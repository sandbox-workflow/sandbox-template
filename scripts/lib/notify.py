"""Send bounded, optional notifications from the sandbox hook adapter."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
from queue import Queue, Empty
import re
import subprocess
import sys
from threading import Thread
import time
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from claude_settings import has_project_hook
from config import SandboxError, load_config, notify_backends, sandbox_root
from local_secret import resolve_secret
from memory import NoRedirect, private_dir
from workspaces import read_json, write_json

STRINGS = {
    "en": {
        "complete": "Turn finished", "attention": "Input needed", "failure": "Agent failed",
        "test": "Test notification", "sample": "Your sandbox notifications are configured.",
    },
    "zh-TW": {
        "complete": "回合已完成", "attention": "需要你的回覆", "failure": "代理程式執行失敗",
        "test": "測試通知", "sample": "沙盒通知已設定完成。",
    },
}
AGENT_NAMES = {"claude": "Claude Code", "codex": "Codex", "copilot": "Copilot CLI", "sandbox": "Sandbox"}
INPUT_NOTIFICATIONS = {"permission_prompt", "elicitation_dialog", "elicitation_url_dialog", "agent_needs_input"}
SUMMARY_LENGTH = 400
DEDUPE_SECONDS = 90
DELIVERY_SECONDS = 3


def safe_summary(value):
    if not isinstance(value, str):
        return ""
    text = re.sub(r"(?i)\b(?:https?|ftp)://[^\s<>]+", "[URL redacted]", value)
    text = re.sub(r"(?i)\b(Bearer|Basic)\s+[A-Za-z0-9._~+/\-=]+", r"\1 [redacted]", text)
    text = re.sub(
        r"""(?i)\b((?:[\w-]*[_-])?(?:token|secret|password|api[_-]?key|authorization))["']?\s*[:=]\s*"""
        r"""(?:"[^"]*"|'[^']*'|[^\s,;}]+)""", r"\1=[redacted]", text,
    )
    text = re.sub(r"\b(?:gh[pousr]_|github_pat_|glpat-|xox[baprs]-|sk-)[\w-]+", "[redacted]", text)
    text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]", " ", text)
    text = " ".join(text.replace("@", "＠").split())
    return text if len(text) <= SUMMARY_LENGTH else text[:SUMMARY_LENGTH - 1].rstrip() + "…"


def event_details(adapter, action, data):
    if action == "notify-stop":
        if adapter == "claude" and (data.get("background_tasks") or data.get("session_crons")):
            return None
        return "complete", data.get("last_assistant_message")
    if action == "notify-permission" and adapter == "codex":
        details = data.get("tool_input")
        description = details.get("description") if isinstance(details, dict) else None
        return "attention", description or data.get("tool_name")
    if action == "notify-notification" and data.get("notification_type") in INPUT_NOTIFICATIONS:
        return "attention", data.get("message")
    if action == "notify-failure":
        if adapter == "claude":
            return "failure", data.get("error_details") or data.get("last_assistant_message") or data.get("error")
        if adapter == "copilot" and data.get("recoverable") is False:
            details = data.get("error")
            return "failure", details.get("message") if isinstance(details, dict) else None
    return None


def message(locale, adapter, status, summary):
    strings = STRINGS.get(locale, STRINGS["en"])
    return {"agent": adapter, "status": status,
            "title": f"{AGENT_NAMES[adapter]} · {strings[status]}",
            "summary": safe_summary(summary) or strings[status]}


def reserve(state, adapter, status, data, summary):
    # Keep only hashes and timestamps. Stable turn IDs distinguish repeated
    # messages in distinct turns even when the client emits them close together.
    session = data.get("session_id") or data.get("sessionId") or ""
    turn = data.get("turn_id") or ""
    timestamp = (data.get("timestamp") or "") if adapter == "copilot" else ""
    key = hashlib.sha256(json.dumps([adapter, status, session, turn, timestamp, summary]).encode()).hexdigest()
    path = state / "recent.json"
    fd = os.open(state / "lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    with os.fdopen(fd, "rb") as lock:
        # A parallel hook already owns the short update. Never wait indefinitely.
        for _ in range(10):
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                time.sleep(0.01)
        else:
            return False
        now = time.time()
        previous = read_json(path) if path.exists() else {}
        recent = {key: value for key, value in previous.items()
                  if type(value) in (int, float) and 0 <= now - value < DEDUPE_SECONDS}
        if key in recent:
            return False
        recent[key] = now
        write_json(path, recent, 0o600)
        return True


def destination(reference):
    url = resolve_secret(reference, "notification destination", allow_literal=True)
    try:
        parts = urlsplit(url)
        if (not url or re.search(r"[\s\\]", url) or not parts.hostname or parts.port == 0
                or parts.username is not None or parts.password is not None or "#" in url
                or (parts.scheme != "https" and not
                    (parts.scheme == "http" and parts.hostname in {"localhost", "127.0.0.1", "::1"}))):
            raise ValueError
    except ValueError:
        raise SandboxError("invalid or missing destination") from None
    return url


def deliver(backend, reference, info):
    text = f"{info['title']}\n{info['summary']}"
    if backend == "desktop":
        subprocess.run(["notify-send", "--", info["title"], info["summary"]],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       check=True, timeout=2)
        return
    headers = {"Content-Type": "application/json"}
    if backend == "ntfy":
        headers = {"Content-Type": "text/plain; charset=utf-8",
                   "Title": info["title"].encode("utf-8")}
        body = info["summary"].encode()
    else:
        payload = {
            "discord": {"content": text, "allowed_mentions": {"parse": []}},
            "slack": {"text": text, "mrkdwn": False, "unfurl_links": False, "unfurl_media": False},
            "webhook": info,
        }[backend]
        body = json.dumps(payload, ensure_ascii=False).encode()
    request = Request(destination(reference), body, headers, method="POST")
    with build_opener(ProxyHandler({}), NoRedirect).open(request, timeout=2):
        pass


def attempt(results, backend, reference, info):
    try:
        deliver(backend, reference, info)
    except SandboxError:
        results.put((backend, "invalid or missing destination"))
    except Exception:
        # Exception strings may contain URLs, response bodies or argv.
        results.put((backend, "delivery failed"))
    else:
        results.put((backend, "sent"))


def send(state, config, backends, info):
    results = Queue()
    pending = set(backends)
    for backend in backends:
        reference = config["notify"]["destinations"].get(backend, "")
        Thread(target=attempt, args=(results, backend, reference, info), daemon=True).start()
    deadline = time.monotonic() + DELIVERY_SECONDS
    outcome = {}
    while pending:
        try:
            backend, result = results.get(timeout=max(0, deadline - time.monotonic()))
        except Empty:
            break
        pending.remove(backend)
        outcome[backend] = result
    outcome.update(dict.fromkeys(pending, "delivery timed out"))
    # A diagnostic names only a backend and a fixed result, never the URL or payload.
    for backend, result in outcome.items():
        write_json(state / (backend + ".json"), {"time": int(time.time()), "result": result}, 0o600)
    return outcome


def hook():
    adapter, action = sys.argv[1:3]
    data = json.loads(sys.stdin.buffer.read(4 * 1024 * 1024))
    if not isinstance(data, dict) or adapter not in {"claude", "codex", "copilot"}:
        return
    # Copilot also loads Claude project/user hooks. Its Claude-format payloads
    # carry a timestamp and its native hooks own notifications.
    if adapter == "claude" and "timestamp" in data:
        return
    cwd = Path(data.get("cwd") or Path.cwd()).resolve()
    root = sandbox_root(cwd)
    if not cwd.is_relative_to(root):
        return
    if adapter == "claude" and sys.argv[3:] == ["user"]:
        project = os.environ.get("CLAUDE_PROJECT_DIR")
        if project and has_project_hook(root, project, action):
            return
    config = load_config(root)
    backends = notify_backends(config)
    if not backends or adapter not in config["agents"]["enabled"]:
        return
    event = event_details(adapter, action, data)
    if event is None:
        return
    status, summary = event
    info = message(config["locale"]["notifications"], adapter, status, summary)
    state = notification_state(root)
    if reserve(state, adapter, status, data, info["summary"]):
        send(state, config, backends, info)


def notification_state(root):
    runtime = root / ".sandbox-runtime"
    runtime.mkdir(exist_ok=True)
    if runtime.is_symlink() or not runtime.is_dir():
        raise SandboxError("Expected a sandbox runtime directory")
    return private_dir(runtime / "notify")


def test():
    parser = argparse.ArgumentParser(description="Send one sample to each active notification backend.")
    parser.add_argument("action", choices=["test"])
    parser.parse_args()
    root = sandbox_root()
    config = load_config(root)
    backends = notify_backends(config)
    if not backends:
        print("No notification backends enabled.")
        return
    locale = config["locale"]["notifications"]
    info = message(locale, "sandbox", "test", STRINGS.get(locale, STRINGS["en"])["sample"])
    result = send(notification_state(root), config, backends, info)
    for backend in backends:
        print(f"{backend}: {result[backend]}")
    sys.exit(any(value != "sent" for value in result.values()))


if __name__ == "__main__":
    try:
        if len(sys.argv) >= 3 and sys.argv[2].startswith("notify-"):
            hook()
        else:
            test()
    except Exception:
        # No traceback, including when local settings are malformed.
        if len(sys.argv) < 3:
            print("Could not run notification test. Check local sandbox settings.", file=sys.stderr)
            sys.exit(1)

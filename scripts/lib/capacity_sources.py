"""Read provider metadata and Herdr load without sending prompts."""

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import select
import shutil
import signal
import subprocess
import tempfile
import time

from claude_snapshot import WINDOWS, read_snapshot
from config import AGENTS, herdr_environment, state_home
from dotfiles import HOME_VARS

TIMEOUT = 15
MAX_LINE = 4 * 1024 * 1024
STATES = ("working", "done", "blocked", "unknown")
HERDR_AGENTS = {"claude-code": "claude", "claude": "claude", "codex": "codex",
                "github-copilot": "copilot", "copilot": "copilot", "copilot-cli": "copilot",
                "gh-copilot": "copilot"}


class Unavailable(Exception):
    """A short error code safe to include in a capacity report."""


def object_value(value):
    return value if isinstance(value, dict) else {}


def array(value):
    return value if isinstance(value, list) else []


def provider_environment(config, provider):
    env = os.environ.copy()
    env.setdefault(HOME_VARS[provider], str(state_home(config) / ("." + provider)))
    env.pop("CLAUDECODE", None)
    env.pop("CLAUDE_CODE_ENTRYPOINT", None)
    if provider == "copilot":
        for key in ("COPILOT_GITHUB_TOKEN", "GITHUB_COPILOT_API_TOKEN", "GH_TOKEN", "GITHUB_TOKEN",
                    "NODE_OPTIONS", "NODE_PATH"):
            env.pop(key, None)
    return env


def executable(name):
    path = shutil.which(name)
    if not path:
        raise Unavailable(f"{name}_not_installed")
    return str(Path(path).absolute())


def run(command, env, *, payload=None, timeout=TIMEOUT):
    with subprocess.Popen(
        command, cwd=tempfile.gettempdir(), env=env, stdin=subprocess.PIPE,
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True,
    ) as process:
        try:
            output, _ = process.communicate(payload, timeout=timeout)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.communicate()
            raise Unavailable("timeout") from None
        return process.returncode, output


def window(used, reset, now, minutes):
    if type(used) not in (int, float) or not 0 <= used <= 100:
        return None
    if type(reset) is not int or reset <= now:
        return None
    return {"duration_minutes": minutes, "used_percent": used,
            "remaining_percent": round(100 - used, 2), "resets_at": reset}


def claude_quota(root, config):
    try:
        written_at, limits = read_snapshot(root)
    except FileNotFoundError:
        raise Unavailable("snapshot_missing") from None
    except (OSError, ValueError):
        raise Unavailable("snapshot_invalid") from None
    now = int(time.time())
    age = now - written_at
    if age < 0:
        raise Unavailable("snapshot_clock_skew")
    windows = {key: None for key in WINDOWS}
    for key, item in limits.items():
        windows[key] = window(item["used_percentage"], item["resets_at"], now, WINDOWS[key])
    stale = age > config["delegation"]["claude_snapshot_max_age_seconds"]
    expired = any(windows[key] is None for key in limits)
    return {
        "status": "stale" if stale else "partial" if expired else "ok",
        "reason": "snapshot_stale" if stale else "window_reset" if expired else None,
        "age_seconds": age, "remaining_is_upper_bound": stale, "windows": windows,
    }


def codex_rpc(config):
    command = [executable("codex"), "app-server"]
    with subprocess.Popen(
        command, cwd=tempfile.gettempdir(), env=provider_environment(config, "codex"),
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        bufsize=0,
    ) as process:
        deadline = time.monotonic() + TIMEOUT
        pending = bytearray()

        def send(method, **fields):
            process.stdin.write((json.dumps({"method": method, **fields}) + "\n").encode())

        def receive(request_id):
            while time.monotonic() < deadline:
                end = pending.find(b"\n")
                if end >= 0:
                    if end > MAX_LINE:
                        raise Unavailable("protocol_error")
                    line = pending[:end]
                    del pending[:end + 1]
                    try:
                        message = object_value(json.loads(line))
                    except ValueError:
                        continue
                    if message.get("id") == request_id:
                        if "error" in message:
                            raise Unavailable("rpc_error")
                        if isinstance(message.get("result"), dict):
                            return message["result"]
                        raise Unavailable("protocol_error")
                    continue

                left = deadline - time.monotonic()
                if left <= 0 or not select.select([process.stdout], [], [], left)[0]:
                    break
                chunk = os.read(process.stdout.fileno(), 65536)
                if not chunk:
                    raise Unavailable("server_exited")
                pending.extend(chunk)
                if len(pending) > MAX_LINE and b"\n" not in pending:
                    raise Unavailable("protocol_error")
            raise Unavailable("timeout")

        try:
            send("initialize", id=1, params={
                "clientInfo": {"name": "sandbox-agent-capacity", "version": "1"},
            })
            receive(1)
            send("initialized")
            send("account/rateLimits/read", id=2)
            return receive(2)
        finally:
            process.kill()


def codex_quota(config):
    result = codex_rpc(config)
    bucket = object_value(object_value(result.get("rateLimitsByLimitId")).get("codex"))
    fallback = object_value(result.get("rateLimits"))
    if not bucket and fallback.get("limitId") == "codex":
        bucket = fallback
    if not bucket:
        raise Unavailable("codex_bucket_missing")

    now = int(time.time())
    labels = {minutes: key for key, minutes in WINDOWS.items()}
    windows = {key: None for key in WINDOWS}
    for key in ("primary", "secondary"):
        item = object_value(bucket.get(key))
        minutes = item.get("windowDurationMins")
        if type(minutes) is int and minutes > 0:
            windows[labels.get(minutes, f"{minutes}_minute")] = window(
                item.get("usedPercent"), item.get("resetsAt"), now, minutes,
            )
    ordinary_usage = result.get("ordinaryUsageAllowed")
    if not any(windows.values()) and type(ordinary_usage) is not bool:
        raise Unavailable("no_active_windows")
    complete = all(windows[key] is not None for key in WINDOWS)
    report = {"status": "ok" if complete else "partial",
              "reason": None if complete else "windows_incomplete", "windows": windows}
    if type(ordinary_usage) is bool:
        report["ordinary_usage_allowed"] = ordinary_usage
    return report


def claude_models(config):
    command = [executable("claude"), "-p", "--input-format", "stream-json",
               "--output-format", "stream-json", "--verbose", "--no-session-persistence",
               "--safe-mode", "--strict-mcp-config", "--setting-sources", ""]
    payload = {
        "type": "control_request", "request_id": "catalog",
        "request": {"subtype": "initialize"},
    }
    _, output = run(command, provider_environment(config, "claude"),
                    payload=(json.dumps(payload) + "\n").encode())
    for line in output.splitlines():
        try:
            message = object_value(json.loads(line))
        except ValueError:
            continue
        response = object_value(message.get("response"))
        result = object_value(response.get("response"))
        if (message.get("type") == "control_response" and response.get("request_id") == "catalog"
                and response.get("subtype") == "success" and isinstance(result.get("models"), list)):
            return result["models"]
    raise Unavailable("catalog_response_missing")


def codex_models(config):
    code, output = run([executable("codex"), "debug", "models"], provider_environment(config, "codex"))
    if code:
        raise Unavailable("catalog_command_failed")
    models = object_value(json.loads(output)).get("models")
    if not isinstance(models, list):
        raise Unavailable("catalog_response_missing")
    return [item for item in models if object_value(item).get("visibility") == "list"]


def copilot_read(root, config, operation):
    if not config["delegation"]["copilot_sdk"]:
        raise Unavailable("copilot_sdk_disabled")
    prefix = root / ".sandbox-runtime/copilot-sdk"
    if not (prefix / "node_modules/@github/copilot-sdk/package.json").is_file():
        raise Unavailable("copilot_sdk_not_installed")
    helper = Path(__file__).with_name("copilot_capacity.cjs")
    command = [executable("node"), str(helper), operation, str(prefix), executable("copilot")]
    code, output = run(command, provider_environment(config, "copilot"), timeout=30)
    if code == 2:
        raise Unavailable("copilot_sdk_version_mismatch")
    if code:
        raise Unavailable("copilot_sdk_read_failed")
    return json.loads(output)


def copilot_models(root, config):
    models = copilot_read(root, config, "models")
    if not isinstance(models, list):
        raise Unavailable("catalog_response_missing")
    return [item for item in models
            if object_value(object_value(item).get("policy")).get("state") != "disabled"]


def copilot_quota(root, config):
    result = object_value(copilot_read(root, config, "quota"))
    premium = object_value(object_value(result.get("quotaSnapshots")).get("premium_interactions"))
    if not premium:
        raise Unavailable("copilot_premium_quota_missing")
    if premium.get("entitlementRequests") == -1:
        return {"status": "ok", "reason": None, "unlimited": True, "windows": {}}
    remaining = premium.get("remainingPercentage")
    if type(remaining) not in (int, float) or not 0 <= remaining <= 100:
        raise Unavailable("copilot_premium_quota_invalid")

    reset = None
    if isinstance(premium.get("resetDate"), str):
        try:
            date = datetime.fromisoformat(premium["resetDate"])
            reset = int((date if date.tzinfo else date.replace(tzinfo=timezone.utc)).timestamp())
        except (ValueError, OverflowError):
            pass
    if reset is not None and reset <= time.time():
        return {"status": "partial", "reason": "window_reset",
                "windows": {"premium_interactions": None}}
    return {"status": "ok" if reset else "partial", "reason": None if reset else "reset_unknown",
            "windows": {"premium_interactions": {
                "duration_minutes": None, "used_percent": round(100 - remaining, 2),
                "remaining_percent": remaining, "resets_at": reset,
            }}}


def herdr_load(config, lead):
    if not config["modules"]["herdr"]:
        raise Unavailable("herdr_disabled")
    session = config["herdr"]["session"]
    if not session:
        raise Unavailable("no_configured_core")
    env = herdr_environment(session)
    if not lead and env.get("HC_TERMINAL_SOCKET") in (None, env.get("HC_SOCKET")):
        lead = env.get("HC_TERMINAL_ID")
    code, output = run([executable("hc"), "ls", "--json"], env, timeout=5)
    if code:
        raise Unavailable("herdr_list_failed")
    rows = object_value(json.loads(output)).get("terminals")
    if not isinstance(rows, list):
        raise Unavailable("herdr_response_invalid")

    counts = {provider: dict.fromkeys(STATES, 0) for provider in (*AGENTS, "other")}
    excluded = False
    incomplete = False
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("address"), str):
            incomplete = True
            continue
        if lead and row["address"] == lead:
            excluded = True
        elif row.get("state") != "finished":
            agent = row.get("agent")
            provider = HERDR_AGENTS.get(agent, "other") if isinstance(agent, str) else "other"
            status = row.get("status") if row.get("state") == "live" else None
            state = "done" if status == "idle" else status if status in STATES else "unknown"
            counts[provider][state] += 1

    reason = None
    if not excluded:
        reason = "lead_not_found" if lead else "lead_unidentified"
    elif incomplete:
        reason = "invalid_terminal_rows"
    return {"status": "partial" if reason else "ok", "reason": reason,
            "lead_excluded": excluded, "counts": counts}

"""Run one pinned Hindsight hook for an enabled bank, or do nothing."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

from claude_settings import has_project_hook
from config import load_config, memory_agents, sandbox_root
from memory import (
    apply_policy, bank_for, child_environment, client_path, create_state, load_client,
    reachable, redact, runtime_dir, session_disabled,
)

# Each limit stays below the timeout in the matching hook registration.
EVENTS = {"memory-session-start": ("sessionstart-hook", 12), "memory-prompt": ("hook", 12),
          "memory-stop": ("stop-hook", 55)}
# The client keeps retry cursors for three days. Older scratch has no use.
SCRATCH_SECONDS = 7 * 24 * 3600


def first_bank(state, agent, session, event, bank):
    """Remember where a session began, so one that moves never retains elsewhere."""
    path = state / "sessions" / hashlib.sha256(f"{agent}:{session}".encode()).hexdigest()
    if event != "memory-stop":
        try:
            with path.open("x") as stream:
                stream.write(bank or "")
        except FileExistsError:
            os.utime(path)
    return path.read_text() if path.is_file() else None


def prune(state):
    cutoff = time.time() - SCRATCH_SECONDS
    for directory in (state / "tmp", state / "sessions"):
        for path in directory.rglob("*"):
            try:
                if path.is_file() and path.stat().st_mtime < cutoff:
                    path.unlink()
            except OSError:
                continue


def run_client(state, entry, data, limit):
    env = child_environment(
        # Keep vendor files out of the user's home and the shared /tmp.
        HOME=str(state / "home"), TMPDIR=str(state / "tmp"),
        HINDSIGHT_CONFIG=str(state / "client.json"),
        HINDSIGHT_LOG_FILE=str(state / "logs/plugin.log"),
        HINDSIGHT_DIAG_FILE=str(state / "logs/diag.jsonl"),
        HINDSIGHT_USAGE_FILE=str(state / "logs/usage.jsonl"),
        # The config file overrides these. If the client cannot read it, they
        # keep the client off instead of letting it use its Cloud default.
        HINDSIGHT_DISABLED="true", HINDSIGHT_SERVER_MODE="self-hosted",
        HINDSIGHT_API_URL="http://127.0.0.1:9", HINDSIGHT_OPT_IN_ONLY="true",
        HINDSIGHT_AUTO_UPDATE="false", HINDSIGHT_CODEBASE_SURVEY="false",
        HINDSIGHT_AUTO_SEED="false", HINDSIGHT_GIT_INGEST="none",
    )
    result = subprocess.run(["node", str(entry)], input=json.dumps(data), text=True, cwd=state,
                            env=env, capture_output=True, timeout=limit)
    return json.loads(result.stdout) if result.returncode == 0 and result.stdout.strip() else {}


def prompt_output(agent, data, reply):
    """Keep recalled context only. Drop banners and failure notices."""
    if agent == "copilot":
        # This hook replaces the prompt, so accept only an addition to it.
        original = data.get("transformedPrompt")
        changed = reply.get("modifiedTransformedPrompt")
        if not isinstance(original, str) or not original.strip() or not isinstance(changed, str):
            return None
        added = changed.removeprefix(original.lstrip())
        if added == changed or not added.strip():
            return None
        return {"modifiedTransformedPrompt": original + added}
    context = reply.get("hookSpecificOutput", {}).get("additionalContext")
    if not isinstance(context, str) or not context.strip():
        return None
    return {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": context}}


def evaluate(agent, event, data, scope=None):
    suffix, limit = EVENTS[event]
    cwd = Path(data["cwd"]).resolve()
    root = sandbox_root(cwd)
    config = load_config(root)
    if agent not in memory_agents(config) or not client_path(root, config).exists():
        return None
    if agent == "claude":
        # Copilot CLI also loads .claude/settings.json. Its payloads carry a
        # timestamp, Claude Code's do not, and it has its own memory hooks.
        if "timestamp" in data:
            return None
        project = os.environ.get("CLAUDE_PROJECT_DIR")
        if scope == "user" and project and has_project_hook(root, project, event):
            return None
    client = load_client(root, config)
    bank = bank_for(client, cwd)
    state = create_state(root, config)
    started = first_bank(state, agent, data["sessionId" if agent == "copilot" else "session_id"], event, bank)
    runtime, installed = runtime_dir(root, config)
    entry = runtime / f"dist/{agent}-{suffix}.js"
    if bank is None or not installed or not entry.is_file() or not shutil.which("node"):
        return None
    if event == "memory-stop" and (
            started != bank or client["banks"].get(bank, {}).get("retainSessions") is False):
        return None
    if not reachable(client):
        return None
    if event == "memory-session-start":
        prune(state)
    elif event == "memory-stop":
        apply_policy(root, config, client, [bank])
    # The client compares paths literally. Give it the directory checked here.
    reply = run_client(state, entry, {**data, "cwd": str(cwd)}, limit)
    if event != "memory-prompt":
        return None
    output = prompt_output(agent, data, reply)
    return redact(client, json.dumps(output)) if output else None


def main():
    # Memory is optional context. Every failure leaves the agent without it.
    try:
        if session_disabled():
            return
        agent, event, *scope = sys.argv[1:]
        output = evaluate(agent, event, json.load(sys.stdin), next(iter(scope), None))
        if output:
            print(output)
    except Exception as error:
        print(f"Memory hook skipped ({type(error).__name__})", file=sys.stderr)


if __name__ == "__main__":
    main()

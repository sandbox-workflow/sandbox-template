"""Normalize vendor hook payloads and adapt the response to each CLI."""
import json
import os
from pathlib import Path
import sys

from awareness import hook_context, status
from claude_settings import has_project_hook
from config import load_config, sandbox_root
from guard import guard_command


def tool_call(data):
    name = data.get("tool_name", data.get("toolName"))
    if name not in {"Bash", "bash", "shell", "exec_command"}:
        return {}
    details = data.get("tool_input", data.get("toolArgs", {}))
    if isinstance(details, str):
        try:
            details = json.loads(details)
        except ValueError:
            details = {"command": details}
    return details if isinstance(details, dict) else {}


def evaluate(adapter, event, data, scope=None):
    cwd = Path(data.get("cwd") or Path.cwd()).resolve()
    root = sandbox_root(cwd)
    config = load_config(root)
    if adapter == "claude" and scope == "user":
        project = os.environ.get("CLAUDE_PROJECT_DIR")
        if project and has_project_hook(root, project, event):
            return {}
    if adapter not in config["agents"]["enabled"]:
        return {}
    if event == "pre-tool":
        details = tool_call(data)
        location = details.get("workdir") or details.get("cwd")
        target = (cwd / location).resolve() if isinstance(location, str) else cwd
        reason = guard_command(root, target, details.get("command", details.get("cmd")), config)
        if reason and adapter == "copilot":
            return {"permissionDecision": "deny", "permissionDecisionReason": reason}
        if reason:
            return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                           "permissionDecision": "deny",
                                           "permissionDecisionReason": reason}}
        return {}
    if not config["modules"]["environment"]:
        return {}
    result = status(root, config, cwd, adapter)
    session_id = data.get("session_id", data.get("sessionId"))
    prompt = data.get("prompt", data.get("initialPrompt", data.get("initial_prompt", "")))
    return hook_context(root, result, adapter, event,
                        session_id if isinstance(session_id, str) else None,
                        prompt if isinstance(prompt, str) else "")


def main():
    try:
        adapter, event, *scope = sys.argv[1:]
        data = json.load(sys.stdin)
        if not isinstance(data, dict):
            raise ValueError("Expected a JSON object")
        print(json.dumps(evaluate(adapter, event, data, next(iter(scope), None))))
    except Exception as error:
        # Never turn a parser or probe failure into an unintended denial.
        print(f"Sandbox hook skipped ({type(error).__name__})", file=sys.stderr)
        print("{}")


if __name__ == "__main__":
    main()

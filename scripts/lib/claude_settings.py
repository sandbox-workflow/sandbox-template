"""Maintain workspace Claude Code hook registrations without replacing user settings."""
import argparse
from copy import deepcopy
from pathlib import Path
import stat

from config import SandboxError, cli, load_config, sandbox_root
from workspaces import atomic_write, directory, manifests, read_json, sandbox_lock, write_json

SETTINGS = ".claude/settings.json"
EVENTS = {
    "SessionStart": ("session-start", "environment"),
    "UserPromptSubmit": ("prompt", "environment"),
    "PreToolUse": ("pre-tool", "guardrails"),
}
STAMP = " # sandbox-template workspace hook"
# Walk from the hook's working directory to the owning runtime. Keep the
# command portable when the workspace is versioned or the checkout moves.
FIND_ROOT = (
    'sandbox_dir="$PWD"; '
    'while [ "$sandbox_dir" != / ] && '
    ' ! { [ -x "$sandbox_dir/scripts/hooks/adapter.sh" ] && '
    ' { [ -f "$sandbox_dir/.sandbox-runtime/root.json" ] || '
    '   { [ -d "$sandbox_dir/repos" ] && [ -d "$sandbox_dir/workspaces" ]; }; }; }; do '
    '  sandbox_dir="${sandbox_dir%/*}"; sandbox_dir="${sandbox_dir:-/}"; '
    'done; '
    'if [ "$sandbox_dir" = / ]; then sandbox_dir="${SANDBOX_ROOT:-}"; fi; '
    'if [ -n "$sandbox_dir" ] && [ -x "$sandbox_dir/scripts/hooks/adapter.sh" ]; then '
    '  SANDBOX_ROOT="$sandbox_dir" exec "$sandbox_dir/scripts/hooks/adapter.sh"'
)
INSTRUCTION_MODE = "claude-md-and-agents-md"


def managed(handler):
    command = handler.get("command") if isinstance(handler, dict) else None
    return isinstance(command, str) and command.endswith(STAMP)


def handler_group(event, action):
    command = f"{FIND_ROOT} claude {action}; fi{STAMP}"
    group = {"hooks": [{"type": "command", "command": command, "timeout": 5}]}
    if event == "PreToolUse":
        group["matcher"] = "Bash"
    return group


def without_managed(path, groups):
    result = []
    if not isinstance(groups, list):
        raise SandboxError(f"Expected a Claude hook group list in {path}")
    for group in groups:
        if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
            raise SandboxError(f"Expected a Claude hook group object in {path}")
        handlers = group["hooks"]
        kept = [handler for handler in handlers if not managed(handler)]
        if kept or not handlers:
            result.append({**group, "hooks": kept})
    return result


def with_instruction_mode(settings):
    layer = settings
    for key in ("pluginConfigs", "agents-md@builtin", "options"):
        layer = layer.setdefault(key, {})
        if not isinstance(layer, dict):
            return
    layer.setdefault("instructionFiles", INSTRUCTION_MODE)


def write_workspace_settings(workspace, config):
    path = workspace / SETTINGS
    wanted = {
        event: handler_group(event, action)
        for event, (action, module) in EVENTS.items()
        if "claude" in config["agents"]["enabled"] and config["modules"][module]
    }
    if path.parent.is_symlink():
        raise SandboxError(f"Expected a real Claude settings directory: {path.parent}")
    existing = path.exists() or path.is_symlink()
    if not wanted and not existing:
        return
    settings = read_json(path) if existing else {}
    result = settings.copy()
    live_hooks = settings.get("hooks", {})
    if not isinstance(live_hooks, dict):
        raise SandboxError(f"Expected a Claude hooks object in {path}")
    hooks = live_hooks.copy()
    for event in EVENTS:
        if event not in live_hooks and event not in wanted:
            continue
        groups = without_managed(path, live_hooks.get(event, []))
        if event in wanted:
            groups.append(wanted[event])
        if groups or live_hooks.get(event) == []:
            hooks[event] = groups
        else:
            del hooks[event]
    if hooks or ("hooks" in settings and not live_hooks):
        result["hooks"] = hooks
    else:
        result.pop("hooks", None)
    if wanted and config["modules"]["agents_md"]:
        result["pluginConfigs"] = deepcopy(result.get("pluginConfigs", {}))
        with_instruction_mode(result)
    if not existing or result != settings:
        directory(path.parent, create=True)
        mode = stat.S_IMODE(path.stat().st_mode) if existing else 0o644
        if existing and wanted and not any(
            managed(handler) for event in EVENTS for group in live_hooks.get(event, [])
            for handler in group["hooks"]
        ):
            backup = path.with_name("settings.local.pre-sandbox.json")
            if not backup.exists() and not backup.is_symlink():
                atomic_write(backup, path.read_bytes().decode(), 0o600)
        write_json(path, result, mode)


def sync_workspace_hooks(root, config):
    for data in manifests(root):
        write_workspace_settings(root / "workspaces" / data["name"], config)


def has_project_hook(root, project, action):
    """Avoid duplicate user-hook work where an active project hook owns the event."""
    event = next((name for name, (name_action, _) in EVENTS.items() if name_action == action), None)
    if event is None:
        return False
    project = Path(project).resolve()
    workspace = project.parent == root / "workspaces" and (project / ".workspace.json").is_file()
    if project != root and not workspace:
        return False
    try:
        groups = read_json(project / SETTINGS).get("hooks", {}).get(event, [])
        handlers = [handler for group in groups for handler in group["hooks"]]
        if project == root:
            return any(handler.get("command") ==
                       f'"${{CLAUDE_PROJECT_DIR}}/scripts/hooks/adapter.sh" claude {action}'
                       for handler in handlers)
        return any(managed(handler) for handler in handlers)
    except (OSError, ValueError, SandboxError, AttributeError, TypeError, KeyError):
        return False


def main():
    parser = argparse.ArgumentParser(description="Synchronize Claude hooks in registered workspaces.")
    parser.parse_args()
    root = sandbox_root()
    with sandbox_lock(root):
        sync_workspace_hooks(root, load_config(root))


if __name__ == "__main__":
    cli(main)

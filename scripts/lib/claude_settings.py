"""Maintain Claude Code project hook registrations without replacing user settings."""
import argparse
from copy import deepcopy
from pathlib import Path
import stat

from config import SandboxError, cli, load_config, memory_agents, notify_backends, sandbox_root
from workspaces import atomic_write, directory, manifests, read_json, sandbox_lock, write_json

SETTINGS = ".claude/settings.json"
HOOKS = (
    ("SessionStart", "session-start", "environment", 5),
    ("UserPromptSubmit", "prompt", "environment", 5),
    ("PreToolUse", "pre-tool", "guardrails", 5),
    ("SessionStart", "memory-session-start", "memory", 15),
    ("UserPromptSubmit", "memory-prompt", "memory", 15),
    ("Stop", "memory-stop", "memory", 60),
    ("Stop", "notify-stop", "notify", 6),
    ("StopFailure", "notify-failure", "notify", 6),
    ("Notification", "notify-notification", "notify", 6),
)
EVENTS = tuple(dict.fromkeys(event for event, *_ in HOOKS))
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
ROOT_COMMAND = '"${CLAUDE_PROJECT_DIR}/scripts/hooks/adapter.sh" claude '
INSTRUCTION_MODE = "claude-md-and-agents-md"
AUTO_MEMORY = "autoMemoryEnabled"
# The memory SessionStart hook records the setting that disabling the module restores.
PREVIOUS = {" (auto memory was unset)": None, " (auto memory was on)": True}


def managed(handler):
    command = handler.get("command") if isinstance(handler, dict) else None
    return isinstance(command, str) and STAMP in command


def handler_group(event, action, timeout, *, root=False):
    command = ROOT_COMMAND + action if root else f"{FIND_ROOT} claude {action}; fi"
    group = {"hooks": [{"type": "command", "command": command + STAMP, "timeout": timeout}]}
    if event == "PreToolUse":
        group["matcher"] = "Bash"
    return group


def wanted_hooks(config, *, root=False):
    """Return managed groups per event. The root file carries its other hooks itself."""
    wanted = {}
    for event, action, module, timeout in HOOKS:
        if module == "memory":
            enabled = "claude" in memory_agents(config)
        elif module == "notify":
            enabled = "claude" in config["agents"]["enabled"] and notify_backends(config)
        else:
            enabled = not root and "claude" in config["agents"]["enabled"] and config["modules"][module]
        if enabled:
            wanted.setdefault(event, []).append(handler_group(event, action, timeout, root=root))
    return wanted


def sync_auto_memory(settings, result, enabled):
    """Use one memory source while enabled, then put the project's own setting back."""
    commands = [handler["command"] for group in settings.get("hooks", {}).get("SessionStart", [])
                for handler in group["hooks"] if managed(handler)]
    note = next((note for note in PREVIOUS for command in commands if command.endswith(note)), "")
    if enabled:
        if result.get(AUTO_MEMORY) is not False:
            note = " (auto memory was on)" if result.get(AUTO_MEMORY) else " (auto memory was unset)"
            result[AUTO_MEMORY] = False
        for group in result["hooks"]["SessionStart"]:
            for handler in group["hooks"]:
                if managed(handler) and " claude memory-session-start" in handler["command"]:
                    handler["command"] += note
    elif note and result.get(AUTO_MEMORY) is False:
        del result[AUTO_MEMORY]
        if PREVIOUS[note] is not None:
            result[AUTO_MEMORY] = PREVIOUS[note]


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


def write_project_settings(project, config, *, root=False):
    path = project / SETTINGS
    wanted = wanted_hooks(config, root=root)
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
            groups.extend(wanted[event])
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
    sync_auto_memory(settings, result, "claude" in memory_agents(config))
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


def sync_project_hooks(root, config):
    write_project_settings(root, config, root=True)
    for data in manifests(root):
        write_project_settings(root / "workspaces" / data["name"], config)


def has_project_hook(root, project, action):
    """Avoid duplicate user-hook work where an active project hook owns the event."""
    event = next((name for name, name_action, *_ in HOOKS if name_action == action), None)
    if event is None:
        return False
    project = Path(project).resolve()
    workspace = project.parent == root / "workspaces" and (project / ".workspace.json").is_file()
    if project != root and not workspace:
        return False
    try:
        groups = read_json(project / SETTINGS).get("hooks", {}).get(event, [])
        commands = [handler.get("command", "").split(STAMP)[0] for group in groups
                    for handler in group["hooks"] if project == root or managed(handler)]
        suffix = "" if project == root else "; fi"
        return any(command.endswith(f" claude {action}{suffix}") for command in commands)
    except (OSError, ValueError, SandboxError, AttributeError, TypeError, KeyError):
        return False


def main():
    parser = argparse.ArgumentParser(description="Synchronize Claude hooks in the root and registered workspaces.")
    parser.parse_args()
    root = sandbox_root()
    with sandbox_lock(root):
        sync_project_hooks(root, load_config(root))


if __name__ == "__main__":
    cli(main)

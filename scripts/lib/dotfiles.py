"""Stow an allowlist of local adapter settings, with recoverable imports."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shlex
import stat
import subprocess
import sys

from config import AGENTS, SandboxError, memory_agents, notify_backends, state_home
from workspaces import atomic_write, directory, read_json, write_json

FILES = {
    "claude": [".claude/settings.json"],
    "codex": [".codex/hooks.json", ".codex/rules/sandbox-guardrails.rules"],
    "copilot": [".copilot/hooks/sandbox.json"],
}
HOME_VARS = {"claude": "CLAUDE_CONFIG_DIR", "codex": "CODEX_HOME", "copilot": "COPILOT_HOME"}


def digest(contents):
    return hashlib.sha256(contents.encode()).hexdigest()


def selected_files(agents):
    return {relative: agent for agent in agents for relative in FILES[agent]}


def merge_settings(existing, required):
    if isinstance(existing, dict) and isinstance(required, dict):
        result = existing.copy()
        for key, value in required.items():
            result[key] = merge_settings(result[key], value) if key in result else value
        return result
    if isinstance(existing, list) and isinstance(required, list):
        return existing + [value for value in required if value not in existing]
    return existing


def rule_text(template, root, config):
    enabled = config["modules"]["guardrails"]
    result = []
    for line in template.splitlines():
        if line.startswith("# guard:"):
            enabled = config["modules"]["guardrails"] and config["guard"][line.split(":", 1)[1]]
        elif line.startswith("#") or enabled:
            encoded_root = json.dumps(str(root), ensure_ascii=False)[1:-1]
            result.append(line.replace("@SANDBOX_ROOT@", encoded_root))
    return "\n".join(result) + "\n"


def hook_enabled(config, agent, command):
    action = command.split()[-1]
    if action.startswith("notify-"):
        return bool(notify_backends(config))
    if action.startswith("memory-"):
        return agent in memory_agents(config)
    return config["modules"]["guardrails" if action == "pre-tool" else "environment"]


def rendered(root, config, relative, agent, original):
    template = (root / "dotfiles" / agent / relative).read_text()
    if relative.endswith(".rules"):
        existing = original.rstrip() + "\n" if original else ""
        return existing + rule_text(template, root, config)
    template = json.loads(template)
    hook_command = ("SANDBOX_ROOT=" + shlex.quote(str(root)) + " " +
                    shlex.quote(str(root / "scripts/hooks/adapter.sh")))
    field = "bash" if agent == "copilot" else "command"
    for event, entries in list(template["hooks"].items()):
        # Each template entry registers one hook.
        entries = [entry for entry in entries
                   if hook_enabled(config, agent, entry.get("hooks", [entry])[0][field])]
        if not entries:
            del template["hooks"][event]
            continue
        template["hooks"][event] = entries
        for entry in entries:
            for hook in entry.get("hooks", [entry]):
                hook[field] = hook[field].replace("@SANDBOX_HOOK_COMMAND@", hook_command)
                if agent == "claude":
                    hook[field] += " user"
    previous = json.loads(original) if original is not None else {}
    if not isinstance(previous, dict):
        raise SandboxError(f"Expected an existing JSON object for {relative}")
    return json.dumps(merge_settings(previous, template), indent=2) + "\n"


def hook_files(config, agent, relative):
    override = os.environ.get(HOME_VARS[agent])
    home = Path(override).expanduser() if override else state_home(config) / ("." + agent)
    if agent == "codex":
        return [home / Path(relative).name]
    return sorted((home / "hooks").glob("*.json"))


def hook_commands(data, agent, event):
    if not isinstance(data, dict) or (agent == "copilot" and data.get("version") != 1):
        return
    hooks = data.get("hooks")
    groups = hooks.get(event) if isinstance(hooks, dict) else None
    if not isinstance(groups, list):
        return
    field = "bash" if agent == "copilot" else "command"
    for group in groups:
        if not isinstance(group, dict):
            continue
        handlers = [group] if agent == "copilot" else group.get("hooks")
        if not isinstance(handlers, list):
            continue
        for handler in handlers:
            command = handler.get(field) if isinstance(handler, dict) else None
            if isinstance(command, str) and handler.get("type") == "command":
                try:
                    yield tuple(shlex.split(command)[-3:])
                except ValueError:
                    continue


def warn_missing_hooks(root, config):
    for agent, name in (("codex", "Codex CLI"), ("copilot", "GitHub Copilot CLI")):
        if agent not in config["agents"]["enabled"]:
            continue
        relative = FILES[agent][0]
        expected = json.loads(rendered(root, config, relative, agent, None))
        if not expected["hooks"]:
            continue
        settings = []
        for path in hook_files(config, agent, relative):
            try:
                if path.is_file():
                    settings.append(json.loads(path.read_text()))
            except (OSError, ValueError):
                continue
        missing = []
        for event in expected["hooks"]:
            installed = {command for data in settings for command in hook_commands(data, agent, event)}
            for command in hook_commands(expected, agent, event):
                if command not in installed:
                    module = command[-1].split("-")[0]
                    missing.append(event + (f" {module}" if module in {"memory", "notify"} else ""))
        if missing:
            print(f"Warning: {name} sandbox user hooks are missing ({', '.join(missing)}). "
                  "Enable modules.dotfiles and run setup.sh --link-dotfiles, or install the "
                  "user hook file manually. See modules/environment/MODULE.md.", file=sys.stderr)


def target_path(home, relative):
    path = home / relative
    for parent in path.parents:
        if parent == home:
            break
        if parent.is_symlink() or (parent.exists() and not parent.is_dir()):
            raise SandboxError(f"Existing directory layout needs manual import: {parent}")
    return path


def own_link(path, source):
    return path.is_symlink() and (path.parent / os.readlink(path)).resolve() == source


def stow(packages, home, agents, *, simulate=False, delete=False):
    if not agents:
        return
    args = ["stow", "--no-folding", "--dir", str(packages), "--target", str(home)]
    if simulate:
        args.append("--simulate")
    args.append("--delete" if delete else "--stow")
    # Stow reads .stowrc by default. Ignore the caller's rc to avoid inherited
    # --adopt or override patterns taking ownership of unmanaged settings.
    env = {key: value for key, value in os.environ.items() if key != "HOME"}
    result = subprocess.run([*args, "--", *sorted(agents)], cwd=packages,
                            env=env, text=True, capture_output=True)
    if result.returncode:
        raise SandboxError("Stow could not update links: " + result.stderr.strip())


def check_installed(home, packages, records):
    for relative, record in records.items():
        agent = record["agent"]
        path = target_path(home, relative)
        source = packages / agent / relative
        if not own_link(path, source) or not source.is_file():
            raise SandboxError(f"Managed link changed since setup: {path}")
        if digest(source.read_text()) != record["digest"]:
            raise SandboxError(f"Managed file has local edits: {path}. Preserve them before changing links.")


def link(root, config, *, import_existing=False, unlink=False):
    home = state_home(config)
    if not home.is_dir():
        raise SandboxError(f"Create the configured state_home before linking dotfiles: {home}")
    for agent in config["agents"]["enabled"] if not unlink else AGENTS:
        override = os.environ.get(HOME_VARS[agent])
        if not unlink and override and Path(override).expanduser().resolve() != home / ("." + agent):
            raise SandboxError(f"{HOME_VARS[agent]} differs from the configured Stow destination")
    local = directory(root / "dotfiles" / ".local", create=True)
    local.chmod(0o700)
    stem = hashlib.sha256(str(home).encode()).hexdigest()[:16]
    store = directory(local / stem, create=True)
    packages = directory(store / "stow", create=True)
    ledger = store / "links.json"
    current = read_json(ledger) if ledger.exists() or ledger.is_symlink() else {}
    check_installed(home, packages, current)
    desired = selected_files(config["agents"]["enabled"]) if not unlink else {}
    removed = current.keys() - desired.keys()
    if removed and not unlink:
        raise SandboxError("Unlink the current packages before changing agents.enabled")
    if unlink:
        if not current:
            return
        for relative, record in current.items():
            if record.get("backup") and not (store / record["backup"]).is_file():
                raise SandboxError(f"Missing backup for {relative}")
        agents = {record["agent"] for record in current.values()}
        stow(packages, home, agents, simulate=True, delete=True)
        stow(packages, home, agents, delete=True)
        for relative, record in current.items():
            if record.get("backup"):
                target = home / relative
                target.parent.mkdir(exist_ok=True, parents=True)
                if os.path.lexists(target):
                    raise SandboxError(f"Unexpected file after unlinking. Backup retained: {target}")
                atomic_write(target, (store / record["backup"]).read_bytes().decode(), record["mode"])
        ledger.unlink()
        # Remove only the generated package tree so later installs cannot adopt
        # stale files. Imports and backups stay available.
        for relative, record in current.items():
            (packages / record["agent"] / relative).unlink(missing_ok=True)
        return

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    stage = {}
    for relative, agent in desired.items():
        target = target_path(home, relative)
        record = current.get(relative, {"agent": agent}).copy()
        original_path = store / "imports" / agent / relative
        existing = None
        if relative not in current and os.path.lexists(target):
            if not import_existing or target.is_symlink() or not target.is_file():
                raise SandboxError(f"Existing file needs consent and import before linking: {target}")
            existing = target.read_bytes().decode()
            record["mode"] = stat.S_IMODE(target.stat().st_mode)
            record["backup"] = str(Path("backups") / timestamp / agent / relative)
        original = existing
        if existing is None and record.get("backup"):
            original = original_path.read_bytes().decode()
        contents = rendered(root, config, relative, agent, original)
        record["digest"] = digest(contents)
        stage[relative] = (record, contents, existing)

    retired = []
    touched = []
    try:
        for relative, (record, contents, existing) in stage.items():
            agent = record["agent"]
            package = packages / agent
            source = package / relative
            source.parent.mkdir(parents=True, exist_ok=True)
            ignore = package / ".stow-local-ignore"
            if not ignore.exists():
                atomic_write(ignore, (root / "dotfiles" / agent / ignore.name).read_text())
            if existing is not None:
                imported = store / "imports" / agent / relative
                backup = store / record["backup"]
                for path in (imported, backup):
                    path.parent.mkdir(parents=True, exist_ok=True)
                    atomic_write(path, existing, 0o600)
                target = home / relative
                if target.is_symlink() or target.read_bytes().decode() != existing:
                    raise SandboxError(f"Settings changed during import: {target}")
                target.unlink()
                retired.append((target, existing, record["mode"]))
            previous = source.read_text() if source.is_file() else None
            if previous != contents:
                atomic_write(source, contents, 0o600)
                touched.append((source, previous))
        agents = set(desired.values())
        stow(packages, home, agents, simulate=True)
        stow(packages, home, agents)
        records = {relative: data[0] for relative, data in stage.items()}
        check_installed(home, packages, records)
        if records != current:
            write_json(ledger, records, 0o600)
    except (OSError, SandboxError):
        for relative, agent in desired.items():
            target = home / relative
            if relative not in current and own_link(target, packages / agent / relative):
                target.unlink()
        for target, existing, mode in retired:
            if not os.path.lexists(target):
                atomic_write(target, existing, mode)
        for source, previous in touched:
            if previous is None:
                source.unlink(missing_ok=True)
            else:
                atomic_write(source, previous, 0o600)
        raise

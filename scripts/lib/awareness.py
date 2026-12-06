"""Observe execution context and render concise workspace routing hints."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
from urllib.parse import urlsplit

from config import AGENTS, cli, load_config, sandbox_root
from forge import is_gitea_cli
from workspaces import atomic_write, current_group, current_workspace, manifests

CLIS = {
    "claude": ["--version"], "codex": ["--version"], "copilot": ["--version"],
    "hc": ["--version"], "stow": ["--version"], "jq": ["--version"],
    "python3": ["--version"], "node": ["--version"], "git": ["--version"],
    "docker": ["--version"], "kubectl": ["version", "--client"],
    "chezmoi": ["--version"], "yadm": ["--version"], "dotbot": ["--version"],
}


def read(path):
    try:
        return Path(path).read_text().strip()
    except OSError:
        return ""


def provenance(value, source):
    return {"value": value or "unknown", "source": source if value else "unknown"}


def is_wsl():
    release = platform.release().lower()
    return ("microsoft" in release or "wsl" in release
            or any(os.environ.get(key) for key in ("WSL_INTEROP", "WSL_DISTRO_NAME")))


def substrate():
    cgroup = read("/proc/1/cgroup").lower()
    if (Path("/.dockerenv").exists() or Path("/run/.containerenv").exists()
            or os.environ.get("container")
            or any(marker in cgroup for marker in ("docker", "kubepods", "containerd"))):
        return "container"
    return "wsl" if is_wsl() else "host" if platform.system() == "Linux" else None


def executable_ancestors():
    pid = os.getppid()
    for _ in range(32):
        if pid <= 1:
            break
        proc = Path("/proc") / str(pid)
        comm = read(proc / "comm")
        if comm:
            yield Path(comm).name
        try:
            executable = Path(os.readlink(proc / "exe")).name
            yield executable
            if executable in {"herdr-core", "herdr-core.exe"} or comm in {"herdr-core", "herdr-core.exe"}:
                args = (proc / "cmdline").read_bytes().split(b"\0")
                if args[1:2] == [b"hold"]:
                    yield "herdr-holder"
        except OSError:
            pass
        parent = re.search(r"^PPid:\s*(\d+)$", read(proc / "status"), flags=re.MULTILINE)
        if not parent or int(parent[1]) == pid:
            break
        pid = int(parent[1])


def observed_runtime(records):
    for name in records:
        if name in AGENTS:
            return name + "-cli"
    return None


def observed_terminal(records):
    terminal_id = os.environ.get("HC_TERMINAL_ID", "")
    if (re.fullmatch(r"t[0-9a-z]+", terminal_id) and os.environ.get("HC_TERMINAL_SOCKET")
            or "herdr-holder" in records):
        return "herdr-terminal"
    if os.environ.get("TMUX") or "tmux" in records:
        return "tmux"
    if os.environ.get("TERM_PROGRAM"):
        return os.environ["TERM_PROGRAM"]
    return None


def status(root, config, cwd, adapter=None):
    workspace = current_workspace(root, cwd)
    if workspace:
        role = "workspace"
    elif cwd.is_relative_to(root) and not cwd.is_relative_to(root / "workspaces"):
        role = "root"
    else:
        role = "stray"
    records = list(executable_ancestors())
    runtime = adapter + "-cli" if adapter else observed_runtime(records)
    return {
        "root": provenance(str(root), "explicit" if os.environ.get("SANDBOX_ROOT") else "discovered"),
        "environment_name": provenance(config["machine"]["environment_name"], "explicit"),
        "substrate": provenance(substrate(), "observed"),
        "terminal_frontend": provenance(observed_terminal(records), "observed"),
        "agent_runtime": provenance(runtime, "hook" if adapter else "observed"),
        "role": role, "cwd": str(cwd),
        "workspace": workspace.name if workspace else None,
        "worktree_group": current_group(workspace, cwd) if workspace else None,
    }


def fingerprint(result):
    data = {key: value for key, value in result.items() if key != "cwd"}
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def one_line(value):
    return " ".join(str(value).split())


def context(result, registry=(), *, prompt="", changed=False):
    values = [f"{key}={one_line(result[key]['value'])} ({result[key]['source']})" for key in (
        "root", "environment_name", "substrate", "terminal_frontend", "agent_runtime"
    )]
    lines = ["Sandbox environment: " + ", ".join(values),
             "Use this context for diagnostics only.",
             "Sandbox role: " + result["role"]]
    if changed:
        lines.append("The environment or workspace context changed since the last observed event.")
    if result["workspace"]:
        lines.append(f"Workspace: {result['workspace']}; cwd group: {result['worktree_group']}. "
                     "The cwd group is a hint. Keep the group selected for the task.")
    if registry:
        lines.append("Registered workspaces:")
        for data in registry:
            lines.append(f"- {data['name']}: {one_line(data['description'])} "
                         f"(ports {data['port_start']}-{data['port_end']})")
    hints = [data["name"] for data in registry if data["name"] != result["workspace"]
             and re.search(r"(?<![\w-])" + re.escape(data["name"]) + r"(?![\w-])",
                           prompt, re.IGNORECASE)]
    if hints:
        lines.append("Possible workspace matches: " + ", ".join(hints) +
                     ". Keyword matches are weak evidence. Check workspace scope before routing.")
    return "\n".join(lines)


def hook_context(root, result, adapter, event, session_id, prompt):
    registry = manifests(root)
    snapshot = fingerprint(result)
    cache = root / ".sandbox-runtime/hooks"
    changed = False
    if session_id:
        key = hashlib.sha256(f"{adapter}:{session_id}".encode()).hexdigest()
        path = cache / key
        # The file contains only a hash. Prompts and raw session IDs stay in memory.
        try:
            cache.mkdir(mode=0o700, parents=True, exist_ok=True)
            previous = read(path)
            changed = bool(previous and previous != snapshot)
            if previous != snapshot:
                atomic_write(path, snapshot + "\n", 0o600)
        except OSError:
            pass
    if adapter == "copilot" and event == "prompt":
        return {}
    message = context(result, registry, prompt=prompt, changed=changed)
    if adapter == "copilot":
        return {"additionalContext": message}
    event_name = "SessionStart" if event == "session-start" else "UserPromptSubmit"
    return {"hookSpecificOutput": {"hookEventName": event_name, "additionalContext": message}}


def check_cli(name, args):
    executable = shutil.which(name)
    if not executable:
        return {"installed": False, "version": None}
    try:
        process = subprocess.run([executable, *args], capture_output=True, text=True,
                                 timeout=4, check=False)
        lines = (process.stdout.strip() or process.stderr.strip()).splitlines()
        version = lines[0] if process.returncode == 0 and lines else None
    except (OSError, subprocess.TimeoutExpired):
        version = None
    return {"installed": True, "version": version}


def forge_hosts(path):
    process = subprocess.run(["git", "-C", str(path), "config", "--get-regexp", r"^remote\..*\.(url|pushurl)$"],
                             capture_output=True, text=True, check=False)
    hosts = set()
    for line in process.stdout.splitlines():
        _, _, url = line.partition(" ")
        if "://" in url:
            host = urlsplit(url).hostname
        else:
            match = re.match(r"(?:[^@/]+@)?([^/:]+):[^/]", url)
            host = match[1] if match else None
        if host:
            hosts.add(host.lower())
    return sorted(hosts)


def discover(path):
    home = Path.home()
    clis = {name: check_cli(name, args) for name, args in CLIS.items()}
    gt = shutil.which("gt")
    if gt is None:
        clis["gt"] = {"installed": False, "version": None}
    elif is_gitea_cli(gt):
        clis["gt"] = check_cli("gt", ["version"])
    else:
        clis["gt"] = {"installed": False, "version": None, "reason": "gt on PATH is not Gitea CLI"}
    return {
        "os": platform.system(), "wsl": is_wsl(), "shell": os.environ.get("SHELL"),
        "clis": clis,
        "existing_agent_config": {name: os.path.lexists(home / name)
                                  for name in (".claude", ".codex", ".copilot", ".agents")},
        "dotfiles_managers": [name for name in ("stow", "chezmoi", "yadm", "dotbot")
                              if clis[name]["installed"]],
        "existing_dotfiles_state": [path for path in (".dotfiles", ".local/share/chezmoi",
                                                       ".local/share/yadm", ".config/yadm")
                                    if (home / path).exists()],
        "forge_hosts": forge_hosts(path) if path is not None and clis["git"]["installed"] else [],
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--format", choices=("context", "json", "fingerprint"), default="context")
    parser.add_argument("--discover", action="store_true")
    parser.add_argument("path", type=Path, nargs="?")
    args = parser.parse_args()
    if args.discover:
        print(json.dumps(discover(args.path), indent=2))
        return
    cwd = (args.path or Path.cwd()).resolve()
    root = sandbox_root(cwd)
    config = load_config(root)
    result = status(root, config, cwd)
    print({"json": lambda: json.dumps(result, indent=2), "fingerprint": lambda: fingerprint(result),
           "context": lambda: context(result, manifests(root))}[args.format]())


if __name__ == "__main__":
    cli(main)

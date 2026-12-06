"""Run a repository-scoped forge command or manage the sandbox Git identity."""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys

from config import SandboxError, cli, load_config, sandbox_root
from workspaces import atomic_write, git, sandbox_lock

CLIS = {"github": "gh", "gitlab": "glab", "gitea": "gt"}
REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*(?:/[A-Za-z0-9][A-Za-z0-9_.-]*)+\Z")
OVERRIDES = {
    "GH_REPO", "GH_HOST", "GLAB_REPO", "GITLAB_REPO", "GITLAB_HOST", "GLAB_HOST", "GL_HOST",
    "GITEA_CLI_REPO", "GITEA_CLI_HOST", "GITEA_CLI_USER", "GITEA_INSTANCE_URL",
}
IDENTITY_MARKER = "# Managed sandbox Git identity\n"


def is_gitea_cli(executable):
    # Gitea documents this local help topic. Graphite also installs a gt binary.
    try:
        result = subprocess.run([executable, "help", "environment"], capture_output=True,
                                stdin=subprocess.DEVNULL, timeout=3)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return (result.returncode == 0 and b"GITEA_CLI_HOST" in result.stdout
            and b"GITEA_CLI_REPO" in result.stdout)


def run_project(config, project, args):
    if not config["modules"]["forge"]:
        raise SandboxError("Enable modules.forge to run forge commands")
    forge = config["forge"]
    provider, host = forge["type"], forge["host"]
    if provider == "none":
        raise SandboxError("No forge selected. Set forge.type and forge.host to use this helper")
    if not REPO.fullmatch(project) or (provider != "gitlab" and project.count("/") != 1):
        raise SandboxError("Specify an owner/repository path (GitLab also supports nested groups)")
    if not args or args[0].startswith("-") or args[0] in {"auth", "login", "logins", "logout"}:
        raise SandboxError("Specify a repository-scoped command. The user runs forge login separately")
    # Keep the repository selector before the CLI's argument terminator.
    end = args.index("--") if "--" in args else len(args)
    scope_flags = {"--repo", "--host", "--hostname", "--remote", "--cwd", "--user", "--config"}
    if any(arg.startswith("-R") or arg.split("=", 1)[0] in scope_flags for arg in args[:end]):
        raise SandboxError("Pass the repository to the sandbox helper without CLI scope overrides")
    executable = shutil.which(CLIS[provider])
    if not executable:
        raise SandboxError(f"Install {CLIS[provider]} before using the selected forge")
    if provider == "gitea" and not is_gitea_cli(executable):
        raise SandboxError("gt on PATH is not recognized as Gitea CLI. Put Gitea's gt first on PATH")
    target = f"https://{host}/{project}" if provider == "gitlab" else f"{host}/{project}"
    command = [executable, *args[:end], "--repo", target]
    if provider == "gitea":
        command += ["--host", f"https://{host}"]
    env = {key: value for key, value in os.environ.items() if key not in OVERRIDES}
    os.execve(executable, command + args[end:], env)


def identity(root, action, config=None):
    path = root / ".sandbox-runtime/git-identity.conf"
    pattern = re.sub(r"([\\*?\[\]])", r"\\\1", str(root))
    key = f"includeIf.gitdir:{pattern}/.path"
    args = ("config", "--global")
    get = git(root, *args, "--fixed-value", "--get-all", key, str(path), check=False)
    if get.returncode not in (0, 1):
        raise SandboxError("Could not inspect the Git configuration for the sandbox include")
    active = get.returncode == 0
    exists = path.exists() or path.is_symlink()
    if exists and (path.is_symlink() or not path.is_file() or not path.read_text().startswith(IDENTITY_MARKER)):
        raise SandboxError("Preserve the existing git-identity.conf before changing the sandbox identity")
    if action == "status":
        print("Sandbox Git identity installed." if active and exists else "Sandbox Git identity not installed.")
        return
    if action == "remove":
        if active:
            git(root, *args, "--fixed-value", "--unset-all", key, str(path))
        if exists:
            path.unlink()
        print("Sandbox Git identity removed.")
        return
    values = config["forge"]["identity"]
    if not config["modules"]["forge"] or not values["name"]:
        raise SandboxError("Enable modules.forge and set forge.identity.name and email before installing")
    contents = IDENTITY_MARKER + "[user]\n" + "".join(
        f"\t{key} = {json.dumps(value, ensure_ascii=False)}\n" for key, value in values.items())
    atomic_write(path, contents, 0o600)
    if not active:
        git(root, *args, "--add", key, str(path))
    print("Sandbox Git identity installed.")


def main():
    parser = argparse.ArgumentParser(description="Scope forge commands to an explicit repository.")
    subparsers = parser.add_subparsers(dest="action", required=True)
    project = subparsers.add_parser("project", help="run the configured CLI with an explicit repository")
    project.add_argument("repo")
    project.add_argument("args", nargs=argparse.REMAINDER)
    git_identity = subparsers.add_parser("identity", help="manage the optional sandbox Git identity")
    git_identity.add_argument("operation", choices=("install", "remove", "status"))
    args = parser.parse_args()
    root = sandbox_root()
    if args.action == "project":
        run_project(load_config(root), args.repo, args.args)
        return
    config = load_config(root) if args.operation == "install" else None
    if args.operation != "install" and not (root / ".sandbox-runtime").exists():
        # An installed pointer can outlive a removed runtime directory.
        identity(root, args.operation, config)
    else:
        with sandbox_lock(root):
            identity(root, args.operation, config)


if __name__ == "__main__":
    cli(main)

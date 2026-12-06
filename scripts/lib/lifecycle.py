"""Commands for repository registration and the workspace lifecycle."""
import argparse
from datetime import datetime, timezone
from pathlib import Path
import re
import shutil
import sys
import tempfile

from claude_settings import write_project_settings
from config import cli, load_config, sandbox_root, SandboxError
from mcp import sync_project_mcp
from memory import follow_lifecycle
from workspaces import (
    MANIFEST, ancestor, atomic_write, branch_valid, canonical_repo, clean_checkout,
    current_group, current_workspace, default_branch, directory, fetch, git, group_name,
    groups, integrated, manifest, manifests, occupied, output, preserved_checkout,
    preserved_metadata, read_json, ref_exists, registered_checkouts, sandbox_lock, slug,
    write_json,
)

CHECKOUT_PREFIX = "refs/remotes/origin/"
ACTION_FILE = ".workspace.local.json"


def repo_add(root, args):
    name = slug(args.name or args.url.rstrip("/").rsplit("/", 1)[-1]
                .rsplit(":", 1)[-1].removesuffix(".git"))
    registry = directory(root / "repos", create=True)
    destination = registry / name
    if destination.exists() or destination.is_symlink():
        raise SandboxError(f"Repository already exists: {destination}")
    with tempfile.TemporaryDirectory(prefix=".clone-", dir=registry) as stage:
        repo = Path(stage) / name
        git(registry, "init", "--bare", str(repo))
        url = args.url
        if Path(url).exists():
            url = str(Path(url).resolve())
        git(repo, "remote", "add", "--", "origin", url)
        fetch(repo)
        repo.rename(destination)
    print(destination)


def canonical_repos(root):
    registry = directory(root / "repos", create=True)
    for path in sorted(registry.iterdir()):
        if not path.name.startswith("."):
            yield canonical_repo(root, path.name)


def repo_sync(root, _args):
    for path in canonical_repos(root):
        if output(path, "remote").splitlines() != ["origin"]:
            print(f"Warning: {path.name} has remotes in addition to or instead of origin", file=sys.stderr)
        fetch(path)
        print(f"Fetched {path.name}")


def worktree_prune(root, args):
    for path in canonical_repos(root):
        flags = ["--dry-run"] if args.check else []
        result = output(path, "worktree", "prune", "--verbose", *flags)
        if result:
            print(result)


def repository_specs(values):
    specs = {}
    for value in values:
        name, sep, branch = value.partition(":")
        slug(name)
        if name in specs:
            raise SandboxError(f"Duplicate repository: {name}")
        if sep and not branch:
            raise SandboxError(f"Missing branch after {name}:")
        specs[name] = branch or None
    return specs


def checkout_plans(root, config, group, specs, *, fresh):
    plans = []
    for name, requested_branch in specs.items():
        checkout = group / name
        if checkout.exists() or checkout.is_symlink():
            raise SandboxError(f"Checkout already exists: {checkout}")
        repository = canonical_repo(root, name)
        fetch(repository)
        default = default_branch(repository, config)
        branch = branch_valid(repository, requested_branch or default)
        local = ref_exists(repository, "refs/heads/" + branch)
        remote = ref_exists(repository, CHECKOUT_PREFIX + branch)
        if fresh and requested_branch is None:
            raise SandboxError(f"Specify a new branch as {name}:<branch> for a parallel group")
        if fresh and (local or remote):
            raise SandboxError(f"Branch {branch} already exists for {name}; choose a fresh branch")
        if occupied(repository, branch):
            raise SandboxError(f"Branch {branch} is checked out in another worktree of {name}")
        source = CHECKOUT_PREFIX + (branch if remote else default)
        plans.append((checkout, repository, branch, local, source))
    return plans


def create_checkouts(plans):
    for checkout, repository, branch, local, source in plans:
        args = [str(checkout), branch] if local else ["-b", branch, str(checkout), source]
        git(repository, "worktree", "add", *args)
        print(checkout)


def allocate_workspace(root, config):
    settings = config["workspaces"]
    span = settings["port_block_size"]
    used = manifests(root)
    for index, first in enumerate(range(settings["port_base"], 65537 - span, span), start=1):
        last = first + span - 1
        suffix = f"{settings['db_suffix_prefix']}{index}"
        if all((last < data["port_start"] or first > data["port_end"])
               and suffix != data["db_suffix"] for data in used):
            return first, last, suffix
    raise SandboxError("No workspace resource blocks are available")


def workspace_new(root, config, args):
    workspace = directory(root / "workspaces", create=True) / slug(args.name)
    if workspace.exists() or workspace.is_symlink():
        raise SandboxError(f"Workspace already exists: {workspace}")
    specs = repository_specs(args.repos)
    group = workspace / "worktrees"
    plans = checkout_plans(root, config, group, specs, fresh=False)
    start, end, suffix = allocate_workspace(root, config)
    data = {"name": args.name, "description": args.describe, "repositories": list(specs),
            "port_start": start, "port_end": end, "db_suffix": suffix}
    workspace.mkdir()
    try:
        write_json(workspace / MANIFEST, data)
        template = (root / "templates/agents-md/workspace.md").read_text()
        # Replace literal template fields only; descriptions are inserted last.
        fields = {"name": args.name, "ports": f"{start}-{end}", "db_suffix": suffix,
                  "repositories": ", ".join(specs), "description": " ".join(args.describe.split())}
        text = re.sub(r"\{\{(\w+)\}\}", lambda match: fields[match[1]], template)
        atomic_write(workspace / "AGENTS.md", text)
        write_project_settings(workspace, config)
        sync_project_mcp(root, config, workspace)
        group.mkdir()
        (workspace / "tmp").mkdir()
    except (OSError, ValueError, KeyError, SandboxError):
        # No Git worktrees have been registered at this point.
        shutil.rmtree(workspace)
        raise
    create_checkouts(plans)
    print(f"{workspace.name}: ports {start}-{end}, database suffix {suffix}")


def get_workspace(root, cwd, name=None):
    workspace = (root / "workspaces" / slug(name)) if name else current_workspace(root, cwd)
    if workspace is None:
        raise SandboxError("Run inside a registered workspace or select a workspace by name")
    directory(root / "workspaces")
    manifest(workspace)
    return workspace


def assert_open(workspace):
    sidecar = workspace / ACTION_FILE
    if (sidecar.exists() or sidecar.is_symlink()) and read_json(sidecar).get("status") == "closed":
        raise SandboxError(f"Workspace is closed: {workspace}")


def group_new(root, config, cwd, args):
    workspace = get_workspace(root, cwd)
    assert_open(workspace)
    group = workspace / group_name(args.group)
    specs = repository_specs(args.repos)
    registered = manifest(workspace)["repositories"]
    if set(specs) - set(registered):
        raise SandboxError("Only repositories registered in the workspace manifest may be used")
    if group.exists() or group.is_symlink():
        list(registered_checkouts(root, workspace, group))
    plans = checkout_plans(root, config, group, specs, fresh=group.name != "worktrees")
    directory(group, create=True)
    create_checkouts(plans)


def outside(cwd, directory_to_remove):
    if cwd.is_relative_to(directory_to_remove):
        raise SandboxError(f"Leave {directory_to_remove} before removing it")


def remove_checkouts(checkouts):
    for checkout, repo in checkouts:
        git(repo, "worktree", "remove", str(checkout))
        print(f"Removed {checkout}")


def group_remove(root, config, cwd, args):
    workspace = get_workspace(root, cwd)
    group = workspace / group_name(args.group)
    if args.group == "worktrees":
        raise SandboxError("Use workspace cleanup for the default worktree group")
    checkouts = registered_checkouts(root, workspace, group)
    for checkout, _ in checkouts:
        preserved_checkout(checkout, config)
    if not args.check:
        outside(cwd, group)
        remove_checkouts(checkouts)
        group.rmdir()
    print(f"{group}: {'ready for removal' if args.check else 'removed'}")


def inspect_workspace(root, config, workspace):
    if (workspace / ".git").exists() or (workspace / ".git").is_symlink():
        raise SandboxError(f"{workspace}: preserve and move its independent Git repository first")
    checkouts = [item for group in groups(workspace)
                 for item in registered_checkouts(root, workspace, group)]
    for checkout, _ in checkouts:
        preserved_checkout(checkout, config)
    preserved_metadata(root, workspace)
    return checkouts


def workspace_clean(root, config, cwd, args):
    workspace = get_workspace(root, cwd, args.name)
    checkouts = inspect_workspace(root, config, workspace)
    if args.check:
        print(f"{workspace.name}: ready for removal")
        return
    outside(cwd, workspace)
    remove_checkouts(checkouts)
    shutil.rmtree(workspace)
    print(f"Removed {workspace.name}")


def workspace_close(root, config, cwd, args):
    if args.action == "context":
        workspace = current_workspace(root, cwd)
        print(workspace.name if workspace else "root" if cwd == root else "stray")
        return
    workspace = get_workspace(root, cwd, args.name)
    if args.action == "remove":
        sidecar = read_json(workspace / ACTION_FILE)
        if sidecar.get("status") != "closed":
            raise SandboxError("Mark the workspace closed before removing it")
        workspace_clean(root, config, cwd, args)
        return
    inspect_workspace(root, config, workspace)
    if args.action == "mark-current":
        path = workspace / ACTION_FILE
        data = read_json(path) if path.exists() or path.is_symlink() else {}
        if data.get("status") != "closed":
            data.update(status="closed", closed_at=datetime.now(timezone.utc).isoformat())
            write_json(path, data, 0o600)
        print(f"Marked {workspace.name} closed")
    else:
        print(f"{workspace.name}: preservation checks passed")


def refresh_plan(path, config, *, root_checkout):
    clean_checkout(path)
    branch = default_branch(path, config)
    target = CHECKOUT_PREFIX + branch
    local = git(path, "symbolic-ref", "--quiet", "--short", "HEAD", check=False).stdout.strip()
    if local == branch:
        if not ancestor(path, "HEAD", target):
            raise SandboxError(f"{path}: cannot fast-forward {branch}")
        return branch, target, False, None
    if root_checkout:
        raise SandboxError(f"{path}: the sandbox root must be on {branch} to refresh")
    if not integrated(path, target):
        raise SandboxError(f"{path}: current work is not integrated into origin/{branch}")
    if occupied(path, branch, except_path=path):
        raise SandboxError(f"{path}: default branch {branch} is checked out elsewhere")
    if ref_exists(path, "refs/heads/" + branch) and not ancestor(path, branch, target):
        raise SandboxError(f"{path}: cannot fast-forward existing local branch {branch}")
    merged = (local, output(path, "rev-parse", "HEAD")) if local and config["git"]["delete_merged_branch"] else None
    return branch, target, True, merged


def workspace_refresh(root, config, cwd, args):
    workspace = get_workspace(root, cwd, args.name)
    group = group_name(args.worktrees or current_group(workspace, cwd))
    if args.action == "context":
        print(workspace / group)
        return
    assert_open(workspace)
    checkouts = registered_checkouts(root, workspace, workspace / group)
    if Path(output(root, "rev-parse", "--show-toplevel")) != root:
        raise SandboxError("The sandbox root must be a Git checkout")
    sources = {root, *(repo for _, repo in checkouts)}
    for repository in sorted(sources):
        fetch(repository)
    plans = [(path, *refresh_plan(path, config, root_checkout=path == root))
             for path in [root, *(checkout for checkout, _ in checkouts)]]
    for path, branch, target, switch, merged in plans:
        print(f"{path}: {'switch to ' if switch else 'fast-forward '}{branch}")
        if merged:
            print(f"{path}: delete integrated local branch {merged[0]} after the switch")
        if args.action == "apply":
            clean_checkout(path)
            if merged and output(path, "rev-parse", "HEAD") != merged[1]:
                raise SandboxError(f"{path}: the task branch moved during refresh. Inspect the group again.")
            if switch:
                if ref_exists(path, "refs/heads/" + branch):
                    git(path, "switch", "--no-overwrite-ignore", branch)
                else:
                    git(path, "switch", "--no-overwrite-ignore", "-c", branch, "--track", target)
            git(path, "merge", "--ff-only", "--no-overwrite-ignore", target)
            if merged:
                current = git(path, "rev-parse", "--verify", "refs/heads/" + merged[0], check=False)
                if current.stdout.strip() == merged[1]:
                    git(path, "branch", "-D", "--", merged[0])


def parse(command, argv):
    parser = argparse.ArgumentParser(prog=command + ".sh")
    if command == "repo-add":
        parser.add_argument("url")
        parser.add_argument("name", nargs="?")
    elif command == "workspace-new":
        parser.add_argument("name")
        parser.add_argument("repos", nargs="+")
        parser.add_argument("--describe", required=True)
    elif command == "workspace-close":
        subcommands = parser.add_subparsers(dest="action", required=True)
        for name in ("context", "inspect", "mark-current", "remove"):
            child = subcommands.add_parser(name)
            if name == "inspect":
                child.add_argument("name", nargs="?")
            elif name == "remove":
                child.add_argument("name")
            else:
                child.set_defaults(name=None)
    elif command == "workspace-refresh":
        parser.add_argument("action", choices=("context", "inspect", "apply"))
        parser.add_argument("--workspace", dest="name")
        parser.add_argument("--worktrees")
    elif command == "workspace-worktree-new":
        parser.add_argument("group")
        parser.add_argument("repos", nargs="+")
    elif command == "workspace-worktree-remove":
        parser.add_argument("group")
    elif command == "workspace-clean":
        parser.add_argument("name")
    if command in {"worktree-prune", "workspace-clean", "workspace-worktree-remove"}:
        parser.add_argument("--check", action="store_true")
    else:
        parser.set_defaults(check=False)
    return parser.parse_args(argv)


def main():
    command, *argv = sys.argv[1:]
    args = parse(command, argv)
    cwd = Path.cwd().resolve()
    root = sandbox_root(cwd)
    config = load_config(root)
    functions = {
        "repo-add": (repo_add, root), "repo-sync": (repo_sync, root),
        "worktree-prune": (worktree_prune, root),
        "workspace-new": (workspace_new, root, config),
        "workspace-clean": (workspace_clean, root, config, cwd),
        "workspace-close": (workspace_close, root, config, cwd),
        "workspace-refresh": (workspace_refresh, root, config, cwd),
        "workspace-worktree-new": (group_new, root, config, cwd),
        "workspace-worktree-remove": (group_remove, root, config, cwd),
    }
    function, *fixed = functions[command]
    if command not in {"repo-add", "repo-sync", "worktree-prune"} and not config["modules"]["workspaces"]:
        raise SandboxError("Enable modules.workspaces to run workspace lifecycle commands")
    with sandbox_lock(root):
        function(*fixed, args)
        if command in {"workspace-new", "workspace-clean"} or (
                command in {"workspace-close", "workspace-refresh"} and args.action in {"remove", "apply"}):
            follow_lifecycle(root, config)


if __name__ == "__main__":
    cli(main)

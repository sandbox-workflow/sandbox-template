"""Shared Git, registry, and checkout operations for workspace lifecycle tools."""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from config import SandboxError, SLUG

GROUP = re.compile(r"worktrees(?:-[a-z0-9][a-z0-9._-]*)?\Z")
MANIFEST = ".workspace.json"
OPERATIONS = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge",
              "rebase-apply", "BISECT_LOG", "sequencer")


def git(path, *args, check=True):
    result = subprocess.run(
        ["git", "-C", str(path), *args], text=True, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if check and result.returncode:
        detail = result.stderr.strip() or result.stdout.strip()
        raise SandboxError(f"{path}: Git {args[0]} failed: {detail}")
    return result


def output(path, *args):
    return git(path, *args).stdout.rstrip("\n")


def directory(path, *, create=False):
    if create:
        path.mkdir(exist_ok=True)
    if path.is_symlink() or not path.is_dir():
        raise SandboxError(f"Expected a real directory: {path}")
    return path


def slug(value):
    if not SLUG.fullmatch(value):
        raise SandboxError(f"Expected a lowercase name: {value}")
    return value


def atomic_write(path, contents, mode=0o644):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            os.fchmod(stream.fileno(), mode)
            stream.write(contents)
            stream.flush()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


@contextmanager
def sandbox_lock(root):
    # One lock serializes registry, worktree, refresh, and setup mutations.
    runtime = directory(root / ".sandbox-runtime", create=True)
    with (runtime / "lifecycle.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def write_json(path, value, mode=0o644):
    atomic_write(path, json.dumps(value, indent=2) + "\n", mode)


def read_json(path):
    if path.is_symlink() or not path.is_file():
        raise SandboxError(f"Expected a regular file: {path}")
    value = json.loads(path.read_text())
    if not isinstance(value, dict):
        raise SandboxError(f"Expected a JSON object: {path}")
    return value


def manifest(path):
    data = read_json(directory(path) / MANIFEST)
    try:
        valid = (
            data["name"] == path.name and SLUG.fullmatch(data["name"])
            and isinstance(data["description"], str) and isinstance(data["db_suffix"], str)
            and type(data["port_start"]) is int and type(data["port_end"]) is int
            and 1 <= data["port_start"] <= data["port_end"] <= 65535
            and isinstance(data["repositories"], list)
            and all(isinstance(name, str) and SLUG.fullmatch(name) for name in data["repositories"])
            and len(set(data["repositories"])) == len(data["repositories"])
        )
    except (KeyError, TypeError):
        valid = False
    if not valid:
        raise SandboxError(f"Invalid workspace manifest: {path / MANIFEST}")
    return data


def manifests(root):
    registry = root / "workspaces"
    if not registry.exists() and not registry.is_symlink():
        return []
    return [manifest(path) for path in sorted(directory(registry).iterdir())
            if path.is_dir() and ((path / MANIFEST).exists() or (path / MANIFEST).is_symlink())]


def current_workspace(root, cwd):
    try:
        name = cwd.relative_to(root / "workspaces").parts[0]
    except (ValueError, IndexError):
        return None
    workspace = root / "workspaces" / name
    if workspace.is_symlink() or not (workspace / MANIFEST).is_file():
        return None
    return workspace


def group_name(value):
    if not GROUP.fullmatch(value):
        raise SandboxError("Use worktrees or worktrees-<task> as the group name")
    return value


def current_group(workspace, cwd):
    try:
        group = cwd.relative_to(workspace).parts[0]
    except (ValueError, IndexError):
        return "worktrees"
    return group if GROUP.fullmatch(group) else "worktrees"


def groups(workspace):
    for path in sorted(workspace.glob("worktrees*")):
        if path.name == "worktrees" or path.name.startswith("worktrees-"):
            group_name(path.name)
            yield directory(path)


def canonical_repo(root, name):
    path = directory(directory(root / "repos") / slug(name))
    if output(path, "rev-parse", "--is-bare-repository") != "true":
        raise SandboxError(f"Expected a bare canonical repository: {path}")
    if Path(output(path, "rev-parse", "--absolute-git-dir")) != path:
        raise SandboxError(f"Git directory does not belong to {path}")
    return path


def registered_checkouts(root, workspace, group):
    registered = manifest(workspace)["repositories"]
    result = []
    for checkout in sorted(directory(group).iterdir()):
        if checkout.name not in registered:
            raise SandboxError(f"Unexpected entry in worktree group: {checkout}")
        repository = canonical_repo(root, checkout.name)
        directory(checkout)
        if Path(output(checkout, "rev-parse", "--show-toplevel")) != checkout:
            raise SandboxError(f"Expected a Git worktree root: {checkout}")
        common = output(checkout, "rev-parse", "--path-format=absolute", "--git-common-dir")
        if Path(common).resolve() != repository:
            raise SandboxError(f"Worktree is not registered to its canonical repository: {checkout}")
        result.append((checkout, repository))
    return result


def fetch(path):
    git(path, "fetch", "--prune", "origin", "+refs/heads/*:refs/remotes/origin/*")
    git(path, "remote", "set-head", "origin", "--auto", check=False)


def ref_exists(path, ref):
    return git(path, "show-ref", "--verify", "--quiet", ref, check=False).returncode == 0


def default_branch(path, config):
    symbolic = git(path, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD", check=False)
    prefix = "refs/remotes/origin/"
    if symbolic.returncode == 0 and symbolic.stdout.startswith(prefix):
        remote = symbolic.stdout.strip()
        if ref_exists(path, remote):
            return remote.removeprefix(prefix)
    branch = config["git"]["default_branch"]
    if ref_exists(path, prefix + branch):
        return branch
    raise SandboxError(f"Cannot resolve the default branch of origin for {path}")


def checkout_records(path):
    raw = output(path, "worktree", "list", "--porcelain", "-z")
    for entry in raw.split("\0\0"):
        if not entry:
            continue
        yield dict((key, value) for key, _, value in
                   (field.partition(" ") for field in entry.split("\0") if field))


def occupied(path, branch, *, except_path=None):
    return any(record.get("branch") == "refs/heads/" + branch
               and record.get("worktree") != str(except_path)
               for record in checkout_records(path))


def branch_valid(path, branch):
    if branch.startswith("-") or not branch or git(
        path, "check-ref-format", "refs/heads/" + branch, check=False
    ).returncode:
        raise SandboxError(f"Invalid branch name: {branch}")
    return branch


def clean_checkout(path, *, removing=False):
    for marker in OPERATIONS:
        state = output(path, "rev-parse", "--path-format=absolute", "--git-path", marker)
        if Path(state).exists():
            raise SandboxError(f"{path}: a Git operation is in progress")
    flags = ["--ignored=matching"] if removing else []
    if output(path, "status", "--porcelain", "--untracked-files=all", *flags):
        detail = "modified, untracked, or ignored files" if removing else "uncommitted files"
        raise SandboxError(f"{path}: preserve {detail} first")
    if removing and any(record.get("worktree") == str(path) and "locked" in record
                        for record in checkout_records(path)):
        raise SandboxError(f"{path}: Git worktree is locked")


def ancestor(path, older, newer):
    return git(path, "merge-base", "--is-ancestor", older, newer, check=False).returncode == 0


def remote_refs(path):
    for row in output(path, "for-each-ref", "--format=%(refname)%09%(symref)", "refs/remotes/origin").splitlines():
        ref, _, symref = row.partition("\t")
        if not symref:
            yield ref


def integrated(path, target):
    if ancestor(path, "HEAD", target):
        return True
    # A three-way tree comparison preserves a squash merge even if later
    # commits touched unrelated paths. Git refuses to compare conflicting trees.
    if output(path, "rev-list", "--count", "--merges", target + "..HEAD") != "0":
        return False
    tree = output(path, "rev-parse", target + "^{tree}")
    if output(path, "rev-parse", "HEAD^{tree}") == tree:
        return True
    merged = git(path, "merge-tree", "--write-tree", "--no-messages", target, "HEAD", check=False)
    return merged.returncode == 0 and merged.stdout.strip() == tree


def preserved_checkout(path, config):
    clean_checkout(path, removing=True)
    if any(ancestor(path, "HEAD", ref) for ref in remote_refs(path)):
        return
    target = "refs/remotes/origin/" + default_branch(path, config)
    if not integrated(path, target):
        raise SandboxError(f"{path}: HEAD is not preserved by the fetched origin branches")


def preserved_metadata(root, workspace):
    if workspace.name.startswith("temp-"):
        return
    if (workspace / ".git").exists() or (workspace / ".git").is_symlink():
        raise SandboxError(f"{workspace}: preserve and move its independent Git repository first")
    if not (root / ".git").exists():
        raise SandboxError("Commit and push persistent workspace metadata from the sandbox checkout first")
    relative = str(workspace.relative_to(root))
    if output(root, "status", "--porcelain", "--untracked-files=all", "--", relative):
        raise SandboxError(f"{workspace}: commit and push workspace metadata first")
    if not output(root, "ls-files", "--", relative):
        raise SandboxError(f"{workspace}: no versioned metadata to preserve")
    for ref in remote_refs(root):
        result = git(root, "diff", "--quiet", ref, "HEAD", "--", relative, check=False)
        if result.returncode == 0:
            return
    raise SandboxError(f"{workspace}: metadata is not preserved by a fetched origin branch")

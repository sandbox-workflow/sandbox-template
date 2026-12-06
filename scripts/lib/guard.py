"""Best-effort feedback for recognizable destructive shell commands."""
import os
from pathlib import Path
import re
import shlex

from workspaces import GROUP, occupied

MESSAGES = {
    "git_clean_ignored": "Git clean would remove ignored files. Preview with git clean --dry-run.",
    "protected_recursive_rm": "This targets sandbox state. Use the workspace lifecycle commands.",
    "git_restore": "This Git operation discards working changes. Preserve the changes first.",
    "forced_worktree_remove": "Use workspace-clean or workspace-worktree-remove to check preservation.",
    "checked_out_branch": "The branch is held by another worktree. Create a fresh branch.",
    "terraform_destroy": "Terraform destroy needs a separate, user-controlled operation.",
    "kubectl_namespace_delete": "Namespace deletion needs a separate, user-controlled operation.",
    "docker_system_prune_all": "Pruning all Docker state needs a separate, user-controlled operation.",
}


def segments(command):
    for line in command.splitlines():
        lexer = shlex.shlex(line, posix=True, punctuation_chars=";&|()")
        lexer.whitespace_split = True
        part = []
        for token in lexer:
            if token and all(char in ";&|()" for char in token):
                if part:
                    yield part
                part = []
            else:
                part.append(token)
        if part:
            yield part


def options(args):
    flags = set()
    operands = []
    end = False
    for arg in args:
        if arg == "--" and not end:
            end = True
        elif not end and arg.startswith("--"):
            flags.add(arg.partition("=")[0])
        elif not end and arg.startswith("-") and arg != "-":
            flags.update("-" + char for char in arg[1:])
        else:
            operands.append(arg)
    return flags, operands


def subcommand(args, cwd, *, git=False):
    """Skip common global switches. Track the directory for Git -C."""
    value_flags = {
        "-C", "-c", "--git-dir", "--work-tree", "--config-env",
        "--context", "--kubeconfig", "--namespace", "-n", "--server", "--user",
        "--host", "-H", "--config",
    }
    while args and args[0].startswith("-"):
        flag, *args = args
        if git and flag.startswith("-C") and flag != "-C":
            cwd = (cwd / flag[2:]).resolve()
        elif flag in value_flags and args:
            value, *args = args
            if git and flag == "-C":
                cwd = (cwd / value).resolve()
    return args, cwd


def protected_target(root, cwd, operand):
    operand = re.sub(r"^\$(?:\{SANDBOX_ROOT\}|SANDBOX_ROOT(?=/|$))", lambda _: str(root), operand)
    path = (cwd / Path(operand).expanduser()).resolve()
    if root.is_relative_to(path):
        return True
    if not path.is_relative_to(root):
        return False
    parts = path.relative_to(root).parts
    if parts[0] in {"repos", "cache", ".sandbox-runtime"}:
        return len(parts) <= (2 if parts[0] == "repos" else 1)
    if parts[0] == "workspaces":
        return len(parts) <= 2 or (len(parts) <= 4 and GROUP.fullmatch(parts[2]))
    return False


def git_rule(args, cwd, guard):
    args, cwd = subcommand(args, cwd, git=True)
    if not args:
        return None
    command, *tail = args
    flags, operands = options(tail)
    if (guard["git_clean_ignored"] and command == "clean" and flags & {"-x", "-X"}
            and not flags & {"-n", "--dry-run"}):
        return "git_clean_ignored"
    if guard["git_restore"]:
        if command == "reset" and "--hard" in flags:
            return "git_restore"
        if command == "restore" and operands and not flags & {"-p", "--patch", "--help"}:
            return "git_restore"
        if command == "checkout" and "--" in tail and tail[-1] in {".", ":/"}:
            return "git_restore"
    if (guard["forced_worktree_remove"] and args[:2] == ["worktree", "remove"]
            and flags & {"-f", "--force"}):
        return "forced_worktree_remove"
    if guard["checked_out_branch"] and command in {"switch", "checkout"}:
        flag = "-C" if command == "switch" else "-B"
        long = "--force-create" if command == "switch" else None
        for index, arg in enumerate(tail):
            if arg == "--":
                break
            if arg == flag or arg == long:
                branch = tail[index + 1] if index + 1 < len(tail) else ""
            elif arg.startswith(flag) or (long and arg.startswith(long + "=")):
                branch = arg[len(flag):] if arg.startswith(flag) else arg.split("=", 1)[1]
            elif re.fullmatch(r"-[qfml]*" + flag[-1] + r".*", arg):
                ending = arg.split(flag[-1], 1)[1]
                branch = ending or (tail[index + 1] if index + 1 < len(tail) else "")
            else:
                continue
            if branch and occupied(cwd, branch, except_path=cwd):
                return "checked_out_branch"
    return None


def rm_options(args):
    flags, operands = options(args)
    roots = [operand for operand in operands if operand not in {">", "2>"}]
    return bool(flags & {"-r", "-R", "--recursive"}), roots


def rule_for(root, cwd, words, guard):
    while words:
        head = Path(words[0]).name
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", words[0]) or head in {"command", "sudo", "env"}:
            words = words[1:]
        else:
            break
    if not words:
        return None
    program, *args = words
    program = Path(program).name
    if program == "git":
        return git_rule(args, cwd, guard)
    if program == "rm" and guard["protected_recursive_rm"]:
        recursive, paths = rm_options(args)
        if recursive and any(protected_target(root, cwd, path) for path in paths):
            return "protected_recursive_rm"
    if program == "terraform" and guard["terraform_destroy"]:
        tail, _ = subcommand(args, cwd)
        if tail[:1] == ["destroy"]:
            return "terraform_destroy"
    if program == "kubectl" and guard["kubectl_namespace_delete"]:
        tail, _ = subcommand(args, cwd)
        if tail[:1] == ["delete"]:
            _, operands = options(tail[1:])
            if operands and operands[0].split("/", 1)[0] in {"ns", "namespace", "namespaces"}:
                return "kubectl_namespace_delete"
    if program == "docker" and guard["docker_system_prune_all"]:
        tail, _ = subcommand(args, cwd)
        flags, _ = options(tail[2:])
        if tail[:2] == ["system", "prune"] and flags & {"-a", "--all"}:
            return "docker_system_prune_all"
    return None


def guard_command(root, cwd, command, config):
    if not isinstance(command, str) or not config["modules"]["guardrails"]:
        return None
    for words in segments(command):
        if words[:1] == ["cd"] and len(words) == 2:
            cwd = (cwd / Path(words[1]).expanduser()).resolve()
            continue
        rule = rule_for(root, cwd, words, config["guard"])
        if rule:
            return MESSAGES[rule]
    return None

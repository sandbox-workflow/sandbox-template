"""Render the shared instructions and copy canonical agent skills."""
import argparse
import hashlib
import re

from config import SandboxError, cli, load_config, sandbox_root
from workspaces import atomic_write, sandbox_lock

BEGIN = "<!-- BEGIN SANDBOX GENERATED -->"
END = "<!-- END SANDBOX GENERATED -->"
USER = "<!-- Put your instructions here. Setup preserves this section. -->"
FRAGMENTS = {
    "core": "core.md", "workspaces": "workspaces.md", "guardrails": "safety.md",
    "environment": "environment.md", "shortcuts": "shortcuts.md", "skills": "skills.md",
    "herdr": "herdr.md", "memory": "memory.md", "mcp": "mcp.md",
    "sandbox_command": "sandbox-command.md",
}
SKILLS = ("workspace-new", "workspace-close", "workspace-refresh", "workspace-worktrees",
          "environment-status", "agent-delegation", "sandbox-mcp", "sandbox-command")
MIRRORS = (".claude/skills", ".github/skills")
SKILL_STAMP = re.compile(r"\n<!-- Sandbox skill source: ([0-9a-f]{64}) -->\n\Z")


def skill_digest(contents):
    return hashlib.sha256(contents.encode()).hexdigest()


def generated_skill(contents):
    stamp = SKILL_STAMP.search(contents)
    return stamp is not None and stamp[1] == skill_digest(contents[:stamp.start()])


def render_agents(root, config):
    path = root / "AGENTS.md"
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise SandboxError(f"Cannot render into a non-regular file: {path}")
    fragments = root / "templates/agents-md"
    names = [name for key, name in FRAGMENTS.items() if config["modules"][key]]
    if config["modules"]["herdr"] and config["modules"]["memory"]:
        names.insert(names.index("herdr.md") + 1, "herdr-memory.md")
    names.extend(("change-requests.md", "language.md"))
    names.extend(agent + ".md" for agent in config["agents"]["enabled"])
    block = []
    herdr = config["herdr"]
    substitutions = {
        **config["locale"], "maintenance_workspace": config["workspaces"]["maintenance_workspace"],
        "default_branch": config["git"]["default_branch"], "merge_policy": config["git"]["merge_policy"],
        "author_merge": ("Authors may merge their own change requests if the project permits it."
                         if config["git"]["allow_author_merge"] else
                         "Have someone other than the author merge each change request."),
        "merged_branch": (
            "Refresh returns the task checkout to the updated default branch and deletes the local branch "
            "after verifying its changes are integrated."
            if config["git"]["delete_merged_branch"] else
            "Refresh returns the task checkout to the updated default branch and keeps the local task branch."
        ),
        "recommended_sessions": str(herdr["recommended_sessions"]),
        "max_sessions": str(herdr["max_sessions"]),
        "launch_authorization": (
            "Ask the user for permission before launching."
            if herdr["ask_before_launch"] else
            "The lead may launch without a separate question under these conditions."
        ),
        "model_policy": "\n".join(
            f"- {agent}: models requiring authorization: "
            f'{", ".join(config["agents"][agent]["models_requiring_authorization"]) or "none"}; '
            f'forbidden efforts: {", ".join(config["agents"][agent]["forbidden_efforts"]) or "none"}.'
            for agent in config["agents"]["enabled"]
        ),
    }
    for name in names:
        text = (fragments / name).read_text().strip()
        for key, value in substitutions.items():
            text = text.replace("{{" + key + "}}", value)
        block.append(text)
    generated = "\n\n".join(block)
    existing = path.read_bytes().decode() if path.exists() else ""
    block = f"{BEGIN}\n\n{generated}\n\n{END}"
    if not path.exists():
        contents = f"# Sandbox agent instructions\n\n{block}\n\n## Local instructions\n\n{USER}\n"
    elif BEGIN not in existing and END not in existing:
        separator = "\n" if existing.endswith("\n") else "\n\n"
        contents = f"{existing}{separator}{block}\n"
    else:
        if existing.count(BEGIN) != 1 or existing.count(END) != 1 or existing.index(BEGIN) > existing.index(END):
            raise SandboxError("AGENTS.md has invalid generated section markers")
        prefix, rest = existing.split(BEGIN, 1)
        _, suffix = rest.split(END, 1)
        contents = f"{prefix}{block}{suffix}"
    if contents != existing:
        atomic_write(path, contents)


def sync_skills(root, *, check=False):
    for mirror in MIRRORS:
        for name in SKILLS:
            source = root / ".agents/skills" / name / "SKILL.md"
            destination = root / mirror / name / "SKILL.md"
            if any(path.is_symlink() for path in (destination, *destination.parents)
                   if path.is_relative_to(root) and path != root):
                raise SandboxError(f"Skill mirror has a symbolic link: {destination}")
            canonical = source.read_text()
            expected = canonical + f"\n<!-- Sandbox skill source: {skill_digest(canonical)} -->\n"
            existing = destination.read_text() if destination.is_file() else None
            if existing == expected:
                continue
            if check:
                raise SandboxError(f"Skill mirror is out of sync: {destination.relative_to(root)}")
            if existing is not None and existing != canonical and not generated_skill(existing):
                raise SandboxError(f"Preserve and resolve local skill edits in {destination} before syncing")
            destination.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(destination, expected)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("agents", "skills"))
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.check and args.action != "skills":
        parser.error("--check is available for skills")
    root = sandbox_root()
    if args.check:
        sync_skills(root, check=True)
        return
    with sandbox_lock(root):
        if args.action == "agents":
            render_agents(root, load_config(root))
        else:
            sync_skills(root)


if __name__ == "__main__":
    cli(main)

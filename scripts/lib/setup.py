"""Initialize only the selected sandbox and explicitly requested integrations."""
import argparse
import shutil

from claude_settings import sync_project_hooks
from config import SCRIPT_ROOT, SandboxError, cli, load_config
from dotfiles import link, warn_missing_hooks
from mcp import sync_project_mcp
from memory import follow_lifecycle, warn_not_ready
from workspaces import directory, sandbox_lock, write_json

from render import render_agents, sync_skills


def main():
    parser = argparse.ArgumentParser()
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--link-dotfiles", action="store_true")
    modes.add_argument("--unlink-dotfiles", action="store_true")
    parser.add_argument("--import-existing", action="store_true")
    args = parser.parse_args()
    if args.import_existing and not args.link_dotfiles:
        parser.error("--import-existing requires --link-dotfiles")
    root = SCRIPT_ROOT
    config = load_config(root)
    if not config["modules"]["core"] and not args.unlink_dotfiles:
        raise SandboxError("Enable modules.core to initialize the sandbox")
    required = ["bash", "git", "jq", "flock"]
    if args.link_dotfiles or args.unlink_dotfiles:
        required.append("stow")
    missing = [name for name in required if shutil.which(name) is None]
    if missing:
        raise SandboxError("Install missing commands first: " + ", ".join(missing))
    if args.link_dotfiles and not config["modules"]["dotfiles"]:
        raise SandboxError("Enable modules.dotfiles before explicitly linking settings")
    with sandbox_lock(root):
        for name in ("repos", "cache", "tmp", "workspaces"):
            directory(root / name, create=True)
        marker = root / ".sandbox-runtime/root.json"
        if not marker.exists():
            write_json(marker, {"schema_version": 1})
        if config["modules"]["agents_md"]:
            render_agents(root, config)
        if config["modules"]["skills"]:
            sync_skills(root)
        sync_project_hooks(root, config)
        sync_project_mcp(root, config)
        follow_lifecycle(root, config)
        if args.link_dotfiles or args.unlink_dotfiles:
            link(root, config, import_existing=args.import_existing, unlink=args.unlink_dotfiles)
    warn_missing_hooks(root, config)
    warn_not_ready(root, config)
    print(f"Sandbox initialized at {root}")


if __name__ == "__main__":
    cli(main)

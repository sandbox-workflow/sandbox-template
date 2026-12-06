"""Route Herdr commands to the explicitly selected Core."""
import os
import sys

from config import SandboxError, cli, herdr_environment, load_config, sandbox_root

SHORTCUTS = {
    "sandbox-herdr": (),
    "sandbox-herdr-bg": ("run", "--bg"),
    "sandbox-herdr-outlive": ("run", "--bg", "--outlive-parent"),
}


def main():
    shortcut, *args = sys.argv[1:]
    config = load_config(sandbox_root())
    if not config["modules"]["herdr"]:
        raise SandboxError("Enable modules.herdr to use the Herdr shortcuts")
    session = config["herdr"]["session"]
    if not session:
        raise SandboxError("Configure herdr.session in sandbox.local.toml")
    if not args:
        raise SandboxError(f"Pass a command to {shortcut}")
    os.execvpe("hc", ["hc", *SHORTCUTS[shortcut], *args], herdr_environment(session))


if __name__ == "__main__":
    cli(main)

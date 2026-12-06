"""Launch one enabled provider with its configured permission mode."""
import os
from pathlib import Path
import sys

from config import cli, environment, load_config, memory_agents, sandbox_root, SandboxError, state_home
from dotfiles import HOME_VARS
from memory import session_disabled

BYPASS = {
    "claude": ("--dangerously-skip-permissions", "--allow-dangerously-skip-permissions"),
    "codex": ("--yolo", "--dangerously-bypass-approvals-and-sandbox"),
    "copilot": ("--allow-all", "--yolo", "--allow-all-tools", "--allow-all-paths", "--allow-all-urls"),
}


def main():
    agent, *args = sys.argv[1:]
    root = sandbox_root()
    config = load_config(root)
    if not config["modules"]["shortcuts"] or agent not in config["agents"]["enabled"]:
        raise SandboxError(f"{agent} shortcut is disabled")
    bypass = BYPASS[agent]
    if config["agents"][agent]["launch_mode"] == "bypass":
        args.insert(0, bypass[0])
    elif any(arg.split("=", 1)[0] in bypass for arg in args):
        raise SandboxError(f"{agent} shortcut uses normal permissions")
    inside = Path.cwd().resolve().is_relative_to(root)
    if agent == "codex" and agent in memory_agents(config):
        if inside:
            args[:0] = ["-c", "features.memories=false"]
        if session_disabled():
            # The shared background server runs hooks with its own environment.
            args.insert(0, "--no-daemon")
    child_env = os.environ.copy()
    if agent == "claude" and agent in memory_agents(config) and inside:
        child_env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] = "1"
    child_env.update(environment(root, config))
    child_env.setdefault(HOME_VARS[agent], str(state_home(config) / ("." + agent)))
    os.execvpe(agent, [agent, *args], child_env)


if __name__ == "__main__":
    cli(main)

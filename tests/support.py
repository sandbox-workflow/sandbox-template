"""Shared fixture: a disposable sandbox copy with an isolated environment."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import textwrap
import unittest

SOURCE = Path(__file__).resolve().parents[1]


class SandboxFixture(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="sandbox-test-")
        self.addCleanup(self.temporary.cleanup)
        self.scratch = Path(self.temporary.name)
        self.root = self.scratch / "my-sandbox"
        self.root.mkdir()
        for directory in ("scripts", "config", "templates", ".agents", ".claude", ".github", "dotfiles"):
            shutil.copytree(
                SOURCE / directory, self.root / directory,
                ignore=shutil.ignore_patterns("__pycache__", ".local"),
            )
        for file in (".gitignore", "AGENTS.md", "sandbox.local.example.toml"):
            shutil.copyfile(SOURCE / file, self.root / file)
        self.env = {key: value for key, value in os.environ.items()
                    if not key.startswith(("SANDBOX_", "HINDSIGHT_", "GIT_", "HC_", "WSL_"))
                    and key not in {"CLAUDE_PROJECT_DIR", "CLAUDE_CONFIG_DIR", "CODEX_HOME", "COPILOT_HOME"}}
        self.env.update(GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1",
                        GIT_ALLOW_PROTOCOL="file", GIT_TERMINAL_PROMPT="0")

    def fake_bin(self, name, program):
        directory = self.scratch / "test-bin"
        directory.mkdir(exist_ok=True)
        path = directory / name
        path.write_text(textwrap.dedent(program).lstrip())
        path.chmod(0o755)
        self.env["PATH"] = f"{directory}:{os.environ['PATH']}"
        return path

    def capacity(self, *args, **kwargs):
        return json.loads(self.script("agent-capacity.sh", *args, **kwargs).stdout)

    def run_command(self, argv, *, cwd=None, env=None, expect=0, payload=None):
        result = subprocess.run(
            list(map(str, argv)), cwd=cwd or self.root, env=self.env | (env or {}),
            text=True, input=payload, capture_output=True, timeout=15,
        )
        self.assertEqual(result.returncode, expect,
                         f"{argv}\n{result.stdout}\n{result.stderr}")
        return result

    def script(self, name, *args, **kwargs):
        return self.run_command([self.root / "scripts" / name, *args], **kwargs)

    def git(self, path, *args):
        return self.run_command([
            "git", "-C", path, "-c", "user.name=Sandbox fixture",
            "-c", "user.email=fixture@example.com", *args,
        ]).stdout.strip()

    def remote(self, name, branch="main"):
        origin = self.scratch / (name + ".git")
        source = self.scratch / (name + "-source")
        source.mkdir()
        self.git(self.scratch, "init", "--bare", "-b", branch, origin)
        self.git(source, "init", "-b", branch)
        (source / "project.txt").write_text("base\n")
        self.git(source, "add", "project.txt")
        self.git(source, "commit", "-m", "seed")
        self.git(source, "remote", "add", "origin", origin)
        self.git(source, "push", "-u", "origin", branch)
        return origin, source

    def local(self, content, mode=0o600):
        path = self.root / "sandbox.local.toml"
        path.write_text(content)
        path.chmod(mode)
        return path

    def new_workspace(self, name="temp-web"):
        origin, source = self.remote("website", branch="trunk")
        self.script("setup.sh")
        self.script("repo-add.sh", origin, "website")
        self.script("workspace-new.sh", name, "website:feat/layout", "--describe", "Website work")
        workspace = self.root / "workspaces" / name
        return workspace, workspace / "worktrees/website", source

    def run_hook(self, adapter, event, data, **kwargs):
        result = self.script("hooks/adapter.sh", adapter, event, payload=json.dumps(data), **kwargs)
        return json.loads(result.stdout)

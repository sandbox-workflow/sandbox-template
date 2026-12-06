import json
import os
import shlex
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE / "scripts/lib"))

from config import DEFAULTS, load_config
from render import generated_skill


class SandboxTest(unittest.TestCase):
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
                    if not key.startswith(("SANDBOX_", "GIT_", "HC_", "WSL_"))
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

    def test_schema_and_two_layers(self):
        self.assertEqual(load_config(self.root), DEFAULTS)
        self.local("""
[locale]
conversation = "fr"
[cache]
ecosystems = ["pip", "go"]
[machine]
environment_name = "laptop"
state_home = "${STATE_TEST_SUBDIR}"
[secrets]
webhook_url = "https://example.com/fake-private-secret"
""".replace("${STATE_TEST_SUBDIR}", str(self.scratch / "state with spaces $")))
        exports = self.script("sandbox-env.sh").stdout
        self.assertIn("export SANDBOX_CONVERSATION_LOCALE=fr", exports)
        self.assertIn("export SANDBOX_ENVIRONMENT_NAME=laptop", exports)
        self.assertIn(f"export PIP_CACHE_DIR={self.root}/cache/pip", exports)
        self.assertIn(f"export SANDBOX_STATE_HOME='{self.scratch}/state with spaces $'", exports)
        self.assertNotIn("fake-private-secret", exports)
        status = json.loads(self.script("environment-status.sh", "--format", "json").stdout)
        self.assertEqual(status["environment_name"], {"value": "laptop", "source": "explicit"})

    def test_local_permissions_types_warnings_and_secrets(self):
        local = self.local('[secrets]\nsource = "local"\n', mode=0o644)
        self.assertIn("mode 0600", self.script("sandbox-env.sh", expect=1).stderr)
        local.chmod(0o600)
        shared = self.root / "config/sandbox.toml"
        original = shared.read_text()
        shared.write_text(original + '\n[extras]\nlabel = "unused"\n')
        self.assertIn("unknown sandbox configuration key extras", self.script("sandbox-env.sh").stderr)
        for table in ("machine", "secrets"):
            shared.write_text(original + f'\n[{table}]\nvalue = "local"\n')
            self.assertIn("belongs in sandbox.local.toml", self.script("sandbox-env.sh", expect=1).stderr)
        shared.write_text(original)
        self.local('[workspaces]\nport_base = "wrong type"\n')
        self.assertIn("expected int", self.script("sandbox-env.sh", expect=1).stderr)

    def test_root_discovery_and_setup_idempotence(self):
        root_metadata = self.root / "AGENTS.md"
        root_metadata.write_text(root_metadata.read_text() + "\nMy local note.\n")
        before = root_metadata.read_bytes()
        self.script("setup.sh")
        self.script("setup.sh")
        self.assertEqual(root_metadata.read_bytes(), before)
        self.assertTrue((self.root / ".sandbox-runtime/root.json").is_file())
        nested = self.root / "workspaces/demo/worktrees/sandbox"
        nested.mkdir(parents=True)
        shutil.copytree(self.root / "scripts", nested / "scripts")
        shutil.copytree(self.root / "config", nested / "config")
        result = self.run_command([nested / "scripts/sandbox-env.sh", "root"], cwd=nested)
        self.assertEqual(result.stdout.strip(), str(self.root))
        result = self.script("sandbox-env.sh", "root", cwd=self.scratch)
        self.assertEqual(result.stdout.strip(), str(self.root))
        self.script("sandbox-env.sh", "root", env={"SANDBOX_ROOT": str(self.scratch)}, expect=1)

    def test_discovery_lists_versions_and_redacts_remote_details(self):
        git_dir = self.scratch / "check"
        git_dir.mkdir()
        self.git(git_dir, "init")
        self.git(git_dir, "remote", "add", "origin", "https://private-user@code.example.com/group/app")
        self.git(git_dir, "remote", "add", "backup", "git@forge.example.org:org/app")
        fake = self.scratch / "mock-bin"
        fake.mkdir()
        for binary in ("claude", "codex", "copilot", "hc"):
            path = fake / binary
            path.write_text("#!/bin/sh\nprintf 'fixture 1.2.3\\n'\n")
            path.chmod(0o755)
        before = set(self.root.iterdir())
        result = self.script("bootstrap/discover.sh", git_dir,
                             env={"PATH": f"{fake}:{self.env['PATH']}"})
        discovery = json.loads(result.stdout)
        self.assertEqual(discovery["forge_hosts"], ["code.example.com", "forge.example.org"])
        self.assertNotIn("private-user", result.stdout)
        self.assertEqual(discovery["clis"]["copilot"]["version"], "fixture 1.2.3")
        self.assertIn("docker", discovery["clis"])
        self.assertEqual(set(self.root.iterdir()), before)

    def test_workspace_lifecycle_and_groups(self):
        workspace, checkout, _ = self.new_workspace()
        manifest = json.loads((workspace / ".workspace.json").read_text())
        self.assertEqual(manifest["db_suffix"], "_ws1")
        self.assertEqual(manifest["port_end"] - manifest["port_start"], 99)
        self.assertEqual(self.git(checkout, "branch", "--show-current"), "feat/layout")
        self.script("workspace-worktree-new.sh", "worktrees-extra", "website:feat/parallel", cwd=workspace)
        parallel = workspace / "worktrees-extra/website"
        self.assertTrue(parallel.is_dir())
        self.script("workspace-worktree-new.sh", "worktrees-other", "website:feat/layout",
                    cwd=workspace, expect=1)
        self.script("workspace-new.sh", "temp-second", "website:feat/second", "--describe", "Another task")
        second = json.loads((self.root / "workspaces/temp-second/.workspace.json").read_text())
        self.assertGreater(second["port_start"], manifest["port_end"])
        scratch = parallel / "scratch.txt"
        scratch.write_text("preserve this")
        self.assertIn("untracked", self.script("workspace-close.sh", "inspect", workspace.name, expect=1).stderr)
        scratch.unlink()
        self.script("workspace-worktree-remove.sh", "worktrees-extra", "--check", cwd=workspace)
        self.script("workspace-worktree-remove.sh", "worktrees-extra", cwd=workspace)
        self.assertFalse(parallel.exists())
        self.script("workspace-close.sh", "mark-current", cwd=workspace)
        sidecar = workspace / ".workspace.local.json"
        self.assertEqual(json.loads(sidecar.read_text())["status"], "closed")
        self.script("workspace-close.sh", "remove", workspace.name, cwd=checkout, expect=1)
        self.script("workspace-close.sh", "remove", workspace.name)
        self.assertFalse(workspace.exists())
        self.assertTrue((self.root / "workspaces/temp-second").is_dir())

    def test_cleanup_preserves_local_and_squash_integrated_commits(self):
        workspace, checkout, source = self.new_workspace()
        (checkout / "project.txt").write_text("new content\n")
        self.git(checkout, "commit", "-am", "local work")
        before = self.git(checkout, "rev-parse", "HEAD")
        self.assertIn("not preserved", self.script("workspace-clean.sh", workspace.name, "--check", expect=1).stderr)
        (checkout / "second.txt").write_text("follow-up\n")
        self.git(checkout, "add", "second.txt")
        self.git(checkout, "commit", "-m", "local follow-up")
        self.git(checkout, "push", "origin", "HEAD:refs/heads/feature-squash")
        self.git(source, "fetch", "origin", "feature-squash")
        self.git(source, "merge", "--squash", "FETCH_HEAD")
        self.git(source, "commit", "-m", "squash changes")
        self.git(source, "push", "origin", "trunk")
        self.git(source, "push", "origin", "--delete", "feature-squash")
        self.script("repo-sync.sh")
        self.assertNotEqual(self.git(source, "rev-parse", "HEAD"), before)
        self.script("workspace-clean.sh", workspace.name, "--check")

    def test_refresh_touches_selected_group_and_root(self):
        workspace, checkout, source = self.new_workspace()
        self.script("workspace-worktree-new.sh", "worktrees-extra", "website:feat/late", cwd=workspace)
        other = workspace / "worktrees-extra/website"
        initial = self.git(other, "rev-parse", "HEAD")
        root_origin = self.scratch / "root.git"
        self.git(self.scratch, "init", "--bare", "-b", "main", root_origin)
        self.git(self.root, "init", "-b", "main")
        self.git(self.root, "add", ".")
        self.git(self.root, "commit", "-m", "sandbox fixture")
        self.git(self.root, "remote", "add", "origin", root_origin)
        self.git(self.root, "push", "-u", "origin", "main")
        writer = self.scratch / "root-writer"
        self.git(self.scratch, "clone", root_origin, writer)
        (writer / "note.txt").write_text("upstream note\n")
        self.git(writer, "add", "note.txt")
        self.git(writer, "commit", "-m", "upstream note")
        self.git(writer, "push", "origin", "main")
        (source / "project.txt").write_text("upstream app\n")
        self.git(source, "commit", "-am", "advance trunk")
        self.git(source, "push", "origin", "trunk")
        self.script("workspace-refresh.sh", "inspect", "--worktrees", "worktrees", cwd=workspace)
        self.assertEqual(self.git(checkout, "branch", "--show-current"), "feat/layout")
        self.script("workspace-refresh.sh", "apply", "--worktrees", "worktrees", cwd=workspace)
        self.assertEqual(self.git(checkout, "branch", "--show-current"), "trunk")
        self.assertEqual((checkout / "project.txt").read_text(), "upstream app\n")
        self.assertEqual((self.root / "note.txt").read_text(), "upstream note\n")
        self.assertEqual(self.git(other, "rev-parse", "HEAD"), initial)

    def test_persistent_metadata_must_be_committed_and_fetched(self):
        workspace, _, _ = self.new_workspace("web")
        self.assertIn("metadata", self.script("workspace-clean.sh", workspace.name, "--check", expect=1).stderr)
        root_origin = self.scratch / "root.git"
        self.git(self.scratch, "init", "--bare", "-b", "main", root_origin)
        self.git(self.root, "init", "-b", "main")
        self.git(self.root, "add", ".")
        self.git(self.root, "commit", "-m", "workspace fixture")
        self.git(self.root, "remote", "add", "origin", root_origin)
        self.assertIn("fetched origin", self.script("workspace-clean.sh", workspace.name, "--check", expect=1).stderr)
        self.git(self.root, "push", "-u", "origin", "main")
        self.script("workspace-clean.sh", workspace.name, "--check")

    def test_guard_generic_rules_and_infra_switches(self):
        workspace, checkout, _ = self.new_workspace()
        self.script("workspace-worktree-new.sh", "worktrees-extra", "website:feat/parallel", cwd=workspace)
        def blocked(command):
            data = {"cwd": str(checkout), "tool_name": "Bash", "tool_input": {"command": command}}
            result = self.run_hook("claude", "pre-tool", data)
            return result.get("hookSpecificOutput", {}).get("permissionDecision") == "deny"

        for command in ("git clean -fdX", "git clean -fx", "git restore file.txt",
                        "git reset --hard HEAD", "git worktree remove -ff /tmp/sample",
                        "git switch -C feat/parallel", "git checkout -Bfeat/parallel",
                        'echo next && rm --recursive "${SANDBOX_ROOT}/workspaces"'):
            with self.subTest(command=command):
                self.assertTrue(blocked(command))
        for command in ("git clean -ndx", "git restore -p file.txt", "git restore --help",
                        "git switch -C feat/layout", "git worktree remove /tmp/sample", "rm -rf /tmp/sample",
                        "terraform destroy", "kubectl delete ns demo", "docker system prune -af"):
            with self.subTest(command=command):
                self.assertFalse(blocked(command))
        self.local("[guard]\nterraform_destroy=true\nkubectl_namespace_delete=true\ndocker_system_prune_all=true\n")
        for command in ("terraform -chdir=demo destroy", "kubectl --context dev delete namespace/demo",
                        "docker system prune -fa"):
            self.assertTrue(blocked(command))
        self.assertFalse(blocked("docker system prune -f"))
        self.assertEqual(self.script("hooks/adapter.sh", "copilot", "pre-tool", payload="{").stdout, "{}\n")

    def test_hooks_per_agent_and_fingerprint_changes(self):
        workspace, checkout, _ = self.new_workspace()
        second = "temp-api"
        self.script("workspace-new.sh", second, "website:feat/api", "--describe", "Service work")
        for adapter in ("claude", "codex", "copilot"):
            begin = {"cwd": str(self.root), "sessionId" if adapter == "copilot" else "session_id": adapter}
            result = self.run_hook(adapter, "session-start", begin, env={"HC_TERMINAL_ID": "tabc", "HC_TERMINAL_SOCKET": "/tmp/herdr-fixture"})
            context = result.get("hookSpecificOutput", result)["additionalContext"]
            self.assertIn("herdr-terminal", context)
            self.assertNotIn("herdr-fixture", context)
            self.assertIn("Sandbox role: root", context)
            self.assertIn(second, context)
            moved = {**begin, "cwd": str(checkout), "prompt": "This mentions temp-api"}
            result = self.run_hook(adapter, "prompt", moved)
            if adapter != "copilot":
                self.assertEqual(result["hookSpecificOutput"]["hookEventName"], "UserPromptSubmit")
                context = result["hookSpecificOutput"]["additionalContext"]
                self.assertIn("weak evidence", context)
                self.assertIn("changed since", context)
            else:
                self.assertEqual(result, {})
            tools = (
                {"toolName": "bash", "toolArgs": json.dumps({"command": "git clean -fx"})}
                if adapter == "copilot" else
                {"tool_name": "Bash", "tool_input": {"command": "git clean -fx"}}
            )
            result = self.run_hook(adapter, "pre-tool", {**begin, **tools})
            self.assertEqual(result.get("hookSpecificOutput", result)["permissionDecision"], "deny")
        self.assertEqual(len(list((self.root / ".sandbox-runtime/hooks").iterdir())), 3)
        unknown = json.loads(self.script("environment-status.sh", "--format", "json", self.scratch).stdout)
        self.assertEqual(unknown["role"], "stray")
        self.assertEqual(unknown["environment_name"]["source"], "unknown")

    def test_workspace_claude_settings_run_hooks_without_dotfiles(self):
        workspace, checkout, _ = self.new_workspace("web")
        path = workspace / ".claude/settings.json"
        settings = json.loads(path.read_text())
        self.assertEqual(settings["pluginConfigs"]["agents-md@builtin"]["options"]["instructionFiles"],
                         "claude-md-and-agents-md")
        hooks = settings["hooks"]
        self.assertEqual(set(hooks), {"SessionStart", "UserPromptSubmit", "PreToolUse"})
        for event, payload, cwd in (
            ("SessionStart", {"session_id": "fixture-workspace"}, workspace),
            ("PreToolUse", {"tool_name": "Bash", "tool_input": {"command": "git clean -fdx"}}, checkout),
        ):
            command = hooks[event][0]["hooks"][0]["command"]
            self.assertNotIn(str(self.root), command)
            self.assertNotIn("CLAUDE_PROJECT_DIR", command)
            result = self.run_command(["bash", "-c", command], cwd=cwd,
                                      payload=json.dumps({"cwd": str(cwd), **payload}))
            reply = json.loads(result.stdout)["hookSpecificOutput"]
            self.assertEqual(reply["hookEventName"], event)
            if event == "SessionStart":
                self.assertIn("Workspace: web", reply["additionalContext"])
            else:
                self.assertEqual(reply["permissionDecision"], "deny")
        user_hook = self.script("hooks/adapter.sh", "claude", "session-start", "user",
                                env={"CLAUDE_PROJECT_DIR": str(workspace)},
                                payload=json.dumps({"cwd": str(workspace)}))
        self.assertEqual(json.loads(user_hook.stdout), {})
        self.local('[agents]\nenabled = ["codex"]\n')
        self.script("workspace-new.sh", "temp-no-claude", "website:feat/no-claude",
                    "--describe", "Workspace without Claude")
        self.assertFalse((self.root / "workspaces/temp-no-claude/.claude/settings.json").exists())

    def test_sync_workspace_claude_settings_preserves_customization(self):
        workspace, _, _ = self.new_workspace()
        path = workspace / ".claude/settings.json"
        custom_handler = {"type": "command", "command": "printf fixture", "timeout": 2}
        custom_group = {"matcher": "startup", "hooks": [custom_handler]}
        old_settings = {
            "permissions": {"allow": ["Read"]},
            "hooks": {"SessionStart": [custom_group], "Stop": [{"hooks": [custom_handler]}]},
            "pluginConfigs": {"other-plugin": {"options": {"fixture": "existing"}}},
        }
        path.write_text(json.dumps(old_settings))
        path.chmod(0o600)
        self.script("setup.sh")
        synced = json.loads(path.read_text())
        self.assertEqual(synced["permissions"], old_settings["permissions"])
        self.assertEqual(synced["pluginConfigs"]["other-plugin"], old_settings["pluginConfigs"]["other-plugin"])
        self.assertEqual(synced["hooks"]["SessionStart"][0], custom_group)
        self.assertEqual(synced["hooks"]["Stop"], old_settings["hooks"]["Stop"])
        self.assertEqual(len(synced["hooks"]["SessionStart"]), 2)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        backup = path.with_name("settings.local.pre-sandbox.json")
        self.assertEqual(json.loads(backup.read_text()), old_settings)
        before = (path.read_bytes(), path.stat().st_mtime_ns)
        self.script("sync-workspace-hooks.sh")
        self.assertEqual((path.read_bytes(), path.stat().st_mtime_ns), before)
        self.local("[modules]\nenvironment = false\n")
        self.script("setup.sh")
        hooks = json.loads(path.read_text())["hooks"]
        self.assertEqual(hooks["SessionStart"], [custom_group])
        self.assertNotIn("UserPromptSubmit", hooks)
        self.assertIn("PreToolUse", hooks)
        self.local("[modules]\nenvironment = false\nguardrails = false\n")
        self.script("sync-workspace-hooks.sh")
        self.assertEqual(json.loads(path.read_text())["hooks"], old_settings["hooks"])

    def test_setup_detects_missing_and_manually_installed_user_hooks(self):
        state = self.scratch / "manual state"
        state.mkdir()
        self.local(f'[machine]\nstate_home = "{state}"\n')
        result = self.script("setup.sh")
        self.assertIn("Codex CLI sandbox user hooks are missing (SessionStart, UserPromptSubmit, PreToolUse)",
                      result.stderr)
        self.assertIn("GitHub Copilot CLI sandbox user hooks are missing (sessionStart, userPromptSubmitted, preToolUse)",
                      result.stderr)
        adapter = shlex.quote(str(self.root / "scripts/hooks/adapter.sh"))
        for relative in (".codex/hooks.json", ".copilot/hooks/sandbox.json"):
            agent = Path(relative).parts[0].removeprefix(".")
            template = (self.root / "dotfiles" / agent / relative).read_text()
            target = state / relative
            target.parent.mkdir(parents=True)
            target.write_text(template.replace("@SANDBOX_HOOK_COMMAND@", adapter))
        self.assertNotIn("user hooks are missing", self.script("setup.sh").stderr)
        path = state / ".copilot/hooks/sandbox.json"
        profile = json.loads(path.read_text())
        del profile["hooks"]["preToolUse"]
        path.write_text(json.dumps(profile))
        self.assertIn("Copilot CLI sandbox user hooks are missing (preToolUse)", self.script("setup.sh").stderr)
        self.local(f'[machine]\nstate_home = "{state}"\n[modules]\nguardrails = false\n')
        self.assertNotIn("user hooks are missing", self.script("setup.sh").stderr)

    def test_canonical_and_generated_skill_directories(self):
        canonical = self.root / ".agents/skills"
        sources = sorted(canonical.glob("*/SKILL.md"))
        self.assertEqual(len(sources), 6)
        for dir_name in (".claude/skills", ".github/skills"):
            for source in sources:
                mirror = self.root / dir_name / source.parent.name / source.name
                self.assertFalse(mirror.is_symlink())
                self.assertTrue(generated_skill(mirror.read_text()))
                self.assertTrue(mirror.read_bytes().startswith(source.read_bytes()))
                self.assertIn(f"name: {source.parent.name}\n", mirror.read_text())
        first = sources[0]
        first.write_text(first.read_text() + "\nFixture change.\n")
        self.script("sync-skills.sh", "--check", expect=1)
        self.script("sync-skills.sh")
        self.script("sync-skills.sh", "--check")
        modified = self.root / ".claude/skills" / first.parent.name / first.name
        edited = modified.read_text() + "\nUser-authored note.\n"
        modified.write_text(edited)
        self.assertIn("Preserve and resolve local skill edits", self.script("sync-skills.sh", expect=1).stderr)
        self.assertEqual(modified.read_text(), edited)

    def test_shell_init_preserves_current_shell_and_quotes_paths(self):
        state = str(self.scratch / "config with spaces $")
        self.local(f'[machine]\nenvironment_name = "dev"\nstate_home = "{state}"\n')
        init = self.root / "scripts/shell/sandbox-shell-init.sh"
        result = self.run_command(["bash", "-c",
            'source "$1" && source "$1" && printf "%s\\n" "$SANDBOX_STATE_HOME" "$(command -v sandbox-claude)" "$PATH"',
            "sandbox", init])
        values = result.stdout.splitlines()
        self.assertEqual(values[0], state)
        self.assertEqual(values[1], str(self.root / "scripts/bin/sandbox-claude"))
        self.assertEqual(values[2].split(":").count(str(self.root / "scripts/bin")), 1)
        self.local("invalid toml")
        self.run_command(["bash", "-c", 'source "$1"', "sandbox", init], expect=1)

    def test_dotfiles_import_link_idempotence_and_restore(self):
        state = self.scratch / "my state"
        (state / ".claude").mkdir(parents=True)
        original = state / ".claude/settings.json"
        original_contents = b'{\r\n  "theme": "dark"\r\n}\r\n'
        original.write_bytes(original_contents)
        original.chmod(0o640)
        credentials = state / ".claude/credentials.json"
        credentials.write_text('{"fixture":"keep this in place"}\n')
        self.local(f'[modules]\ndotfiles = true\n[machine]\nstate_home = "{state}"\n')
        self.script("setup.sh")
        self.assertFalse(original.is_symlink())
        self.script("setup.sh", "--link-dotfiles", expect=1)
        self.assertEqual(original.read_bytes(), original_contents)
        linked = self.script("setup.sh", "--link-dotfiles", "--import-existing")
        self.assertNotIn("user hooks are missing", linked.stderr)
        self.assertTrue(original.is_symlink())
        config = json.loads(original.read_text())
        self.assertEqual(config["theme"], "dark")
        self.assertIn("SessionStart", config["hooks"])
        self.assertFalse((state / ".codex").is_symlink())
        self.assertFalse((state / ".copilot/hooks").is_symlink())
        self.assertTrue((state / ".codex/hooks.json").is_symlink())
        self.assertTrue((state / ".copilot/hooks/sandbox.json").is_symlink())
        self.assertFalse(credentials.is_symlink())
        backups = list((self.root / "dotfiles/.local").glob("*/backups/**/settings.json"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_bytes(), original_contents)
        self.script("setup.sh", "--link-dotfiles")
        self.assertEqual(json.loads(original.read_text()), config)
        command = config["hooks"]["SessionStart"][0]["hooks"][0]["command"]
        result = self.run_command(["bash", "-c", command], payload=json.dumps({"cwd": str(self.root)}))
        self.assertIn("additionalContext", result.stdout)
        unlinked = self.script("setup.sh", "--unlink-dotfiles")
        self.assertIn("Codex CLI sandbox user hooks are missing", unlinked.stderr)
        self.assertIn("Copilot CLI sandbox user hooks are missing", unlinked.stderr)
        self.assertFalse(original.is_symlink())
        self.assertEqual(original.read_bytes(), original_contents)
        self.assertEqual(original.stat().st_mode & 0o777, 0o640)
        self.assertFalse((state / ".codex/hooks.json").exists())
        self.assertFalse((state / ".copilot/hooks/sandbox.json").exists())
        self.assertEqual(credentials.read_text(), '{"fixture":"keep this in place"}\n')

    def test_normal_and_bypass_launch_modes_use_fake_binaries(self):
        binary_dir = self.scratch / "bin"
        binary_dir.mkdir()
        modes = {"claude": "--dangerously-skip-permissions", "codex": "--yolo", "copilot": "--allow-all"}
        for agent, bypass in modes.items():
            executable = binary_dir / agent
            executable.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
            executable.chmod(0o755)
            env = {"PATH": f"{binary_dir}:{self.env['PATH']}"}
            self.local(f'[agents.{agent}]\nlaunch_mode = "normal"\n')
            flags = (['-m', 'example-model', '-c', 'model_reasoning_effort=high'] if agent == 'codex'
                     else ['--model', 'example-model', '--effort', 'high'])
            prompt = ['-i', 'hello'] if agent == 'copilot' else ['hello']
            args = flags + prompt
            result = self.script("bin/sandbox-" + agent, *args, env=env)
            self.assertEqual(result.stdout.splitlines(), args)
            self.script("bin/sandbox-" + agent, bypass, env=env, expect=1)
            self.local(f'[agents.{agent}]\nlaunch_mode = "bypass"\n')
            result = self.script("bin/sandbox-" + agent, *args, env=env)
            self.assertEqual(result.stdout.splitlines(), [bypass, *args])

    def test_herdr_and_delegation_schema(self):
        shared = self.root / "config/sandbox.toml"
        original = shared.read_text()
        shared.write_text(original.replace("[herdr]", '[herdr]\nsession = "work"'))
        self.assertIn("belongs in sandbox.local.toml", self.script("sandbox-env.sh", expect=1).stderr)
        shared.write_text(original)
        for toml, message in (
            ("[herdr]\nmax_sessions = true", "expected int"),
            ('[herdr]\nsession = "../wrong"', "herdr.session must use"),
            ("[herdr]\nrecommended_sessions = 5", "herdr session limits"),
            ("[delegation]\nclaude_snapshot_max_age_seconds = 0", "must be positive"),
            ('[delegation]\ncopilot_sdk = "true"', "expected bool"),
        ):
            with self.subTest(toml=toml):
                self.local(toml)
                self.assertIn(message, self.script("sandbox-env.sh", expect=1).stderr)

    def test_herdr_fragment_follows_module_and_policy(self):
        agents_md = self.root / "AGENTS.md"
        self.script("render-agents.sh")
        self.assertNotIn("## Herdr agents", agents_md.read_text())
        self.local("[modules]\nherdr = true\n")
        self.script("render-agents.sh")
        first = agents_md.read_text()
        self.assertIn("## Herdr agents", first)
        self.assertIn("Ask the user for permission before launching", first)
        self.assertIn("up to 4", first)
        self.local(
            "[modules]\nherdr = true\n[herdr]\nask_before_launch = false\n"
            "recommended_sessions = 3\nmax_sessions = 5\n"
        )
        self.script("render-agents.sh")
        self.assertIn("without a separate question", agents_md.read_text())
        self.assertIn("up to 5", agents_md.read_text())
        self.local("[modules]\nherdr = false\n")
        self.script("render-agents.sh")
        self.assertNotIn("## Herdr agents", agents_md.read_text())

    def test_herdr_wrappers_and_optional_shell_export(self):
        self.fake_bin("hc", """
            #!/usr/bin/env python3
            import json, os, sys
            print(json.dumps([sys.argv[1:], os.getenv("HC_SESSION"),
                              os.getenv("HC_SOCKET"), os.getenv("HC_TERMINAL_ID")]))
        """)
        foreign = {"HC_SESSION": "other", "HC_SOCKET": "/other/socket", "HC_TERMINAL_ID": "t9"}
        self.script("bin/sandbox-herdr", "ls", env=foreign, expect=1)
        self.local('[modules]\nherdr = true\n[herdr]\nsession = "work"\n')
        for shortcut, flags in (
            ("sandbox-herdr", []), ("sandbox-herdr-bg", ["run", "--bg"]),
            ("sandbox-herdr-outlive", ["run", "--bg", "--outlive-parent"]),
        ):
            with self.subTest(shortcut=shortcut):
                result = self.script(f"bin/{shortcut}", "--", "test command", env=foreign)
                self.assertEqual(json.loads(result.stdout),
                                 [flags + ["--", "test command"], "work", None, None])

        script = 'source "$1" && printf "%s\\n" "$HC_SESSION" "$HC_SOCKET" "$HC_TERMINAL_ID"'
        args = ["bash", "-c", script, "sandbox", self.root / "scripts/shell/sandbox-shell-init.sh"]
        self.assertEqual(self.run_command(args, env=foreign).stdout.splitlines(),
                         ["other", "/other/socket", "t9"])
        enabled = '[herdr]\nsession = "work"\nexport_session = true\n'
        self.local("[modules]\nherdr = true\n" + enabled)
        self.assertEqual(self.run_command(args, env=foreign).stdout.splitlines(), ["work", "", ""])
        self.local(enabled)
        self.assertEqual(self.run_command(args, env=foreign).stdout.splitlines(),
                         ["other", "/other/socket", "t9"])

    def test_herdr_load_excludes_lead_and_skips_unconfigured_core(self):
        self.fake_bin("hc", """
            #!/usr/bin/env python3
            import json, os, sys
            from pathlib import Path
            Path(os.environ["FIXTURE_HC_TRACE"]).touch()
            assert os.environ["HC_SESSION"] == "work"
            assert sys.argv[1:] == ["ls", "--json"]
            print(json.dumps({"terminals": [
                {"address": "t1", "agent": "codex", "state": "live", "status": "working"},
                {"address": "t2", "agent": "claude-code", "state": "live", "status": "working"},
                {"address": "t3", "agent": "claude-code", "state": "live", "status": "done"},
                {"address": "t4", "agent": "copilot", "state": "live", "status": "blocked"},
                {"address": "t5", "agent": "codex", "state": "live", "status": "pending"},
                {"address": "t6", "agent": "codex", "state": "finished", "status": "done"},
                {"address": "t7", "agent": None, "state": "live", "status": "idle",
                 "cwd": "fixture-private-cwd", "argv": ["fixture-private-argument"]},
            ]}))
        """)
        trace = self.scratch / "hc-trace"
        env = {"FIXTURE_HC_TRACE": str(trace), "HC_SESSION": "work", "HC_TERMINAL_ID": "t1"}
        base = "[modules]\nherdr = true\ndelegation = true\n[agents]\nenabled = []\n"
        self.local(base)
        self.assertEqual(self.capacity(env=env)["herdr"]["reason"], "no_configured_core")
        self.assertFalse(trace.exists())
        self.local(base + '[herdr]\nsession = "work"\n')
        report = self.capacity(env=env)
        self.assertTrue(trace.exists())
        self.assertEqual(report["schema_version"], 1)
        self.assertEqual(report["policy"]["max_sessions"], 4)
        load = report["herdr"]
        self.assertTrue(load["lead_excluded"])
        self.assertEqual(load["status"], "ok")
        self.assertEqual(load["counts"]["codex"], {"working": 0, "done": 0, "blocked": 0, "unknown": 1})
        self.assertEqual(load["counts"]["claude"], {"working": 1, "done": 1, "blocked": 0, "unknown": 0})
        self.assertEqual(load["counts"]["copilot"]["blocked"], 1)
        self.assertEqual(load["counts"]["other"]["done"], 1)
        self.assertNotIn("fixture-private", json.dumps(report))
        missing = self.capacity("capacity", "--lead", "t0", env=env)["herdr"]
        self.assertEqual(missing["status"], "partial")
        self.assertFalse(missing["lead_excluded"])

    def test_claude_snapshot_refresh_and_expiry(self):
        self.local('[modules]\ndelegation = true\n[agents]\nenabled = ["claude"]\n')
        snapshot = self.root / ".sandbox-runtime/claude-quota/snapshot.json"

        def quota():
            return self.capacity()["providers"]["claude"]

        self.assertEqual(quota()["reason"], "snapshot_missing")
        self.script("claude-quota-snapshot.sh", payload="{}")
        self.assertFalse(snapshot.exists())
        now = int(time.time())
        data = {"rate_limits": {
            "five_hour": {"used_percentage": 40, "resets_at": now + 600, "other": "fixture-secret"},
            "unrelated": {"used_percentage": 100, "resets_at": now},
        }, "transcript_path": "fixture-secret"}
        self.assertEqual(self.script("claude-quota-snapshot.sh", payload=json.dumps(data)).stdout, "")
        self.assertEqual(snapshot.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual(snapshot.stat().st_mode & 0o777, 0o600)
        self.assertEqual((snapshot.parent / "write.lock").stat().st_mode & 0o777, 0o600)
        self.assertNotIn("fixture-secret", snapshot.read_text())
        original = snapshot.stat().st_ino
        self.script("claude-quota-snapshot.sh", payload=json.dumps(data))
        self.assertEqual(snapshot.stat().st_ino, original)
        self.assertEqual(quota()["status"], "ok")
        self.assertEqual(quota()["windows"]["five_hour"]["remaining_percent"], 60)
        self.assertIsNone(quota()["windows"]["seven_day"])

        data["rate_limits"]["five_hour"]["used_percentage"] = 45
        self.script("claude-quota-snapshot.sh", payload=json.dumps(data))
        self.assertNotEqual(snapshot.stat().st_ino, original)
        record = json.loads(snapshot.read_text())
        record["written_at"] = now - 60
        snapshot.write_text(json.dumps(record))
        self.script("claude-quota-snapshot.sh", payload=json.dumps(data))
        self.assertGreaterEqual(json.loads(snapshot.read_text())["written_at"], now)

        for age, status in ((901, "stale"), (1, "ok")):
            record["written_at"] = now - age
            snapshot.write_text(json.dumps(record))
            observed = quota()
            self.assertEqual(observed["status"], status)
            self.assertGreaterEqual(observed["age_seconds"], age)
            self.assertEqual(observed["remaining_is_upper_bound"], status == "stale")

        record["rate_limits"]["five_hour"]["resets_at"] = now
        snapshot.write_text(json.dumps(record))
        observed = quota()
        self.assertEqual(observed["reason"], "window_reset")
        self.assertIsNone(observed["windows"]["five_hour"])
        snapshot.write_text('{"schema_version":2}')
        self.assertEqual(quota()["reason"], "snapshot_invalid")

    def test_delegation_preserves_existing_statusline(self):
        state = self.scratch / "cli-home"
        self.local(f'[modules]\ndelegation = true\n[machine]\nstate_home = "{state}"\n')
        settings = state / ".claude/settings.json"
        settings.parent.mkdir(parents=True)
        statusline = b'{"statusLine":{"type":"command","command":"existing-statusline"}}\n'
        settings.write_bytes(statusline)
        self.script("setup.sh")
        self.script("claude-quota-snapshot.sh", payload="{}")
        self.assertEqual(settings.read_bytes(), statusline)
        root_settings = self.root / ".claude/settings.json"
        self.assertNotIn("statusLine", json.loads(root_settings.read_text()))

    def test_codex_protocol_and_visible_model_policy(self):
        self.fake_bin("codex", """
            #!/usr/bin/env python3
            import json, os, sys, time
            if sys.argv[1:] == ["app-server"]:
                handshake = json.loads(input())
                assert handshake["method"] == "initialize"
                print(json.dumps({"id": handshake["id"], "result": {"identity": "fixture-secret"}}), flush=True)
                assert json.loads(input())["method"] == "initialized"
                quota = json.loads(input())
                assert quota["method"] == "account/rateLimits/read"
                print(json.dumps({"method": "ignored/server/notice", "params": {"secret": "fixture-secret"}}))
                if os.environ.get("FIXTURE_RPC_ERROR"):
                    print(json.dumps({"id": quota["id"], "error": {"message": "fixture-secret"}}), flush=True)
                else:
                    reset = int(time.time()) + 900
                    bucket = {
                        "primary": {"usedPercent": 70, "windowDurationMins": 10080, "resetsAt": reset},
                        "secondary": {"usedPercent": 20, "windowDurationMins": 300, "resetsAt": reset},
                    }
                    print(json.dumps({"id": quota["id"], "result": {
                        "rateLimitsByLimitId": {"codex": bucket},
                    }}), flush=True)
            elif sys.argv[1:] == ["debug", "models"]:
                print(json.dumps({"models": [
                    {"slug": "visible", "visibility": "list", "display_name": "fixture-secret",
                     "supported_reasoning_levels": [{"effort": "low"}, {"effort": "ultra"}]},
                    {"slug": "hidden", "visibility": "hide", "supported_reasoning_levels": [{"effort": "low"}]},
                ]}))
            else:
                raise AssertionError(sys.argv)
        """)
        base = '[modules]\ndelegation = true\n[agents]\nenabled = ["claude", "codex", "copilot"]\n'
        self.local(base)
        report = self.capacity()
        self.assertNotIn("fixture-secret", json.dumps(report))
        self.assertEqual(report["providers"]["claude"]["reason"], "snapshot_missing")
        self.assertEqual(report["providers"]["copilot"]["reason"], "copilot_sdk_disabled")
        codex = report["providers"]["codex"]
        self.assertEqual(codex["status"], "ok")
        self.assertEqual(codex["windows"]["five_hour"]["remaining_percent"], 80)
        self.assertEqual(codex["windows"]["seven_day"]["remaining_percent"], 30)
        failed = self.capacity(env={"FIXTURE_RPC_ERROR": "1"})
        self.assertEqual(failed["providers"]["codex"]["reason"], "rpc_error")
        self.assertNotIn("fixture-secret", json.dumps(failed))
        models = self.capacity("models", "codex")["providers"]["codex"]["models"]
        self.assertEqual([entry["model"] for entry in models], ["visible"])
        self.assertEqual(models[0]["forbidden_efforts"], ["ultra"])
        self.assertNotIn("fixture-secret", json.dumps(models))
        self.assertEqual(self.capacity("check", "codex", "visible", "ultra", expect=1)["decision"], "forbidden")
        self.assertEqual(self.capacity("check", "codex", "hidden", "low", expect=1)["decision"], "unsupported")
        self.assertEqual(self.capacity("check", "codex", "visible", "high", expect=1)["decision"], "unsupported")
        self.assertEqual(self.capacity("check", "codex", "visible", "low")["decision"], "allowed")
        self.local(base + '[agents.codex]\nmodels_requiring_authorization = ["VISIBLE"]\n')
        self.assertEqual(self.capacity("check", "codex", "visible", "low", expect=1)["decision"],
                         "authorization_required")

    def test_claude_catalog_uses_only_isolated_initialize_and_matches_aliases(self):
        self.fake_bin("claude", """
            #!/usr/bin/env python3
            import json, sys
            assert sys.argv[1:] == [
                "-p", "--input-format", "stream-json", "--output-format", "stream-json",
                "--verbose", "--no-session-persistence", "--safe-mode", "--strict-mcp-config",
                "--setting-sources", "",
            ]
            request = json.loads(input())
            assert request["type"] == "control_request" and request["request"] == {"subtype": "initialize"}
            assert not sys.stdin.read()
            print(json.dumps({"type": "control_response", "response": {
                "request_id": request["request_id"], "subtype": "success", "response": {"models": [
                    {"value": "large", "resolvedModel": "large-v1", "supportedEffortLevels": ["low"]},
                ]},
            }}))
        """)
        self.local('[modules]\ndelegation = true\n[agents]\nenabled = ["claude"]\n'
                   '[agents.claude]\nmodels_requiring_authorization = ["large-v1"]\n')
        self.assertEqual(self.capacity("check", "claude", "large", "low", expect=1)["decision"],
                         "authorization_required")

    @unittest.skipUnless(shutil.which("node"), "Node is optional for the Copilot SDK fixture")
    def test_copilot_sdk_opt_in_and_rpc_allowlist(self):
        self.fake_bin("copilot", """
            #!/bin/sh
            exit 12
        """)
        trace = self.scratch / "sdk-trace"
        env = {"FIXTURE_SDK_TRACE": str(trace)}
        base = '[modules]\ndelegation = true\n[agents]\nenabled = ["copilot"]\n'
        self.local(base)
        self.assertEqual(self.capacity(env=env)["providers"]["copilot"]["reason"], "copilot_sdk_disabled")
        self.assertFalse(trace.exists())
        self.local(base + "[delegation]\ncopilot_sdk = true\n")
        self.assertEqual(self.capacity(env=env)["providers"]["copilot"]["reason"], "copilot_sdk_not_installed")
        self.assertFalse(trace.exists())

        prefix = self.root / ".sandbox-runtime/copilot-sdk/node_modules/@github/copilot-sdk"
        prefix.mkdir(parents=True)
        manifest = prefix / "package.json"
        manifest.write_text('{"version":"1.0.0"}')
        self.assertEqual(self.capacity(env=env)["providers"]["copilot"]["reason"], "copilot_sdk_version_mismatch")
        manifest.write_text('{"version":"1.0.34"}')
        (prefix / "index.js").write_text(textwrap.dedent("""
            const { appendFileSync } = require("node:fs");
            const assert = require("node:assert/strict");
            async function fakeServer(method) {
                appendFileSync(process.env.FIXTURE_SDK_TRACE, method + "\\n");
                switch (method) {
                    case "connect":
                    case "ping":
                        return {};
                    case "models.list":
                        return [
                            { id: "listed", supportedReasoningEfforts: ["low"], name: "fixture-secret" },
                            { id: "disallowed", policy: { state: "disabled" } },
                        ];
                    case "account.getQuota":
                        return { quotaSnapshots: { premium_interactions: {
                            remainingPercentage: 80, resetDate: "2099-01-01T00:00:00Z",
                        } }, identity: "fixture-secret" };
                    default:
                        throw new Error("Unexpected method " + method);
                }
            }
            exports.RuntimeConnection = { forStdio(options) { return options; } };
            exports.CopilotClient = class {
                constructor(options) {
                    assert.equal(options.useLoggedInUser, true);
                    assert.ok(options.connection.path.endsWith("/copilot"));
                    this.rpc = { account: { getQuota: () => fakeServer("account.getQuota") } };
                }
                async start() { await fakeServer("connect"); }
                async listModels() { return fakeServer("models.list"); }
                async stop() { appendFileSync(process.env.FIXTURE_SDK_TRACE, "closed\\n"); }
            };
        """))
        quota = self.capacity(env=env)["providers"]["copilot"]
        self.assertEqual(quota["status"], "ok")
        self.assertEqual(quota["windows"]["premium_interactions"]["remaining_percent"], 80)
        catalog = self.capacity("models", "copilot", env=env)["providers"]["copilot"]
        self.assertEqual(catalog["status"], "ok")
        self.assertEqual([item["model"] for item in catalog["models"]], ["listed"])
        self.assertNotIn("fixture-secret", json.dumps([quota, catalog]))
        self.assertEqual(trace.read_text().splitlines(),
                         ["connect", "account.getQuota", "closed", "connect", "models.list", "closed"])


if __name__ == "__main__":
    unittest.main()

"""Offline tests for sandbox notifications, MCP, forge and command guidance."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Thread
import tomllib

from support import SandboxFixture


@contextmanager
def receiver():
    received = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            received.append((self.path, dict(self.headers), body))
            if self.path == "/redirect":
                self.send_response(302)
                self.send_header("Location", "/must-not-follow")
            else:
                self.send_response(204)
            self.end_headers()

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", received
        finally:
            server.shutdown()
            worker.join()


class IntegrationTests(SandboxFixture):
    def local_hook(self, adapter, action, data, **kwargs):
        return self.script("hooks/adapter.sh", adapter, action, payload=json.dumps({
            "cwd": str(self.root), **data,
        }), **kwargs)

    def configure(self, changes):
        path = self.root / "config/sandbox.toml"
        text = path.read_text()
        for old, new in changes.items():
            self.assertIn(old, text)
            text = text.replace(old, new, 1)
        path.write_text(text)

    def test_notify_backends_redaction_and_private_state(self):
        desktop = self.scratch / "desktop.json"
        self.fake_bin("notify-send", """
            #!/usr/bin/env python3
            import json, os, sys
            with open(os.environ["DESKTOP_LOG"], "w") as stream:
                json.dump(sys.argv[1:], stream)
        """)
        with receiver() as (url, received):
            slack = self.scratch / "slack-secret"
            slack.write_text(f"{url}/slack-fixture-secret\n")
            slack.chmod(0o600)
            local = self.local(f"""
[modules]
notify = true
[locale]
notifications = "zh-TW"
[notify]
backends = ["discord", "slack", "webhook", "ntfy", "desktop"]
[notify.destinations]
discord = "env:DISCORD_ENDPOINT"
slack = "file:{slack}"
webhook = "{url}/generic-fixture-secret"
ntfy = "{url}/ntfy-fixture-secret"
""".strip())
            env = {"DESKTOP_LOG": str(desktop), "DISCORD_ENDPOINT": f"{url}/discord-fixture-secret"}
            data = {"session_id": "test-session", "turn_id": "first", "last_assistant_message":
                    f'Finished @everyone token="fake value with spaces" Bearer sample-bearer '
                    f'{url}/generic-fixture-secret ghp_sampletoken ' + 600 * "x"}
            for _ in range(2):
                run = self.local_hook("codex", "notify-stop", data, env=env)
                self.assertEqual(run.stdout, "{}\n")
                self.assertEqual(run.stderr, "")
            self.assertEqual(len(received), 4)
            requests = {path: (headers, body) for path, headers, body in received}
            payload = json.loads(requests["/generic-fixture-secret"][1])
            self.assertEqual(payload.keys(), {"agent", "status", "title", "summary"})
            self.assertEqual(payload["status"], "complete")
            self.assertIn("回合已完成", payload["title"])
            self.assertEqual(len(payload["summary"]), 400)
            self.assertIn("＠everyone", payload["summary"])
            self.assertIn("[URL redacted]", payload["summary"])
            discord = json.loads(requests["/discord-fixture-secret"][1])
            self.assertEqual(discord["allowed_mentions"], {"parse": []})
            slack_payload = json.loads(requests["/slack-fixture-secret"][1])
            self.assertFalse(slack_payload["mrkdwn"])
            self.assertFalse(slack_payload["unfurl_links"])
            self.assertFalse(slack_payload["unfurl_media"])
            ntfy = requests["/ntfy-fixture-secret"]
            self.assertEqual(ntfy[0]["Title"].encode("latin-1").decode(), payload["title"])
            self.assertEqual(ntfy[1].decode(), payload["summary"])
            self.assertEqual(json.loads(desktop.read_text()), ["--", payload["title"], payload["summary"]])
            fingerprint = self.root / ".sandbox-runtime/notify"
            self.assertEqual(fingerprint.stat().st_mode & 0o777, 0o700)
            logs = []
            for path in fingerprint.glob("*.json"):
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                logs.append(path.read_text())
            for forbidden in (url, "fake value", "sample-bearer", "ghp_sampletoken", "@everyone"):
                for value in [*(str(body) for _, _, body in received), desktop.read_text(), *logs,
                              run.stdout, run.stderr]:
                    self.assertNotIn(forbidden, value)

            self.git(self.root, "init")
            self.git(self.root, "add", ".")
            self.assertNotIn(url, self.git(self.root, "diff", "--cached"))
            self.assertEqual(self.git(self.root, "check-ignore", local.name), local.name)
            sent = self.script("notify.sh", "test", env=env)
            self.assertEqual(len(received), 8)
            self.assertNotIn(url, sent.stdout + sent.stderr)
            self.assertIn("desktop: sent", sent.stdout)

    def test_selected_hook_events_and_locale_fallback(self):
        with receiver() as (url, received):
            self.local(f"""
[modules]
notify = true
[locale]
notifications = "missing-locale"
[notify]
backends = ["webhook"]
[notify.destinations]
webhook = "{url}/hook-fixture-secret"
""".strip())
            setup = self.script("setup.sh")
            self.assertIn("PermissionRequest notify", setup.stderr)
            self.assertIn("errorOccurred notify", setup.stderr)
            settings = json.loads((self.root / ".claude/settings.json").read_text())
            self.assertIn("StopFailure", settings["hooks"])
            for adapter, action, data in [
                ("claude", "notify-notification", {"notification_type": "idle_prompt"}),
                ("claude", "notify-stop", {"background_tasks": [1]}),
                ("claude", "notify-stop", {"timestamp": "2030-01-01T00:00:00Z"}),
                ("claude", "notify-notification", {"timestamp": 42, "notification_type": "permission_prompt"}),
                ("copilot", "notify-failure", {"recoverable": True}),
                ("codex", "notify-failure", {"error": "unknown"}),
            ]:
                self.local_hook(adapter, action, data)
            self.assertEqual(received, [])
            for adapter, action, data in [
                ("claude", "notify-failure", {"error_details": "An API error"}),
                ("claude", "notify-notification", {"notification_type": "permission_prompt"}),
                ("codex", "notify-permission", {"tool_name": "Bash"}),
                ("copilot", "notify-stop", {"sessionId": "test", "timestamp": 42}),
                ("copilot", "notify-stop", {"sessionId": "test", "timestamp": 42}),
                ("copilot", "notify-failure", {"recoverable": False, "error": {"message": "Failed"}}),
            ]:
                run = self.local_hook(adapter, action, data)
                self.assertEqual(run.stderr, "")
            self.assertEqual([json.loads(body)["status"] for _, _, body in received],
                             ["failure", "attention", "attention", "complete", "failure"])
            self.assertEqual(json.loads(received[3][2])["title"], "Copilot CLI · Turn finished")

    def test_notify_never_follows_redirects_and_has_no_default_backend(self):
        self.assertIn("No notification backends", self.script("notify.sh", "test").stdout)
        with receiver() as (url, received):
            self.local(f"""
[modules]
notify = true
[notify]
backends = ["webhook"]
[notify.destinations]
webhook = "{url}/redirect"
""".strip())
            test = self.script("notify.sh", "test", expect=1)
            self.assertEqual([entry[0] for entry in received], ["/redirect"])
            self.assertEqual(test.stdout, "webhook: delivery failed\n")
            self.assertEqual(test.stderr, "")

    def test_mcp_render_remove_preserve_and_forward_names_only(self):
        shared = r'''
[mcp.servers.manual-docs]
url = "https://mcp.example.com/docs"

[mcp.servers.header-docs]
url = "https://mcp.example.com/header-docs"
headers = { Authorization = "env:DOCS_HEADER" }

[mcp.servers.local-index]
type = "stdio"
command = "/opt/index-2.4.0/bin/index"
args = ["--profile", "sample profile", "résumé"]
env_vars = ["INDEX_KEY"]
'''
        all_agents = '[agents]\nenabled = ["claude", "codex", "copilot"]'
        claude_codex = '[agents]\nenabled = ["claude", "codex"]'
        copilot_only = '[agents]\nenabled = ["copilot"]'
        self.configure({"[forge]": shared + "\n[forge]", "mcp = false": "mcp = true",
                        all_agents: claude_codex})
        claude = self.root / ".mcp.json"
        claude_user = {"mcpServers": {"personal": {"type": "http", "url": "https://mcp.example.org"}},
                       "customSetting": True}
        claude.write_text(json.dumps(claude_user))
        copilot = self.root / ".github/mcp.json"
        copilot_user = {"personal-copilot": {"type": "http", "url": "https://mcp.example.org", "tools": ["*"]}}
        copilot.write_text(json.dumps(copilot_user))
        codex = self.root / ".codex/config.toml"
        codex.parent.mkdir()
        codex_user = '# Preferences\nmodel = "my-model"\n[mcp_servers.personal]\nurl = "https://mcp.example.org"'
        codex.write_text(codex_user)
        workspace, _, _ = self.new_workspace("web")
        env = {"DOCS_HEADER": "mock-header-value", "INDEX_KEY": "mock-stdio-value"}
        self.script("mcp.sh", "sync", env=env)
        projects = (self.root, workspace)
        claude_and_codex = {
            project: ((project / ".mcp.json").read_text(), (project / ".codex/config.toml").read_text())
            for project in projects
        }
        self.configure({claude_codex: copilot_only})
        self.script("mcp.sh", "sync", env=env)
        for project in projects:
            claude_text, codex_text = claude_and_codex[project]
            configs = [claude_text, (project / ".github/mcp.json").read_text(), codex_text]
            self.assertNotIn("mock-header-value", repr(configs))
            self.assertNotIn("mock-stdio-value", repr(configs))
            claude_config, copilot_config, codex_config = (
                json.loads(configs[0])["mcpServers"], json.loads(configs[1]), tomllib.loads(configs[2])["mcp_servers"])
            copilot_config = copilot_config.get("mcpServers", copilot_config)
            self.assertEqual(claude_config["header-docs"]["headers"], {"Authorization": "${DOCS_HEADER}"})
            self.assertEqual(claude_config["local-index"]["env"], {"INDEX_KEY": "${INDEX_KEY}"})
            self.assertNotIn("tools", claude_config["manual-docs"])
            self.assertEqual(copilot_config["header-docs"]["headers"], {"Authorization": "${DOCS_HEADER}"})
            self.assertEqual(copilot_config["local-index"]["env"], {"INDEX_KEY": "${INDEX_KEY}"})
            self.assertEqual(copilot_config["manual-docs"]["tools"], ["*"])
            self.assertEqual(codex_config["header-docs"]["env_http_headers"], {"Authorization": "DOCS_HEADER"})
            self.assertEqual(codex_config["local-index"]["env_vars"], ["INDEX_KEY"])
            self.assertEqual(codex_config["local-index"]["args"][-1], "résumé")
            settings = json.loads((project / ".claude/settings.json").read_text())
            self.assertNotIn("enabledMcpjsonServers", settings)
            self.assertNotIn("enableAllProjectMcpServers", settings)

        self.configure({shared: "", copilot_only: all_agents})
        self.script("mcp.sh", "sync")
        self.assertEqual(json.loads(claude.read_text()), claude_user)
        self.assertEqual(json.loads(copilot.read_text()), copilot_user)
        self.assertEqual(codex.read_text(), codex_user)
        for relative in (".mcp.json", ".github/mcp.json", ".codex/config.toml"):
            self.assertFalse((workspace / relative).exists())

    def test_mcp_rejects_unsupported_shapes_without_logging_values(self):
        path = self.root / "config/sandbox.toml"
        original = path.read_text().replace("mcp = false", "mcp = true")
        for shape in [
            'type = "sse"\nurl = "https://example.com/mcp"',
            'url = "https://example.com/mcp?secret=fixture-sensitive-value"',
            'url = "https://example.com/mcp"\nheaders = { Authorization = "fixture-sensitive-value" }',
            'url = "https://example.com/mcp"\noauthClientSecret = "fixture-sensitive-value"',
            'type = "stdio"\ncommand = "sample"\nenv = { SECRET = "fixture-sensitive-value" }',
        ]:
            with self.subTest(shape=shape):
                path.write_text(original + "\n[mcp.servers.invalid]\n" + shape + "\n")
                failure = self.script("mcp.sh", "sync", expect=1)
                self.assertIn("MCP server invalid", failure.stderr)
                self.assertNotIn("fixture-sensitive-value", failure.stderr)
                self.assertFalse((self.root / ".mcp.json").exists())

    def test_mcp_shared_cli_selection_and_unverified_secret_shapes_are_refused(self):
        path = self.root / "config/sandbox.toml"
        original = path.read_text().replace("mcp = false", "mcp = true")
        for server in [
            'url = "https://example.com/mcp"\nheaders = { Authorization = "env:FIXTURE_HEADER" }',
            'type = "stdio"\ncommand = "reviewed-2.0.0"\nenv_vars = ["FIXTURE_STDIO"]',
            'url = "https://example.com/mcp"\nagents = ["claude"]',
            'url = "https://example.com/mcp"\ntools = ["read"]',
        ]:
            with self.subTest(server=server):
                path.write_text(original + "\n[mcp.servers.docs]\n" + server + "\n")
                failure = self.script("mcp.sh", "sync", expect=1)
                self.assertIn("Claude Code and Copilot CLI", failure.stderr)
                self.assertFalse((self.root / ".mcp.json").exists())
                self.assertFalse((self.root / ".github/mcp.json").exists())
        path.write_text(original + '\n[mcp.servers.local-index]\ntype = "stdio"\ncommand = "reviewed-2.0.0"\n')
        self.script("mcp.sh", "sync")
        self.assertTrue((self.root / ".mcp.json").exists())
        self.assertTrue((self.root / ".github/mcp.json").exists())

    def test_mcp_conflicts_and_edited_entries_are_preserved(self):
        server = '\n[mcp.servers.docs]\nurl = "https://example.com/mcp"\n'
        self.configure({"[forge]": server + "\n[forge]", "mcp = false": "mcp = true"})
        codex = self.root / ".codex/config.toml"
        codex.parent.mkdir()
        codex_user = '[mcp_servers.docs]\nurl = "https://other.example.com"\n'
        codex.write_text(codex_user)
        self.assertIn("conflicting", self.script("mcp.sh", "sync", expect=1).stderr)
        self.assertEqual(codex.read_text(), codex_user)
        claude = self.root / ".mcp.json"
        self.assertFalse(claude.exists())
        codex.unlink()
        self.script("mcp.sh", "sync")
        claude_user = {"mcpServers": {"docs": {"type": "http", "url": "https://other.example.com"}}}
        claude.write_text(json.dumps(claude_user))
        self.assertIn("choose distinct", self.script("mcp.sh", "sync", expect=1).stderr)
        self.configure({server: ""})
        self.script("mcp.sh", "sync")
        self.assertEqual(json.loads(claude.read_text()), claude_user)
        self.assertFalse(codex.exists())

    def test_shared_destinations_and_unknown_module_switches_are_invalid(self):
        path = self.root / "config/sandbox.toml"
        original = path.read_text()
        path.write_text(original + '\n[notify.destinations]\nwebhook = "https://example.com/fixture-secret"\n')
        result = self.script("setup.sh", expect=1)
        self.assertIn("belongs in sandbox.local.toml only", result.stderr)
        self.assertNotIn("fixture-secret", result.stderr)
        path.write_text(original + "\nnotification = true\n")
        self.assertIn("Unsupported key in modules", self.script("setup.sh", expect=1).stderr)

    def test_forge_helper_arguments_and_gitea_discovery(self):
        cli = """
            #!/usr/bin/env python3
            import json, os, sys
            if sys.argv[1:] == ["help", "environment"]:
                print("GITEA_CLI_HOST GITEA_CLI_REPO")
            elif sys.argv[1:] == ["version"]:
                print("gt version 2.0.0")
            else:
                names = ["GH_REPO", "GH_HOST", "GITLAB_REPO", "GITEA_CLI_REPO", "GITEA_CLI_HOST"]
                print(json.dumps([sys.argv[1:], {name: os.environ.get(name) for name in names}]))
        """
        for name in ("gh", "glab", "gt"):
            self.fake_bin(name, cli)
        inherited_repo = dict.fromkeys(("GH_REPO", "GH_HOST", "GITLAB_REPO",
                                        "GITEA_CLI_REPO", "GITEA_CLI_HOST"), "elsewhere")
        for provider, repo, target, extra in [
            ("github", "team/app", "code.example.com/team/app", []),
            ("gitlab", "team/apps/app", "https://code.example.com/team/apps/app", []),
            ("gitea", "team/app", "code.example.com/team/app", ["--host", "https://code.example.com"]),
        ]:
            self.local(f'[modules]\nforge = true\n[forge]\ntype = "{provider}"\nhost = "code.example.com"\n')
            result = self.script("forge.sh", "project", repo, "issue", "list", "--", "some value",
                                 env=inherited_repo)
            argv, environment = json.loads(result.stdout)
            self.assertEqual(argv, ["issue", "list", "--repo", target, *extra, "--", "some value"])
            self.assertTrue(all(value is None for value in environment.values()))
            result = self.script("forge.sh", "project", repo, "issue", "list", "-Rbad/repo", expect=1)
            self.assertIn("without CLI scope overrides", result.stderr)

        discovery = self.script("bootstrap/discover.sh")
        self.assertEqual(json.loads(discovery.stdout)["clis"]["gt"]["version"], "gt version 2.0.0")
        self.fake_bin("gt", """
            #!/usr/bin/env bash
            [[ "$*" == "help environment" ]] || printf 'Unexpected Graphite invocation\\n' >&2
            printf 'Graphite CLI\\n'
        """)
        result = self.script("forge.sh", "project", "team/app", "issue", "list", expect=1)
        self.assertIn("not recognized as Gitea CLI", result.stderr)
        self.assertNotIn("Unexpected Graphite invocation", result.stderr)
        discovery = json.loads(self.script("bootstrap/discover.sh").stdout)
        self.assertFalse(discovery["clis"]["gt"]["installed"])
        self.assertIn("not Gitea CLI", discovery["clis"]["gt"]["reason"])
        self.local("[modules]\nforge = true\n")
        self.assertIn("No forge selected",
                      self.script("forge.sh", "project", "team/app", "pr", "list", expect=1).stderr)

    def test_identity_include_is_scoped_idempotent_and_removable(self):
        git_config = self.scratch / "isolated-gitconfig"
        git_config.write_text("[user]\n\tname = Existing user\n\temail = existing@example.org\n")
        self.env["GIT_CONFIG_GLOBAL"] = str(git_config)
        self.local('[modules]\nforge = true\n[forge.identity]\nname = "Sandbox \\"Agent\\" Runner"\nemail = "agent@example.com"\n')
        workspace, checkout, source = self.new_workspace("web")
        for _ in range(2):
            self.script("forge.sh", "identity", "install")
        contents = git_config.read_text()
        self.assertEqual(contents.count("git-identity.conf"), 1)
        self.assertIn("name = Existing user", contents)
        self.assertIn('Sandbox "Agent" Runner <agent@example.com>', self.run_command(
            ["git", "var", "GIT_AUTHOR_IDENT"], cwd=checkout).stdout)
        self.assertIn("Existing user <existing@example.org>", self.run_command(
            ["git", "var", "GIT_AUTHOR_IDENT"], cwd=source).stdout)
        self.assertIn("installed", self.script("forge.sh", "identity", "status").stdout)
        for _ in range(2):
            self.script("forge.sh", "identity", "remove")
        self.assertNotIn("git-identity.conf", git_config.read_text())
        self.assertFalse((self.root / ".sandbox-runtime/git-identity.conf").exists())
        self.assertIn("Existing user", self.run_command(["git", "var", "GIT_AUTHOR_IDENT"], cwd=checkout).stdout)

    def test_policy_render_and_command_skill(self):
        self.local("""
[git]
default_branch = "trunk"
allow_author_merge = true
delete_merged_branch = false
[locale]
commit = "en"
change_request_title = "fr"
change_request_body = "de"
[modules]
sandbox_command = true
""".strip())
        self.script("setup.sh")
        guidance = (self.root / "AGENTS.md").read_text()
        self.assertIn("`trunk`", guidance)
        self.assertIn("Authors may merge", guidance)
        self.assertIn("keeps the local task branch", guidance)
        self.assertIn("change request titles in\n`fr`, and bodies in `de`", guidance)
        self.assertIn("## Custom sandbox commands", guidance)
        self.script("sync-skills.sh", "--check")

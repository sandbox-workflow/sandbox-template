import base64
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import tarfile
import threading
import unittest

from support import SandboxFixture

# Random, because the tests search every process for it.
KEY = "fixture-" + secrets.token_hex(16)
PACKAGE = "@vectorize-io/hindsight-coding-agents"
DEFENSE = {"memory_defense": {"enabled": True, "rules": [{"on": "sensitive_data", "action": "redact"}]}}
CLOUD = ("https://api.hindsight.ai", "https://API.Hindsight.Vectorize.IO./", "https://hindsight.ai/path")


class StubServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        self.requests = []
        self.status = 200
        super().__init__(("127.0.0.1", 0), StubHandler)


class StubHandler(BaseHTTPRequestHandler):
    def answer(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length)) if length else None
        self.server.requests.append({
            "method": self.command, "path": self.path, "body": body,
            "authorized": self.headers.get("Authorization") == "Bearer " + KEY,
            "exposed": key_in_processes(),
        })
        reply = {}
        if self.path.endswith("/memories/recall"):
            reply = {"results": [{"text": f"Recalled fact. {KEY}"}, {"text": "long " * 5000}]}
        elif self.path.endswith("/version"):
            reply = {"api_version": "1.3.1"}
        elif self.command == "GET" and self.path.endswith("/config"):
            reply = {"overrides": {}, "config": {}}
        payload = json.dumps(reply if self.server.status == 200 else {"detail": KEY}).encode()
        self.send_response(self.server.status)
        if self.server.status == 302:
            self.send_header("Location", "/redirected")
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    do_GET = do_POST = do_PATCH = do_PUT = do_DELETE = answer

    def log_message(self, *_args):
        pass


def key_in_processes():
    for process in Path("/proc").glob("[0-9]*"):
        for name in ("cmdline", "environ"):
            try:
                if KEY.encode() in (process / name).read_bytes():
                    return True
            except OSError:
                continue
    return False


class MemoryTest(SandboxFixture):
    def setUp(self):
        super().setUp()
        self.state = self.scratch / "state"
        self.state.mkdir()
        self.server = StubServer()
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.key_file = self.scratch / "memory-key"
        self.key_file.write_text(KEY + "\n")
        self.key_file.chmod(0o600)
        self.calls = self.scratch / "client-calls.jsonl"
        self.reply = self.scratch / "client-reply.json"
        self.reply.write_text("")

    def settings(self, extra="", *, modules="", url=None, key=None, memory=True):
        self.local(f"""
[modules]
memory = {str(memory).lower()}
{modules}
[machine]
state_home = "{self.state}"
[memory]
server_url = "{self.url if url is None else url}"
api_key = "{f'file:{self.key_file}' if key is None else key}"
{extra}
""")

    def memory(self, *args, **kwargs):
        result = self.script("memory.sh", *args, **kwargs)
        self.assertNotIn(KEY, result.stdout + result.stderr)
        return result

    @property
    def client_file(self):
        return next(self.state.glob(".sandbox-memory/roots/*/client.json"))

    def client(self):
        return json.loads(self.client_file.read_text())

    def workspace(self, name):
        path = self.root / "workspaces" / name
        path.mkdir(parents=True)
        (path / ".workspace.json").write_text(json.dumps({
            "name": name, "description": "Fixture", "repositories": [],
            "port_start": 20000, "port_end": 20099, "db_suffix": "_ws1",
        }))
        return path

    def fake_runtime(self, *, integrity=None, member="package/dist/extra.js", kind=tarfile.REGTYPE):
        """Serve a small package from a fake npm and record calls to a fake node."""
        archive = self.scratch / "client.tgz"
        files = {"package/package.json": json.dumps({"name": PACKAGE, "version": "9.9.9"}), member: ""}
        for agent in ("claude", "codex", "copilot"):
            files.update({f"package/dist/{agent}-{name}.js": "" for name in
                          ("sessionstart-hook", "hook", "stop-hook")})
        with tarfile.open(archive, "w:gz") as stream:
            for name, text in files.items():
                info = tarfile.TarInfo(name)
                info.size = len(text)
                if name == member:
                    info.type, info.linkname = kind, "/etc/passwd"
                stream.addfile(info, io.BytesIO(text.encode()))
        digest = "sha512-" + base64.b64encode(hashlib.sha512(archive.read_bytes()).digest()).decode()
        (self.root / "config/memory/runtime.json").write_text(json.dumps(
            {"package": PACKAGE, "version": "9.9.9", "integrity": integrity or digest}))
        self.npm_trace = self.scratch / "npm-trace.json"
        self.fake_bin("npm", f"""
            #!/usr/bin/env python3
            import json, os, shutil, sys
            open({str(self.npm_trace)!r}, "w").write(json.dumps([sys.argv[1:], dict(os.environ)]))
            shutil.copy({str(archive)!r}, "client.tgz")
        """)
        self.fake_bin("node", f"""
            #!/usr/bin/env python3
            import json, os, sys
            entry = os.path.basename(sys.argv[1])
            with open({str(self.calls)!r}, "a") as stream:
                stream.write(json.dumps({{"entry": entry, "argv": sys.argv, "env": dict(os.environ),
                                          "input": json.load(sys.stdin)}}) + "\\n")
            sys.stdout.write(open({str(self.reply)!r}).read())
        """)

    def ready(self, extra="", **kwargs):
        self.fake_runtime()
        self.settings(extra, **kwargs)
        self.memory("install")
        self.memory("configure")

    def hook(self, agent, event, cwd, session="s1", *, env=None, scope=(), **data):
        payload = {"sessionId" if agent == "copilot" else "session_id": session, "cwd": str(cwd), **data}
        result = self.script("hooks/adapter.sh", agent, "memory-" + event, *scope,
                             payload=json.dumps(payload), env=env)
        self.assertEqual(result.stderr, "")
        return result.stdout

    def client_calls(self):
        calls = [json.loads(line) for line in self.calls.read_text().splitlines()] if self.calls.exists() else []
        self.calls.unlink(missing_ok=True)
        return calls

    def test_settings_layers_and_validation(self):
        shared = self.root / "config/sandbox.toml"
        original = shared.read_text()
        for line in ('server_url = "http://127.0.0.1:1"', 'api_key = "env:NAME"', "allow_cloud = true"):
            shared.write_text(original.replace("[memory]", "[memory]\n" + line))
            self.assertIn("belongs in sandbox.local.toml", self.script("sandbox-env.sh", expect=1).stderr)
        shared.write_text(original)
        self.settings(memory=False)
        self.assertIn("Enable modules.memory", self.memory("status", expect=1).stderr)
        for extra, message in (
            ('bank_prefix = "Not Valid"', "bank_prefix"), ('recall_budget = "max"', "recall_budget"),
            ("recall_max_tokens = 0", "recall_max_tokens"), ("recall_max_tokens = 99999", "recall_max_tokens"),
            ('agents = ["other"]', "unsupported agent"),
        ):
            with self.subTest(extra=extra):
                self.settings(extra)
                self.assertIn(message, self.memory("configure", expect=1).stderr)
        for url in ("", "ftp://example.com", "http://user:fixture-password@example.com", "http://example.com/?q=1"):
            with self.subTest(url=url):
                self.settings(url=url)
                error = self.memory("configure", expect=1).stderr
                self.assertIn("memory.server_url", error)
                self.assertNotIn("fixture-password", error)
        self.assertEqual(list(self.state.iterdir()), [])

    def test_secret_references_and_private_files(self):
        self.settings()
        self.memory("configure")
        self.assertEqual(self.client()["apiToken"], KEY)
        for path in (self.client_file.parent, *self.client_file.parent.parents):
            if path == self.state:
                break
            self.assertEqual(path.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.client_file.stat().st_mode & 0o777, 0o600)
        self.assertIn("api key: stored", self.memory("status").stdout)
        self.client_file.unlink()

        self.key_file.chmod(0o640)
        self.assertIn("without group or other access", self.memory("configure", expect=1).stderr)
        self.key_file.chmod(0o600)
        link = self.scratch / "linked-key"
        link.symlink_to(self.key_file)
        # A key pasted in place of a reference must not be repeated in the error.
        for reference in (f"file:{link}", f"file:{self.scratch}/missing", "file:relative", KEY, "env:UNSET_KEY"):
            with self.subTest(reference=reference):
                self.settings(key=reference)
                self.memory("configure", expect=1)
                self.assertEqual(list(self.state.glob(".sandbox-memory/roots/*/client.json")), [])
        self.settings(key="env:FIXTURE_KEY")
        self.memory("configure", env={"FIXTURE_KEY": KEY})
        self.assertEqual(self.client()["apiToken"], KEY)
        self.settings(key="")
        self.memory("configure")
        self.assertEqual(self.client()["apiToken"], "")
        self.assertNotIn(KEY, self.script("sandbox-env.sh").stdout)
        self.script("setup.sh")
        for path in self.root.rglob("*"):
            if path.is_file():
                self.assertNotIn(KEY.encode(), path.read_bytes(), path)

    def test_cloud_requires_explicit_opt_in(self):
        for url in CLOUD:
            with self.subTest(url=url):
                self.settings(url=url)
                self.assertIn("allow_cloud", self.memory("configure", expect=1).stderr)
                self.assertFalse((self.state / ".sandbox-memory").exists())
        self.settings("allow_cloud = true", url="http://api.hindsight.ai")
        self.assertIn("https", self.memory("configure", expect=1).stderr)
        self.settings("allow_cloud = true", url=CLOUD[0], key="")
        self.assertIn("requires memory.api_key", self.memory("configure", expect=1).stderr)
        self.settings("allow_cloud = true", url=CLOUD[0])
        self.memory("configure")
        self.assertEqual(self.client()["serverMode"], "cloud")
        # Withdrawing the opt-in makes the existing config unusable.
        self.fake_runtime()
        self.memory("install")
        self.settings(url=CLOUD[0])
        self.assertIn("allow_cloud", self.memory("recall", "query", expect=1).stderr)
        self.assertEqual(self.hook("claude", "prompt", self.root), "")
        self.assertEqual(self.client_calls(), [])

    def test_install_checks_integrity_and_archive_contents(self):
        self.settings(key="env:FIXTURE_KEY")
        runtime = self.state / ".sandbox-memory/runtime"
        for options, message in (
            ({"integrity": "sha512-" + "A" * 86 + "=="}, "pinned integrity"),
            ({"member": "package/link", "kind": tarfile.SYMTYPE}, "links or special files"),
            ({"member": "../escaped"}, ""),
        ):
            with self.subTest(options=options):
                self.fake_runtime(**options)
                result = self.script("memory.sh", "install", env={"FIXTURE_KEY": KEY}, expect=1)
                self.assertIn(message, result.stderr)
                self.assertEqual(list(runtime.iterdir()), [])
        self.fake_runtime()
        self.memory("install", env={"FIXTURE_KEY": KEY, "NODE_OPTIONS": "--inspect"})
        argv, env = json.loads(self.npm_trace.read_text())
        self.assertEqual(argv, ["pack", "--ignore-scripts", "--silent", PACKAGE + "@9.9.9"])
        self.assertNotIn(KEY, json.dumps(env))
        self.assertNotIn("NODE_OPTIONS", env)
        self.assertEqual([path.name for path in runtime.iterdir()], ["hindsight-coding-agents-9.9.9"])
        self.npm_trace.unlink()
        self.assertIn("already installed", self.memory("install").stdout)
        self.assertFalse(self.npm_trace.exists())

    def test_shipped_pin_and_exposure_limits(self):
        pin = json.loads((self.root / "config/memory/runtime.json").read_text())
        self.assertRegex(pin["version"], r"\A\d+\.\d+\.\d+\Z")
        self.assertRegex(pin["integrity"], r"\Asha512-[A-Za-z0-9+/]{86}==\Z")
        base = json.loads((self.root / "config/memory/client.base.json").read_text())
        expected = {"optInOnly": True, "autoUpdate": False, "codebaseSurvey": False, "autoSeed": False,
                    "gitIngest": "none", "autoInject": "recall", "defaultBankConfig": DEFENSE}
        self.assertEqual({key: base[key] for key in expected}, expected)
        self.assertLess(base["injectTimeoutMs"], 12000)
        self.assertFalse({"apiUrl", "apiToken", "serverMode", "retainSessions"} & base.keys())

    def test_bank_map_prefix_and_refresh(self):
        self.workspace("web")
        self.workspace("temp-scratch")
        self.settings('bank_prefix = "team-a."\nrecall_budget = "mid"\nrecall_max_tokens = 900')
        self.memory("configure")
        client = self.client()
        self.assertEqual(client["mapPathToBank"], {
            str(self.root): "team-a.sandbox-root",
            str(self.root / "workspaces"): "team-a.disabled-workspaces",
            str(self.root / "repos"): "team-a.disabled-repos",
            str(self.root / "workspaces/web"): "team-a.ws-web",
        })
        self.assertEqual(client["banks"], {
            "team-a.sandbox-root": {"retainSessions": False},
            "team-a.disabled-workspaces": {"disabled": True}, "team-a.disabled-repos": {"disabled": True},
        })
        self.assertEqual(client["recallOptions"], {"budget": "mid", "max_tokens": 900})
        self.assertNotIn("retainSessions", client)
        self.settings()
        self.assertIn("out of date", self.memory("status").stdout)
        self.key_file.unlink()
        self.memory("refresh")
        self.assertEqual(self.client()["apiToken"], KEY)
        self.assertEqual(sorted((call["method"], call["path"]) for call in self.server.requests), [
            ("PATCH", "/v1/default/banks/sandbox-root/config"), ("PATCH", "/v1/default/banks/ws-web/config")])
        self.assertTrue(all(call["body"] == {"updates": DEFENSE} and call["authorized"]
                            for call in self.server.requests))
        # A stored key stays with the server it was configured for.
        self.settings(url="http://127.0.0.1:9")
        self.assertIn("server changed", self.memory("refresh", expect=1).stderr)

    def test_lifecycle_refreshes_banks_and_never_fails(self):
        origin, _ = self.remote("website")
        self.settings()
        self.assertIn("not configured", self.script("setup.sh").stderr)
        self.script("repo-add.sh", origin, "website")

        def create(name):
            return self.script("workspace-new.sh", name, f"website:feat/{name}", "--describe", "Fixture")

        self.assertEqual(create("early").stderr, "")
        self.assertFalse((self.state / ".sandbox-memory").exists())
        self.memory("configure")
        self.assertEqual(create("web").stderr, "")
        self.assertIn("ws-web", self.client()["mapPathToBank"].values())
        self.assertIn("/v1/default/banks/ws-web/config", [call["path"] for call in self.server.requests])
        create("temp-task")
        self.assertNotIn("ws-temp-task", self.client()["mapPathToBank"].values())
        self.server.status = 500
        self.assertIn("HTTP 500", create("second").stderr)
        self.server.shutdown()
        self.server.server_close()
        self.assertIn("unreachable", create("third").stderr)
        self.assertIn("ws-third", self.client()["mapPathToBank"].values())
        shutil.rmtree(self.root / "workspaces/early/worktrees")
        shutil.rmtree(self.root / "workspaces/early")
        self.script("workspace-clean.sh", "temp-task")
        self.assertNotIn("ws-early", self.client()["mapPathToBank"].values())
        self.client_file.write_text("{")
        self.assertIn("not refreshed", create("fourth").stderr)
        before = self.client_file.read_bytes()
        self.settings(memory=False)
        self.assertEqual(create("fifth").stderr, "")
        self.assertEqual(self.client_file.read_bytes(), before)

    def test_recall_and_retain_scope(self):
        web = self.workspace("web")
        nested = web / "worktrees/app"
        nested.mkdir(parents=True)
        temporary = self.workspace("temp-scratch")
        unlisted = self.root / "workspaces/unlisted"
        repos = self.root / "repos"
        unlisted.mkdir()
        repos.mkdir()
        (web / "outside").symlink_to(self.scratch)
        self.settings()
        self.memory("configure")
        env = {"http_proxy": "http://127.0.0.1:9", "HTTP_PROXY": "http://127.0.0.1:9"}

        output = self.memory("recall", "decisions", cwd=nested, env=env).stdout
        self.assertIn("ws-web:\n- Recalled fact. [REDACTED]", output)
        self.assertLess(len(output), 1500 * 4 + 200)
        report = json.loads(self.memory("recall", "--bank", "sandbox-root", "--bank", "ws-web", "--json",
                                        "--budget", "high", "--max-tokens", "50", "decisions").stdout)
        self.assertEqual(list(report), ["sandbox-root", "ws-web"])
        self.assertLessEqual(sum(map(len, report["ws-web"])), 200)
        self.assertEqual([call["path"] for call in self.server.requests], [
            f"/v1/default/banks/{bank}/memories/recall" for bank in ("ws-web", "sandbox-root", "ws-web")])
        self.assertEqual(self.server.requests[0]["body"],
                         {"query": "decisions", "budget": "low", "max_tokens": 1500})
        self.assertTrue(all(call["authorized"] and not call["exposed"] for call in self.server.requests))

        self.server.requests.clear()
        note = self.scratch / "note.md"
        note.write_text("A verified lesson.\n")
        self.memory("retain", "--id", "lesson", "--title", "Lesson", "--tags", "a,b", "--file", note)
        self.memory("retain", "--id", "lesson", "-", cwd=nested, payload="Second.")
        writes = [call for call in self.server.requests if call["path"].endswith("/memories")]
        self.assertEqual([call["path"].split("/")[4] for call in writes], ["sandbox-root", "ws-web"])
        self.assertEqual(writes[0]["body"], {"async": True, "items": [{
            "content": "A verified lesson.\n", "document_id": "note:lesson", "update_mode": "replace",
            "tags": ["origin:explicit", "a", "b"], "strategy": "document", "observation_scopes": "shared",
            "context": "Lesson", "metadata": {"title": "Lesson"}}]})
        # Redaction is on before the first write to each bank.
        self.assertEqual([call["method"] for call in self.server.requests], ["PATCH", "POST"] * 2)

        self.server.requests.clear()
        for cwd in (temporary, unlisted, repos, self.scratch, web / "outside"):
            with self.subTest(cwd=cwd):
                # Name the root because a directory outside it cannot lead there.
                env = {"SANDBOX_ROOT": str(self.root)}
                self.assertIn("no enabled memory bank", self.memory("recall", "q", cwd=cwd, env=env, expect=1).stderr)
                self.memory("retain", "--id", "x", "-", cwd=cwd, env=env, payload="text", expect=1)
        for bank in ("disabled-workspaces", "disabled-repos", "other"):
            self.memory("recall", "--bank", "ws-web", "--bank", bank, "q", expect=1)
        self.memory("retain", "--bank", "ws-web", "--id", "x", "-", payload="text", expect=2)
        for slug, payload in (("../x", "text"), ("x", " \n"), ("x", "y" * 70000), ("x", f"the key is {KEY}")):
            self.memory("retain", "--id", slug, "-", payload=payload, expect=1)
        self.memory("recall", "q", env={"SANDBOX_MEMORY_DISABLED": "1"}, expect=1)
        self.client_file.chmod(0o644)
        self.memory("recall", "q", expect=1)
        self.client_file.chmod(0o600)
        self.assertEqual(self.server.requests, [])

        for status in (401, 302):
            self.server.status = status
            self.assertIn(f"HTTP {status}", self.memory("recall", "q", expect=1).stderr)
        self.assertNotIn("/redirected", [call["path"] for call in self.server.requests])
        self.server.status = 500
        self.workspace("new")
        self.memory("refresh", expect=1)
        self.server.requests.clear()
        self.memory("retain", "--id", "x", "-", cwd=self.root / "workspaces/new", payload="text", expect=1)
        self.assertEqual([call["method"] for call in self.server.requests], ["PATCH"])

    def test_hooks_run_the_client_in_isolation(self):
        web = self.workspace("web")
        self.ready()
        foreign = {"HINDSIGHT_API_TOKEN": "foreign", "HINDSIGHT_API_URL": "https://api.hindsight.ai",
                   "NODE_OPTIONS": "--inspect", "OTHER_SECRET": "fixture-other"}
        context = {"systemMessage": "banner", "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit", "additionalContext": f"Recalled {KEY}"}}
        for agent in ("claude", "codex"):
            with self.subTest(agent=agent):
                self.reply.write_text(json.dumps(context))
                self.assertEqual(self.hook(agent, "session-start", web, env=foreign), "")
                output = json.loads(self.hook(agent, "prompt", web, env=foreign, prompt="hello"))
                self.assertEqual(output, {"hookSpecificOutput": {
                    "hookEventName": "UserPromptSubmit", "additionalContext": "Recalled [REDACTED]"}})
                self.assertEqual(self.hook(agent, "stop", web, env=foreign), "")
                calls = self.client_calls()
                self.assertEqual([call["entry"] for call in calls], [
                    f"{agent}-{name}.js" for name in ("sessionstart-hook", "hook", "stop-hook")])
                for call in calls:
                    env = call["env"]
                    self.assertNotIn(KEY, json.dumps([call["argv"], env]))
                    self.assertFalse({"HINDSIGHT_API_TOKEN", "NODE_OPTIONS", "OTHER_SECRET"} & env.keys())
                    self.assertEqual(env["HINDSIGHT_DISABLED"], "true")
                    self.assertEqual(env["HINDSIGHT_API_URL"], "http://127.0.0.1:9")
                    for name in ("HOME", "TMPDIR", "HINDSIGHT_CONFIG", "HINDSIGHT_LOG_FILE"):
                        self.assertTrue(Path(env[name]).is_relative_to(self.client_file.parent))
        original = "Please help.\n"
        self.reply.write_text(json.dumps({"modifiedTransformedPrompt": original + "\n\nRecalled"}))
        self.assertEqual(json.loads(self.hook("copilot", "prompt", web, prompt="x", transformedPrompt=original)),
                         {"modifiedTransformedPrompt": original + "\n\nRecalled"})
        # A reply that would drop or replace the user's prompt is ignored.
        self.assertEqual(self.hook("copilot", "prompt", web, prompt="x", transformedPrompt="Other text"), "")
        self.assertEqual(self.hook("copilot", "prompt", web, prompt="x"), "")
        for reply in ("", "not json", "[]", json.dumps({"systemMessage": "no memory this turn",
                      "hookSpecificOutput": {"additionalContext": ""}})):
            self.reply.write_text(reply)
            self.assertEqual(self.hook("claude", "prompt", web, prompt="x"), "")

    def test_hooks_respect_banks_and_session_origin(self):
        web, api = self.workspace("web"), self.workspace("api")
        temporary = self.workspace("temp-scratch")
        (self.root / "repos").mkdir()
        self.ready()

        def entries(agent, event, cwd, session, **kwargs):
            self.hook(agent, event, cwd, session, **kwargs)
            return [call["entry"] for call in self.client_calls()]

        for cwd in (temporary, self.root / "repos", self.scratch):
            for event in ("session-start", "prompt", "stop"):
                self.assertEqual(entries("codex", event, cwd, "off"), [])
        # The root recalls but never retains, even after its cwd moves.
        self.assertEqual(entries("codex", "session-start", self.root, "lead"), ["codex-sessionstart-hook.js"])
        self.assertEqual(entries("codex", "prompt", self.root, "lead"), ["codex-hook.js"])
        self.assertEqual(entries("codex", "stop", self.root, "lead"), [])
        self.assertEqual(entries("codex", "stop", web, "lead"), [])
        # A workspace session never retains its transcript to another bank.
        entries("codex", "session-start", web, "task")
        self.assertEqual(entries("codex", "stop", api, "task"), [])
        self.assertEqual(entries("codex", "stop", web, "task"), ["codex-stop-hook.js"])
        self.assertEqual(entries("codex", "stop", web, "unseen"), [])
        # Copilot CLI also runs project Claude hooks. Its payloads carry a timestamp.
        self.assertEqual(entries("claude", "prompt", web, "copilot", timestamp="2030-01-01T00:00:00Z"), [])
        for name in ("SANDBOX_MEMORY_DISABLED", "HINDSIGHT_DISABLE_HOOKS"):
            self.assertEqual(entries("codex", "prompt", web, "task", env={name: "1"}), [])
        self.script("sync-workspace-hooks.sh")
        project = {"CLAUDE_PROJECT_DIR": str(web)}
        self.assertEqual(entries("claude", "prompt", web, "c", env=project, scope=["user"]), [])
        self.assertEqual(entries("claude", "prompt", web, "c", env=project), ["claude-hook.js"])
        self.settings('agents = ["claude"]')
        self.assertEqual(entries("codex", "prompt", web, "task"), [])

    def test_hooks_are_silent_without_a_usable_client(self):
        web = self.workspace("web")
        self.reply.write_text(json.dumps({"hookSpecificOutput": {"additionalContext": "unexpected"}}))

        def silent():
            for agent in ("claude", "codex", "copilot"):
                for event in ("session-start", "prompt", "stop", "unknown"):
                    self.assertEqual(self.hook(agent, event, web, transformedPrompt="x"), "")
            self.assertEqual(self.client_calls(), [])

        silent()
        self.fake_runtime()
        self.settings()
        silent()
        self.assertFalse((self.state / ".sandbox-memory").exists())
        self.memory("configure")
        silent()
        self.memory("install")
        self.assertNotEqual(self.hook("claude", "prompt", web), "")
        self.client_calls()
        pin = self.root / "config/memory/runtime.json"
        pinned = pin.read_text()
        pin.write_text(pinned.replace("9.9.9", "9.9.8"))
        silent()
        pin.write_text(pinned)
        self.client_file.chmod(0o644)
        silent()
        self.client_file.chmod(0o600)
        # Without confirmed redaction, a session is not retained.
        self.server.status = 500
        self.hook("claude", "session-start", web)
        self.client_calls()
        self.assertEqual(self.hook("claude", "stop", web), "")
        self.assertEqual(self.client_calls(), [])
        self.server.status = 200
        self.settings(memory=False)
        silent()
        with socket.socket() as unused:
            unused.bind(("127.0.0.1", 0))
            self.settings(url=f"http://127.0.0.1:{unused.getsockname()[1]}")
            self.memory("configure")
            silent()
        self.assertEqual(self.script("hooks/adapter.sh", "claude", "memory-prompt", payload="{").stdout, "")

    def test_provider_memory_and_claude_hooks_follow_the_module(self):
        web = self.workspace("web")
        root_settings = self.root / ".claude/settings.json"
        original = root_settings.read_bytes()
        self.settings(memory=False)
        self.script("setup.sh")
        self.assertEqual(root_settings.read_bytes(), original)
        path = web / ".claude/settings.json"
        before = path.read_bytes()
        self.assertNotIn(b"utoMemory", before)
        self.assertNotIn(b"memory-", before)
        for previous in (None, True, False):
            with self.subTest(previous=previous):
                data = json.loads(before)
                if previous is not None:
                    data["autoMemoryEnabled"] = previous
                path.write_text(json.dumps(data, indent=2) + "\n")
                self.settings()
                self.script("setup.sh")
                self.script("setup.sh")
                for file in (path, root_settings):
                    settings = json.loads(file.read_text())
                    self.assertIs(settings["autoMemoryEnabled"], False)
                    for event, timeout in (("SessionStart", 15), ("UserPromptSubmit", 15), ("Stop", 60)):
                        hooks = [hook for group in settings["hooks"][event] for hook in group["hooks"]
                                 if "claude memory-" in hook["command"]]
                        self.assertEqual([hook["timeout"] for hook in hooks], [timeout])
                        self.assertNotIn(str(self.root), hooks[0]["command"])
                self.settings(memory=False)
                self.script("setup.sh")
                self.assertEqual(json.loads(path.read_text()), data)
                self.assertEqual(root_settings.read_bytes(), original)
        path.write_bytes(before)
        self.ready()
        self.script("setup.sh")
        self.reply.write_text(json.dumps({"hookSpecificOutput": {"additionalContext": "Recalled"}}))
        for file, cwd in ((path, web), (root_settings, self.root)):
            command = json.loads(file.read_text())["hooks"]["UserPromptSubmit"][-1]["hooks"][0]["command"]
            result = self.run_command(["bash", "-c", command], cwd=cwd, env={"CLAUDE_PROJECT_DIR": str(cwd)},
                                      payload=json.dumps({"cwd": str(cwd), "session_id": "s"}))
            self.assertIn("Recalled", result.stdout)

    def test_launchers_turn_off_provider_memory(self):
        for agent in ("claude", "codex"):
            self.fake_bin(agent, """
                #!/usr/bin/env python3
                import json, os, sys
                print(json.dumps([sys.argv[1:], os.getenv("CLAUDE_CODE_DISABLE_AUTO_MEMORY")]))
            """)

        def launch(agent, **kwargs):
            return json.loads(self.script("bin/sandbox-" + agent, "task", **kwargs).stdout)

        off = {"SANDBOX_MEMORY_DISABLED": "1"}
        self.settings(memory=False)
        self.assertEqual(launch("claude"), [["task"], None])
        self.assertEqual(launch("codex", env=off), [["task"], None])
        self.settings()
        self.assertEqual(launch("claude"), [["task"], "1"])
        self.assertEqual(launch("codex"), [["-c", "features.memories=false", "task"], None])
        self.assertEqual(launch("codex", env=off)[0], ["--no-daemon", "-c", "features.memories=false", "task"])
        self.assertEqual(launch("claude", cwd=self.scratch), [["task"], None])

    def test_user_hooks_and_missing_warnings(self):
        self.settings(memory=False, modules="dotfiles = true")
        self.script("setup.sh", "--link-dotfiles")
        files = [self.state / name for name in (".claude/settings.json", ".codex/hooks.json",
                                                ".copilot/hooks/sandbox.json")]
        for file in files:
            self.assertNotIn("memory-", file.read_text())
        self.settings(modules="dotfiles = true")
        warning = self.script("setup.sh").stderr
        self.assertIn("Codex CLI sandbox user hooks are missing "
                      "(SessionStart memory, UserPromptSubmit memory, Stop memory)", warning)
        self.assertIn("(sessionStart memory, userPromptTransformed memory, agentStop memory)", warning)
        self.assertNotIn("hooks are missing", self.script("setup.sh", "--link-dotfiles").stderr)
        for file in files:
            self.assertEqual(file.read_text().count(" memory-"), 3)
            # The module is inactive outside the sandbox, so user settings keep provider memory.
            self.assertNotIn("autoMemoryEnabled", file.read_text())

    def test_instructions_follow_the_modules(self):
        agents_md = self.root / "AGENTS.md"
        for memory, herdr in ((False, True), (True, False), (True, True), (False, False)):
            with self.subTest(memory=memory, herdr=herdr):
                self.settings(memory=memory, modules=f"herdr = {str(herdr).lower()}")
                self.script("render-agents.sh")
                text = agents_md.read_text()
                self.assertEqual("## Shared memory" in text, memory)
                self.assertEqual("SANDBOX_MEMORY_DISABLED=1" in text, memory and herdr)

    @unittest.skipUnless(os.environ.get("MEMORY_CLIENT_TARBALL") and shutil.which("node"),
                         "Set MEMORY_CLIENT_TARBALL to the pinned npm archive to test the real client")
    def test_real_client_against_the_stub(self):
        web = self.workspace("web")
        self.fake_bin("npm", f"""
            #!/bin/sh
            cp {os.environ["MEMORY_CLIENT_TARBALL"]} client.tgz
        """)
        self.settings()
        self.memory("install")
        self.memory("configure")
        claude = self.scratch / "claude.jsonl"
        claude.write_text("".join(json.dumps(line) + "\n" for line in (
            {"type": "user", "message": {"content": "Record the fixture outcome."}},
            {"type": "assistant", "message": {"content": [{"type": "text", "text": "Fixture verified."}]}})))
        codex = self.scratch / "codex.jsonl"
        codex.write_text("".join(json.dumps({"type": "response_item", "payload": {
            "type": "message", "role": role, "content": [{"type": kind, "text": text}]}}) + "\n"
            for role, kind, text in (("user", "input_text", "Record the fixture outcome."),
                                     ("assistant", "output_text", "Fixture verified."))))
        copilot = self.scratch / "copilot.jsonl"
        copilot.write_text("".join(json.dumps({"type": kind, "data": {"content": text}}) + "\n" for kind, text in (
            ("user.message", "Record the fixture outcome."), ("assistant.message", "Fixture verified."))))
        for agent, transcript in (("claude", claude), ("codex", codex), ("copilot", copilot)):
            for cwd, bank, retained in ((web, "ws-web", 1), (self.root, "sandbox-root", 0)):
                with self.subTest(agent=agent, bank=bank):
                    self.server.requests.clear()
                    session = f"{agent}-{bank}"
                    path = {"transcriptPath" if agent == "copilot" else "transcript_path": str(transcript)}
                    self.assertEqual(self.hook(agent, "session-start", cwd, session, **path), "")
                    output = self.hook(agent, "prompt", cwd, session, prompt="What was decided?",
                                       transformedPrompt="What was decided?", **path)
                    self.assertIn("Recalled fact. [REDACTED]", output)
                    self.assertNotIn("hindsight_ingest", output)
                    json.loads(output)
                    self.assertEqual(self.hook(agent, "stop", cwd, session, **path), "")
                    self.assertEqual({call["path"].split("/")[4] for call in self.server.requests
                                      if "/banks/" in call["path"]}, {bank})
                    self.assertTrue(all(call["authorized"] and not call["exposed"]
                                        for call in self.server.requests))
                    writes = [call["body"]["items"][0] for call in self.server.requests
                              if call["method"] == "POST" and call["path"].endswith("/memories")]
                    self.assertEqual(len(writes), retained)
                    if writes:
                        self.assertIn("Fixture verified.", writes[0]["content"])
                    recalls = [call["body"] for call in self.server.requests
                               if call["path"].endswith("/memories/recall")]
                    self.assertEqual([(body["budget"], body["max_tokens"]) for body in recalls], [("low", 1500)])
                    self.assertFalse([call for call in self.server.requests if "reflect" in call["path"]])


if __name__ == "__main__":
    unittest.main()

"""Install, configure and query the self-hosted Hindsight memory client."""
import argparse
import base64
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import socket
import stat
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
from urllib.parse import quote, urlsplit
import urllib.request

from config import AGENTS, SandboxError, cli, load_config, memory_agents, sandbox_root, state_home
from workspaces import manifests, sandbox_lock, write_json

DISABLE_VARS = ("SANDBOX_MEMORY_DISABLED", "HINDSIGHT_DISABLE_HOOKS")
# Hindsight Cloud answers on both vendor domains.
CLOUD_DOMAINS = ("hindsight.ai", "vectorize.io")
BUDGETS = ("low", "mid", "high")
MAX_RECALL_TOKENS = 4000
MAX_NOTE_BYTES = 64 * 1024
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
ENV_REFERENCE = re.compile(r"env:([A-Za-z_][A-Za-z0-9_]*)\Z")
SLUG = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")
# The client process gets this allowlist and no other inherited variables.
CHILD_ENV = ("PATH", "LANG", "LC_ALL", "NODE_EXTRA_CA_CERTS")


class Unreachable(SandboxError):
    """The server did not answer, so a later retry can succeed."""


def session_disabled():
    return any(os.environ.get(name) for name in DISABLE_VARS)


# Settings and the secret reference

def is_cloud(url):
    host = (urlsplit(url).hostname or "").rstrip(".").lower()
    return any(host == domain or host.endswith("." + domain) for domain in CLOUD_DOMAINS)


def server_url(memory):
    # Errors leave out the value because a URL can carry credentials.
    url = memory["server_url"].rstrip("/")
    if not url:
        raise SandboxError("Set memory.server_url in sandbox.local.toml to your Hindsight server")
    try:
        parts = urlsplit(url)
        valid = (parts.scheme in {"http", "https"} and parts.hostname and parts.port != 0
                 and not (parts.username or parts.password or parts.query or parts.fragment)
                 and not re.search(r"\s", url))
    except ValueError:
        valid = False
    if not valid:
        raise SandboxError("memory.server_url must be an http(s) URL without credentials or a query")
    if is_cloud(url):
        if not memory["allow_cloud"]:
            raise SandboxError("memory.server_url names Hindsight Cloud. Use a self-hosted server, or "
                               "opt in with memory.allow_cloud = true in sandbox.local.toml")
        if parts.scheme != "https":
            raise SandboxError("Hindsight Cloud requires an https memory.server_url")
    return url


def check_settings(config):
    memory = config["memory"]
    if not config["modules"]["memory"]:
        raise SandboxError("Enable modules.memory to use the memory client")
    if set(memory["agents"]) - set(AGENTS):
        raise SandboxError("memory.agents contains an unsupported agent")
    if memory["bank_prefix"] and not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}", memory["bank_prefix"]):
        raise SandboxError("memory.bank_prefix must use lowercase letters, digits, dots, dashes or underscores")
    if memory["recall_budget"] not in BUDGETS:
        raise SandboxError("memory.recall_budget must be low, mid or high")
    if not 1 <= memory["recall_max_tokens"] <= MAX_RECALL_TOKENS:
        raise SandboxError(f"memory.recall_max_tokens must be between 1 and {MAX_RECALL_TOKENS}")
    return server_url(memory)


def read_private(path, label):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as error:
        raise SandboxError(f"Cannot read {label} ({error.strerror})") from None
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) & 0o077):
            raise SandboxError(f"{label} must be a user-owned regular file without group or other access")
        return stream.read()


def resolve_key(reference):
    """Read the API key. Errors never repeat the reference, which may be a pasted key."""
    if not reference:
        return ""
    variable = ENV_REFERENCE.match(reference)
    if variable:
        key = os.environ.get(variable[1], "")
    elif reference.startswith("file:/"):
        try:
            key = read_private(reference.removeprefix("file:"), "The memory.api_key file").decode()
        except UnicodeError:
            key = ""
    else:
        raise SandboxError("memory.api_key must be a reference: env:NAME or file:/absolute/path")
    key = key.strip()
    if not re.fullmatch(r"[!-~]+", key):
        raise SandboxError("The memory.api_key reference resolves to an empty or invalid key")
    return key


def child_environment(**extra):
    return {name: os.environ[name] for name in CHILD_ENV if name in os.environ} | extra


# State directory and pinned runtime

def private_dir(path):
    path.mkdir(mode=0o700, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid():
        raise SandboxError(f"Expected a user-owned directory: {path}")
    if stat.S_IMODE(info.st_mode) != 0o700:
        path.chmod(0o700)
    return path


def memory_home(config):
    return state_home(config) / ".sandbox-memory"


def root_state(root, config):
    """Separate checkouts that share a state home keep separate client state."""
    return memory_home(config) / "roots" / hashlib.sha256(str(root).encode()).hexdigest()[:16]


def create_state(root, config):
    if not state_home(config).is_dir():
        raise SandboxError("Create the configured state_home first")
    home = private_dir(memory_home(config))
    private_dir(home / "roots")
    state = private_dir(root_state(root, config))
    for name in ("home", "tmp", "logs", "sessions"):
        private_dir(state / name)
    return state


def runtime_pin(root):
    return json.loads((root / "config/memory/runtime.json").read_text())


def runtime_dir(root, config):
    pin = runtime_pin(root)
    path = memory_home(config) / "runtime" / f"{pin['package'].rsplit('/', 1)[-1]}-{pin['version']}"
    marker = path / ".integrity"
    installed = marker.is_file() and marker.read_text().strip() == pin["integrity"]
    return path, installed


def unpack(tarball, pin, destination, work):
    digest = "sha512-" + base64.b64encode(hashlib.sha512(tarball.read_bytes()).digest()).decode()
    if digest != pin["integrity"]:
        raise SandboxError("The downloaded memory client does not match the pinned integrity")
    if not hasattr(tarfile, "data_filter"):
        raise SandboxError("Safe extraction needs Python 3.11.4 or newer")
    staging = work / "unpacked"
    with tarfile.open(tarball, "r:gz") as archive:
        if any(not (member.isfile() or member.isdir()) for member in archive):
            raise SandboxError("The memory client archive contains links or special files")
        archive.extractall(staging, filter="data")
    package = staging / "package"
    manifest = json.loads((package / "package.json").read_text())
    if (manifest.get("name"), manifest.get("version")) != (pin["package"], pin["version"]):
        raise SandboxError("The memory client archive has an unexpected name or version")
    (package / ".integrity").write_text(pin["integrity"] + "\n")
    if destination.exists():
        shutil.rmtree(destination)
    package.rename(destination)


def install(root, config):
    pin = runtime_pin(root)
    for command in ("node", "npm"):
        if shutil.which(command) is None:
            raise SandboxError(f"Install {command} before the memory client")
    create_state(root, config)
    destination, installed = runtime_dir(root, config)
    if installed:
        print(f"Memory client {pin['version']} is already installed")
        return
    private_dir(destination.parent)
    with tempfile.TemporaryDirectory(prefix=".download-", dir=destination.parent) as directory:
        work = Path(directory)
        # npm pack only downloads the archive. A scratch cwd and HOME keep project
        # and user npm settings out of it.
        env = child_environment(HOME=directory, TMPDIR=directory)
        for name, value in os.environ.items():
            if name.lower() in {"npm_config_registry", "https_proxy", "http_proxy", "no_proxy"}:
                env[name] = value
        try:
            failed = subprocess.run(
                ["npm", "pack", "--ignore-scripts", "--silent", f"{pin['package']}@{pin['version']}"],
                cwd=work, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=300,
            ).returncode
        except subprocess.TimeoutExpired:
            failed = True
        archives = list(work.glob("*.tgz"))
        if failed or len(archives) != 1:
            raise SandboxError("npm pack could not download the pinned memory client")
        unpack(archives[0], pin, destination, work)
    print(f"Installed memory client {pin['version']} in {destination}")


# Client configuration and bank map

def bank_map(root, prefix):
    """Map directories to banks. The longest matching directory wins."""
    root_bank = prefix + "sandbox-root"
    # Workspace banks start with ws-, so these names cannot collide with one.
    catch_all = {str(root / name): f"{prefix}disabled-{name}" for name in ("workspaces", "repos")}
    paths = {str(root): root_bank, **catch_all}
    for data in manifests(root):
        if not data["name"].startswith("temp-"):
            paths[str(root / "workspaces" / data["name"])] = f"{prefix}ws-{data['name']}"
    banks = {root_bank: {"retainSessions": False}}
    banks.update({bank: {"disabled": True} for bank in catch_all.values()})
    return paths, banks


def render_client(root, config, key):
    memory = config["memory"]
    url = check_settings(config)
    client = json.loads((root / "config/memory/client.base.json").read_text())
    paths, banks = bank_map(root, memory["bank_prefix"])
    client.update(
        serverMode="cloud" if is_cloud(url) else "self-hosted", apiUrl=url, apiToken=key,
        recallOptions={"budget": memory["recall_budget"], "max_tokens": memory["recall_max_tokens"]},
        mapPathToBank=paths, banks=banks,
    )
    return client


def client_path(root, config):
    return root_state(root, config) / "client.json"


def load_client(root, config):
    """Load the rendered config only while it still agrees with the TOML policy."""
    url = check_settings(config)
    path = client_path(root, config)
    if not path.exists():
        raise SandboxError("The memory client is not configured. Run scripts/memory.sh configure")
    client = json.loads(read_private(path, "The memory client config"))
    if client["apiUrl"] != url or client["mapPathToBank"].get(str(root)) is None:
        raise SandboxError("The memory server changed. Run scripts/memory.sh configure")
    return client


def save_client(root, config, client):
    create_state(root, config)
    write_json(client_path(root, config), client, 0o600)


def configure(root, config):
    url = check_settings(config)
    key = resolve_key(config["memory"]["api_key"])
    if is_cloud(url) and not key:
        raise SandboxError("Hindsight Cloud requires memory.api_key")
    client = render_client(root, config, key)
    save_client(root, config, client)
    if url.startswith("http:") and urlsplit(url).hostname not in {"localhost", "127.0.0.1", "::1"}:
        print("Warning: memory.server_url uses plain http. Memories and the key cross the network "
              "unencrypted.", file=sys.stderr)
    print(f"Configured {len(enabled_banks(client))} memory banks")


def refresh_map(root, config):
    """Rebuild banks and limits from TOML and manifests, keeping the stored key."""
    client = load_client(root, config)
    rendered = render_client(root, config, client["apiToken"])
    if rendered != client:
        save_client(root, config, rendered)
    return rendered


def enabled_banks(client):
    return sorted({bank for bank in client["mapPathToBank"].values()
                   if not client["banks"].get(bank, {}).get("disabled")})


def bank_for(client, directory):
    """Return the enabled bank for a resolved directory, or None."""
    matches = [(len(prefix), bank) for prefix, bank in client["mapPathToBank"].items()
               if directory.is_relative_to(prefix)]
    bank = max(matches)[1] if matches else None
    return bank if bank in enabled_banks(client) else None


# Server requests

class NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would forward the bearer key to another address."""

    def redirect_request(self, *_args):
        return None


def request(client, method, path, body=None, timeout=10):
    headers = {"Content-Type": "application/json"}
    if client["apiToken"]:
        headers["Authorization"] = "Bearer " + client["apiToken"]
    data = json.dumps(body).encode() if body is not None else None
    call = urllib.request.Request(client["apiUrl"] + path, data=data, headers=headers, method=method)
    # Connect directly, like the hook client, so an inherited proxy never sees the key.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect)
    try:
        with opener.open(call, timeout=timeout) as response:
            raw = response.read(MAX_RESPONSE_BYTES).decode()
    except urllib.error.HTTPError as error:
        # Response bodies can repeat request data.
        raise SandboxError(f"The memory server answered HTTP {error.code}") from None
    except (OSError, ValueError, http.client.HTTPException):
        raise Unreachable("The memory server is unreachable") from None
    try:
        return json.loads(redact(client, raw) or "{}")
    except ValueError:
        raise SandboxError("The memory server returned invalid JSON") from None


def redact(client, text):
    return text.replace(client["apiToken"], "[REDACTED]") if client["apiToken"] else text


def bank_path(bank, suffix):
    return f"/v1/default/banks/{quote(bank, safe='')}{suffix}"


def reachable(client):
    parts = urlsplit(client["apiUrl"])
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
        socket.create_connection((parts.hostname, port), timeout=1.5).close()
        return True
    except OSError:
        return False


def apply_policy(root, config, client, banks, *, force=False, timeout=10):
    """Turn on redaction before a bank receives content, and remember where it is on."""
    marker = root_state(root, config) / "policy.json"
    policy = client["defaultBankConfig"]
    current = {"server": client["apiUrl"], "policy": policy, "banks": []}
    try:
        saved = json.loads(marker.read_text())
        if {**saved, "banks": []} == current:
            current = saved
    except (OSError, ValueError, TypeError):
        pass
    for bank in banks:
        if force or bank not in current["banks"]:
            request(client, "PATCH", bank_path(bank, "/config"), {"updates": policy}, timeout)
            current["banks"] = sorted({*current["banks"], bank})
            write_json(marker, current, 0o600)


def follow_lifecycle(root, config):
    """Keep banks in step after workspace changes without ever failing the caller."""
    if not config["modules"]["memory"]:
        return
    try:
        if not client_path(root, config).exists():
            return
        client = refresh_map(root, config)
        apply_policy(root, config, client, enabled_banks(client), timeout=3)
    except Unreachable:
        print("Memory: the server is unreachable. Run scripts/memory.sh banks when it answers.",
              file=sys.stderr)
    except Exception as error:
        detail = str(error) if isinstance(error, SandboxError) else type(error).__name__
        print(f"Memory: banks were not refreshed ({detail}). Run scripts/memory.sh refresh.",
              file=sys.stderr)


def warn_not_ready(root, config):
    if not config["modules"]["memory"]:
        return
    try:
        load_client(root, config)
        detail = "" if runtime_dir(root, config)[1] else "Run scripts/memory.sh install"
    except (OSError, ValueError, KeyError, SandboxError) as error:
        detail = str(error) if isinstance(error, SandboxError) else "The client config is invalid"
    if detail:
        print(f"Warning: memory hooks stay inactive. {detail}. See modules/memory/MODULE.md.", file=sys.stderr)


# Commands

def status(root, config):
    pin = runtime_pin(root)
    path, installed = runtime_dir(root, config)
    print(f"client: {pin['version']} {'installed in ' + str(path) if installed else 'not installed'}")
    print(f"node: {shutil.which('node') or 'not found on PATH'}")
    print(f"agents: {', '.join(memory_agents(config)) or 'none'}")
    print(f"session: {'disabled by environment' if session_disabled() else 'enabled'}")
    print(f"state: {root_state(root, config)}")
    try:
        client = load_client(root, config)
    except SandboxError as error:
        print(f"config: unusable, hooks stay inactive. {error}")
        return
    print(f"server: {client['apiUrl']} ({client['serverMode']}, "
          f"{'reachable' if reachable(client) else 'unreachable'})")
    print(f"api key: {'stored' if client['apiToken'] else 'none'}")
    if render_client(root, config, client["apiToken"]) != client:
        print("config: out of date, run scripts/memory.sh refresh")
    enabled = enabled_banks(client)
    print("banks:")
    for prefix, bank in sorted(client["mapPathToBank"].items()):
        automatic = client["banks"].get(bank, {}).get("retainSessions", True)
        mode = "disabled" if bank not in enabled else (
            "recall, automatic retain" if automatic else "recall, explicit retain")
        print(f"  {bank}: {mode} ({Path(prefix).relative_to(root)})")


def current_bank(client, cwd):
    bank = bank_for(client, cwd)
    if bank is None:
        raise SandboxError("This directory has no enabled memory bank")
    return bank


def recall(root, config, cwd, args):
    client = load_client(root, config)
    banks = list(dict.fromkeys(args.bank or [current_bank(client, cwd)]))
    if set(banks) - set(enabled_banks(client)):
        raise SandboxError("Unknown or disabled memory bank. See scripts/memory.sh status")
    if not args.query.strip():
        raise SandboxError("Pass a recall query")
    tokens = args.max_tokens or client["recallOptions"]["max_tokens"]
    if not 1 <= tokens <= MAX_RECALL_TOKENS:
        raise SandboxError(f"--max-tokens must be between 1 and {MAX_RECALL_TOKENS}")
    body = {"query": args.query, "budget": args.budget or client["recallOptions"]["budget"],
            "max_tokens": tokens}
    report = {}
    for bank in banks:
        reply = request(client, "POST", bank_path(bank, "/memories/recall"), body, timeout=30)
        results = reply.get("results") if isinstance(reply, dict) else None
        # Bound the output here too. About four characters make one token.
        remaining = tokens * 4
        report[bank] = []
        for item in results if isinstance(results, list) else []:
            text = " ".join(str(item.get("text") or "").split()) if isinstance(item, dict) else ""
            if text and remaining > 0:
                report[bank].append(text[:remaining])
                remaining -= len(text)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return
    for bank, texts in report.items():
        print(f"{bank}:")
        print("\n".join(f"- {text}" for text in texts) or "  no memories found")


def retain(root, config, cwd, args):
    client = load_client(root, config)
    bank = current_bank(client, cwd)
    if not SLUG.match(args.id):
        raise SandboxError("--id must be a slug of letters, digits, dots, dashes or underscores")
    if args.file:
        with open(args.file, "rb") as stream:
            raw = stream.read(MAX_NOTE_BYTES + 1)
    else:
        raw = sys.stdin.buffer.read(MAX_NOTE_BYTES + 1)
    if len(raw) > MAX_NOTE_BYTES:
        raise SandboxError(f"A note can hold up to {MAX_NOTE_BYTES} bytes")
    content = raw.decode()
    if not content.strip():
        raise SandboxError("The note is empty")
    tags = [tag.strip() for tag in args.tags.split(",") if tag.strip()]
    item = {"content": content, "document_id": "note:" + args.id, "update_mode": "replace",
            "tags": list(dict.fromkeys(["origin:explicit", *tags])),
            "strategy": "document", "observation_scopes": "shared"}
    if args.title:
        item.update(context=args.title, metadata={"title": args.title})
    if redact(client, json.dumps(item)) != json.dumps(item):
        raise SandboxError("The note contains the memory API key")
    apply_policy(root, config, client, [bank])
    request(client, "POST", bank_path(bank, "/memories"), {"items": [item], "async": True}, timeout=30)
    print(f"Queued note:{args.id} in {bank}")


def parse():
    parser = argparse.ArgumentParser(prog="memory.sh", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (
        ("install", "download and verify the pinned client"),
        ("configure", "read the key reference and write the owner-only client config"),
        ("banks", "turn on redaction for every enabled bank"),
        ("refresh", "rebuild the bank map and limits, keeping the stored key"),
        ("status", "show the client, server and banks without the key"),
    ):
        commands.add_parser(name, help=text)
    child = commands.add_parser("recall", help="read memories, by default from this directory's bank")
    child.add_argument("--bank", action="append")
    child.add_argument("--budget", choices=BUDGETS)
    child.add_argument("--max-tokens", type=int)
    child.add_argument("--json", action="store_true")
    child.add_argument("query")
    child = commands.add_parser("retain", help="write a note to this directory's bank")
    child.add_argument("--id", required=True, help="slug; reusing it replaces the note")
    child.add_argument("--title")
    child.add_argument("--tags", default="")
    source = child.add_mutually_exclusive_group(required=True)
    source.add_argument("--file")
    source.add_argument("stdin", nargs="?", choices=("-",))
    return parser.parse_args()


def main():
    args = parse()
    cwd = Path.cwd().resolve()
    root = sandbox_root(cwd)
    config = load_config(root)
    if not config["modules"]["memory"]:
        raise SandboxError("Enable modules.memory to use the memory client")
    if args.command in {"recall", "retain"}:
        if session_disabled():
            raise SandboxError("Memory is disabled for this session")
        {"recall": recall, "retain": retain}[args.command](root, config, cwd, args)
    elif args.command == "status":
        status(root, config)
    elif args.command == "banks":
        client = load_client(root, config)
        banks = enabled_banks(client)
        apply_policy(root, config, client, banks, force=True)
        print(f"Redaction is on for {len(banks)} memory banks")
    else:
        with sandbox_lock(root):
            {"install": install, "configure": configure, "refresh": refresh_map}[args.command](root, config)
        if args.command == "refresh":
            client = load_client(root, config)
            apply_policy(root, config, client, enabled_banks(client))
            print(f"Refreshed {len(enabled_banks(client))} memory banks")


if __name__ == "__main__":
    cli(main)

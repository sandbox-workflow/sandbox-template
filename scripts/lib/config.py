"""Root discovery and the sandbox TOML schema."""
import os
from pathlib import Path
import re
import shlex
import stat
import sys
import tomllib
from urllib.parse import urlsplit

SCRIPT_ROOT = Path(__file__).resolve().parents[2]
SLUG = re.compile(r"[a-z][a-z0-9]*(?:[-_][a-z0-9]+)*\Z")
ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
NOTIFY_REMOTE = ("discord", "slack", "webhook", "ntfy")
AGENTS = ("claude", "codex", "copilot")
MODULES = {
    "core": True, "workspaces": True, "guardrails": True, "environment": True,
    "dotfiles": False, "agents_md": True, "skills": True, "shortcuts": True,
    "herdr": False, "delegation": False, "memory": False, "notify": False,
    "mcp": False, "forge": False, "sandbox_command": False,
}
DEFAULTS = {
    "locale": dict.fromkeys(
        ("conversation", "agent_files", "commit", "change_request_title",
         "change_request_body", "notifications"), "en"
    ),
    "agents": {
        "enabled": list(AGENTS),
        **{
            agent: {"launch_mode": "normal", "models_requiring_authorization": [],
                    "forbidden_efforts": ["ultra"] if agent == "codex" else []}
            for agent in AGENTS
        },
    },
    "workspaces": {"port_base": 20000, "port_block_size": 100, "db_suffix_prefix": "_ws",
                   "maintenance_workspace": "sandbox-maintenance"},
    "cache": {"ecosystems": []},
    "guard": {
        "git_clean_ignored": True, "protected_recursive_rm": True, "git_restore": True,
        "forced_worktree_remove": True, "checked_out_branch": True,
        "terraform_destroy": False, "kubectl_namespace_delete": False,
        "docker_system_prune_all": False,
    },
    "git": {"default_branch": "main", "merge_policy": "change-request",
            "allow_author_merge": False, "delete_merged_branch": True},
    "notify": {"backends": [], "destinations": dict.fromkeys(NOTIFY_REMOTE, "")},
    "mcp": {"servers": {}},
    "forge": {"type": "none", "host": "", "identity": {"name": "", "email": ""}},
    "herdr": {"session": "", "export_session": False, "ask_before_launch": True,
              "recommended_sessions": 2, "max_sessions": 4},
    "delegation": {"claude_snapshot_max_age_seconds": 900, "copilot_sdk": False},
    "memory": {"server_url": "", "api_key": "", "allow_cloud": False, "agents": list(AGENTS),
               "bank_prefix": "", "recall_budget": "low", "recall_max_tokens": 1500},
    "modules": MODULES,
    "machine": {"environment_name": "", "state_home": ""},
}
CACHE_VARS = {
    "pip": {"PIP_CACHE_DIR": "pip"},
    "npm": {"npm_config_cache": "npm"},
    "go": {"GOMODCACHE": "go/modules", "GOCACHE": "go/build"},
    "nuget": {"NUGET_PACKAGES": "nuget/packages", "NUGET_HTTP_CACHE_PATH": "nuget/http"},
    "uv": {"UV_CACHE_DIR": "uv"},
}


LOCAL_ONLY = {"machine", "secrets", "herdr.session", "memory.server_url", "memory.api_key",
              "memory.allow_cloud", "notify.destinations"}


class SandboxError(Exception):
    """An actionable configuration or lifecycle error."""


def root_candidate(path):
    return (path / "config/sandbox.toml").is_file() and (path / "scripts/lib/config.py").is_file()


def sandbox_root(start=None):
    explicit = os.environ.get("SANDBOX_ROOT")
    if explicit:
        path = Path(explicit).resolve()
        if not root_candidate(path):
            raise SandboxError("SANDBOX_ROOT does not point to a sandbox checkout")
        return path
    start = Path(start or Path.cwd()).resolve()
    nearest = None
    for path in (start, *start.parents):
        if root_candidate(path):
            if (path / ".sandbox-runtime/root.json").is_file():
                return path
            if nearest is None:
                nearest = path
    if nearest is not None:
        return nearest
    if root_candidate(SCRIPT_ROOT):
        return SCRIPT_ROOT
    raise SandboxError("Cannot discover the sandbox root. Set SANDBOX_ROOT to its checkout.")


def apply_layer(current, data, *, local, prefix=""):
    merged = current.copy()
    for key, value in data.items():
        name = prefix + key
        if not local and name in LOCAL_ONLY:
            raise SandboxError(f"{name} belongs in sandbox.local.toml only")
        if name == "mcp.servers":
            if local:
                raise SandboxError("mcp.servers belongs in config/sandbox.toml only")
            merged[key] = validate_mcp(value)
            continue
        if local and name == "secrets":
            if not isinstance(value, dict):
                raise SandboxError("secrets must be a TOML table")
            merged[key] = value
            continue
        if key not in current:
            if prefix in {"modules.", "notify.", "notify.destinations.", "mcp.", "forge.", "forge.identity."}:
                raise SandboxError(f"Unsupported key in {prefix.rstrip('.')}")
            print(f"Warning: unknown sandbox configuration key {name}", file=sys.stderr)
            continue
        expected = current[key]
        if type(value) is not type(expected):
            raise SandboxError(f"{name} has an invalid type (expected {type(expected).__name__})")
        if isinstance(value, dict):
            value = apply_layer(expected, value, local=local, prefix=name + ".")
        elif isinstance(value, list) and any(not isinstance(item, str) for item in value):
            raise SandboxError(f"{name} must be a list of strings")
        elif isinstance(value, str) and any(char in value for char in "\0\r\n"):
            raise SandboxError(f"{name} must be a single line of text")
        merged[key] = value
    return merged


def read_local(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return {}
    with os.fdopen(fd, "rb") as stream:
        mode = os.fstat(stream.fileno())
        if (not stat.S_ISREG(mode.st_mode) or stat.S_IMODE(mode.st_mode) != 0o600
                or mode.st_uid != os.geteuid()):
            raise SandboxError("sandbox.local.toml must be a user-owned regular file with mode 0600")
        try:
            return tomllib.load(stream)
        except tomllib.TOMLDecodeError:
            raise SandboxError("sandbox.local.toml contains invalid TOML") from None


def load_config(root):
    with (root / "config/sandbox.toml").open("rb") as stream:
        shared = apply_layer(DEFAULTS, tomllib.load(stream), local=False)
    config = apply_layer(shared, read_local(root / "sandbox.local.toml"), local=True)
    agents = config["agents"]
    if set(agents["enabled"]) - set(AGENTS):
        raise SandboxError("agents.enabled contains an unsupported agent")
    for agent in AGENTS:
        if agents[agent]["launch_mode"] not in {"normal", "bypass"}:
            raise SandboxError(f"agents.{agent}.launch_mode must be normal or bypass")
    herdr = config["herdr"]
    if herdr["session"] and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", herdr["session"]):
        raise SandboxError("herdr.session must use letters, digits, dashes, underscores or dots")
    if not 1 <= herdr["recommended_sessions"] <= herdr["max_sessions"]:
        raise SandboxError("herdr session limits must satisfy 1 <= recommended_sessions <= max_sessions")
    if config["delegation"]["claude_snapshot_max_age_seconds"] < 1:
        raise SandboxError("delegation.claude_snapshot_max_age_seconds must be positive")
    if set(config["cache"]["ecosystems"]) - set(CACHE_VARS):
        raise SandboxError("cache.ecosystems contains an unsupported ecosystem")
    machine = config["machine"]
    if machine["environment_name"] and not SLUG.fullmatch(machine["environment_name"]):
        raise SandboxError("machine.environment_name must be a lowercase slug")
    if machine["state_home"] and not Path(machine["state_home"]).expanduser().is_absolute():
        raise SandboxError("machine.state_home must be absolute or start with ~/")
    ws = config["workspaces"]
    if not (1 <= ws["port_base"] <= 65535 and 1 <= ws["port_block_size"] <= 65535
            and ws["port_base"] + ws["port_block_size"] <= 65536):
        raise SandboxError("Invalid workspace port allocation settings")
    if not SLUG.fullmatch(ws["maintenance_workspace"]):
        raise SandboxError("workspaces.maintenance_workspace must be a lowercase slug")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", ws["db_suffix_prefix"]):
        raise SandboxError("workspaces.db_suffix_prefix must be a database identifier prefix")
    backends = config["notify"]["backends"]
    if (set(backends) - {*NOTIFY_REMOTE, "desktop", "none"}
            or len(set(backends)) != len(backends) or ("none" in backends and len(backends) > 1)):
        raise SandboxError("notify.backends must select distinct backends or none alone")
    forge = config["forge"]
    if forge["type"] not in {"github", "gitlab", "gitea", "none"}:
        raise SandboxError("forge.type must be github, gitlab, gitea or none")
    if forge["type"] != "none" and not re.fullmatch(
            r"[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?(?::[1-9][0-9]{0,4})?", forge["host"]):
        raise SandboxError("forge.host must be a hostname with an optional port")
    identity = forge["identity"]
    if (bool(identity["name"]) != bool(identity["email"]) or
            any(char in identity["name"] for char in "<>") or
            (identity["email"] and not re.fullmatch(r"[^\s<>@]+@[^\s<>@]+", identity["email"]))):
        raise SandboxError("Set forge.identity.name and forge.identity.email together with a valid email")
    return config


def validate_mcp(servers):
    if not isinstance(servers, dict):
        raise SandboxError("mcp.servers must be a table of server definitions")
    for name, server in servers.items():
        if not SLUG.fullmatch(name) or not isinstance(server, dict):
            raise SandboxError("MCP servers must be tables with lowercase slug names")
        if server.keys() & {"agents", "tools", "enabled_tools", "disabled_tools"}:
            raise SandboxError(f"MCP server {name}: shared servers must have the same selection "
                               "and tools for Claude Code and Copilot CLI")
        transport = server.get("type", "http")
        allowed = {"type", "url", "headers"} if transport == "http" else {"type", "command", "args", "env_vars"}
        if transport not in ("http", "stdio") or server.keys() - allowed:
            raise SandboxError(f"MCP server {name}: use HTTP OAuth, env-only HTTP headers, or stdio with env_vars")
        if transport == "http":
            if not valid_mcp_url(server.get("url")):
                raise SandboxError(f"MCP server {name}: use an HTTPS endpoint without credentials, query or fragment")
            headers = server.get("headers", {})
            if not isinstance(headers, dict) or any(
                not re.fullmatch(r"[A-Za-z0-9-]+", key) or not isinstance(value, str)
                or not value.startswith("env:") or not ENV_NAME.fullmatch(value[4:])
                for key, value in headers.items()
            ) or len({key.lower() for key in headers}) != len(headers):
                raise SandboxError(f"MCP server {name}: headers must map distinct names to env:NAME references")
        else:
            command, args, variables = server.get("command"), server.get("args", []), server.get("env_vars", [])
            if (not plain_mcp_text(command) or not command or not isinstance(args, list)
                    or not all(plain_mcp_text(arg) for arg in args)
                    or not isinstance(variables, list)
                    or not all(isinstance(var, str) and ENV_NAME.fullmatch(var) for var in variables)):
                raise SandboxError(f"MCP server {name}: use a command, public args and named env_vars")
    return servers


def plain_mcp_text(value):
    return isinstance(value, str) and not re.search(r"[\x00-\x1f\x7f$]", value)


def valid_mcp_url(value):
    if not plain_mcp_text(value) or re.search(r"[\s?#\\]", value):
        return False
    try:
        url = urlsplit(value)
        return (url.scheme == "https" or
                (url.scheme == "http" and url.hostname in {"localhost", "127.0.0.1", "::1"})) and (
            bool(url.hostname) and url.port != 0 and url.username is None and url.password is None)
    except ValueError:
        return False


def notify_backends(config):
    if not config["modules"]["notify"]:
        return []
    return [backend for backend in config["notify"]["backends"] if backend != "none"]


def state_home(config):
    setting = config["machine"]["state_home"]
    return Path(setting).expanduser().resolve() if setting else Path.home().resolve()


def memory_agents(config):
    if not config["modules"]["memory"]:
        return []
    return [agent for agent in config["agents"]["enabled"] if agent in config["memory"]["agents"]]


def environment(root, config):
    values = {
        "SANDBOX_ROOT": str(root),
        "SANDBOX_STATE_HOME": str(state_home(config)),
        "SANDBOX_ENVIRONMENT_NAME": config["machine"]["environment_name"],
        "SANDBOX_CONVERSATION_LOCALE": config["locale"]["conversation"],
    }
    for ecosystem in config["cache"]["ecosystems"]:
        for variable, subdir in CACHE_VARS[ecosystem].items():
            values[variable] = str(root / "cache" / subdir)
    return values


HERDR_TERMINAL_VARS = ("HC_SOCKET", "HC_TERMINAL_SOCKET", "HC_TERMINAL_ID")


def herdr_environment(session):
    env = os.environ.copy()
    if session != (env.get("HC_SESSION") or "default"):
        for key in HERDR_TERMINAL_VARS:
            env.pop(key, None)
    env["HC_SESSION"] = session
    return env


def main():
    root = sandbox_root()
    config = load_config(root)
    command = sys.argv[1:] or ["exports"]
    if command == ["root"]:
        print(root)
    elif command == ["exports"]:
        for key, value in environment(root, config).items():
            print(f"export {key}={shlex.quote(value)}")
        herdr = config["herdr"]
        if config["modules"]["herdr"] and herdr["export_session"] and herdr["session"]:
            env = herdr_environment(herdr["session"])
            for key in HERDR_TERMINAL_VARS:
                if key in os.environ and key not in env:
                    print(f"unset {key}")
            print(f"export HC_SESSION={shlex.quote(env['HC_SESSION'])}")
    elif command == ["shortcuts"]:
        sys.exit(not config["modules"]["shortcuts"])
    else:
        raise SandboxError("Usage: sandbox-env.sh [exports|root|shortcuts]")


def cli(function):
    try:
        function()
    except (SandboxError, OSError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    cli(main)

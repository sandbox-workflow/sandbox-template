"""Render project MCP servers while preserving user-owned configuration."""
import argparse
import hashlib
import json
import re
import stat
import tomllib

from config import SandboxError, cli, load_config, sandbox_root
from workspaces import atomic_write, directory, manifests, read_json, sandbox_lock, write_json

CLAUDE = ".mcp.json"
COPILOT = ".github/mcp.json"
CODEX = ".codex/config.toml"
FENCE = re.compile(r"\n# BEGIN SANDBOX MCP ([0-9a-f]{64})\n(.*?)^# END SANDBOX MCP\n", re.M | re.S)
MARKER = re.compile(r"^# (?:BEGIN|END) SANDBOX MCP\b", re.M)


def digest(contents):
    return hashlib.sha256(contents.encode()).hexdigest()


def json_digest(data):
    return digest(json.dumps(data, sort_keys=True))


def project_file(project, relative):
    path = project / relative
    if path.parent.is_symlink() or path.is_symlink() or (path.exists() and not path.is_file()):
        raise SandboxError(f"Expected regular project configuration at {path}")
    return path


def server_configs(servers, *, copilot=False, codex=False):
    result = {}
    for name, entry in sorted(servers.items()):
        transport = entry.get("type", "http")
        server = {} if codex else {"type": transport}
        if transport == "http":
            server["url"] = entry["url"]
            headers = {header: ref[4:] for header, ref in entry.get("headers", {}).items()}
            if headers and codex:
                server["env_http_headers"] = headers
            elif headers:
                server["headers"] = {header: "${" + var + "}" for header, var in headers.items()}
        else:
            server.update(command=entry["command"], args=entry.get("args", []))
            variables = entry.get("env_vars", [])
            if variables and codex:
                server["env_vars"] = variables
            elif variables:
                server["env"] = {var: "${" + var + "}" for var in variables}
        if copilot:
            server["tools"] = ["*"]
        result[name] = server
    return result


def json_project(path, bare_allowed):
    if not path.exists():
        return {}, False, {}
    try:
        data = read_json(path)
    except ValueError:
        raise SandboxError(f"Expected strict JSON in {path}; existing configuration was preserved") from None
    bare = bare_allowed and "mcpServers" not in data and bool(data)
    servers = data if bare else data.get("mcpServers", {})
    if not isinstance(servers, dict):
        raise SandboxError(f"Expected an MCP server object in {path}")
    return data, bare, servers


def json_plan(path, record, wanted, *, bare_allowed):
    existing, bare, servers = json_project(path, bare_allowed)
    owned = read_json(record) if record.exists() or record.is_symlink() else {}
    previous = owned.get("entries", {})
    created = owned.get("created", not path.exists())
    remaining = servers.copy()
    for name, hashes in previous.items():
        if name in servers and json_digest(servers[name]) in hashes:
            del remaining[name]
    conflict = remaining.keys() & wanted.keys()
    if conflict:
        raise SandboxError(f"{path}: choose distinct MCP names or move these user entries to sandbox TOML: "
                           + ", ".join(sorted(conflict)))
    if len(remaining) != len(servers) or wanted:
        updated = remaining | wanted
        if bare:
            result = updated
        else:
            result = existing | {"mcpServers": updated}
            if not updated and not owned.get("had_table", False):
                result.pop("mcpServers")
    else:
        result = existing
    remove = created and not result
    hashes = {name: [json_digest(value)] for name, value in wanted.items()}
    had_table = owned.get("had_table", "mcpServers" in existing)
    ownership = {"created": created, "had_table": had_table, "entries": hashes}

    def apply():
        if wanted and owned != ownership:
            # Record both versions before updating the target. After interruption,
            # either on-disk version is still recognized as generated.
            staged = {name: sorted(set(previous.get(name, []) + hashes.get(name, [])))
                      for name in previous.keys() | hashes.keys()}
            directory(record.parent, create=True)
            write_json(record, ownership | {"entries": staged}, 0o600)
        if remove and path.exists():
            path.unlink()
        elif result != existing:
            directory(path.parent, create=True)
            write_json(path, result, stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o644)
        if wanted and owned != ownership:
            write_json(record, ownership, 0o600)
        elif not wanted and owned:
            record.unlink()

    return apply, remaining.keys()


def codex_toml(servers):
    lines = []
    for name, server in servers.items():
        lines.append(f"[mcp_servers.{name}]")
        for key, value in server.items():
            if isinstance(value, dict):
                value = "{ " + ", ".join(f"{json.dumps(k)} = {json.dumps(v)}" for k, v in value.items()) + " }"
            else:
                value = json.dumps(value, ensure_ascii=False)
            lines.append(f"{key} = {value}")
        lines.append("")
    return "\n".join(lines)


def toml_plan(path, servers):
    existing = path.read_bytes().decode() if path.exists() else ""
    blocks = list(FENCE.finditer(existing))
    if len(blocks) > 1 or len(MARKER.findall(existing)) != 2 * len(blocks):
        raise SandboxError(f"Invalid sandbox MCP markers in {path}")
    base = existing
    if blocks:
        block = blocks[0]
        if digest(block[2]) != block[1]:
            raise SandboxError(f"Preserve or remove the edited sandbox MCP block in {path} before syncing")
        base = existing[:block.start()] + existing[block.end():]
    result = base
    if servers:
        tables = codex_toml(servers)
        result += f"\n# BEGIN SANDBOX MCP {digest(tables)}\n{tables}# END SANDBOX MCP\n"

    def apply():
        if not result and blocks:
            path.unlink()
        elif result != existing:
            directory(path.parent, create=True)
            atomic_write(path, result, stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o644)

    try:
        if blocks:
            original = tomllib.loads(existing)
            previous = tomllib.loads(blocks[0][2])["mcp_servers"]
            current = original.get("mcp_servers", {})
            if any(current.get(name) != value for name, value in previous.items()):
                raise SandboxError(f"Move settings out of the generated MCP tables in {path} before syncing")
        tomllib.loads(result)
    except tomllib.TOMLDecodeError:
        raise SandboxError(f"{path}: invalid or conflicting MCP tables; existing configuration was preserved") from None
    return apply


def project_plans(root, project, config):
    servers = config["mcp"]["servers"] if config["modules"]["mcp"] else {}
    agents = config["agents"]["enabled"]
    claude = "claude" in agents
    copilot = "copilot" in agents
    # Copilot documents a tools list with a different schema than Claude's.
    render_claude = server_configs(servers) if claude else {}
    render_copilot = server_configs(servers, copilot=True) if copilot else {}
    render_codex = server_configs(servers, codex=True) if "codex" in agents else {}
    scope = "root" if project == root else "workspace-" + project.name
    runtime = root / ".sandbox-runtime"
    ownership = runtime / "mcp" / scope
    if ownership.parent.is_symlink() or ownership.is_symlink():
        raise SandboxError("Expected real MCP ownership directories")
    plans = []
    for slot, relative, wanted, bare_allowed, other in (
            ("claude", CLAUDE, render_claude, not claude, render_copilot),
            ("copilot", COPILOT, render_copilot, True, render_claude if copilot else {})):
        record = ownership / (slot + ".json")
        if not wanted and not other and not (record.exists() or record.is_symlink()):
            continue
        path = project_file(project, relative)
        apply, unmanaged = json_plan(path, record, wanted, bare_allowed=bare_allowed)
        if unmanaged & other.keys():
            raise SandboxError(f"{path}: choose MCP names distinct from the existing project servers")
        plans.append(apply)
    path = project_file(project, CODEX) if render_codex else project / CODEX
    if render_codex or (path.is_file() and not path.is_symlink() and not path.parent.is_symlink()
                        and b"# BEGIN SANDBOX MCP" in path.read_bytes()):
        plans.append(toml_plan(path, render_codex))
    return plans


def sync_project_mcp(root, config, project=None):
    runtime = root / ".sandbox-runtime"
    directory(runtime)
    if config["modules"]["mcp"] and {"claude", "copilot"} <= set(config["agents"]["enabled"]):
        for name, server in config["mcp"]["servers"].items():
            if server.get("headers") or server.get("env_vars"):
                raise SandboxError(f"MCP server {name}: header and stdio secrets cannot be shared between "
                                   "Claude Code and Copilot CLI until expansion is verified. "
                                   "Use OAuth HTTP, secret-free stdio, or render for one of those CLIs.")
    projects = [project] if project is not None else [
        root, *(root / "workspaces" / data["name"] for data in manifests(root))]
    # Validate every target before changing any project file.
    plans = [plan for location in projects for plan in project_plans(root, location, config)]
    if (runtime / "mcp").exists() or (config["modules"]["mcp"] and config["mcp"]["servers"]):
        directory(runtime / "mcp", create=True)
    for apply in plans:
        apply()


def main():
    parser = argparse.ArgumentParser(description="Render MCP definitions in the sandbox and its workspaces.")
    parser.add_argument("action", choices=["sync"])
    parser.parse_args()
    root = sandbox_root()
    with sandbox_lock(root):
        sync_project_mcp(root, load_config(root))
    print("Project MCP configuration synchronized.")


if __name__ == "__main__":
    cli(main)

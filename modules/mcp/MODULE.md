# MCP configuration

Status: available

Confirm which servers the user wants, which agents should see them, and which
authentication the server offers. Prefer Streamable HTTP with browser OAuth.
Enable `modules.mcp` in `config/sandbox.toml` and define each server in
`[mcp.servers.<name>]`. The default set is empty.

```toml
[mcp.servers.docs]
type = "http"
url = "https://mcp.example.com/docs"
```

For an HTTP server that needs an environment-sourced header, add a `headers`
table mapping names to `env:NAME`, for example
`headers = { Authorization = "env:DOCS_AUTH_HEADER" }`. The variable holds the
complete header value, including `Bearer` when required. Launch each CLI from
an environment that provides it. The generated files contain the reference.
Keep endpoint paths public and free of credentials. URLs with credentials,
queries or fragments, literal headers, static OAuth client credentials, and
other transports such as SSE are rejected.

For stdio, first review the local code and get the user's agreement on the
exact version-pinned launcher and public arguments. The command runs with the
user's permissions. Use `type = "stdio"`, `command`, an optional `args` list and
optional `env_vars` with names to forward. Supply sensitive values through
those variables. Use a versioned executable path or reviewed package pin.
Do not pass credentials as arguments or put them in shared TOML.

## Rendering and discovery

Run `scripts/mcp.sh sync` or `scripts/setup.sh`. A new registered workspace
also gets its files at creation. Generated entries are local to the
checkout and tracked for cleanup in `.sandbox-runtime/mcp` or in a marked
Codex TOML block. Keep generated files and ownership records out of Git.
Sync preserves other project definitions and refuses to claim a conflicting
server name. Keep names distinct from existing user-level servers as well.
The generated JSON targets must be strict JSON if they already exist.

| CLI | Sandbox root launch | Registered `workspaces/<name>` launch |
| --- | --- | --- |
| Claude Code | Root `.mcp.json` | Workspace and ancestor `.mcp.json` files. Review project settings and approvals in the launch directory. |
| Codex CLI | Root `.codex/config.toml` | Workspace `.codex/config.toml` and ancestor project layers from the trusted Git root. |
| GitHub Copilot CLI | Root `.mcp.json` or `.github/mcp.json` | Workspace and ancestor MCP files up to the Git root after folder trust. |

Copilot prefers `.mcp.json` when both files define the same name. A Claude
project server is visible to Copilot in the checkout with all its tools,
even if only the Claude renderer is enabled. Shared server definitions
support a single configuration and tool set across both CLIs. The renderer
rejects per-server agent selection and tool filters.

When Claude and Copilot are both enabled, sync rejects HTTP header refs and
stdio `env_vars`. Copilot's runtime expansion of the Claude file's refs
could not be verified without signing in. Use OAuth HTTP or secret-free
stdio, or enable one of those two renderers for a checkout used only by
that CLI. For a Claude-only checkout with secret-backed servers, keep
Copilot out of that checkout until you remove the entries or verify its
handling. Before changing an existing checkout to combined use, remove the
secret-backed entries and sync.

Root and workspace discovery were checked with Claude Code 2.1.337,
Codex CLI 0.174.0, and Copilot CLI 1.0.121 in isolated homes. Copilot
1.0.121 read both project formats and defaulted Claude definitions to all
tools. A nested project checkout has its own Git root and can have
different discovery. Launch from the workspace directory for the workspace
settings.

## Approval and sign-in

- Claude Code prompts for project MCP approval in interactive sessions.
  Review the choices from the actual launch directory and approve only the
  agreed servers. Setup does not grant approvals. Review the set before using
  modes that cannot show the interactive prompt. Use `/mcp` to check status
  and authenticate. Use `claude mcp list` in the relevant directory if needed.
- Codex CLI requires trust for project configuration. Use `codex mcp list`
  in the trusted launch directory and `/mcp` for status. The user runs
  `codex mcp login <name>` for OAuth from that directory.
- Copilot CLI requires workspace trust. Check `/mcp` in the actual launch
  directory. For a server marked `needs-auth`, the user runs
  `/mcp auth <name>` and completes the browser flow.

Keep existing personal and managed settings in place. The user owns CLI
credential stores, browser approval and any token revocation. If the
provider needs a transport or credential shape the renderer cannot express,
stop and record the affected CLI during adoption.

[Claude Code MCP](https://code.claude.com/docs/en/mcp) ·
[Codex MCP](https://learn.chatgpt.com/docs/extend/mcp) ·
[Codex configuration layers](https://developers.openai.com/codex/config-basic) ·
[Copilot CLI project MCP](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-mcp-servers) ·
[Copilot CLI schemas](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference)

## Reverse

Remove the server from shared TOML or disable `modules.mcp`, then rerun sync
and restart the affected sessions. Sync removes only the generated entries.
Use the native CLI to review or reset approvals and revoke a sign-in if needed.

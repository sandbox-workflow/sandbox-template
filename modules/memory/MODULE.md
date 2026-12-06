# Shared memory

Status: available

## Purpose

Let Claude Code, Codex CLI and GitHub Copilot CLI share one memory on a
[Hindsight](https://github.com/hindsightai/hindsight) server you host. Each
persistent workspace has its own bank, and its sessions retain to it
automatically. The sandbox root recalls from its own bank and stores only
notes written on purpose. The template ships the client side. It does not
deploy, back up, or upgrade a server.

With the module off, or while the server is down, the agents work as before.

## Dependencies and license notes

- Core, and a reachable Hindsight server with its bank configuration API
  enabled. See the official
  [installation](https://hindsight.ai/oss/developer/installation) and
  [configuration](https://hindsight.ai/oss/developer/configuration) guides.
- Node.js and npm for the client. The module was tested with Node 24.
  Installing also needs Python 3.11.4 or newer for safe extraction.
- The environment module's hook files, through
  [dotfiles](../dotfiles/MODULE.md) or a manual install, for Codex CLI and
  Copilot CLI.

Hindsight is MIT. The client is the npm package
`@vectorize-io/hindsight-coding-agents`, pinned to 0.9.1 in
[runtime.json](../../config/memory/runtime.json). Its archive has no
`license` field and no LICENSE file. Its `repository` field points to
the MIT-licensed Hindsight repository, and its bundles include
BSD-3-Clause code from `smol-toml`. Review this before adoption if your
organization needs explicit package terms. The template downloads the
package on request and does not redistribute it.

## Questions

- Do you already run a Hindsight server? Which version, and can every machine
  that runs agents reach it? Does the connection need TLS?
- Is the server personal or shared? If several people or sandboxes share it,
  which `bank_prefix` should this one use?
- Which LLM provider does the server use to extract memories? It receives
  the retained conversations. For commercial use, an API-key provider under
  commercial terms is a better fit than a personal-plan login.
- What may be stored? Workspace sessions are retained in full conversation
  form, with tool calls reduced to one line each. Are there workspaces or
  clients whose conversations must stay out?
- How long should memories be kept, and who deletes them? The template sets
  no retention period.
- Which agents should use it? Do you want Hindsight Cloud? The default answer
  is no, and the client refuses it without an explicit opt-in.

**Bank names organize memory. They are not an authorization boundary.** One
API key usually reaches every bank on the server, so anyone with the key can
read all of them, whatever prefix they use. Use separate servers or keys when
people must not read each other's memories.

## Install

1. Set the machine's values in the ignored `sandbox.local.toml` (mode 0600).
   These three keys are refused in the shared file.

   ```toml
   [memory]
   server_url = "http://127.0.0.1:8888"
   api_key = "file:/absolute/path/to/key"
   ```

   `api_key` is a reference, never the key itself.

   | Form | Source |
   | --- | --- |
   | `env:NAME` | An environment variable, read only while `configure` runs |
   | `file:/absolute/path` | A regular file you own, without group or other access |
   | empty | A server without authentication |

2. Enable `modules.memory`, preferably in the shared `config/sandbox.toml`,
   because setup then updates tracked files. Adjust the shared policy there.

   | `[memory]` key | Default | Meaning |
   | --- | --- | --- |
   | `agents` | all three | Enabled agents that use memory |
   | `bank_prefix` | empty | Added to every bank name |
   | `recall_budget` | `low` | Server search effort: `low`, `mid` or `high` |
   | `recall_max_tokens` | 1500 | Recall limit, up to 4000 |

3. With the user's agreement to download the package, run:

   ```bash
   scripts/memory.sh install
   scripts/memory.sh configure
   scripts/memory.sh banks
   scripts/setup.sh
   ```

   `install` runs `npm pack` without scripts, compares the archive with the
   pinned registry hash, and unpacks it. A mismatch leaves nothing behind.
   The vendor's installer, daemon, auto-update and `npx` are never used.
   `configure` stores the key in an owner-only client config. `banks` turns on
   redaction. `setup.sh` registers the hooks and renders the instructions.

4. For Codex CLI and Copilot CLI, run `scripts/setup.sh --link-dotfiles`, or
   merge the memory entries from the hook templates by hand as described in
   the [environment module](../environment/MODULE.md). Review the new Codex
   hooks in `/hooks`. Setup warns about missing registrations.
5. Turn off the built-in memory of each CLI, described below.

Everything is stored under `<state_home>/.sandbox-memory/`, which only its
owner can open. Each checkout has its own client config, logs and scratch
files there.

### Hindsight Cloud

A `server_url` on the vendor's domains is refused unless
`allow_cloud = true` is set in `sandbox.local.toml`. This sends conversations
to a third party. Removing the opt-in deactivates an existing Cloud config.
The check reads the host name, so it cannot recognize a private proxy that
forwards to Cloud.

### Built-in provider memory

One source avoids conflicting recollections.

- **Claude Code**: setup writes `autoMemoryEnabled: false` to the project
  settings of the root and each workspace, and restores the earlier value
  when the module is disabled. `sandbox-claude` also sets
  `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1` inside the sandbox. User settings stay
  unchanged, so other projects keep auto memory.
- **Codex CLI**: [memories](https://developers.openai.com/codex/memories) are
  off by default. `sandbox-codex` passes `features.memories=false` inside the
  sandbox. For direct launches, keep `memories = false` under `[features]` in
  the Codex `config.toml`.
- **Copilot CLI**: no documented settings key exists. Run `/memory off` once
  per machine in an interactive session and check it with `/memory show`.
  Non-interactive runs leave memory off unless given `--enable-memory`. See
  [Copilot Memory](https://docs.github.com/en/copilot/concepts/agents/copilot-memory).

## How it behaves

The directory of each hook event selects the bank. The longest match wins.

| Directory | Bank | Use |
| --- | --- | --- |
| Sandbox root | `<prefix>sandbox-root` | Recall, explicit notes |
| `workspaces/<name>` | `<prefix>ws-<name>` | Recall, automatic retain, explicit notes |
| `workspaces/temp-*`, unregistered workspaces, `repos/` | none | Disabled |
| Outside the sandbox | none | Inactive |

Creating, removing or refreshing workspaces updates this map. A memory problem
prints a notice and never fails those commands. A session retains only to
the bank where it began. If it moves to another workspace, its transcript
stays out of that workspace's bank.

The first prompt of a session receives recalled memories. The hooks print
nothing when the config or client is missing, the server is unreachable, or
the TOML names a different server than the config. Turns that finish while the server is
down are sent with the session's next completed turn. If the session ends
first, they are not retained.

Set `SANDBOX_MEMORY_DISABLED=1` to turn memory off for one session. Codex may
run hooks in a shared background server with its own environment, so start
it with `--no-daemon` too. `sandbox-codex` adds that flag for you.

### Limits on cost and exposure

[client.base.json](../../config/memory/client.base.json) holds the fixed
client settings.

| Setting | Reason |
| --- | --- |
| `optInOnly`, `resolveWorktrees: false` | Only mapped directories are active. Git links never pull in an outside checkout |
| `autoInject: recall` | Recall searches without an LLM call |
| `injectTimeoutMs: 8000` | Ends before the 15-second prompt hook limit |
| `codebaseSurvey: false` | The survey would start an agent on the user's plan |
| `autoSeed`, `gitIngest`, `pages` off | No background import of Git history or generated pages |
| `autoUpdate: false` | The client stays at the reviewed version |
| `defaultBankConfig` | Memory Defense redacts recognized secrets before storage |
| `writeTools: false`, `pageRefreshEveryTurns: 1000` | No prompts about MCP tools this module does not install |
| `retainExtractionMode: concise`, `maxParallelRetains: 3` | Fewer extracted facts and less server load |
| `logLevel: warn` | Smaller logs |

Retention waits until the server has accepted the redaction policy for a
bank. [Memory Defense](https://hindsight.ai/oss/developer/memory-defense)
matches known patterns, so it cannot catch every secret. Keep credentials out
of prompts. The hook process gets a minimal environment, with its own home
and temporary directory. Requests ignore proxy variables, and
`scripts/memory.sh` refuses redirects.

## Use

```bash
scripts/memory.sh status
scripts/memory.sh recall "What did we decide about caching?"
scripts/memory.sh recall --bank ws-web --bank ws-api --max-tokens 800 "Shared API rules"
scripts/memory.sh retain --id deploy-order --title "Deploy order" --file note.md
printf 'A verified finding.\n' | scripts/memory.sh retain --id finding -
```

`recall` only reads. `retain` writes to the current directory's bank, has no
option for another bank, and refuses disabled and unmapped directories.
Reusing an ID replaces that note. The server extracts memories in the
background, so a new note can take a moment to appear.

After changing the key or server, run `configure`. After changing the other
`[memory]` settings, run `refresh`. After pulling a new client pin, run
`install`. Update the version and hash together, and only after reviewing the
new release.

## Verify

- `scripts/memory.sh status` shows the client installed, the server reachable,
  and the expected banks. It never prints the key.
- Retain and recall a harmless test note from a workspace.
- Start each CLI in a workspace, finish one turn, and confirm on the server
  that the session arrived in that workspace's bank. Do the same from the
  root and confirm that nothing was retained.
- `tests/run.sh` uses a stub server and a fake client. To also test the real
  hooks, set `MEMORY_CLIENT_TARBALL` to the `npm pack` archive of the pinned
  version.

If memory stays silent, check `status`, then `logs/diag.jsonl` in the state
directory it prints. `node` must be on the agent's PATH.

## Remove

1. Set `modules.memory = false` and run `scripts/setup.sh`. This removes the
   project hooks and the instructions and restores the Claude Code setting.
   Rerun `--link-dotfiles`, or remove manually installed entries.
2. Remove the `[memory]` values from `sandbox.local.toml`. Delete
   `<state_home>/.sandbox-memory/` after closing the sessions. It holds the
   stored key and log files.
3. Turn built-in provider memory back on if wanted.
4. Memories stay on the server. Export or delete the banks there under the
   agreed policy, and revoke the key if nothing else uses it.

# Bootstrap a sandbox with an agent

Use this playbook when a user asks you to adopt this template. The output is
a working sandbox and an `ADOPTION.md` in its root. Keep the user's existing
workflow and ask whenever a choice is unclear or would replace local files.

## 1. Discover and agree on scope

1. Identify the user's sandbox destination and the template revision. Record
   a tag or full commit ID. Use a fresh checkout when appropriate. For an
   existing sandbox, inspect its layout and work on a reviewed feature
   branch. Do not copy repository history into another repository.
2. Run `scripts/bootstrap/discover.sh [project-path]`. It reports the OS,
   WSL, shell, tools and versions, existing agent directories and dotfiles
   managers, forge hosts, and local container and Kubernetes tools. It reads
   directories and tool versions without changing configuration.
3. Confirm the Linux or WSL target, the existing dotfiles manager if any,
   enabled agents and expected user permissions. Inventory only relevant
   setting filenames. Keep credentials and machine-specific values local.

## 2. Walk the modules in order

Read each linked module. Ask the questions that apply and agree on what
to install, customize, skip, or defer. Record the reason for each decision.

For each enabled Codex CLI or Copilot CLI, ask whether to use Stow dotfiles
or manually install its user hook file if environment context, guardrails,
memory, or notifications are chosen. Dotfiles are disabled by default. If the
user skips both paths, mark that CLI's hooks as not adopted in `ADOPTION.md`.

| Module | Decision |
| --- | --- |
| [Core](modules/core/MODULE.md) | Layout, locale, machine identity, configuration and cache choices |
| [Workspaces](modules/workspaces/MODULE.md) | Registered repos, resource settings, maintenance workspace and lifecycle |
| [Guardrails](modules/guardrails/MODULE.md) | Generic and optional infrastructure checks |
| [Environment](modules/environment/MODULE.md) | Diagnostic hooks for the selected CLIs |
| [Dotfiles](modules/dotfiles/MODULE.md) | Stow destination, imports and integration with the current manager |
| [AGENTS.md](modules/agents-md/MODULE.md) | Shared instructions and local guidance |
| [Skills](modules/skills/MODULE.md) | Canonical source and per-agent copies |
| [Shortcuts](modules/shortcuts/MODULE.md) | Shell setup and agent launch permissions |
| [Herdr](modules/herdr/MODULE.md) | Pinned Core, machine-local session, shell export, launch authorization and capacity cap |
| [Delegation](modules/delegation/MODULE.md) | Provider and model policy, Claude statusline snapshot, optional Copilot SDK and handoff skill |
| [Memory](modules/memory/MODULE.md) | Existing self-hosted server, key reference, bank prefix, what may be stored, participating agents and Cloud opt-in |
| [Notifications](modules/notify/MODULE.md) | Backends, language, permission to send excerpts and whether Codex's lack of failure notifications is acceptable |
| [MCP](modules/mcp/MODULE.md) | Server names, transports, endpoints or reviewed stdio pins, OAuth, and whether Copilot may see all tools from Claude project servers in the checkout |
| [Forge](modules/forge/MODULE.md) | Forge and host, optional Git identity, default branch, author merge policy, branch cleanup, and languages |
| [Sandbox command](modules/sandbox-command/MODULE.md) | User-requested commands, whether they change the calling shell, and installation location |

## 3. Apply and verify

1. Record the agreed shared defaults in `config/sandbox.toml`. If needed,
   create `sandbox.local.toml` with `install -m 600 sandbox.local.example.toml
   sandbox.local.toml` once. If the destination exists, inspect and preserve
   it first. Keep local settings out of Git.
2. Run `scripts/setup.sh` and use the install and verification steps for each
   adopted module. If settings already exist, get consent to import and
   back up the affected files before running the Stow integration. Review
   config produced by the template before trusting the agent hooks. Address any
   setup warnings about missing user hooks using the installation method the
   user chose. Verify Claude Code hooks from a registered workspace.
   For Herdr, verify the selected Core. For delegation, review capacity and
   catalog results for each enabled provider. Preserve any current Claude
   statusline. Confirm a standalone statusline setting or opt-in Copilot SDK
   installation with the user before changing their machine.
   For memory, ask for the user's own server. Never deploy one, choose
   Hindsight Cloud, or ask for the key in the conversation. Have the user
   store the key and give you only its `env:` or `file:` reference. Get
   consent before `scripts/memory.sh install` downloads the client and before
   workspace conversations are retained.
   For notifications, have the user enter their destinations in the ignored
   local layer. Check hook registrations and ask before the user sends a
   sample notification.
   For MCP, review generated definitions before launching trusted sessions.
   Verify discovery from the sandbox root and a registered workspace.
   Combined Claude and Copilot adoption uses OAuth HTTP or secret-free
   servers. The user approves chosen servers and performs any OAuth logins.
   For the forge, ask the user to complete CLI login if needed. Install the
   sandbox Git identity only with separate consent and verify its scope in a
   sandbox checkout and a repository outside it. Verify the effective Git
   policy in the generated AGENTS.md. Apply custom commands only when requested
   and verify their behavior in a clean shell.
3. Run `tests/run.sh` locally. Use the adopted workspace and CLI paths to
   verify their behavior in the actual environment. Record anything you
   could only verify with the offline fixtures or have to defer.
4. Copy `templates/ADOPTION.md` to the user's sandbox root, or update their
   existing adoption record. Record a status, reason, template version, and
   verification for every row. Keep machine values and credentials out of
   the record. Explain what was installed and where the local backups live.

Keep the ownership of any existing shell startup files, settings and workspace
data with the user. Remove or reverse modules using their documented procedures.

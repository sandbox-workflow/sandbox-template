# Sandbox Template

[繁體中文](README.zh-TW.md)

A customizable Linux and WSL workspace model for teams using Claude Code,
Codex CLI, GitHub Copilot CLI, or any combination of the three. Use one
sandbox repository to track workspace scope, configuration and agent
guidance across separate project repositories.

## Adopt with your agent

Give your agent access to this repository and tell it:

> Use this repository and my current environment to build a sandbox working
> model that fits me. Start with BOOTSTRAP.md and record my decisions in
> ADOPTION.md.

[Bootstrap instructions](BOOTSTRAP.md) · [Working model](docs/concepts.md)

The agent inventories the environment, asks about the available modules and
helps you apply the ones you choose. Existing settings are imported with your
consent, backed up and linked individually. The core needs Bash 4+, Git,
Python 3.11+ with `tomllib`, jq and flock (util-linux). The optional dotfiles
module also needs GNU Stow.

## Try the core

Use a fresh checkout or follow the bootstrap steps for an existing setup.
Choose an environment name in your ignored machine config if you need one.

```bash
scripts/bootstrap/discover.sh "$PWD"
scripts/setup.sh
source scripts/shell/sandbox-shell-init.sh
scripts/environment-status.sh --format json
scripts/repo-add.sh https://example.com/my-org/web-app.git web-app
scripts/workspace-new.sh web web-app:feat/first-task --describe "Work on the web app"
```

Replace the example URL with your project's remote. The final command creates
`workspaces/web/worktrees/web-app/`, assigns the workspace a port block and
database suffix, and writes its manifest and guidance. For a parallel task
use `scripts/workspace-worktree-new.sh` from inside that workspace.

## Included

- [Core](modules/core/MODULE.md) and [workspace lifecycle](modules/workspaces/MODULE.md)
- [Guardrails](modules/guardrails/MODULE.md) and [environment awareness](modules/environment/MODULE.md)
- [Dotfiles](modules/dotfiles/MODULE.md) and [command shortcuts](modules/shortcuts/MODULE.md)
- [Shared AGENTS.md](modules/agents-md/MODULE.md) and [skills](modules/skills/MODULE.md)
- Optional [Herdr terminals](modules/herdr/MODULE.md) and [delegation](modules/delegation/MODULE.md) for shared task specs, capacity reports, and model selection
- Optional [shared memory](modules/memory/MODULE.md) across all three CLIs on a Hindsight server you host, with one bank per workspace
- Optional [notifications](modules/notify/MODULE.md) with a choice of desktop and remote backends
- Optional [project MCP configuration](modules/mcp/MODULE.md) from shared TOML
- Optional [forge tooling](modules/forge/MODULE.md) and [custom command guidance](modules/sandbox-command/MODULE.md)

Run `tests/run.sh` for the offline suite.

[MIT License](LICENSE)

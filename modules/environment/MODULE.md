# Environment awareness

Status: available

## Purpose

Describe the current process, root, workspace, worktree group, and routing
hints on session start and prompt submission. Detect when those observations
change. A Herdr marker describes the terminal frontend. The client and
connection may be unknown.

## Dependencies and license notes

Core, plus the selected agents. Claude Code and GitHub Copilot CLI are
proprietary. Commercial teams should use their commercial plans. Copilot
requires a seat for each user and an organization policy that enables its
CLI. Codex CLI is Apache-2.0 and account usage is governed by OpenAI terms.
The template adapters are MIT.

## Questions

- Which CLIs should receive context? Should existing hooks be kept alongside
  them?
- What is the machine's configured environment name?

## Install

Enable `modules.environment` and register the desired providers under
`agents.enabled`. Claude Code uses a versioned `.claude/settings.json` in
the root or registered workspace from which it starts. New workspaces
receive this file during creation. `scripts/setup.sh` synchronizes existing
workspaces. Run `scripts/sync-workspace-hooks.sh` to synchronize just these
settings, including the root's memory hooks, after changing the module flags. Existing project keys and custom
hooks are preserved. On the first update of a workspace's existing settings,
sync keeps an ignored backup at `.claude/settings.local.pre-sandbox.json`. For sessions launched from a separate project checkout,
use the user-level Claude settings from [dotfiles](../dotfiles/MODULE.md).

Codex CLI and Copilot CLI need user hook files for this module. The Stow
[dotfiles module](../dotfiles/MODULE.md) is off by default. Enable it and run
`scripts/setup.sh --link-dotfiles`, or install the hook files manually with
the user's approval. Setup warns when enabled user hook registrations are
missing.

For manual installation, use the [Codex hook template](../../dotfiles/codex/.codex/hooks.json)
in `$CODEX_HOME/hooks.json` (default `~/.codex/hooks.json`) and the
[Copilot hook template](../../dotfiles/copilot/.copilot/hooks/sandbox.json)
in `$COPILOT_HOME/hooks/sandbox.json` (default `~/.copilot/hooks/sandbox.json`).
Replace `@SANDBOX_HOOK_COMMAND@` with the shell-quoted absolute path to
`scripts/hooks/adapter.sh` in the adopted sandbox. Entries whose command
ends in `memory-*` belong to the [memory module](../memory/MODULE.md) and do
nothing while it is off. Leave them out if you skip it. Back up and merge any
existing hook files before saving changes. Codex requires trust review in
`/hooks`. Review active Copilot hooks and the trusted-directory prompt when
the CLI requests one.

Copilot CLI's command `sessionStart` uses a JSON `additionalContext`
string. Command `userPromptSubmitted` output is dropped. The adapter records
the fingerprint on both events and conditionally supplies context on
session start. The Copilot AGENTS.md fragment calls for a manual probe if no
context arrives, or when the session changes environments. See the
[Copilot hook reference](https://docs.github.com/en/copilot/reference/hooks-reference)
and [user-level hook setup](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/use-hooks).

## Verify

Call `scripts/environment-status.sh --format json` and inspect provenance
for each field. Use `--format fingerprint` to compare equivalent
observations. The offline tests exercise native-shaped payloads for each
adapter. Verify startup context and trust in the actual CLI versions
during adoption.

## Remove

Disable the module in TOML. Run `scripts/setup.sh` to synchronize the
workspace settings. Reapply dotfiles if installed, or update manually
installed hook registrations. To clear previous observations,
remove the fingerprint files under `.sandbox-runtime/hooks/` after
closing the sessions.

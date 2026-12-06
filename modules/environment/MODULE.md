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
`agents.enabled`. The root Claude Code project uses
`.claude/settings.json`. For user-level settings and use in other
checkouts, follow [dotfiles](../dotfiles/MODULE.md). Codex loads
`hooks.json` from its user config directory and requires trust review in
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

Disable the module in TOML. Reapply the dotfiles module if installed to
remove the generated event definitions. To clear previous observations,
remove the fingerprint files under `.sandbox-runtime/hooks/` after
closing the sessions.

# Guardrails

Status: available

## Purpose

Catch common destructive shell commands before an agent runs them. Guards
are best-effort UX feedback. Real permissions and infrastructure controls
enforce access.

## Dependencies and license notes

Core and a supported CLI that loads the hook. Template code is MIT. Native
Codex rules are optional and apply from their active configuration layer.

## Questions

- Which Git and filesystem checks should be enabled?
- Should prompts about Terraform destroy, Kubernetes namespace removal,
  or pruning all Docker state be enabled?

## Install

Enable `modules.guardrails` and set each check in `[guard]`. The generic
checks cover Git clean with ignored-file flags, protected recursive
removal, destructive restore, forced worktree removal, and force-creating
a branch checked out elsewhere. Infrastructure switches default to off.

Claude Code uses the settings of the sandbox root or workspace from which it
starts. Codex CLI and Copilot CLI need a user-level hook file. Adopt the
optional [dotfiles module](../dotfiles/MODULE.md) and link the settings, or
install the user hook file manually as described in
[the environment module](../environment/MODULE.md). Setup warns if the
enabled guard hook is missing.
The [Codex rules file](../../dotfiles/codex/.codex/rules/sandbox-guardrails.rules)
mirrors supported literal prefixes with settings substituted at link time.
Prefix rules cannot query the current worktree or match arbitrary option
ordering. The hook handles those cases. The generated user-level prefix
rules can also match outside the sandbox. Review the generated rules before
linking. See [Codex rules](https://learn.chatgpt.com/docs/agent-configuration/rules).

## Verify

Run `tests/run.sh` to exercise agent event payloads with fixtures. Confirm
a dry-run Git clean and a removal in a disposable scratch directory pass
through the hook. Hook errors defer to the client's normal approval flow.

## Remove

Disable `modules.guardrails` or its individual switches. Re-run the dotfile
link step to regenerate or remove native rules and restart Codex. The project hook reads the switches on its next invocation. Run
setup to synchronize the workspace event definitions.

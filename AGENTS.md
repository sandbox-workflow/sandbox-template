# Sandbox agent instructions

<!-- BEGIN SANDBOX GENERATED -->

## Sandbox layout and scope

This directory owns routing and orchestration. Use `repos/` for fetch-only
canonical repositories, `workspaces/` for registered work, `cache/` for
shared package caches, and `tmp/` for disposable root scratch files.

Read the owning workspace's `AGENTS.md` and manifest before implementing.
Implement only inside that workspace and its registered repository worktrees.
Use the root for explicitly authorized lifecycle and shared maintenance. When
work fits another workspace, route it there before editing or testing.

## Workspaces and worktrees

Do not develop in canonical repositories. Use `worktrees/<repo>/` when the
checkout is clean and available. A feature branch owned by another task counts
as occupied even when clean. Add an isolated `worktrees-<task>/<repo>/`
checkout for a parallel task.

Keep the task, worktree group, repository path, branch, and change request in
task notes. Use explicit working directories. A cwd hint can identify a group.
Task notes decide which group to refresh. Groups isolate files and checkouts.
Git refs, config, credentials, ports, and deployed resources remain shared.

Use `git switch -c` or `git checkout -b` for new branches. Never use
`git switch -C` or `git checkout -B` on a branch held by another worktree.
Preserve commits and local files before removing groups or closing a workspace.
Use the lifecycle scripts for removal. Scratch in `tmp/` is disposable.

## Operation guardrails

Avoid Git clean commands that remove ignored files, forced worktree removal,
and direct recursive deletion of sandbox state. The guard hook and native
Codex rules provide best-effort UX feedback. Use the platform's permissions
and infrastructure controls to enforce authorization.

## Environment awareness

Run `scripts/environment-status.sh --format json` before environment-sensitive
work and after a session moves. The configured logical environment stays
independent of the observed execution substrate. Treat hook reports as
diagnostic context and workspace keyword matches as weak routing evidence.

## Command shortcuts

Source `scripts/shell/sandbox-shell-init.sh` to apply the sandbox environment
and add `scripts/bin/` to PATH. Keep subprocess commands in executables. Use
shell initialization for changes to the calling shell, such as environment
exports and PATH.

## Skills

Edit canonical skills in `.agents/skills/`. Run `scripts/sync-skills.sh`
to update the Claude Code and Copilot CLI copies.

## Change requests

Make changes to the sandbox repository in its dedicated maintenance workspace
(`sandbox-maintenance`). Deliver them on a feature branch through a
change request to the default branch. The configured default branch fallback
is `main` and the declared merge policy is `change-request`.
Have someone other than the author merge each change request.
After a merge, use `scripts/workspace-refresh.sh inspect|apply --worktrees <group>`
for the selected task group. Refresh returns the task checkout to the updated default branch and deletes the local branch after verifying its changes are integrated.
Write commit messages in `en`, change request titles in
`en`, and bodies in `en`.
Run task-specific tests and review the staged diff before committing. Follow
the owning project's review and merge rules.

## Language and model policy

Use the sandbox locale settings for the following contexts.

- Conversation: `en`
- Agent instruction files and skills: `en`
- Commits: `en`
- Change request titles: `en`
- Change request bodies: `en`
- Notifications: `en`

Honor explicit model authorization and the configured effort limits.

- claude: models requiring authorization: none; forbidden efforts: none.
- codex: models requiring authorization: none; forbidden efforts: ultra.
- copilot: models requiring authorization: none; forbidden efforts: none.

## Claude Code

Keep the `agents-md@builtin` instruction mode set to
`claude-md-and-agents-md` so existing files do not hide shared instructions.
Never add `CLAUDE.md`, `.claude/CLAUDE.md`, or `CLAUDE.local.md` to this
sandbox. Follow the shared `AGENTS.md` hierarchy.

## Codex CLI

Use `AGENTS.md` for shared guidance and review the installed hooks in Codex
before trusting them. The shell guard covers contextual checks that the native
prefix rules cannot express.

## GitHub Copilot CLI

Run `scripts/environment-status.sh --format json` at session start if no
sandbox context appears, and again when the cwd or execution environment changes.
Copilot CLI consumes session start context. Its command-based prompt hook
cannot inject a routing update into the conversation.

<!-- END SANDBOX GENERATED -->

## Local instructions

<!-- Put your instructions here. Setup preserves this section. -->

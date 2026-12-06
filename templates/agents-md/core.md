## Sandbox layout and scope

This directory owns routing and orchestration. Use `repos/` for fetch-only
canonical repositories, `workspaces/` for registered work, `cache/` for
shared package caches, and `tmp/` for disposable root scratch files.

Read the owning workspace's `AGENTS.md` and manifest before implementing.
Implement only inside that workspace and its registered repository worktrees.
Use the root for explicitly authorized lifecycle and shared maintenance. When
work fits another workspace, route it there before editing or testing.

---
name: workspace-new
description: Create a registered sandbox workspace with repository worktrees and separate resources when the user authorizes it.
---

Find the sandbox root with `scripts/sandbox-env.sh root`. Confirm the workspace
name, scope, and repositories. Use an existing workspace when it owns the
work. Use a named worktree group for checkout contention.

Run `scripts/workspace-new.sh <name> <repo>[:<branch>]... --describe "<scope>"`
from the sandbox root. Use the `temp-` prefix for intentionally disposable
workspaces. Confirm the manifest, guidance, checkouts, and resource block.
Deliver persistent workspace metadata through a change request.

<!-- Sandbox skill source: 64e11dd4e49f651949de9131798bf2ee0916134d3362d4b8a9604803c4852a3a -->

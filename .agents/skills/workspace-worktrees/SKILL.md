---
name: workspace-worktrees
description: Add or remove task worktree groups inside a registered sandbox workspace.
---

Record the task and group, then call
`scripts/workspace-worktree-new.sh worktrees-<task> <repo>:<new-branch>...`
from the owning workspace. Choose registered repositories and fresh branch
names. Git refs and runtime resources are shared between groups.

To remove a finished group, run
`scripts/workspace-worktree-remove.sh worktrees-<task> --check`. With
authorization, run it again from outside that group without `--check`.

---
name: workspace-refresh
description: Refresh the sandbox root and one task worktree group after changes land upstream.
---

Identify the task's group from its notes. From inside the workspace run
`scripts/workspace-refresh.sh inspect --worktrees <group>`, review the
root and every selected checkout, then run the same command with
`apply`. Outside the workspace pass `--workspace <name>`.

The script refreshes origin and checks cleanliness and preservation. It
fast-forwards the default branch and moves integrated task checkouts back
to the default branch. Review the planned local branch deletions when
the sandbox Git policy enables them.

<!-- Sandbox skill source: 9cdcea8919cc523b3cfb0a4ea28e326f068f3b0c00f7d9c385b91082888a3b6a -->

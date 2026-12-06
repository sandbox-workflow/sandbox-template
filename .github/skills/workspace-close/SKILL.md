---
name: workspace-close
description: Inspect preservation, record closure, and remove a sandbox workspace with user authorization.
---

Check the exact target and run `scripts/workspace-close.sh inspect <name>`.
It checks every group. Resolve preservation errors before proceeding. Move
durable material out of ignored scratch directories before removal.

With authorization, run `scripts/workspace-close.sh mark-current` from inside
the workspace. Leave the workspace before running
`scripts/workspace-close.sh remove <name>`. Data loss requires a separate
manual decision. Use `scripts/workspace-worktree-remove.sh` for a single group.

<!-- Sandbox skill source: b45828bb44f50abc60c11007ce24bec8916fcca3aadf8dd85a7be9d1ce514981 -->

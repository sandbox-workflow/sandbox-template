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

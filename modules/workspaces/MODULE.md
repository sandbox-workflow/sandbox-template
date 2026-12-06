# Workspace lifecycle

Status: available

## Purpose

Register canonical Git repositories and manage separate workspaces and
parallel checkout groups. The sandbox root owns shared operations. A
workspace owns implementation in its registered scope.

## Dependencies and license notes

Core and Git worktrees. The scripts are MIT. Git 2.38+ enables tree-based
preservation checks for squash integration through `git merge-tree --write-tree`.

## Questions

- Which repositories belong in each workspace?
- Which port blocks and database suffixes should they receive?
- What is the maintenance workspace called? Are any workspaces disposable?

## Install

Enable `modules.workspaces`. Set the starting port, block size, database
prefix, and maintenance workspace name in `[workspaces]`. Register the
sandbox repository as a canonical repo when you need to work on the
sandbox itself. Use a feature branch in the maintenance workspace for changes.

```bash
scripts/repo-add.sh https://example.com/my-org/web-app.git web-app
scripts/repo-sync.sh
scripts/workspace-new.sh web web-app:feat/layout --describe "Web application"
```

Port blocks are allocated against current manifests. The default group is
`worktrees/`. A task group inside the workspace can use a subset of repos.
For example, from the workspace run
`$SANDBOX_ROOT/scripts/workspace-worktree-new.sh worktrees-parallel web-app:feat/parallel`.
An empty group path and fresh branches are easy to verify. If creating
checkouts stops partway, keep the manifest and use the group command to add
the missing repositories after resolving the error.

## Verify

Inspect `.workspace.json` and `AGENTS.md` and test the intended project
checkout. Verify isolation with `git worktree list`. Run
`scripts/workspace-refresh.sh context --workspace web --worktrees worktrees`
from the sandbox root. `inspect` fetches refs and checks whether changes
can be applied. `apply` updates the root and selected group. It removes
integrated local task branches by default under `git.delete_merged_branch`.
`scripts/worktree-prune.sh --check` previews stale worktree
metadata cleanup.

## Remove

For a task group, check and use
`scripts/workspace-worktree-remove.sh worktrees-parallel` from outside that
group. For a workspace, first move any durable scratch files and commit and
push persistent metadata. Then inspect with `scripts/workspace-close.sh
inspect <name>`, mark with `scripts/workspace-close.sh mark-current`
inside the workspace, and use `scripts/workspace-close.sh remove <name>`
from outside. `workspace-clean.sh <name> --check` previews the same
preservation checks. Actual deletion needs explicit user authorization.
The scripts refuse dirty checkouts and unpreserved commits.

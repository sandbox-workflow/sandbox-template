## Change requests

Make changes to the sandbox repository in its dedicated maintenance workspace
(`{{maintenance_workspace}}`). Deliver them on a feature branch through a
change request to the default branch. The configured default branch fallback
is `{{default_branch}}` and the declared merge policy is `{{merge_policy}}`.
{{author_merge}}
After a merge, use `scripts/workspace-refresh.sh inspect|apply --worktrees <group>`
for the selected task group. {{merged_branch}}
Write commit messages in `{{commit}}`, change request titles in
`{{change_request_title}}`, and bodies in `{{change_request_body}}`.
Run task-specific tests and review the staged diff before committing. Follow
the owning project's review and merge rules.

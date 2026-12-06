# Workspace: {{name}}

{{description}}

## Scope

Work inside this workspace and these registered repositories: {{repositories}}.
Read the root sandbox guidance and project-level `AGENTS.md` files. Keep
project checkouts in `worktrees/` or a task group under `worktrees-*/`.
Create a fresh group when another task owns the needed checkout. Use explicit
paths and keep the task's group and branch in its notes.

## Resources

- Ports: {{ports}}
- Database suffix: `{{db_suffix}}`

Coordinate distinct runtime resources between parallel groups. Keep the
manifest and durable workspace guidance in the sandbox repository. Put
disposable scratch files in `tmp/`.

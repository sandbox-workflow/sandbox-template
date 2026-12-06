# Forge helpers

Status: available

Choose a forge and hostname, decide whether the sandbox needs a separate
Git identity, and record change-request policy and languages.

## Project scope and authentication

Enable `modules.forge` in `config/sandbox.toml`. Set `forge.type` to `github`,
`gitlab`, `gitea` or `none`, and set `forge.host` for the chosen instance.
Keep the default `none` if you will skip forge commands. Source the sandbox
shell initialization and run the helper from the relevant checkout. GitLab
paths can include subgroups. Use a repository-aware command.

```bash
# GitHub
"$SANDBOX_ROOT/scripts/forge.sh" project example-org/web-app pr list

# GitLab
"$SANDBOX_ROOT/scripts/forge.sh" project example-group/platform/web-app mr list

# Gitea
"$SANDBOX_ROOT/scripts/forge.sh" project example-org/web-app issue list
```

The helper sets `--repo` explicitly and clears inherited repository and host
overrides. It supports `gh`, `glab`, and Gitea's `gt`. The Gitea server must be
version 28 or newer. Discovery and the helper check `gt help environment`
before accepting `gt` because Graphite uses the same binary name. Follow the
official migration guide when moving older integrations to the current CLI.
[Gitea CLI](https://docs.gitea.com/cli/) ·
[Gitea migration guide](https://gitea.com/gitea/cli/src/branch/main/docs/migrating-from-tea.md)

The user owns authentication. On an authentication failure, ask the user to
run the selected CLI's native login in their own terminal. Use
`gh auth login --hostname <host>`, `glab auth login --hostname <host>`, or
`gt auth login --host https://<host>`. Keep credential values and storage
with the user.

## Optional Git identity

Set `forge.identity.name` and `forge.identity.email` together. Values can be
local if the identity is personal. With the user's consent, have them run
`scripts/forge.sh identity install`. It writes a private config in
`.sandbox-runtime` and adds one global `includeIf` entry scoped to Git
directories under this sandbox. Canonical repositories and their linked
worktrees are covered. A project's local Git configuration can override it.
Outside the sandbox Git uses the user's regular identity.

Use `scripts/forge.sh identity status` and `git var GIT_AUTHOR_IDENT` in a
sandbox checkout and an external repository to verify the effect. Keep the
optional include out of normal setup. Rerun install to refresh it after a
TOML identity edit.

## Change-request policy

`git.default_branch` is the fallback when origin does not publish its
default. `git.merge_policy` declares the project workflow, and
`git.allow_author_merge` defaults to `false`. `[locale]` sets the commit message,
change-request title and body languages used in `AGENTS.md`.

After a merge, inspect and apply the [scoped refresh](../workspaces/MODULE.md).
It returns the checkout to the updated default branch after verifying
integration, including squash-equivalent changes. It deletes the resulting
local task branch when `git.delete_merged_branch` is `true`, the default.
Use `false` if you keep integrated branches locally.

## Reverse

Run `scripts/forge.sh identity remove` from the same sandbox and Git
configuration before moving the checkout or removing its runtime files.
This removes the sandbox include and its managed file. Disable `modules.forge`
to stop the project helper. Edit the independent Git policy in TOML and run
setup to render the updated guidance.

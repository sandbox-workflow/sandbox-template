# Working model

## Root, workspace and checkout group

The sandbox root registers repositories and owns shared layout and policies.
A workspace describes an area of responsibility and holds any needed project
repositories. Start implementation in the workspace that owns the request.
To change the sandbox itself, register its repository and work on a branch
inside the configured maintenance workspace, then submit a change request.

```text
sandbox/
  config/sandbox.toml
  sandbox.local.toml
  repos/web-app/
  workspaces/web/
    .workspace.json
    AGENTS.md
    worktrees/web-app/
    worktrees-parallel/web-app/
    tmp/
  cache/
  tmp/
```

The sandbox repository versions the workspace manifest and durable guidance.
Canonical repositories are bare Git stores. Checkouts share their refs and
configuration. Other resources like port and database allocations are shared
at workspace level. For simultaneous services, choose distinct assignments
inside that block. A task can select any group that has the needed checkouts
and should record which one it used.

## Shared policy and machine configuration

The shared TOML contains team choices. The ignored local TOML holds machine
identity, an optional state home and references to secrets. The
loader reads shared values first and overlays known local values. The
`machine` and `secrets` tables, `herdr.session`, and the memory server, key
reference, Cloud opt-in and notification destinations belong only to the
local layer. Shell initialization exports only its named environment settings. Declare only inputs
that cannot be derived. The loader computes the root and cache paths and
prints shell-quoted exports.
The agent adapters use their respective native configuration formats.

## Changes, refresh and removal

Feature branches and change requests carry changes to the project's default
branch. Each project determines its review and merge rules. Refresh fetches
origin and preflights the sandbox root and exactly one selected group. It
fast-forwards default branch checkouts and can switch back to the default
branch after it proves a task's changes have been integrated. It removes the
local task branch by default. Teams can retain branches through the Git
policy. If the default branch is held elsewhere, Git needs that worktree to
release the branch before it can be used in another group.

Clean and close check every registered checkout in the target workspace.
They verify Git state and preservation in fetched origin refs or the
default branch's tree. Persistent workspace metadata must be committed and
pushed, and ignored scratch directories are disposable. `temp-` workspaces
keep their metadata out of the sandbox history. Use `repo-sync.sh` to
refresh remote-tracking refs before inspecting cleanup when origin moved.
Lifecycle locks serialize the provided scripts. Coordinate other shell,
editor and agent work separately.

## Execution context and guardrails

The configured environment name describes a logical environment, like
`dev`. A substrate observation describes where the current process is
running. A Herdr terminal marker identifies its frontend. Remote client
details are unavailable from that marker alone. Hook outputs and guard
decisions are best-effort diagnostic and UX signals. The operating system,
agent permissions, and project access rules enforce authorization.

## Handing work to another agent

With the [Herdr module](../modules/herdr/MODULE.md), a lead can assign work to
a separate agent CLI session in the workspace that owns it. The lead records
the scope, restrictions, and reporting procedure in a shared spec under the
workspace's `tmp/`. Herdr carries messages between terminals. The lead
checks the result against the spec, sends a verdict, and closes the task
terminal after acknowledgment.

The [delegation module](../modules/delegation/MODULE.md) adds observations
for that decision. Herdr load comes from the configured Core. Provider quota
and the installed model catalogs come from their respective CLI interfaces.
Each source has a status because it can fail or age independently. The
lead combines this evidence with the team policy and user authorization
before choosing a provider, model, effort, and launch time.

## Remembering across sessions and providers

With the [memory module](../modules/memory/MODULE.md), all selected CLIs use
one self-hosted Hindsight server in place of their built-in memories. Banks
follow the workspace boundary. A workspace session retains to its
workspace's bank. The root coordinates many workspaces, so it stores only
verified notes written on purpose. Temporary workspaces and canonical
repositories are left out.

Memory says what was true or decided at the time. Git, the code and
`AGENTS.md` say what holds now. Move a lesson that should always apply into
`AGENTS.md`. A bank name is a label for organizing memory. The server and its
keys decide who can read it.

## Optional user integrations

The notification module uses project or user hooks for the chosen agents and
keeps delivery destinations local. The MCP module renders each shared server
in the native project formats. The user chooses approvals and completes OAuth
in the relevant CLI.
[Notifications](../modules/notify/MODULE.md) · [MCP](../modules/mcp/MODULE.md)

The forge module scopes project calls to one repository and leaves login to
the user. An optional Git include supplies an identity for Git directories
inside the sandbox. The custom command module describes how to add an
executable or an explicitly sourced Bash function.
[Forge](../modules/forge/MODULE.md) · [Sandbox command](../modules/sandbox-command/MODULE.md)

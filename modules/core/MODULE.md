# Core

Status: available

## Purpose

Establish a sandbox checkout, reusable layout, and two-layer configuration.

## Dependencies and license notes

Linux or WSL, Bash 4+, Git, Python 3.11+ with `tomllib`, jq, and flock from
util-linux. The template scripts are MIT. System tools retain their own
licenses.

## Questions

- Where should the sandbox checkout live and which agents should it support?
- Which locales, default branch, and change-request policy fit the team?
- Does this machine need a logical environment name, a custom state home,
  or shared caches for pip, npm, Go, NuGet or uv?

## Install

Set the shared policy in `config/sandbox.toml`. Copy
`sandbox.local.example.toml` to the ignored `sandbox.local.toml` with
mode `0600` if machine settings are needed. The versioned file rejects
`machine` and `secrets` keys. Unknown typed schema keys warn. A known local
policy value overrides the shared value on this machine. Keep the defaults
in the shared file for team-wide policy.

Run `scripts/setup.sh` from the intended checkout. It creates layout
directories and a root marker. It leaves existing shell startup files alone.
Set up separate optional integrations through their modules.

## Verify

Run `scripts/sandbox-env.sh root` and `scripts/sandbox-env.sh exports`.
Check the root, environment name, and cache paths. The exports exclude
`[secrets]`.

## Remove

Remove any shell-init line and unlink adopted dotfiles before retiring the
checkout. Close workspaces using their lifecycle procedures and preserve
any persistent content before removing the sandbox directory.

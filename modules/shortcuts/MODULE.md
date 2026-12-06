# Command shortcuts

Status: available

## Purpose

Keep executable launch wrappers separate from shell initialization.

## Dependencies and license notes

Core and the chosen CLI binaries on PATH. The wrappers are MIT. See
[environment](../environment/MODULE.md) for provider license and use notes.

## Questions

- Should shells load the sandbox environment automatically?
- Which enabled agents need wrappers, and should each keep normal permissions?
- Which models need explicit authorization? Which efforts are disallowed?

## Install

Enable `modules.shortcuts` and source
`scripts/shell/sandbox-shell-init.sh`. With consent, add that command
using an absolute path to a shell startup file. The wrappers are
`sandbox-claude`, `sandbox-codex`, and `sandbox-copilot`.

Each wrapper uses `launch_mode = "normal"` by default. Set
`launch_mode = "bypass"` only with explicit user approval. It adds
`--dangerously-skip-permissions`, `--yolo`, or `--allow-all` as
appropriate. Bypass can grant tools access to local files or network
resources without the normal permission prompts. Review the task and
environment before using it. Model and effort lists are instructions for
the user and responsible agent to follow when choosing a model.

## Verify

Check that `command -v sandbox-codex` or the equivalent is under
`scripts/bin/` and check configured mode before launching a real
session. The offline tests use fake provider executables.

## Remove

Remove the shell startup line or stop sourcing the script. Disable the
module and restart the shell to drop its PATH and environment additions.

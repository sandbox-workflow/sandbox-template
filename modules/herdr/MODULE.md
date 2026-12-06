# Herdr orchestration

Status: available

## Purpose

Give the lead and each delegated task a separate terminal and CLI session.
The lead assigns work through a shared spec, verifies the results, and
cleans up the terminals.

## Dependencies and license notes

Requires core and [Herdr Core](https://herdr.dev/core/). Enable the AGENTS.md
module for the rendered handoff rules and shortcuts for the provider wrappers
used by [delegation](../delegation/MODULE.md).

Herdr, herdr-core, and herdr-app are Apache-2.0. The early herdr 0.1.0 crate
used AGPL-3.0-or-later. This template pins Core **0.1.23** for its CLI and
JSON interface.

## Questions

Which Core session should this checkout use? Should the shell export its
name for direct `hc` commands? Should an eligible handoff require a separate
launch confirmation? How many sessions fit the team's resources?

## Install

1. Review Herdr's [official project and install guidance](https://github.com/herdrdev/herdr-core).
   Fetch the official installer into a local scratch directory, inspect it
   and its download and update behavior, and then run the reviewed file if
   the user chooses to install.

   ```bash
   mkdir -p tmp
   curl -fsSLo tmp/install-herdr.sh https://releases.herdr.dev/core/install.sh
   # Review tmp/install-herdr.sh before executing it.
   HC_VERSION=0.1.23 sh tmp/install-herdr.sh
   hc --version
   ```

2. Set `modules.herdr = true` in the shared or local TOML. Under `[herdr]` in
   `sandbox.local.toml`, set `session = "work"` to use a named Core. Set
   `session = "default"` explicitly to select the default Core. A blank
   session disables the wrappers and skips capacity observation.
3. Set shared `[herdr]` policy as needed. `ask_before_launch = true` requires
   an explicit launch decision unless the user has already authorized that
   launch. With `false`, the lead may hand off user-approved implementation
   when the current workspace is unfit and the destination is clear. The
   default `recommended_sessions = 2` and `max_sessions = 4` include the lead
   and concurrently working Herdr agents.
4. Run `scripts/setup.sh` to render the handoff fragment. Use
   `scripts/bin/sandbox-herdr` for routed `hc` commands. The shortcuts
   `sandbox-herdr-bg` and `sandbox-herdr-outlive` add `run --bg` and
   `run --bg --outlive-parent` respectively.
5. Optionally set `herdr.export_session = true` and source
   `scripts/shell/sandbox-shell-init.sh` to export the selected `HC_SESSION`
   for direct `hc` use. Switching from another session clears its inherited
   socket and terminal variables in that shell. Prefer the routed wrappers
   if the shell should retain its current terminal context.

## Verify

Check that `hc --version` reports the pinned release, that setup rendered
`Herdr agents` in the root AGENTS.md, and that
`scripts/bin/sandbox-herdr ls --json` reaches the intended Core. Herdr can
start the explicitly selected Core when this command runs. The capacity
tool skips Herdr entirely when no session is configured. Run `tests/run.sh`
to verify session selection and launch arguments with fake commands.

## Remove

Verify task results and have the lead stop and remove its finished task
terminals. Set `modules.herdr = false`, remove the machine's `herdr.session`
and optional shell export, and rerun setup to remove the rendered handoff
fragment. Start a new shell to clear any previous export. Remove an installed
Core only if the user no longer needs it for other work.

# Dotfiles

Status: available

## Purpose

Link a small allowlist of agent settings into the configured state home.
Use separate files and keep credentials and runtime history in their
original locations.

## Dependencies and license notes

Core and GNU Stow. Stow is GPL-3.0. Local use of the tool creates no
redistribution obligation for the template or linked files.

## Questions

- Where are the current provider settings? Does a dotfiles manager own
  those paths?
- May the agent import the affected regular files and keep private backups?
- Which providers should get linked settings, and is their CLI state
  directory under the configured `state_home`?

## Install

This module is off by default. Linking the user hook files enables
environment context, guardrails and, if enabled, [memory](../memory/MODULE.md)
for Codex CLI and Copilot CLI. With
Stow disabled, install those files manually using the
[environment instructions](../environment/MODULE.md). Claude Code also
loads project hooks when launched from the sandbox root or a registered
workspace. The Claude user file adds coverage for separate checkouts.

The default `state_home` is `$HOME`. For a different path, set
`machine.state_home` in `sandbox.local.toml` and use the launch wrappers
to select the corresponding provider config dirs. Review the packages
under [dotfiles](../../dotfiles/README.md). Set `modules.dotfiles = true`
and run `scripts/setup.sh --link-dotfiles`. The first run refuses any
existing unmanaged settings at target paths.

With consent, review affected file paths and rerun with
`--import-existing`. It writes private imports and timestamped backups
under ignored `dotfiles/.local/` before replacing any regular file with
a link. Existing JSON values win on scalar conflicts and hook arrays
are combined. Existing symlinks and symlinked parent directories are
left to the current manager. Import settings from that manager and
resolve path ownership manually before retrying.

The generated packages are allowlisted and linked with GNU Stow
`--no-folding`. Never stage imported or generated private files. Review
hooks before trusting them. Keep the checkout and its ignored packages
in place while the links are active.

## Verify

Inspect the resulting leaf symlinks and merged settings. Verify backup
presence locally without displaying its contents. Run the same command
again to confirm it converges.

## Remove

Run `scripts/setup.sh --unlink-dotfiles` before moving the checkout or
changing state home. This restores the backed-up originals and leaves the
private archive available for inspection. Preserve edits to a generated
file before unlinking. Adjust the private import for managed settings
and rerun linking when you want those edits to persist across setup.

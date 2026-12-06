# Stow packages

The Claude Code package carries user settings. The Codex package carries
user hooks and the native guard rules. The Copilot CLI package carries a
user hook file. `scripts/setup.sh --link-dotfiles` renders a private Stow
package from each selected directory and links individual files.

The tracked source lists only the supported config files. Runtime
material, imports, backups, generated files, credentials, sessions, logs,
history, and caches belong outside the tracked packages. See
[dotfiles adoption](../modules/dotfiles/MODULE.md).

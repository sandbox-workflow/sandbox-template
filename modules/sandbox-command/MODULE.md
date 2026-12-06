# Sandbox commands

Status: available

Enable `modules.sandbox_command` to include the authoring guidance in
`AGENTS.md`. Use the sandbox-command skill when the user asks to add a
command. Ask what it should do, where it should be callable, and which
inputs and outputs matter. The module ships no custom commands.

## Executable commands

Put a user-requested executable with a shebang in `scripts/bin/`. Call it by
its path or enable `modules.shortcuts` and source the existing Bash
initialization to add `scripts/bin/` to PATH. Include a usage message, quote
paths and arguments, forward arguments as "$@", and preserve exit status.

## Calling-shell changes

Keep the work in an executable where possible. Put operations that must
change the caller, such as cd or export, in a small Bash function in a
separate `scripts/shell`/<name>.sh file. Source that file explicitly, or add a
source line to a shell startup file with the user's agreement. Resolve
paths relative to the current source when needed by using BASH_SOURCE[0].
For a shell already configured by sandbox-shell-init.sh, the pattern is

```bash
source "$SANDBOX_ROOT/scripts/shell/<name>.sh"
```

Keep secrets out of both files. Use the user's existing environment or
credential storage. Test in an isolated Bash process with a path containing
spaces, invalid arguments and any required caller-shell effect.

## Reverse

Remove the user-owned executable or sourced file and its corresponding
source line. Start a new shell to unload existing functions or exports.
Disable `modules.sandbox_command` and rerun setup to remove the guidance.

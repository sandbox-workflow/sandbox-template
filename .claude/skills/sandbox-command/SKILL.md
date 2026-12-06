---
name: sandbox-command
description: Add a user-requested sandbox command with a focused test and a reversible shell setup.
---

Read the [sandbox command module](../../../modules/sandbox-command/MODULE.md).
Agree on the command name, inputs, output, side effects and required tools.

1. Use an executable in the sandbox's scripts/bin directory when a child
   process can do the work. Make it executable and quote path and argument
   expansions. Forward arguments with "$@".
2. If an operation needs to change the calling shell, such as changing
   directory or exporting a value, put a thin Bash function in its own
   scripts/shell file and keep the substantive work in an executable.
   Source the file explicitly through the documented pattern.
3. Give the command a usage message and actionable errors. Keep credentials
   in the user's existing environment or credential store.
4. Test success, a path or argument containing spaces, invalid usage, and
   any caller-shell effects with an isolated Bash invocation.
5. Record the command and its removal steps in ADOPTION.md. Sync the skill
   mirrors if editing this skill's canonical source.

<!-- Sandbox skill source: b76f2096d684321781037474423a2dec24424423299f2388ac1f543edfb66fbd -->

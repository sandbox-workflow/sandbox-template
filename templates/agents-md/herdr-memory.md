A Herdr agent in a persistent workspace retains its session to that
workspace's bank. For a purely mechanical handoff, add
`SANDBOX_MEMORY_DISABLED=1` after `env` in the launch command to turn memory
off for that session. A direct `codex` launch also needs `--no-daemon`. The
`sandbox-codex` wrapper adds it.

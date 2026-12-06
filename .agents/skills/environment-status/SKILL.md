---
name: environment-status
description: Re-probe the sandbox identity, execution substrate, terminal frontend, and agent context.
---

Run `scripts/environment-status.sh --format json` from the current task
directory. Report the configured environment name, observed substrate,
terminal frontend, and agent runtime with their sources. Leave unavailable
facts unknown. Re-probe after a resume or cwd change for environment-sensitive
work. Workspace and group hints inform routing and diagnostics.

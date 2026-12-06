## GitHub Copilot CLI

Run `scripts/environment-status.sh --format json` at session start if no
sandbox context appears, and again when the cwd or execution environment changes.
Copilot CLI consumes session start context. Its command-based prompt hook
cannot inject a routing update into the conversation.

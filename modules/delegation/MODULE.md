# Delegation and capacity policy

Status: available

## Purpose

Choose a provider, model, effort, and launch timing using available account
quota, Herdr load, installed model catalogs, and user authorization. The
[agent-delegation skill](../../.agents/skills/agent-delegation/SKILL.md)
documents the handoff.

## Dependencies and license notes

Core, [Herdr](../herdr/MODULE.md), skills, and shortcuts for the handoff.
Choose any supported CLI and sign in through that CLI's normal flow.
Provider licenses and service terms apply. The optional
[`@github/copilot-sdk` 1.0.34 package](https://www.npmjs.com/package/@github/copilot-sdk/v/1.0.34)
is MIT-licensed and requires Node.js 20.19.x or later in the 20.x line, or
22.12.0 and later.

## Questions

Which providers and permission modes should agents use? Which models need
explicit user authorization, and which efforts should be forbidden? Is a
Claude statusline already in use? Does this machine need the optional
Copilot catalog and quota integration?

## Install

Set `modules.delegation = true` and run `scripts/setup.sh` to sync the skill.
Use the existing `[agents.<provider>]` tables for `launch_mode`,
`models_requiring_authorization` (exact model IDs or known aliases,
case-insensitive), and `forbidden_efforts`. The default permission mode is
`normal`. The default authorization lists are empty and Codex `ultra` is
forbidden because it can spawn built-in subagents. Review current CLI
catalogs before changing the effort policy.

### Claude Code

The standalone `scripts/claude-quota-snapshot.sh` reads stdin and emits no
statusline text. It uses only Claude Code's documented
[`rate_limits`](https://code.claude.com/docs/en/statusline) five-hour and
seven-day windows. The values are available on eligible subscriptions after
a response. Account or model information and other statusline fields are
excluded. The snapshot and lock are in the checkout's ignored
`.sandbox-runtime/claude-quota/` directory (0700, files 0600). The writer
replaces the snapshot atomically when a window changes or 60 seconds have
passed since the previous write. No settings are edited by setup.

If you already have a statusline, call the writer from it and pass the
same JSON to the display logic. For example, a shell wrapper may run:

```bash
payload=$(cat)
printf '%s\n' "$payload" | /path/to/sandbox/scripts/claude-quota-snapshot.sh || :
printf '%s\n' "$payload" | /path/to/my-existing-statusline
```

If you have no statusline and consent to using the writer as your statusline,
add only this entry to the effective Claude settings while preserving the
rest of the file. Replace the example absolute path with the checkout path.

```json
{
  "statusLine": {
    "type": "command",
    "command": "/path/to/sandbox/scripts/claude-quota-snapshot.sh"
  }
}
```

Quote the command path if it contains spaces. The read threshold defaults
to 900 seconds and can be changed with
`delegation.claude_snapshot_max_age_seconds`. A stale result includes its
age and estimates the remaining quota as an upper bound. Missing windows
and expired reset times are unknown. The catalog uses Claude's stream-JSON
`initialize` control request with settings sources isolated and session
persistence disabled. The catalog sends no prompt.

### Codex

Quota uses the existing login via the documented
[`account/rateLimits/read` app-server request](https://developers.openai.com/codex/app-server/).
The tool reads the Codex bucket and matches rate-limit windows by duration.
The catalog uses the installed `codex debug models` and includes
list-visible models and their supported reasoning levels. If the installed
CLI lacks either interface, that source reports unavailable.

### GitHub Copilot CLI

The documented standalone CLI model picker is interactive. The public ACP
interface does not expose a standalone catalog read without opening a
session. For unattended observation, the optional SDK adapter uses the
existing Copilot CLI login and invokes only `models.list` and
`account.getQuota`. SDK startup handles protocol negotiation (`connect`, or
`ping` for older runtimes) and shutdown closes the owned connection. The
adapter creates no Copilot session and sends no prompt. Quota currently
reports the documented `premium_interactions` bucket when available.
[CLI model picker](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-programmatic-reference)
· [Copilot ACP](https://docs.github.com/en/copilot/reference/copilot-cli-reference/acp-server)

GitHub describes the model catalog as a sessionless call for estimating
cost before a turn, account quota as a server-level lookup, and legacy CLI
premium requests in terms of prompts. This implies the metadata reads run
without inference or a premium request charge. GitHub does not state a
per-RPC billing guarantee. Check your Copilot usage after first enabling the
integration. [Copilot SDK usage metrics](https://docs.github.com/en/copilot/how-tos/copilot-sdk/features/usage-and-billing)
· [Copilot request-based billing](https://docs.github.com/en/copilot/reference/copilot-billing/request-based-billing-legacy/copilot-requests)

The adapter defaults to off. To opt in on this machine, review and install
the pinned package yourself from the sandbox root, then set
`delegation.copilot_sdk = true` in `sandbox.local.toml`:

```bash
sdk_package=@github/copilot-sdk
sdk_version=1.0.34
npm install --prefix .sandbox-runtime/copilot-sdk --save-exact "$sdk_package@$sdk_version"
```

The tool reports unavailable when the adapter is off, the package or CLI is
missing, or the installed runtime does not support the requests.

## Verify

```bash
scripts/agent-capacity.sh
scripts/agent-capacity.sh capacity --lead <terminal>
scripts/agent-capacity.sh models
scripts/agent-capacity.sh check <provider> <model> <effort>
tests/run.sh
```

Replace angle-bracket placeholders before running the commands.
Output is versioned JSON. Individual sources report `ok`, `stale`,
`partial`, or `unavailable` with a short reason where applicable.
Window resets use Unix seconds and unknown values are `null`.
The load report contains counts only. With no matching lead address it
reports partial and indicates that the counts may include the lead.
`check` exits 0 for allowed choices, 1 for a forbidden, unsupported, or
authorization-required choice, and 2 if it cannot verify a choice.
The offline tests use fixture CLIs, including a fake Copilot SDK/runtime.

## Remove

Set `modules.delegation = false`. Remove the statusline call or the
standalone setting you added. Delete the generated snapshot and lock after
the writer has stopped. Remove the optional SDK installation in
`.sandbox-runtime/copilot-sdk/` if it was installed for this integration.
Keep task records according to the workspace's retention policy.

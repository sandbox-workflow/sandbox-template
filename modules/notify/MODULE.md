# Notifications

Status: available

Notifications are off by default. Ask which backends and language the user
wants, whether short excerpts may leave the machine, and where they want to
receive them. Choose no destinations by leaving the list empty or selecting
["none"] in TOML.

## Adoption

Enable `modules.notify` and choose any combination of discord, slack, webhook,
ntfy and desktop under [notify].backends in `config/sandbox.toml`. Set
[locale].notifications to en or zh-TW. Other values use English. All
notification strings are in `scripts/lib/notify.py`.

For each remote backend, the user supplies the endpoint in the owner-only
`sandbox.local.toml` under [notify.destinations]. Use the backend name as the
key. The value can be a URL, env:NAME, or file:/absolute/path pointing to a
user-owned regular file that is inaccessible to group and other users. Treat
all destination URLs, including ntfy topics, as secrets. Keep them out of
Git, arguments and conversations. Remote destinations use HTTPS. Plain HTTP
is accepted for loopback endpoints for local testing. Requests do not follow
redirects or use inherited proxies.

| Backend | What it sends |
| --- | --- |
| Discord | JSON content with allowed_mentions.parse empty |
| Slack | JSON text with formatting and unfurls disabled |
| Webhook | JSON object with agent, status, title and summary string fields |
| ntfy | POST to the topic URL with a UTF-8 text body and Title header |
| Desktop | Local `notify-send` toast over the desktop's D-Bus session |

For desktop notifications, install `notify-send` and make a notification
daemon reachable over the session bus. WSL needs a Linux desktop or a
notification service reachable from WSL. A Windows notification center
does not by itself provide a Linux notification service.

## Hook events

| CLI | Turn finished | User input | Failure |
| --- | --- | --- | --- |
| Claude Code | Stop | Notification for permission and elicitation | StopFailure |
| Codex CLI | Stop | PermissionRequest when Codex is about to ask for approval | The documented hooks have no failure event |
| GitHub Copilot CLI | agentStop | notification for permission and elicitation | Unrecoverable errorOccurred |

Claude completion waits for a turn without background tasks or session crons.
Copilot CLI supplies its own native events. The Claude adapter skips
timestamped Copilot payloads when Copilot also loads Claude settings.
Completion messages use the latest assistant message when the hook supplies
it. Copilot's documented agentStop payload supplies a status only. The
adapter ignores unrelated notifications, shortens excerpts, redacts URLs and
common credential patterns, and neutralizes mentions. Review the information
you are willing to send before enabling delivery.

Run `scripts/setup.sh` to register the Claude project hooks. For Codex CLI
and Copilot CLI, apply the [user hook installation](../environment/MODULE.md)
you selected, and review the new registrations. The setup warnings name any
missing notification hooks. Existing agent sessions may need to restart.

Only when the user wants to send a sample, have them run
`scripts/notify.sh` test. It sends one sample to each selected backend and
reports delivery status. Hooks stay silent and continue when delivery fails.
Under `.sandbox-runtime/notify/`, recent-event hashes suppress duplicates for
90 seconds. Owner-only per-backend diagnostic files hold time and outcome.

[Claude Code hooks](https://code.claude.com/docs/en/hooks) ·
[Codex hooks](https://developers.openai.com/codex/hooks) ·
[Copilot CLI hooks](https://docs.github.com/en/copilot/reference/hooks-reference) ·
[ntfy publishing](https://docs.ntfy.sh/publish/)

## Reverse

Disable `modules.notify`, run setup, and refresh the managed user hooks or
remove the notification entries you installed manually. Archive or remove
the local destinations and optional notification state after checking that
the integrations are unused.

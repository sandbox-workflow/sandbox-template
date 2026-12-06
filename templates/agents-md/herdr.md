## Herdr agents

A Herdr agent is a separate Claude Code, Codex CLI, or GitHub Copilot CLI
session in a Herdr Core terminal. The lead assigns and verifies its work.
An in-CLI subagent runs within the originating CLI session. Use the mechanism
the user requests.

Consider a Herdr handoff when the user has decided to implement and the
current workspace is unfit for the task. Questions, reviews, and planning
alone do not trigger launches. Ask when implementation intent or the target
workspace is unclear. Follow the user's explicit launch instructions and
keep separate approvals for lifecycle and other gated actions.
{{launch_authorization}}

Before a launch batch, use the `agent-delegation` skill if adopted. Count the
lead and concurrently working Herdr agents. Plan for {{recommended_sessions}}
sessions, up to {{max_sessions}}, and queue work at the cap. Choose fewer or
lighter sessions when capacity evidence is thin. Pass the provider, model,
and effort explicitly. Start a new session with the same spec when changing
the model or effort. Use `--outlive-parent` only when the user requests it.

Write one shared spec per task under `workspaces/<ws>/tmp/<task>/`. Name the
item, scope, forbidden actions, report format, and lead terminal. Repeat the
item, scope, and forbidden actions in the first message. Record each Herdr
agent's CLI session ID in the task notes for reattachment.

Use `hc send <lead-terminal>` through the selected Core for reports and to
ask before deviating. The lead rules once and appends rulings to the spec.
Herdr agents never merge, run default-branch jobs, or refresh the sandbox
root. The lead independently verifies each report against the requested
deliverables before relaying it, then sends the verdict back. The Herdr
agent acknowledges briefly. After verification and acknowledgment, the lead
stops and removes its terminal.

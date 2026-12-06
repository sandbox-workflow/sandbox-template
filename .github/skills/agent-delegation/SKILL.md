---
name: agent-delegation
description: Choose a provider, model, effort, and launch timing for Herdr agent handoffs using quota, Core load, installed model catalogs, and sandbox policy. Read before each launch batch.
---

# Delegate work through Herdr

Use this skill when both the Herdr and delegation modules are adopted. Follow
the rendered Herdr instructions and the user's authorization before launching.

## Decide what fits

1. Run `scripts/agent-capacity.sh` from the sandbox. From outside Herdr, use
   `scripts/agent-capacity.sh capacity --lead <terminal>` to name the lead
   when it has a terminal in that Core.
2. Read working, blocked, done, and unknown counts for each provider.
   Add the lead once when the report confirms its exclusion. If the lead
   is outside the Core, include it in your local count. Check partial or
   unavailable counts before launching a batch. Count blocked tasks that
   will resume and unknown sessions that may be active conservatively.
   Use the configured recommended count and queue at the cap.
3. Compare the windows available for each provider. Prefer capacity with
   headroom over the expected task duration, considering shorter and longer
   limits and any upcoming reset. Queue work for a provider with an exhausted
   applicable window, or choose another provider. Treat stale Claude remaining
   values as upper bounds. Reduce the batch or choose lighter work when
   evidence is missing. Estimate credit and subscription windows separately.
4. Run `scripts/agent-capacity.sh models` for the installed catalogs, or pass
   one provider. Pick a model suited to the work and the lowest verified effort
   that can reasonably finish it. For each candidate run
   `scripts/agent-capacity.sh check <provider> <model> <effort>`. Obtain
   explicit user authorization for restricted models and exclude forbidden
   efforts. Confirm an unverified option through the provider's supported
   model picker and current policy, or choose a verified option. Keep quota
   availability independent of catalog and policy verification.

## Prepare and launch

Write the shared spec under `workspaces/<ws>/tmp/<task>/` before launching.
Include the work item, workspace and scope, forbidden actions, report format,
lead terminal, provider, model, effort, permission mode, and the capacity
evidence for the choice. Repeat the item, scope, and forbidden actions in
the first message. Record the terminal and CLI session ID in the spec when
available.

Use the existing provider wrappers to preserve each agent's `launch_mode`.
Use absolute wrapper paths so Core can find them independently of its PATH.
For example, pick the matching command for one authorized handoff:

```bash
sandbox-herdr-bg --name "$item" --cwd "$workspace" -- env SANDBOX_ROOT="$SANDBOX_ROOT" \
  "$SANDBOX_ROOT/scripts/bin/sandbox-claude" --model "$model" --effort "$effort" "$message"

sandbox-herdr-bg --name "$item" --cwd "$workspace" -- env SANDBOX_ROOT="$SANDBOX_ROOT" \
  "$SANDBOX_ROOT/scripts/bin/sandbox-codex" -m "$model" -c "model_reasoning_effort=$effort" "$message"

sandbox-herdr-bg --name "$item" --cwd "$workspace" -- env SANDBOX_ROOT="$SANDBOX_ROOT" \
  "$SANDBOX_ROOT/scripts/bin/sandbox-copilot" --model "$model" --effort "$effort" -i "$message"
```

Permission mode defaults to normal. Unattended normal-mode agents can
pause at permission prompts. Surface the prompt to the user and keep the
configured permission mode. Bypass is only available when configured for
the provider. Pass model and effort explicitly and keep them for the
lifetime of the session.

Use `sandbox-herdr send <terminal> <text>` (a routed `hc send`) for reports,
rulings, and acknowledgments. Verify the deliverables against the shared
spec, send the verdict, and wait for a brief acknowledgment before stopping
and removing the terminal. Recheck capacity before launching queued work.

<!-- Sandbox skill source: 322b7b4f247851fe54256a24ff6838707a630e9de6e2c07d311b93f7394bf55a -->

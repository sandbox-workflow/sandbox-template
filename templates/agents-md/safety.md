## Operation guardrails

Avoid Git clean commands that remove ignored files, forced worktree removal,
and direct recursive deletion of sandbox state. The guard hook and native
Codex rules provide best-effort UX feedback. Use the platform's permissions
and infrastructure controls to enforce authorization.

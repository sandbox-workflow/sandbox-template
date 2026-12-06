---
name: sandbox-mcp
description: Add, change, remove, or diagnose a sandbox MCP server and guide the user through OAuth in each enabled CLI.
---

Read the sandbox's [MCP module](../../../modules/mcp/MODULE.md). Confirm
the server, its public endpoint or launcher, the transport, and which agents
are enabled. Prefer browser-based OAuth over static header credentials.

1. With the user's agreement, edit the server's entry in
   [shared TOML](../../../config/sandbox.toml). For stdio, review the local
   executable and agree on a version-pinned launcher before adding it.
   Put only public arguments in TOML. Use named environment variables for
   stdio secrets and env references for header values.
2. Run the sandbox root's MCP sync script. It also renders for registered
   workspaces. Review the generated changes. Resolve name conflicts with the
   user before moving an existing server into the shared source.
3. Check from the sandbox root and from the affected workspace launch
   directory. Review project trust and each server's approval individually.
   Have the user perform OAuth in the documented CLI flow. Keep credentials
   and CLI credential stores with the user.
4. To change or remove a server, edit the shared entry and rerun sync. Restart
   the affected agents. The user can revoke old authorizations separately.
5. To diagnose, check the module and agent switches, spelling, generated files,
   launch directory, trust, approval and the server's OAuth requirements.
   Share status with secrets and headers omitted. Record the adoption decision.

<!-- Sandbox skill source: 12298b9bbd6a16a7059b8b119248dad33927fadff1c5c3878e2756ac02e55b8b -->

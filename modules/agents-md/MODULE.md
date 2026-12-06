# Shared AGENTS.md

Status: available

## Purpose

Provide one instruction file for all agents and workspace-level guidance
for each registered scope.

## Dependencies and license notes

Core and an agent that loads `AGENTS.md`. Template fragments are MIT.

## Questions

- What existing guidance should the agent preserve?
- Which conventions belong in the root, a workspace, or a project?
- Which locales and model rules should be rendered?

## Install

Enable `modules.agents_md`. Run `scripts/render-agents.sh`. The renderer
rebuilds the marked generated section from enabled fragments and leaves
local instructions outside the section intact. Move existing
agent-specific guidance into the applicable `AGENTS.md` files with the
author's consent. The workspace creator uses the workspace template.

Claude Code projects should retain the `agents-md@builtin` option
`claude-md-and-agents-md` where existing Claude files could hide
`AGENTS.md`. Store new shared instructions in `AGENTS.md`.

## Verify

Add a short local instruction outside the generated section, render again
and confirm it stays. Check the generated module and language sections.

## Remove

Disable the module and remove the marked generated section with consent.
Keep user instructions outside it and the workspace's durable guidance.

# Shared skills

Status: available

## Purpose

Keep one editable source for workspace lifecycle, environment status,
delegation, MCP configuration and custom command authoring.

## Dependencies and license notes

Core. The skills are MIT. The provider must support the Agent Skills
`SKILL.md` format.

## Questions

- Which agents will use these skills?
- Do any existing skills use the same names?

## Install

Enable `modules.skills` and run `scripts/sync-skills.sh`. Edit and review
`.agents/skills/` first. The script generates regular file copies for
`.claude/skills/` and `.github/skills/`. Commit the copies with the
source. The source checksum lets setup detect local edits to a mirrored
skill before replacing it. Preserve those edits in the canonical source
before retrying a sync. Plain files use the documented project skill
roots without requiring symlink traversal.

[Codex skills](https://learn.chatgpt.com/docs/skills) ·
[Claude Code skills](https://code.claude.com/docs/en/skills) ·
[Copilot CLI skills](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-skills)

## Verify

Run `scripts/sync-skills.sh --check` and `tests/run.sh`. From the
sandbox project, inspect discoverable skills in each installed CLI during
adoption. When working in a project that does not inherit the sandbox skill
roots, install reviewed copies in its project skill directory or the
provider's user skill directory.

## Remove

Disable the module and remove its skill directories from the three
locations after checking for local edits. Keep unrelated skills.

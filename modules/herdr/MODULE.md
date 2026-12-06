# Herdr orchestration

Status: planned

## Purpose

Manage separate agent terminals and explicit task handoffs.

## Dependencies and license notes

A current Herdr release. Herdr, herdr-core, and herdr-app are Apache-2.0. The early herdr 0.1.0 crate used AGPL-3.0-or-later. Pin and review a current release.

## Questions

Would terminal-based handoffs fit the team's work? Which terminal resources may agents use?

## Install

Record this module as deferred in `ADOPTION.md`. When available, review the controller, supported terminal layouts, and ownership of started sessions.

## Verify

When implemented, verify a local handoff, observation, and terminal cleanup.

## Remove

After adoption, stop managed terminals and remove the module's local configuration.

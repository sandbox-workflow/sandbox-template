# Hindsight memory

Status: planned

## Purpose

Keep workspace-scoped operational decisions available across agent sessions.

## Dependencies and license notes

Hindsight server (MIT). The `hindsight-coding-agents` npm tarball carries no license field or LICENSE file. Review its terms before adoption.

## Questions

Which workspaces may recall and retain memory? Where will the server and data be managed?

## Install

Record this module as deferred in `ADOPTION.md`. When available, agree on bank boundaries and retention before adding a client.

## Verify

When implemented, verify scope, recall, retention policies and opt-out settings using test content.

## Remove

After adoption, disable retention, remove local client integration, and handle retained server data under the agreed policy.

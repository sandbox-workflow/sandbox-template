# Delegation and capacity policy

Status: planned

## Purpose

Choose a provider and effort using capacity, explicit permissions, and a shared task spec.

## Dependencies and license notes

Core and the planned Herdr module. Provider terms also apply. Claude quota must come from documented statusline JSON `rate_limits`, never OAuth credentials or undocumented endpoints. The `five_hour` and `seven_day` windows use `used_percentage` and epoch-second `resets_at` for eligible Pro, Max or Ultra sessions after the first response. A window can disappear at reset.

## Questions

What load, models, efforts, and handoff permissions should be allowed?

## Install

Record this module as deferred in `ADOPTION.md`. When available, choose provider policies and complete the Herdr adoption before enabling execution.

## Verify

When implemented, verify that the selection honors model authorization and capacity limits.

## Remove

After adoption, disable automatic delegation and retain only the needed task records.

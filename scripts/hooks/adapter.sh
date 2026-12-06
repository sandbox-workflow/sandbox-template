#!/usr/bin/env bash
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
# Memory is optional context. Its hooks stay silent and succeed on any failure.
if [[ "${2:-}" == memory-* ]]; then
    [[ -z "$script_dir" ]] || python3 -B "$script_dir/../lib/memory_hook.py" "$@" 2>/dev/null
    exit 0
fi
# Preserve the client's normal permissions if the adapter cannot start.
if [[ -n "$script_dir" ]] && python3 -B "$script_dir/../lib/hooks.py" "$@"; then
    exit 0
fi
printf '{}\n'

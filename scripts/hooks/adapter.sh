#!/usr/bin/env bash
# Preserve the client's normal permissions if the adapter cannot start.
if script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)" &&
   python3 -B "$script_dir/../lib/hooks.py" "$@"; then
    exit 0
fi
printf '{}\n'

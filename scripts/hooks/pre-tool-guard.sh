#!/usr/bin/env bash
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)" || exit 0
exec "$script_dir/adapter.sh" "${1:-claude}" pre-tool

#!/usr/bin/env bash
set -euo pipefail
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
command_name="${0##*/}"
exec python3 -B "$script_dir/lib/lifecycle.py" "${command_name%.sh}" "$@"

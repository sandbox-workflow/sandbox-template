# shellcheck shell=bash
# Source this file from Bash to load the selected sandbox's environment.
_sandbox_init() {
    local script_dir exports
    script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)" || return
    exports="$("$script_dir/sandbox-env.sh")" || return
    eval "$exports"
    if "$script_dir/sandbox-env.sh" shortcuts; then
        case ":$PATH:" in
            *":$SANDBOX_ROOT/scripts/bin:"*) ;;
            *) export PATH="$SANDBOX_ROOT/scripts/bin:$PATH" ;;
        esac
    fi
}
if _sandbox_init; then
    unset -f _sandbox_init
else
    unset -f _sandbox_init
    return 1
fi

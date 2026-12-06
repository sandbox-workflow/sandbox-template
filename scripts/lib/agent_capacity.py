"""Report delegation inputs as versioned JSON, with isolated source failures."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import re
import sys

from capacity_sources import (
    Unavailable, array, claude_models, claude_quota, codex_models, codex_quota,
    copilot_models, copilot_quota, herdr_load, object_value,
)
from config import AGENTS, cli, load_config, sandbox_root

IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.+:/-]{0,127}")
QUOTA_SOURCES = {
    "claude": "statusline_snapshot",
    "codex": "codex_app_server",
    "copilot": "copilot_sdk_account_quota",
}
CATALOG_SOURCES = {
    "claude": "claude_stream_json_initialize",
    "codex": "codex_debug_models",
    "copilot": "copilot_sdk_models",
}


def unavailable(reason):
    return {"status": "unavailable", "reason": reason}


def collect(source, read):
    try:
        report = read()
    except Unavailable as error:
        report = unavailable(str(error))
    except OSError:
        report = unavailable("source_io_error")
    except (ValueError, RecursionError):
        report = unavailable("source_response_invalid")
    return {"source": source, **report}


def quota_report(root, config, lead):
    herdr = config["herdr"]
    readers = {
        "claude": lambda: claude_quota(root, config),
        "codex": lambda: codex_quota(config),
        "copilot": lambda: copilot_quota(root, config),
    }
    with ThreadPoolExecutor() as pool:
        load = pool.submit(collect, "hc_ls", lambda: herdr_load(config, lead))
        quotas = {
            provider: pool.submit(collect, QUOTA_SOURCES[provider], readers[provider])
            for provider in config["agents"]["enabled"]
        }
        return {
            "herdr": load.result(),
            "providers": {provider: future.result() for provider, future in quotas.items()},
            "policy": {key: herdr[key] for key in
                       ("ask_before_launch", "recommended_sessions", "max_sessions")},
        }


def identifier(value):
    return value if isinstance(value, str) and IDENTIFIER.fullmatch(value) else None


def model_entry(provider, raw, policy):
    raw = object_value(raw)
    authorization = {model.casefold() for model in policy["models_requiring_authorization"]}
    forbidden = set(policy["forbidden_efforts"])
    if provider == "claude":
        model = identifier(raw.get("value"))
        alias = identifier(raw.get("resolvedModel"))
        levels = array(raw.get("supportedEffortLevels"))
    elif provider == "codex":
        model = identifier(raw.get("slug"))
        alias = None
        levels = [
            object_value(level).get("effort") for level in array(raw.get("supported_reasoning_levels"))
        ]
    else:
        model = identifier(raw.get("id"))
        alias = None
        levels = array(raw.get("supportedReasoningEfforts"))
    if model is None:
        return None
    names = {name.casefold() for name in (model, alias) if name}
    efforts = list(dict.fromkeys(level for level in levels if identifier(level)))
    return {"model": model, "resolved_model": alias or model,
            "efforts": efforts, "forbidden_efforts": [effort for effort in efforts if effort in forbidden],
            "requires_authorization": bool(names & authorization)}


def catalog_report(root, config, provider):
    def read():
        if provider == "claude":
            raw = claude_models(config)
        elif provider == "codex":
            raw = codex_models(config)
        else:
            raw = copilot_models(root, config)
        models = [model_entry(provider, item, config["agents"][provider]) for item in raw]
        entries = [model for model in models if model is not None]
        if not entries:
            raise Unavailable("no_selectable_models")
        return {"status": "ok", "reason": None, "models": entries}

    return collect(CATALOG_SOURCES[provider], read)


def check_choice(root, config, args):
    provider, model, effort = args.provider, args.model, args.effort
    policy = config["agents"][provider]
    if effort in policy["forbidden_efforts"]:
        return {"status": "ok", "reason": "effort_forbidden", "decision": "forbidden"}
    catalog = catalog_report(root, config, provider)
    if catalog["status"] != "ok":
        # Preserve authorization requirements even when the installed catalog is missing.
        if model.casefold() in {name.casefold() for name in policy["models_requiring_authorization"]}:
            return {**catalog, "decision": "authorization_required"}
        return {**catalog, "decision": "unverified"}

    entries = [entry for entry in catalog["models"] if model.casefold() in
               {entry["model"].casefold(), entry["resolved_model"].casefold()}]
    if not entries:
        return {"status": "ok", "reason": "model_not_listed", "decision": "unsupported"}
    if not any(effort in entry["efforts"] for entry in entries):
        return {"status": "ok", "reason": "effort_not_listed", "decision": "unsupported"}
    if any(entry["requires_authorization"] for entry in entries):
        return {"status": "ok", "reason": "model_requires_authorization",
                "decision": "authorization_required"}
    return {"status": "ok", "reason": None, "decision": "allowed"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command")
    capacity = commands.add_parser("capacity", help="report quota and Herdr load (default)")
    capacity.add_argument("--lead", help="exclude this terminal instead of using HC_TERMINAL_ID")
    models = commands.add_parser("models", help="list selectable models and their efforts")
    models.add_argument("provider", choices=AGENTS, nargs="?")
    check = commands.add_parser("check", help="verify one model and effort against catalog and policy")
    check.add_argument("provider", choices=AGENTS)
    check.add_argument("model")
    check.add_argument("effort")
    args = parser.parse_args()

    root = sandbox_root()
    config = load_config(root)
    command = args.command or "capacity"
    enabled = config["agents"]["enabled"]
    if not config["modules"]["delegation"]:
        report = unavailable("delegation_disabled")
    elif getattr(args, "provider", None) and args.provider not in enabled:
        report = unavailable("provider_disabled")
    elif command == "capacity":
        report = quota_report(root, config, getattr(args, "lead", None))
    elif command == "models":
        providers = [args.provider] if args.provider else enabled
        with ThreadPoolExecutor() as pool:
            futures = {provider: pool.submit(catalog_report, root, config, provider)
                       for provider in providers}
            report = {"providers": {provider: future.result() for provider, future in futures.items()}}
    else:
        report = check_choice(root, config, args)
    print(json.dumps({
        "schema_version": 1, "command": command,
        "observed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        **report,
    }, sort_keys=True, allow_nan=False))
    if command == "check":
        sys.exit({"allowed": 0, "unverified": 2}.get(report.get("decision", "unverified"), 1))


if __name__ == "__main__":
    cli(main)

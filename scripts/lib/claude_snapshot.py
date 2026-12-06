"""Persist only the documented Claude statusline rate-limit fields."""

import fcntl
import json
import os
import stat
import sys
import time

from config import SCRIPT_ROOT, cli, load_config
from workspaces import directory, write_json

VERSION = 1
WINDOWS = {"five_hour": 300, "seven_day": 10080}


def snapshot_directory(root):
    return root / ".sandbox-runtime/claude-quota"


def require_private(info, is_kind, mode):
    if (not is_kind(info.st_mode) or stat.S_IMODE(info.st_mode) != mode
            or info.st_uid != os.geteuid()):
        raise ValueError("Claude quota files require private user-owned storage")


def private_file(path, flags=os.O_RDONLY):
    return os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)


def rate_windows(limits):
    result = {}
    if isinstance(limits, dict):
        for key in WINDOWS:
            item = limits.get(key)
            if not isinstance(item, dict):
                continue
            used, reset = item.get("used_percentage"), item.get("resets_at")
            if (type(used) in (int, float) and 0 <= used <= 100
                    and type(reset) is int and reset > 0):
                result[key] = {"used_percentage": used, "resets_at": reset}
    return result


def read_snapshot(root):
    if (root / ".sandbox-runtime").is_symlink():
        raise ValueError("Claude quota storage must use a real runtime directory")
    folder = snapshot_directory(root)
    require_private(folder.lstat(), stat.S_ISDIR, 0o700)
    with os.fdopen(private_file(folder / "snapshot.json"), "rb") as stream:
        require_private(os.fstat(stream.fileno()), stat.S_ISREG, 0o600)
        raw = json.loads(stream.read(4096))
    if not isinstance(raw, dict):
        raise ValueError("Invalid Claude quota snapshot")
    version, written = raw.get("schema_version"), raw.get("written_at")
    limits = raw.get("rate_limits")
    clean = rate_windows(limits)
    if (type(version) is not int or version != VERSION or type(written) is not int
            or written <= 0 or not clean or clean != limits):
        raise ValueError("Invalid Claude quota snapshot")
    return written, clean


def save_snapshot(root, limits):
    directory(root / ".sandbox-runtime", create=True)
    folder = snapshot_directory(root)
    folder.mkdir(mode=0o700, exist_ok=True)
    require_private(folder.lstat(), stat.S_ISDIR, 0o700)
    with os.fdopen(private_file(folder / "write.lock", os.O_WRONLY | os.O_CREAT), "w") as lock:
        require_private(os.fstat(lock.fileno()), stat.S_ISREG, 0o600)
        fcntl.flock(lock, fcntl.LOCK_EX)
        now = int(time.time())
        try:
            previous, observed = read_snapshot(root)
            if observed == limits and 0 <= now - previous < 60:
                return
        except (OSError, ValueError):
            pass
        write_json(folder / "snapshot.json", {
            "schema_version": VERSION, "written_at": now, "rate_limits": limits,
        }, mode=0o600)


def main():
    # This script can run from any Claude project. Use its own checkout's config.
    config = load_config(SCRIPT_ROOT)
    if not config["modules"]["delegation"] or "claude" not in config["agents"]["enabled"]:
        return
    try:
        data = json.load(sys.stdin)
    except (ValueError, OSError):
        return
    if isinstance(data, dict):
        limits = rate_windows(data.get("rate_limits"))
        if limits:
            save_snapshot(SCRIPT_ROOT, limits)


if __name__ == "__main__":
    cli(main)

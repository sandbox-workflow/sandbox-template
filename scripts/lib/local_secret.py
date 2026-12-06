"""Resolve local secret references without including them in diagnostics."""
import os
import stat

from config import ENV_NAME, SandboxError


def read_private(path, label):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as error:
        raise SandboxError(f"Cannot read {label} ({error.strerror})") from None
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) & 0o077):
            raise SandboxError(f"{label} must be a user-owned regular file without group or other access")
        return stream.read()


def resolve_secret(reference, label, *, allow_literal=False):
    if reference.startswith("env:") and ENV_NAME.fullmatch(reference[4:]):
        value = os.environ.get(reference[4:], "")
    elif reference.startswith("file:/"):
        try:
            value = read_private(reference[5:], f"The {label} file").decode()
        except UnicodeError:
            value = ""
    elif allow_literal:
        value = reference
    else:
        raise SandboxError(f"{label} must be a reference: env:NAME or file:/absolute/path")
    return value.strip()

"""Optional, deployment-owned read credential for api.github.com only.

The token itself never leaves this module: callers configure a private file and
receive an opaque handle. Host-scoped ``authorization()`` is the only way to put
it on a request, and ``api_headers()`` is used by the two pinned API readers.
No environment variable, CLI value, profile, activation record or log carries it.
"""

import os
import re
import stat
import threading
from pathlib import Path

from .check_release_publication import Mismatch

API_HOST = "api.github.com"
_MAX_TOKEN = 256
_TOKEN_SHAPE = re.compile(rb"(?:gh[pousr]_[A-Za-z0-9_]{16,240}|github_pat_[A-Za-z0-9_]{16,240})\n?\Z")
_lock = threading.Lock()
_file = None


def read_private(path):
    """Validate one explicitly configured credential file; never report its bytes."""
    from . import stable_source as pinned

    require = pinned.require
    path = Path(path).absolute()
    require(os.geteuid() != 0, "Use a non-root instance owner for the GitHub read credential")
    try:
        pinned.private_root(path.parent)
        with open(path, "rb", opener=lambda p, flags: os.open(p, flags | os.O_NOFOLLOW | os.O_NONBLOCK)) as stream:
            info = os.fstat(stream.fileno())
            require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1
                    and not info.st_mode & 0o077 and 0 < info.st_size <= _MAX_TOKEN,
                    "Use a private 0600 regular GitHub read credential file")
            raw = stream.read(_MAX_TOKEN + 1)
    except (OSError, ValueError):
        # Never include file contents, the token or an Authorization header.
        raise Mismatch("GitHub read credential file is unavailable or invalid") from None
    require(0 < len(raw) <= _MAX_TOKEN and _TOKEN_SHAPE.fullmatch(raw),
            "Expected one fine-grained GitHub read token")
    return raw.rstrip(b"\n")


def configure(path=None):
    """Bind one optional credential file for this trusted process, before any fork.

    ``None`` keeps the default anonymous access exactly as before. An explicitly
    configured file that is missing or invalid stops the caller with a Mismatch;
    it never silently falls back to anonymous requests.
    """
    global _file
    with _lock:
        if path is not None:
            read_private(path)
        _file = Path(path).absolute() if path is not None else None
    return _file is not None


def configured():
    with _lock:
        return _file


def reload():
    """Recheck the configured file on every discovery poll.

    A credential that has become missing, unreadable, wrongly owned, loose or
    malformed must make checking unavailable; never drop back to anonymous reads.
    """
    path = configured()
    if path is not None:
        read_private(path)
    return path is not None


def authorization(host):
    """Return the Authorization value only for exactly ``api.github.com``."""
    if host != API_HOST:
        return None
    path = configured()
    if path is None:
        return None
    token = read_private(path)
    return b"Bearer " + token


def api_headers(headers, host=API_HOST):
    """Attach the bearer header only to ``api.github.com`` requests."""
    value = authorization(host)
    if value is not None:
        headers["Authorization"] = value
    return headers

"""Stdlib-only bounds shared by the bootstrap Worker and control plane."""
import re

MAX_PATHS = 32
MAX_TEXT_BYTES = 32 * 1024
MAX_BODY = 512 * 1024
OID = r"^[0-9a-f]{40}$"
DIGEST = r"^[0-9a-f]{64}$"


def valid_path(value: str) -> bool:
    """Configured file names only; no shell escapes, ancestor, metadata, or common secret files."""
    if (not isinstance(value, str) or len(value.encode("utf-8")) > 320
            or not value or any(ord(c) < 32 or ord(c) == 127 or c == "\\" for c in value)):
        return False
    parts = value.split("/")
    return all(p not in ("", ".", "..") and not p.startswith(".")
               and not re.search(r"(?:^|[-_.])(secrets?|credentials?|id_rsa|id_ed25519)(?:$|[-_.])|\.(?:pem|pfx|ppk|key|p12)$",
                                 p, re.IGNORECASE) for p in parts)


def valid_paths(paths) -> bool:
    return (isinstance(paths, (tuple, list)) and len(paths) <= MAX_PATHS
            and all(valid_path(path) for path in paths) and len(set(paths)) == len(paths))

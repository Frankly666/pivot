"""Verify content-addressed reports at the point of use."""
from hashlib import file_digest
import re


def verified_blob(root, digest):
    if not root or not re.fullmatch(r"[0-9a-f]{64}", digest):
        return False
    path = root / digest
    try:
        if path.is_symlink() or not path.is_file() or not path.stat().st_size:
            return False
        with path.open("rb") as stream:
            return file_digest(stream, "sha256").hexdigest() == digest
    except OSError:
        return False

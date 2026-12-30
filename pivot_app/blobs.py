from hashlib import sha256
import re

DIGEST = re.compile(r"[0-9a-f]{64}")


def verified_blob(root, digest):
    if not root or not DIGEST.fullmatch(digest):
        return False
    path = root / digest
    try:
        if path.is_symlink() or not path.is_file():
            return False
        with path.open("rb") as stream:
            preview = stream.read(65536)
            checksum = sha256(preview)
            for chunk in iter(lambda: stream.read(65536), b""):
                checksum.update(chunk)
            return preview if checksum.hexdigest() == digest else False
    except OSError:
        return False

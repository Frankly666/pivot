"""Prepare an unsigned profile draft for offline administrator review. Never installs it."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import sys
from tempfile import NamedTemporaryFile

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pivot_release_update.managed import GITHUB_SOURCE, HOST_FIELDS, _decode_profile
from pivot_release_update.manifest import UpdateError, canonical_json, digest, strict_object


def _read(path, limit):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not 0 < info.st_size <= limit:
            raise UpdateError("invalid provisioning input")
        raw = os.read(fd, limit + 1)
        if len(raw) != info.st_size:
            raise UpdateError("provisioning input changed")
        return raw
    finally:
        os.close(fd)


def _pinned_key(path, expected):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat, load_pem_public_key
    from cryptography.exceptions import UnsupportedAlgorithm

    pem = _read(path, 2048)
    if hashlib.sha256(pem).hexdigest() != digest(expected):
        raise UpdateError("untrusted public key")
    try:
        key = load_pem_public_key(pem)
    except (ValueError, UnsupportedAlgorithm) as error:
        raise UpdateError("invalid public key") from error
    if (not isinstance(key, Ed25519PublicKey)
            or key.public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo) != pem):
        raise UpdateError("expected one canonical Ed25519 public key")
    return key.public_bytes_raw().hex()


def prepare(host_file: Path, public_key: Path, fingerprint: str, output: Path) -> str:
    """Bind a separately approved public key to this pre-provisioned host, with no I/O over the network."""
    host = json.loads(_read(host_file, 8192), object_pairs_hook=strict_object)
    if not isinstance(host, dict) or host.keys() != HOST_FIELDS:
        raise UpdateError("only host identity fields are allowed")
    raw = canonical_json(dict(host, v=2, source=GITHUB_SOURCE, raw_key=_pinned_key(public_key, fingerprint)))
    if len(raw) > 8192:
        raise UpdateError("release profile is too large")
    _decode_profile(raw)

    directory = output.parent
    info = directory.stat()
    if (not output.is_absolute() or directory.resolve(strict=True) != directory
            or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700):
        raise UpdateError("choose a private operator directory")
    with NamedTemporaryFile(dir=directory, prefix=".profile-") as draft:
        draft.write(raw)
        draft.flush()
        os.fsync(draft.fileno())
        # Atomic no-replace, including existing symlinks. Only the explicit draft survives.
        os.link(draft.name, output, follow_symlinks=False)
    return hashlib.sha256(raw).hexdigest()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--host", type=Path, required=True, help="site facts only; no release URL, key or token")
    parser.add_argument("--public-key", type=Path, required=True, help="approved Ed25519 public PEM")
    parser.add_argument("--public-key-sha256", required=True, help="independently approved PEM SHA-256")
    parser.add_argument("--output", type=Path, required=True, help="new absolute path in a 0700 directory")
    args = parser.parse_args(argv)
    try:
        print(prepare(args.host, args.public_key, args.public_key_sha256, args.output))
        return 0
    except (UpdateError, OSError, ImportError, ValueError, RecursionError):
        print("Profile not prepared. Check the approved public key, host fields and new output path.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

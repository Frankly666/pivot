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

from pivot_release_update.managed import GITHUB_SOURCE, HOST_FIELDS, NATIVE_SOURCE, _decode_profile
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
    return _draft(host_file, output, v=2, source=GITHUB_SOURCE, raw_key=_pinned_key(public_key, fingerprint))


def prepare_native(host_file, gh, gh_sha256, trusted_root, trusted_root_sha256, output):
    """Prepare a v3 draft from explicitly pinned, admin-owned material, without executing it."""
    from pivot_release_update.github_native import pivot
    try:
        for path, expected, maximum in ((gh, gh_sha256, 256*pivot.MIB),
                                         (trusted_root, trusted_root_sha256, 2*pivot.MIB)):
            with pivot.regular(path, admin=True, maximum=maximum) as (_, info):
                if info["sha256"] != digest(expected):
                    raise UpdateError("untrusted verifier or root")
    except pivot.Blocked as exc:
        raise UpdateError("untrusted verifier or root") from exc
    return _draft(host_file, output, v=3, source=NATIVE_SOURCE, gh=str(gh), gh_sha256=gh_sha256,
                  trusted_root=str(trusted_root), trusted_root_sha256=trusted_root_sha256)


def _draft(host_file, output, **trust):
    host = json.loads(_read(host_file, 8192), object_pairs_hook=strict_object)
    if not isinstance(host, dict) or host.keys() != HOST_FIELDS:
        raise UpdateError("only host identity fields are allowed")
    raw = canonical_json(dict(host, **trust))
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
    parser.add_argument("--public-key", type=Path, help="approved Ed25519 public PEM")
    parser.add_argument("--public-key-sha256", help="independently approved PEM SHA-256")
    parser.add_argument("--output", type=Path, required=True, help="new absolute path in a 0700 directory")
    parser.add_argument("--github-immutable", action="store_true", help="native v3; no legacy public key")
    parser.add_argument("--gh", type=Path)
    parser.add_argument("--gh-sha256")
    parser.add_argument("--trusted-root", type=Path)
    parser.add_argument("--trusted-root-sha256")
    args = parser.parse_args(argv)
    legacy = (args.public_key, args.public_key_sha256)
    native = (args.gh, args.gh_sha256, args.trusted_root, args.trusted_root_sha256)
    required, excluded = (native, legacy) if args.github_immutable else (legacy, native)
    if not all(required) or any(x is not None for x in excluded):
        parser.error("one complete trust configuration required; modes cannot be mixed")
    try:
        if args.github_immutable:
            print(prepare_native(args.host, *native, args.output))
        else:
            print(prepare(args.host, *legacy, args.output))
        return 0
    except (UpdateError, OSError, ImportError, ValueError, RecursionError):
        print("Profile not prepared. Check the approved trust material, host fields and new output path.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

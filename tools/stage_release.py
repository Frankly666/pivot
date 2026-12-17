"""Stage an explicitly pinned immutable Release's source into an inactive dir.

Run with `python -m tools.stage_release --tag vX.Y.Z --commit <40hex>` (and
optionally `--source-channel test`). The tag and full commit SHA are supplied by
the caller after independently reading GitHub; there is no committed pin, public
key or digest file. The Release asset's GitHub-reported digest is checked, but
the real authority is the exact Git tree of that commit. This module never
activates or starts a service.

The read-only primitives, private-root rules and compatibility helpers used by
the rest of the trusted foundation live in `tools/stable_source.py`.
"""

import argparse
import json
import os
import platform
import re
import shutil
import tarfile
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import stable_source as pinned
from . import github_read_credential as credential
from .check_release_publication import Mismatch, REPO, REPO_ID, invalid_constant, unique_object

# Maintainer/foundation modules import these constants from stage_release.
__all__ = ["CDN", "LIMIT", "MAX_FEED", "MAX_ARCHIVE", "CHUNK", "HEX", "SIDECARS", "FIELDS",
           "REPO", "REPO_ID", "invalid_constant", "unique_object", "require", "positive",
           "canonical", "version", "private_root", "response", "chunks", "cdn_path",
           "discover", "stage", "main", "configure_read_credential", "read_credential_configured"]

CDN = pinned.CDN
LIMIT = 2 * 1024 * 1024
MAX_FEED = 512 * 1024
MAX_ARCHIVE = pinned._MAX_ARCHIVE
CHUNK = pinned.CHUNK
HEX = re.compile("[a-f0-9]{64}")
# Offline maintainer preparation tools still use the old unsigned draft's
# sidecar and field contract; they do not consume the pinned download path.
SIDECARS = {
    "compatibility_b64": ("pivot_app/release_compat.json", 32768),
    "foundation_b64": ("pivot_app/release_base.json", 32768),
    "notes_b64": ("pivot_app/release_notes.json", 16384),
}
FIELDS = set("""
    v version channel build_id sequence schema os arch worker_protocol updater_protocol
    published_at expires_at archive_size archive_sha256 files
""".split())
# Aliases used by other trusted foundation modules for their local checks.
require = pinned.require
positive = pinned.positive
canonical = pinned.canonical
response = pinned.response
chunks = pinned.chunks
cdn_path = pinned.cdn_path
private_root = pinned.private_root
version = pinned.version
# The trusted launcher binds an optional deployment-owned api.github.com read
# credential before any child process starts; nothing here takes it from argv.
configure_read_credential = credential.configure
read_credential_configured = credential.configured


def unpack(field, limit):
    import base64

    require(type(field) is str, "Missing release field")
    data = base64.b64decode(field, validate=True)
    require(0 < len(data) <= limit and base64.b64encode(data).decode() == field,
            "Invalid encoded release field")
    return data


def valid_now(manifest):
    def timestamp(s):
        require(type(s) is str and re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", s),
            "Invalid release date")
        return datetime.fromisoformat(s)

    start, end = map(timestamp, (manifest["published_at"], manifest["expires_at"]))
    require(start <= datetime.now(timezone.utc) < end and end - start <= timedelta(days=30),
            "Release is not current")


def discover(*, tag, commit, channel=None):
    """Verify the explicit immutable Release and its exact source archive metadata."""
    from . import source_release_monitor as discovery

    tag, commit, channel = pinned.live_pin(tag, commit, channel)
    tag, commit, release = pinned.release_identity(tag, commit, channel)
    name, size, digest = pinned.archive_identity(release, tag, commit, channel)
    return {"tag": tag, "commit": commit, "asset": name, "source_channel": discovery.source_channel(),
            "archive_size": size, "archive_sha256": digest}


def stage(root, *, tag, commit, channel=None):
    """Return a fresh inactive checkout of the explicitly pinned Release source."""
    require(platform.system() == "Linux" and platform.machine() in ("x86_64", "amd64"),
            "Expected Linux x86_64")
    root = private_root(root)
    tag, commit, release = pinned.release_identity(tag, commit, channel)
    name, size, digest = pinned.archive_identity(release, tag, commit, channel)
    directory = Path(tempfile.mkdtemp(prefix=".staging-", dir=root))
    try:
        with pinned.download_archive(tag, name, size, digest, directory) as archive:
            pinned.extract_source(archive, directory / "payload")
            archive.seek(0)
            blobs = pinned.archive_blobs(archive)
        pinned.checkout(directory / "payload", tag, commit, channel)
        require(pinned.git_blobs(directory / "payload", commit) == blobs,
                "Source archive differs from the pinned commit")
        (directory / "identity.json").write_bytes(json.dumps(
            {"tag": tag, "commit": commit, "asset": name,
             "archive_sha256": digest}, sort_keys=True, separators=(",", ":")).encode("ascii"))
        (directory / "identity.json").chmod(0o600)
        inactive = root / ("inactive-" + directory.name.removeprefix(".staging-"))
        require(not os.path.lexists(inactive), "Inactive path already exists")
        directory.rename(inactive)
        return {"state": "staged", "directory": str(inactive), "tag": tag, "commit": commit,
                "archive_sha256": digest}
    except BaseException:
        if directory.exists():
            shutil.rmtree(directory)
        raise


def main(argv=None):
    from . import source_release_monitor as discovery

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True, help="Existing private staging directory (0700)")
    parser.add_argument("--tag", required=True, help="Exact independently read vX.Y.Z Release tag")
    parser.add_argument("--commit", required=True, help="Full 40-hex annotated-tag commit")
    parser.add_argument("--source-channel", choices=(discovery.STABLE, discovery.TEST),
                        default=discovery.STABLE,
                        help="stable: official stable Release (default); test: same-repo prerelease")
    args = parser.parse_args(argv)
    try:
        discovery.bind_source_channel(args.source_channel)
        result = stage(args.root, tag=args.tag, commit=args.commit, channel=args.source_channel)
    except Mismatch as err:
        parser.exit(2, f"{err}\n")
    except (OSError, ValueError, RecursionError, tarfile.TarError):
        parser.exit(2, "Could not stage the explicitly pinned source release\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()

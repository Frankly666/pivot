"""Canonical GitHub Actions proof + immutable Release, no login or fallback.

This runs only in the protected controller checkout. The Web app cannot select
a different repo, feed, trust policy or verifier.
"""
from contextlib import contextmanager
from dataclasses import dataclass, replace
import hashlib
import http.client
import importlib.util
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from threading import RLock, local
from time import monotonic

from .control import RELEASE_BASIS
from .discovery import COMPAT_PATH
from .manifest import (UpdateError, _parse_authenticated, canonical_json, digest)
from .notes import NOTES_PATH

# The controller's protected copy is independent of both app_base and release slots.
spec = importlib.util.spec_from_file_location(
    "pivot_verified_bootstrap", Path(__file__).resolve().parents[1] / "install/pivot.py")
pivot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pivot)


@dataclass(frozen=True)
class Observation:
    identity: tuple
    index: bytes
    proof: bytes
    asset: dict
    policy: tuple


def _identity(release):
    pivot.require(release["draft"] is False and release["prerelease"] is False
                  and release["immutable"] is True and pivot.matches("v" + pivot.VERSION, release["tag_name"]),
                  "不是正式不可变发行。")
    return (release["id"], release["tag_name"], release["html_url"], release["published_at"],
            pivot.asset_ids(release))


class NativeSource:
    """Poll one small public endpoint per unchanged release. Always recheck on confirmation."""
    def __init__(self, policy, *, now):
        self.policy, self._now = policy, now
        self._lock = RLock()
        self._local, self._cache = local(), None
        self._after = 0.0

    @contextmanager
    def _check(self):
        with self._lock:
            if monotonic() < self._after:
                raise UpdateError("GitHub cooldown active")
            try:
                yield
            except pivot.Throttled as error:
                self._after = monotonic() + max(60, error.seconds)
                raise UpdateError("GitHub rate limited") from None
            except (pivot.Blocked, OSError, TypeError, ValueError, KeyError, RecursionError, AttributeError,
                    IndexError, OverflowError, http.client.HTTPException, subprocess.SubprocessError) as error:
                raise UpdateError("cannot verify GitHub release") from error

    @staticmethod
    def _pins(policy):
        return (policy.gh, policy.gh_sha256, policy.trusted_root, policy.trusted_root_sha256)

    def read_manifest(self, *, force=False):
        self._local.seen = None
        with self._check():
            latest = pivot._metadata("/releases/latest")
            identity = _identity(latest)
            pins = self._pins(self.policy)
            seen = self._cache
            if force or seen is None or seen.identity != identity or seen.policy != pins:
                with TemporaryDirectory(prefix=".pivot-proof-") as tmp:
                    _, raw, proof, _, asset = pivot.native_release(self.policy, Path(tmp), latest)
                seen = Observation(identity, raw, proof, asset, pins)
                self._cache = seen
            self._local.seen = seen
            return seen.index, seen.proof

    def _seen(self):
        seen = getattr(self._local, "seen", None)
        if seen is None or seen.policy != self._pins(self.policy):
            raise UpdateError("missing current GitHub proof")
        return seen

    def authenticate(self, raw, proof, *, now, apply=False):
        """Only an exact observation produced by the pinned verifier on this thread is admissible."""
        with self._check():
            seen = self._seen()
            if (raw, proof) != (seen.index, seen.proof):
                raise UpdateError("unbound GitHub proof")
            if apply:
                if _identity(pivot._metadata("/releases/latest")) != seen.identity:
                    raise UpdateError("release changed before activation")
                doc = pivot.verified_index(self.policy, raw, proof)
            else:
                doc = json.loads(raw)
            manifest = _parse_authenticated(canonical_json(doc["manifest"]), now=now, native=True)
            # Bind confirmation, journal and replay to *all* metadata, not only the payload.
            fingerprint = hashlib.sha256(raw + b"\0" + proof).hexdigest()
            return replace(manifest, fingerprint=fingerprint)

    def assert_current(self, manifest):
        """Last check in maintenance. An activating or installed slot must never depend on the network."""
        with self._check():
            seen = self._seen()
            if (self.authenticate(seen.index, seen.proof, now=self._now()) != manifest
                    or _identity(pivot._metadata("/releases/latest")) != seen.identity):
                raise UpdateError("release withdrawn before opening writes")

    def _metadata(self, checksum, names):
        seen = self._seen()
        doc = json.loads(seen.index)
        for filename, field in names:
            raw = canonical_json(doc[field])
            if doc["manifest"]["files"][filename] == digest(checksum) == pivot.sha(raw):
                return raw
        raise UpdateError("unbound release metadata")

    def read_compatibility(self, checksum):
        return self._metadata(checksum, ((COMPAT_PATH, "compat"), (RELEASE_BASIS, "foundation")))

    def read_notes(self, checksum):
        return self._metadata(checksum, ((NOTES_PATH, "notes"),))

    @contextmanager
    def open_archive(self, manifest):
        seen = self._seen()
        if self.authenticate(seen.index, seen.proof, now=self._now()) != manifest:
            raise UpdateError("unexpected native update archive")
        with self._check():
            with pivot._asset_stream(seen.asset) as stream:
                yield stream
            if _identity(pivot._metadata("/releases/latest")) != seen.identity:
                raise UpdateError("release withdrawn or superseded during download")

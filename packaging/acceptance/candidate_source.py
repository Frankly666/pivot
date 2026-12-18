"""Acceptance-only source for one proven, still-unpublished protected tag build.

This module is not installed as part of the product package and is never
selected by ``managed.release_source``. It mirrors ``NativeSource``'s trust
checks for the exact four artifacts of one GitHub Actions run while reading
the bytes from a locally staged, root-protected acceptance directory.
"""
from contextlib import contextmanager
from dataclasses import replace
import hashlib
import http.client
import os
from pathlib import Path
import re
import stat
from threading import RLock

from pivot_release_update.control import RELEASE_BASIS
from pivot_release_update.discovery import COMPAT_PATH
from pivot_release_update.github_native import NativeSource, pivot
from pivot_release_update.manifest import UpdateError, _parse_authenticated, canonical_json
from pivot_release_update.notes import NOTES_PATH


OWNER_UID = 0


class CandidateSource(NativeSource):
    """Verify a local candidate with the same index, attestation and tag policy."""

    def __init__(self, policy, directory, *, tag, commit, tree, now):
        self.policy = policy
        self._now = now
        self.directory = Path(directory)
        self._expected = (tag, commit, tree)
        # Only the isolated runner starts this transient unit and supplies the approved ID.
        self._run_id = int(os.environ.get("PIVOT_ACCEPTANCE_RUN_ID", "0"))
        self._request_id = os.environ.get("PIVOT_ACCEPTANCE_REQUEST_ID")
        self._evidence = os.environ.get("PIVOT_ACCEPTANCE_EVIDENCE")
        if (self._request_id is None) != (self._evidence is None):
            raise UpdateError("incomplete isolated acceptance evidence configuration")
        if self._request_id is not None and not re.fullmatch(r"[0-9a-f]{64}", self._request_id):
            raise UpdateError("invalid isolated acceptance request id")
        self._tag_checked = None
        self._verified = None
        self._artifacts = {}
        self._lock = RLock()

    @staticmethod
    def _pins(policy):
        return (policy.gh, policy.gh_sha256, policy.trusted_root, policy.trusted_root_sha256)

    @staticmethod
    def _read(directory, name, maximum):
        with pivot.regular(directory / name, admin=True, maximum=maximum) as (fd, info):
            with os.fdopen(os.dup(fd), "rb") as stream:
                raw = stream.read(maximum + 1)
        if len(raw) != info["size"] or pivot.sha(raw) != info["sha256"]:
            raise UpdateError("candidate artifact changed while reading")
        return raw, info

    @staticmethod
    def _signature(info):
        return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns,
                info.st_mode, info.st_uid, info.st_gid, info.st_nlink)

    @staticmethod
    def _stat(directory, name, maximum):
        info = (directory / name).lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != OWNER_UID or info.st_mode & 0o6000
                or info.st_mode & 0o022 or info.st_nlink != 1
                or not 0 < info.st_size <= maximum):
            raise UpdateError("candidate artifact is not an independent protected file")
        return CandidateSource._signature(info), info.st_size

    @staticmethod
    def _measure(directory, name, maximum):
        with pivot.regular(directory / name, admin=True, maximum=maximum) as (fd, info):
            signature = CandidateSource._signature(os.fstat(fd))
        return signature, info["size"], info["sha256"]

    def _record_bad_package(self, name, expected_size, expected_sha256, observed_size, observed_sha256):
        if self._evidence is None:
            return
        path = Path(self._evidence)
        if (not path.is_absolute() or path.name != "acceptance-bad-package.json"
                or self._run_id <= 0 or self._request_id is None):
            raise UpdateError("invalid isolated acceptance evidence destination")
        document = {
            "schema": "pivot-bad-candidate-v1",
            "request_id": self._request_id,
            "run_id": self._run_id,
            "tag": self._expected[0],
            "commit": self._expected[1],
            "tree": self._expected[2],
            "artifact": name,
            "expected_size": expected_size,
            "observed_size": observed_size,
            "expected_sha256": expected_sha256,
            "observed_sha256": observed_sha256,
        }
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        try:
            descriptor = os.open(path, flags, 0o600)
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(canonical_json(document))
                stream.flush()
                os.fsync(stream.fileno())
        except OSError as error:
            raise UpdateError("cannot record rejected candidate evidence") from error

    def _verify(self, *, deep=False):
        try:
            directory = self.directory
            if (not directory.is_absolute() or directory.resolve(strict=True) != directory
                    or not directory.is_dir()):
                raise UpdateError("candidate directory is not an independent absolute directory")
            directory_info = directory.lstat()
            if (not stat.S_ISDIR(directory_info.st_mode) or directory_info.st_uid != OWNER_UID
                    or directory_info.st_mode & 0o022):
                raise UpdateError("candidate directory is not root-controlled and non-writable")
            raw, _ = self._read(directory, pivot.INDEX, pivot.MIB)
            proof, _ = self._read(directory, pivot.BUNDLE, 2 * pivot.MIB)
            tag, commit, tree = self._expected
            verified = (raw, proof, tag, commit, tree)
            if self._verified is None or self._verified[0] != verified:
                doc = pivot.verified_index(self.policy, raw, proof,
                                           expected=(tag[1:], commit, tree), candidate=True,
                                           approved_run=self._run_id)
                self._verified = (verified, doc)
            else:
                doc = self._verified[1]
                # The signature is immutable; live run status can change even for unchanged bytes.
                pivot.current_candidate_run(pivot._metadata, self._run_id, tag, commit)
            update = doc["manifest"]["archive_sha256"] + ".tar"
            expected = {pivot.INDEX, pivot.BUNDLE, doc["source_name"], update}
            if {item.name for item in directory.iterdir()} != expected:
                raise UpdateError("candidate directory must contain exactly four artifacts")
            artifacts = (
                (doc["source_name"], doc["source_size"], doc["source_sha256"], pivot.SOURCE_LIMIT),
                (update, doc["manifest"]["archive_size"],
                 doc["manifest"]["archive_sha256"], 512 * pivot.MIB),
            )
            for name, size, checksum, maximum in artifacts:
                signature, observed_size = self._stat(directory, name, maximum)
                cached = self._artifacts.get(name)
                if deep or cached is None or cached[0] != signature:
                    signature, observed_size, checksum_now = self._measure(directory, name, maximum)
                    cached = self._artifacts[name] = (signature, observed_size, checksum_now)
                if (observed_size, cached[2]) != (size, checksum):
                    self._record_bad_package(name, size, checksum, observed_size, cached[2])
                    raise UpdateError("candidate artifact does not match its proven index")
            identity = (doc["tag"], doc["commit"], doc["tree"])
            if deep or self._tag_checked != identity:
                pivot.native_tag(doc)
                self._tag_checked = identity
            return raw, proof, doc, update
        except UpdateError:
            raise
        except (pivot.Blocked, OSError, ValueError, TypeError, KeyError, RecursionError,
                AttributeError, IndexError, OverflowError, UnicodeError,
                http.client.HTTPException) as error:
            raise UpdateError("cannot verify isolated candidate") from error

    def read_manifest(self, *, force=False):
        with self._lock:
            raw, proof, _, _ = self._verify(deep=force)
        return raw, proof

    def authenticate(self, raw, proof, *, now, apply=False):
        with self._lock:
            current, current_proof, doc, _ = self._verify(deep=apply)
            if (raw, proof) != (current, current_proof):
                raise UpdateError("unbound candidate proof")
        manifest = _parse_authenticated(canonical_json(doc["manifest"]), now=now, native=True)
        fingerprint = hashlib.sha256(raw + b"\0" + proof).hexdigest()
        return replace(manifest, fingerprint=fingerprint)

    def assert_current(self, manifest):
        with self._lock:
            raw, proof, _, _ = self._verify()
            if self.authenticate(raw, proof, now=self._now(), apply=True) != manifest:
                raise UpdateError("candidate changed before opening writes")

    def _metadata(self, checksum, names):
        with self._lock:
            _, _, doc, _ = self._verify()
        for filename, field in names:
            raw = canonical_json(doc[field])
            if (pivot.matches(pivot.SHA, checksum)
                    and doc["manifest"]["files"][filename] == pivot.sha(raw) == checksum):
                return raw
        raise UpdateError("unbound candidate metadata")

    def read_compatibility(self, checksum):
        return self._metadata(checksum, ((COMPAT_PATH, "compat"), (RELEASE_BASIS, "foundation")))

    def read_notes(self, checksum):
        return self._metadata(checksum, ((NOTES_PATH, "notes"),))

    @contextmanager
    def open_archive(self, manifest):
        with self._lock:
            raw, proof, _, _ = self._verify()
            if self.authenticate(raw, proof, now=self._now(), apply=True) != manifest:
                raise UpdateError("unexpected candidate update archive")
        with pivot.regular(self.directory / (manifest.archive_sha256 + ".tar"),
                           admin=True, maximum=512 * pivot.MIB) as (fd, info):
            if (info["size"], info["sha256"]) != (manifest.archive_size, manifest.archive_sha256):
                raise UpdateError("candidate Web artifact changed before download")
            with os.fdopen(os.dup(fd), "rb") as stream:
                yield stream

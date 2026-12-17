"""Fixed, unauthenticated-by-account GitHub transport for signed public releases."""

from base64 import b64decode, b64encode
from binascii import Error as Base64Error
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from email.utils import parsedate_to_datetime
from hashlib import sha256
from http.client import HTTPException
import json
from pathlib import Path
import re
import ssl
from threading import Lock, local
from time import monotonic
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPSHandler, HTTPErrorProcessor, ProxyHandler, Request, build_opener

from .artifact import MAX_COMPATIBILITY
from .control import RELEASE_BASIS
from .discovery import COMPAT_PATH
from .manifest import (
    MAX_ARCHIVE, MAX_MANIFEST, Manifest, UpdateError, authenticate, canonical_json, digest,
    strict_object, version_order,
)
from .notes import MAX_NOTES, NOTES_PATH

_REPOSITORY = "Frankly666/pivot-agent-console"
_REPOSITORY_ID = "1487027785"
FEED_URL = f"https://raw.githubusercontent.com/{_REPOSITORY}/refs/heads/release-channel/stable/feed.json"
MAX_FEED = 512 * 1024
_ASSETS = f"https://github.com/{_REPOSITORY}/releases/download"
_CDN = "release-assets.githubusercontent.com"
_CDN_PATH = re.compile(rf"/github-production-release-asset/{_REPOSITORY_ID}/[A-Za-z0-9_-]{{1,128}}")
_FIELDS = (
    ("manifest_b64", "raw_manifest", MAX_MANIFEST),
    ("signature_b64", "raw_signature", 64),
    ("compatibility_b64", "raw_compat", MAX_COMPATIBILITY),
    ("foundation_b64", "raw_foundation", MAX_COMPATIBILITY),
    ("notes_b64", "raw_notes", MAX_NOTES),
)


@dataclass(frozen=True)
class FeedEnvelope:
    raw_manifest: bytes
    raw_signature: bytes
    raw_compat: bytes
    raw_foundation: bytes
    raw_notes: bytes


def _check_blob(key: str, data: bytes, limit: int) -> None:
    if type(data) is not bytes or not 0 < len(data) <= limit or (key == "signature_b64" and len(data) != limit):
        raise UpdateError("GitHub release feed field size invalid")


def encode_feed(raw_manifest: bytes, raw_signature: bytes, raw_compat: bytes,
                raw_foundation: bytes, raw_notes: bytes) -> bytes:
    """Pack exact bytes; this codec does not sign or authorize a release."""
    envelope = FeedEnvelope(raw_manifest, raw_signature, raw_compat, raw_foundation, raw_notes)
    fields = {"v": 1}
    for key, member, limit in _FIELDS:
        data = getattr(envelope, member)
        _check_blob(key, data, limit)
        fields[key] = b64encode(data).decode("ascii")
    raw = canonical_json(fields)
    if len(raw) > MAX_FEED:
        raise UpdateError("GitHub release feed too large")
    return raw


def decode_feed(raw: bytes) -> FeedEnvelope:
    if type(raw) is not bytes or not 0 < len(raw) <= MAX_FEED:
        raise UpdateError("GitHub release feed size invalid")
    try:
        doc = json.loads(raw.decode("ascii"), object_pairs_hook=strict_object)
    except (ValueError, RecursionError) as exc:
        raise UpdateError("invalid GitHub release feed JSON") from exc
    if (type(doc) is not dict or doc.keys() != {"v", *(key for key, _, _ in _FIELDS)}
            or type(doc["v"]) is not int or doc["v"] != 1
            or any(type(doc[key]) is not str for key, _, _ in _FIELDS)
            or canonical_json(doc) != raw):
        raise UpdateError("invalid GitHub release feed shape")
    fields = {}
    for key, member, limit in _FIELDS:
        encoded = doc[key]
        if len(encoded) > ((limit + 2) // 3) * 4:
            raise UpdateError("GitHub release feed field size invalid")
        try:
            data = b64decode(encoded, validate=True)
        except (Base64Error, ValueError) as exc:
            raise UpdateError("invalid GitHub release feed encoding") from exc
        _check_blob(key, data, limit)
        if b64encode(data).decode("ascii") != encoded:
            raise UpdateError("invalid GitHub release feed encoding")
        fields[member] = data
    return FeedEnvelope(**fields)


class _ReturnStatus(HTTPErrorProcessor):
    def http_response(self, request, response):
        # Do not let urllib dispatch 30x to its redirect parser before our policy.
        return response

    https_response = http_response


def _content_length(response, limit: int, *, exact: int | None = None) -> int | None:
    if response.status != 200 or response.headers.get_all("Content-Encoding", []) not in ([], ["identity"]):
        raise UpdateError("unexpected GitHub release response")
    values = response.headers.get_all("Content-Length", [])
    if not values:
        return None
    if len(values) != 1 or not re.fullmatch(r"[0-9]{1,10}", values[0]):
        raise UpdateError("invalid GitHub release content length")
    size = int(values[0])
    if size > limit or (exact is not None and size != exact):
        raise UpdateError("GitHub release content length mismatch")
    return size


def _cdn_location(response) -> str:
    values = response.headers.get_all("Location", [])
    if len(values) != 1:
        raise UpdateError("GitHub release asset redirect refused")
    value = values[0]
    if not 0 < len(value) <= 8192 or any(not 32 < ord(ch) < 127 or ch == "\\" for ch in value):
        raise UpdateError("GitHub release asset redirect refused")
    try:
        target = urlsplit(value)
    except ValueError:
        raise UpdateError("GitHub release asset redirect refused") from None
    if (not value.startswith(f"https://{_CDN}/") or target.netloc != _CDN or "#" in value
            or not _CDN_PATH.fullmatch(target.path)):
        raise UpdateError("GitHub release asset redirect refused")
    return value  # Preserve the short-lived CDN query verbatim; do not log it.


class GitHubSource:
    """One fixed public repository; caller supplies the independent release trust key."""

    def __init__(self, *, public_key: bytes, now: Callable[[], datetime]):
        if type(public_key) is not bytes or len(public_key) != 32:
            raise UpdateError("GitHub releases need a trusted Ed25519 public key")
        self._key, self._now = public_key, now
        # Keep TLS verification without ambient SSLKEYLOGFILE or CA overrides.
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        roots = ssl.get_default_verify_paths()
        cafile = roots.openssl_cafile if roots.openssl_cafile and Path(roots.openssl_cafile).is_file() else None
        capath = roots.openssl_capath if roots.openssl_capath and Path(roots.openssl_capath).is_dir() else None
        if not (cafile or capath):
            raise UpdateError("approved system CA store unavailable")
        try:
            context.load_verify_locations(cafile=cafile, capath=capath)
        except OSError:
            raise UpdateError("approved system CA store unavailable") from None
        self._opener = build_opener(ProxyHandler({}), HTTPSHandler(context=context), _ReturnStatus())
        self._snapshot = local()
        self._cooldown = Lock()
        self._retry_at = 0.0

    def _rate_limited(self, response) -> None:
        wait = 60.0
        values = response.headers.get_all("Retry-After", [])
        if len(values) == 1 and len(values[0]) <= 64:
            value = values[0]
            if re.fullmatch(r"[0-9]{1,12}", value):
                wait = max(wait, int(value))
            else:
                try:
                    wait = max(wait, (parsedate_to_datetime(value) - self._now()).total_seconds())
                except (TypeError, ValueError, OverflowError):
                    pass
        with self._cooldown:
            self._retry_at = max(self._retry_at, monotonic() + wait)

    @contextmanager
    def _open(self, url: str):
        with self._cooldown:
            if monotonic() < self._retry_at:
                raise UpdateError("GitHub releases temporarily unavailable")
        try:
            request = Request(url, headers={"Accept-Encoding": "identity", "Cache-Control": "no-cache"})
            try:
                response = self._opener.open(request, timeout=12)
            except HTTPError as error:
                response = error  # Inspect status and headers without reading its body.
            with response:
                if response.geturl() != url:
                    raise UpdateError("unexpected GitHub release response")
                if response.status in (403, 429):
                    self._rate_limited(response)
                    raise UpdateError("GitHub releases temporarily unavailable")
                yield response
        except (OSError, HTTPException):
            raise UpdateError("GitHub release transport unavailable") from None

    def read_manifest(self) -> tuple[bytes, bytes]:
        # The current synchronous reader owns this one immutable observation.
        self._snapshot.value = None
        with self._open(FEED_URL) as response:
            size = _content_length(response, MAX_FEED)
            raw = response.read(MAX_FEED + 1)
        if size is not None and len(raw) != size:
            raise UpdateError("GitHub release feed truncated")
        envelope = decode_feed(raw)
        manifest = authenticate(envelope.raw_manifest, envelope.raw_signature, self._key, now=self._now())
        self._snapshot.value = envelope, manifest
        return envelope.raw_manifest, envelope.raw_signature

    def _require_fresh(self, manifest: Manifest) -> None:
        now = self._now()
        if now.utcoffset() is None or manifest.expires_at.utcoffset() is None or now >= manifest.expires_at:
            raise UpdateError("GitHub release manifest expired or clock untrusted")

    def _metadata(self, signed_digest: str, *members: tuple[str, str]) -> bytes:
        expected = digest(signed_digest)
        snapshot = getattr(self._snapshot, "value", None)
        if snapshot is not None:
            envelope, manifest = snapshot
            self._require_fresh(manifest)
            files = dict(manifest.files)
            for path, member in members:
                if files.get(path) == expected:
                    raw = getattr(envelope, member)
                    if sha256(raw).hexdigest() == expected:
                        return raw
        raise UpdateError("GitHub release metadata integrity not proven")

    def read_compatibility(self, signed_digest: str) -> bytes:
        return self._metadata(signed_digest, (COMPAT_PATH, "raw_compat"), (RELEASE_BASIS, "raw_foundation"))

    def read_notes(self, signed_digest: str) -> bytes:
        return self._metadata(signed_digest, (NOTES_PATH, "raw_notes"))

    @contextmanager
    def open_archive(self, manifest: Manifest):
        """The controller or publisher supplies a freshly authenticated manifest."""
        version = manifest.release.version
        version_order(version)
        checksum = digest(manifest.archive_sha256)
        size = manifest.archive_size
        if type(size) is not int or not 0 < size <= MAX_ARCHIVE:
            raise UpdateError("GitHub release archive size invalid")
        self._require_fresh(manifest)
        with self._open(f"{_ASSETS}/v{version}/{checksum}.tar") as response:
            if response.status != 302:
                self._require_fresh(manifest)
                _content_length(response, size, exact=size)
                yield response
                self._require_fresh(manifest)
                return
            cdn = _cdn_location(response)
        # Direct responses and precisely one repository-bound CDN hop are allowed.
        self._require_fresh(manifest)
        with self._open(cdn) as response:
            self._require_fresh(manifest)
            _content_length(response, size, exact=size)
            yield response
            self._require_fresh(manifest)

"""Authenticate release metadata before using any of its fields or fetching a package."""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

MAX_MANIFEST = 256 * 1024
MAX_ARCHIVE = 512 * 1024 * 1024
MAX_FILES = 4000
ROOTS = frozenset({
    "pivot_app", "pivot_ai", "pivot_loop", "pivot_ledger", "pivot_tools", "pivot_im",
    "plugins", "frontend/dist",
})
REQUIRED_FILES = frozenset({"pivot_app/main.py", "frontend/dist/index.html"})
KEYS = frozenset({
    "v", "channel", "sequence", "version", "build_id", "published_at", "expires_at",
    "os", "arch", "updater_protocol", "schema", "worker_protocol", "archive_size",
    "archive_sha256", "files",
})
IDENTIFIER = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,95}")
PATH_PART = re.compile(r"[a-zA-Z0-9_][a-zA-Z0-9._-]{0,159}")
SHA256 = re.compile(r"[0-9a-f]{64}")
STABLE_VERSION = re.compile(r"(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})")


class UpdateError(Exception):
    """An update cannot be performed safely."""


def canonical_json(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("ascii")


def strict_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise UpdateError("duplicate manifest field")
        result[key] = value
    return result


def validate_path(path: str) -> None:
    if len(path) > 320 or not all(PATH_PART.fullmatch(part) for part in path.split("/")):
        raise UpdateError("invalid payload path")
    if not any(path.startswith(root + "/") for root in ROOTS):
        raise UpdateError("unsupported payload path")


def digest(value: object) -> str:
    if not isinstance(value, str) or not SHA256.fullmatch(value):
        raise UpdateError("invalid SHA-256")
    return value


def integer(value: object, *, limit: int = 2**53 - 1) -> int:
    if type(value) is not int or not 1 <= value <= limit:
        raise UpdateError("invalid manifest integer")
    return value


def token(value: object) -> str:
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
        raise UpdateError("invalid release identifier")
    return value


def version_order(value: object) -> tuple[int, ...]:
    if not isinstance(value, str) or not STABLE_VERSION.fullmatch(value):
        raise UpdateError("stable release version must be X.Y.Z")
    return tuple(int(part) for part in value.split("."))


def stamp(value: object) -> datetime:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", value):
        raise UpdateError("invalid manifest time")
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise UpdateError("invalid manifest time") from exc


@dataclass(frozen=True)
class Release:
    version: str
    build_id: str
    sequence: int
    schema: str
    worker_protocol: int


@dataclass(frozen=True)
class Manifest:
    release: Release
    os: str
    arch: str
    updater_protocol: int
    archive_size: int
    archive_sha256: str
    files: tuple[tuple[str, str], ...]
    fingerprint: str
    expires_at: datetime


def authenticate(raw: bytes, signature: bytes, key: bytes, *, now: datetime) -> Manifest:
    """Only the configured Ed25519 trust anchor authorizes the exact canonical JSON bytes."""
    if not 0 < len(raw) <= MAX_MANIFEST or len(signature) != 64 or len(key) != 32:
        raise UpdateError("release signature or manifest length invalid")
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    except ImportError as exc:
        raise UpdateError("update signature verification is not installed") from exc
    try:
        Ed25519PublicKey.from_public_bytes(key).verify(signature, raw)
    except InvalidSignature as exc:
        raise UpdateError("release signature invalid") from exc
    return _parse_authenticated(raw, now=now, native=False)


def _parse_authenticated(raw, *, now, native):
    """Shape checks only, called after the selected verifier succeeds."""
    if not 0 < len(raw) <= MAX_MANIFEST:
        raise UpdateError("release manifest length invalid")
    try:
        data = json.loads(raw, object_pairs_hook=strict_object)
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise UpdateError("invalid release manifest JSON") from exc
    if not isinstance(data, dict) or data.keys() != KEYS or raw != canonical_json(data):
        raise UpdateError("unsupported release manifest shape")
    if integer(data["v"]) != 1 or data["channel"] != "stable":
        raise UpdateError("unsupported release format or channel")
    published, expires = stamp(data["published_at"]), stamp(data["expires_at"])
    if now.tzinfo is None:
        raise UpdateError("an aware trusted clock is required")
    trusted_time = now.astimezone(timezone.utc)
    if not published <= trusted_time < expires or (
            data["expires_at"] != "9999-12-31T23:59:59Z" if native else expires - published > timedelta(days=30)):
        raise UpdateError("release manifest outside its validity interval")
    files = data["files"]
    if not isinstance(files, dict) or not REQUIRED_FILES <= files.keys() or len(files) > MAX_FILES:
        raise UpdateError("invalid release file table")
    for path, value in files.items():
        validate_path(path)
        digest(value)
    version_order(data["version"])
    return Manifest(
        Release(token(data["version"]), token(data["build_id"]), integer(data["sequence"]),
                token(data["schema"]), integer(data["worker_protocol"])),
        token(data["os"]), token(data["arch"]), integer(data["updater_protocol"]),
        integer(data["archive_size"], limit=MAX_ARCHIVE), digest(data["archive_sha256"]),
        tuple(files.items()), hashlib.sha256(raw).hexdigest(), expires,
    )


def native_source(source, key):
    if key is not None or source is None:
        return False
    from .github_native import NativeSource
    return isinstance(source, NativeSource)

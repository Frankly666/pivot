"""Read a bounded release archive from a configured source; never expose arbitrary URLs."""
from __future__ import annotations

from collections.abc import Callable
from contextlib import contextmanager
import hashlib
from http.client import HTTPException
from pathlib import Path
import tarfile
from typing import BinaryIO
from urllib.parse import urlsplit
from urllib.request import HTTPSHandler, HTTPRedirectHandler, ProxyHandler, Request, build_opener
import ssl

from .manifest import Manifest, MAX_MANIFEST, UpdateError, digest, validate_path
from .notes import MAX_NOTES

BLOCK = 128 * 1024
MAX_COMPATIBILITY = 32 * 1024
MAX_UNPACKED = 1024 * 1024 * 1024


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise UpdateError("release origin redirect refused")


class HttpsSource:
    """A release origin is fixed by host configuration, not by the manifest or a request."""

    def __init__(self, origin: str, *, ca_file: Path | None = None) -> None:
        url = urlsplit(origin)
        if (url.scheme != "https" or not url.hostname or url.username is not None
                or url.password is not None or url.path not in ("", "/")
                or url.query or url.fragment):
            raise UpdateError("release origin must be an HTTPS origin")
        self._origin = f"https://{url.netloc}"
        self._opener = build_opener(ProxyHandler({}), HTTPSHandler(context=ssl.create_default_context(cafile=ca_file)),
                                    _NoRedirect())

    @contextmanager
    def _open(self, path: str):
        try:
            request = Request(self._origin + path, headers={"Accept-Encoding": "identity", "Cache-Control": "no-cache"})
            with self._opener.open(request, timeout=12) as response:
                if (response.status != 200 or response.geturl() != self._origin + path
                        or response.headers.get("Content-Encoding", "identity") != "identity"):
                    raise UpdateError("unexpected release response")
                yield response
        except (OSError, HTTPException) as exc:
            raise UpdateError("release origin unavailable") from exc

    def read_manifest(self) -> tuple[bytes, bytes]:
        with self._open("/stable/manifest.json") as body:
            message = body.read(MAX_MANIFEST + 1)
        with self._open("/stable/manifest.sig") as body:
            signature = body.read(65)
        return message, signature

    def read_compatibility(self, signed_digest: str) -> bytes:
        with self._open(f"/compat/{digest(signed_digest)}.json") as body:
            return body.read(MAX_COMPATIBILITY + 1)

    def read_notes(self, signed_digest: str) -> bytes:
        with self._open(f"/notes/{digest(signed_digest)}.json") as body:
            return body.read(MAX_NOTES + 1)

    def open_archive(self, manifest: Manifest):
        return self._open(f"/artifacts/{manifest.archive_sha256}.tar")


def _copy_exact(src: BinaryIO, dst: BinaryIO, size: int, *, check_eof: bool = True,
                received: Callable[[int, int], None] | None = None) -> str:
    sha = hashlib.sha256()
    total = size
    while size > 0:
        chunk = src.read(min(size, BLOCK))
        if not chunk or len(chunk) > size:
            raise UpdateError("release data truncated")
        size -= len(chunk)
        sha.update(chunk)
        dst.write(chunk)
        if received is not None:
            received(total - size, total)
    if check_eof and src.read(1):
        raise UpdateError("release data exceeds declared size")
    return sha.hexdigest()


def stage_archive(source: BinaryIO, manifest: Manifest, archive: Path, payload: Path, *,
                  received: Callable[[int, int], None] | None = None,
                  verifying: Callable[[], None] | None = None) -> None:
    """An uncompressed, file-only tar; directories are created from signed POSIX paths."""
    with archive.open("xb") as out:
        if _copy_exact(source, out, manifest.archive_size, received=received) != manifest.archive_sha256:
            raise UpdateError("release archive checksum mismatch")
    if verifying is not None:
        verifying()
    pending = dict(manifest.files)
    size = 0
    payload.mkdir(mode=0o700)
    try:
        with archive.open("rb") as tar:
            block = tarfile.BLOCKSIZE
            zero = bytes(block)
            while True:
                header = tar.read(block)
                if header == zero:
                    if tar.read(block) != zero or any(
                        padding.strip(b"\0") for padding in iter(lambda: tar.read(BLOCK), b"")
                    ):
                        raise UpdateError("invalid tar trailer")
                    break
                # Parse only the header. Do not let TarFile interpret extension
                # records that would otherwise be hidden from the member loop.
                member = tarfile.TarInfo.frombuf(header, "ascii", "strict")
                validate_path(member.name)
                if (
                    member.type not in (tarfile.REGTYPE, tarfile.AREGTYPE)
                    or member.name not in pending or member.size < 0
                ):
                    raise UpdateError("unsigned, duplicate or unsupported archive entry")
                size += member.size
                if size > MAX_UNPACKED:
                    raise UpdateError("release exceeds expanded size limit")
                path = payload / member.name
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("xb") as out:
                    actual = _copy_exact(tar, out, member.size, check_eof=False)
                    if actual != pending.pop(member.name):
                        raise UpdateError("release file checksum mismatch")
                pad = (-member.size) % block
                if tar.read(pad) != bytes(pad):
                    raise UpdateError("invalid tar padding")
    except (tarfile.HeaderError, UnicodeError, OSError) as exc:
        raise UpdateError("invalid release archive") from exc
    if pending:
        raise UpdateError("release archive missing declared files")

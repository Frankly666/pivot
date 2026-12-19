"""Bounded private uploads and transient model content; no public hash URLs."""
from __future__ import annotations

import base64
import hashlib
import os
import secrets
import struct
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

from pivot_app.settings import AppSettings
from pivot_ledger import Ledger, LedgerError
from pivot_ledger.types import utcnow

MAX_ATTACHMENT_BYTES = 8 * 1024 * 1024
MAX_TEXT_BYTES = 64 * 1024
MEDIA_EXTENSIONS = {"image/png": ".png", "image/jpeg": ".jpg", "text/plain": ".txt", "text/markdown": ".md"}


def _png(data: bytes) -> bool:
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return False
    offset, seen_ihdr = 8, False
    while offset + 12 <= len(data):
        size = struct.unpack(">I", data[offset:offset + 4])[0]
        kind = data[offset + 4:offset + 8]
        end = offset + 12 + size
        if end > len(data):
            return False
        if kind == b"IHDR":
            seen_ihdr = size == 13
        offset = end
        if kind == b"IEND":
            return seen_ihdr and size == 0 and offset == len(data)
    return False


def _jpeg(data: bytes) -> bool:
    if not data.startswith(b"\xff\xd8") or not data.endswith(b"\xff\xd9"):
        return False
    offset = 2
    while offset + 4 <= len(data):
        if data[offset] != 0xFF:
            return False
        marker = data[offset + 1]
        if marker in {0xD8, 0xD9} or 0xD0 <= marker <= 0xD7:
            offset += 2
            continue
        size = struct.unpack(">H", data[offset + 2:offset + 4])[0]
        if size < 2 or offset + 2 + size > len(data):
            return False
        if marker in {0xC0, 0xC1, 0xC2}:
            return size >= 8
        offset += 2 + size
    return False


def detect_content(data: bytes) -> tuple[str, str]:
    if not data or len(data) > MAX_ATTACHMENT_BYTES:
        raise LedgerError("invalid_attachment", "附件为空或超过 8 MiB。", status=422)
    if _png(data):
        return "image/png", ""
    if _jpeg(data):
        return "image/jpeg", ""
    if b"\x00" in data or len(data) > MAX_TEXT_BYTES:
        raise LedgerError("invalid_attachment", "仅支持有效 PNG/JPEG 或不超过 64 KiB 的 UTF-8 文本。", status=422)
    try:
        return "text/plain", data.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        raise LedgerError("invalid_attachment", "附件实际格式不受支持。", status=422)


def safe_title(name: str, media_type: str) -> str:
    cleaned = Path(name.replace("\\", "/")).name.strip()[:160]
    if not cleaned or any(x in name for x in ("/", "\\", "://")):
        cleaned = "附件" + MEDIA_EXTENSIONS[media_type]
    return cleaned


class AttachmentStore:
    def __init__(self, ledger: Ledger, settings: AppSettings) -> None:
        self.ledger, self.settings = ledger, settings
        self.root = (settings.attachments_dir or settings.root_dir / ".artifacts" / "private-attachments").resolve()

    def _path(self, handle: str, media_type: str) -> Path:
        return self.root / f"{handle}{MEDIA_EXTENSIONS[media_type]}"

    def create(self, session_id: str, data: bytes, name: str, *,
               check_owner: Callable[[], None] | None = None) -> dict[str, Any]:
        media_type, _ = detect_content(data)
        if check_owner is not None:
            check_owner()
        title = safe_title(name, media_type)
        if media_type == "text/plain" and title.lower().endswith((".md", ".markdown")):
            media_type = "text/markdown"
        handle = "att_" + secrets.token_urlsafe(24)
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        path = self._path(handle, media_type)
        temp = self.root / f".{handle}.tmp"
        try:
            if check_owner is not None:
                check_owner()
            fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            if check_owner is not None:
                check_owner()
            os.replace(temp, path)
            path.chmod(0o600)
            if check_owner is not None:
                check_owner()
            self.ledger.register_attachment(session_id, handle, media_type=media_type, size=len(data), digest=hashlib.sha256(data).hexdigest(), title=title, expires_at=utcnow() + timedelta(seconds=self.settings.attachment_ttl_s), check_owner=check_owner)
        except Exception:
            temp.unlink(missing_ok=True)
            path.unlink(missing_ok=True)
            raise
        return {"handle": handle, "title": title, "media_type": media_type, "size": len(data)}

    def read(self, handle: str, *, session_id: str | None = None, worker: tuple[str, str, int, str] | None = None) -> tuple[dict[str, Any], bytes]:
        meta = self.ledger.authorize_worker_attachment(*worker[:2], handle, worker[2], worker[3]) if worker else self.ledger.attachment_meta(handle, session_id=session_id)
        if not meta:
            raise LedgerError("attachment_not_found", "附件不存在或无权读取。", status=404)
        path = self._path(handle, str(meta["media_type"]))
        if not path.is_file() or path.is_symlink():
            raise LedgerError("attachment_not_found", "附件内容不可用。", status=404)
        data = path.read_bytes()
        if len(data) != meta["size"] or hashlib.sha256(data).hexdigest() != meta["digest"]:
            raise LedgerError("attachment_corrupt", "附件完整性校验失败。", status=422)
        return meta, data

    def model_content(self, handles: list[str], session_id: str) -> list[dict[str, Any]]:
        blocks: list[dict[str, Any]] = []
        for handle in handles:
            meta, data = self.read(handle, session_id=session_id)
            if meta["media_type"] in {"text/plain", "text/markdown"}:
                blocks.append({"type": "text", "text": f"\n\n## 附件：{meta['title']}\n{data.decode('utf-8')}"})
            else:
                blocks.append({"type": "image", "source": {"type": "base64", "media_type": meta["media_type"], "data": base64.b64encode(data).decode("ascii")}})
        return blocks

    def expire(self) -> None:
        for handle in self.ledger.expire_attachments():
            for suffix in MEDIA_EXTENSIONS.values():
                (self.root / f"{handle}{suffix}").unlink(missing_ok=True)

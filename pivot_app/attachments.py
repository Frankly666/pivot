from __future__ import annotations
import base64
import hashlib
import os
import secrets
import struct
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any
from pivot_app.model_catalog import ModelCatalog, selected_model
from pivot_app.settings import AppSettings
from pivot_ledger import Ledger, LedgerError
from pivot_ledger.types import utcnow
MAX_ATTACHMENT_BYTES = 8 * 1024 * 1024
MAX_TEXT_BYTES = 64 * 1024
MEDIA_EXTENSIONS = {"image/png": ".png", "image/jpeg": ".jpg", "text/plain": ".txt", "text/markdown": ".md"}
def _require(condition: bool, code: str, message: str) -> None:
    if not condition:
        raise LedgerError(code, message, status=422)
@dataclass(frozen=True)
class MessageContent:
    blocks: list[dict[str, Any]]
    task_ref: str | None
    handles: tuple[str, ...]
def handles_from_message(message) -> tuple[str, ...]:
    return tuple(str(item["handle"]) for block in message.blocks if block.get("kind") == "attachments" for item in block.get("items", []))
def target_summary(ledger: Ledger, message) -> str:
    target = next((str(b["task_id"]) for b in message.blocks if b.get("kind") == "task_ref"), None)
    if not target:
        return ""
    with ledger.readonly() as db:
        from pivot_ledger import schema as S
        task = db.get(S.Task, target)
    if task is None or task.session_id != message.session_id:
        raise LedgerError("invalid_task_ref", "目标任务不存在或已无权访问。", status=404)
    return (
        f"\n\n## 本回合明确引用任务\nID: {task.id}\n状态: {task.state}\n目标: {task.goal}"
        f"\n结果: {task.latest_result or '(无)'}\n阻塞: {task.blocker or '(无)'}"
        f"\n下一步: {task.next_action or '(无)'}\n仅当用户明确要求原卡续作或补充时设置 continue_task={task.id}；仅询问结果不得重跑。"
    )
def load_message_content(ledger: Ledger, settings, message, prompt: str, catalog: ModelCatalog | None = None) -> MessageContent:
    handles = handles_from_message(message)
    store = AttachmentStore(ledger, settings)
    blocks = store.model_content(list(handles), message.session_id) if handles else []
    if handles:
        total = sum(store.ledger.attachment_meta(h, session_id=message.session_id)["size"] for h in handles)
        _require(total <= MAX_ATTACHMENT_BYTES, "attachment_budget", "本消息附件合计超过 8 MiB。")
        images = any(b["type"] == "image" for b in blocks)
        model = next((str(b["id"]) for b in message.blocks if b.get("kind") == "model"), None) or selected_model(ledger, settings)
        capability = catalog.capability(model) if catalog else None
        _require(not images or capability is not None and capability.image_input, "image_not_supported", "当前主脑模型尚未验证图像输入能力；请先在模型设置中刷新目录或改用文本资料。")
        used = (len(prompt) + sum(len(str(b.get("text", ""))) for b in blocks)) // 4 + total // 1000
        _require(
            not capability or capability.max_input_tokens is None or used <= capability.max_input_tokens,
            "input_budget", "本回合文本、附件与投影超过模型声明的输入预算；未截断或丢弃资料。",
        )
    return MessageContent(blocks, next((str(b["task_id"]) for b in message.blocks if b.get("kind") == "task_ref"), None), handles)
def _png(data: bytes) -> bool:
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return False
    offset, seen = 8, False
    while offset + 12 <= len(data):
        size = struct.unpack(">I", data[offset:offset + 4])[0]
        kind, end = data[offset + 4:offset + 8], offset + 12 + size
        if end > len(data):
            return False
        seen = seen or kind == b"IHDR" and size == 13
        offset = end
        if kind == b"IEND":
            return seen and size == 0 and offset == len(data)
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
    _require(bool(data) and len(data) <= MAX_ATTACHMENT_BYTES, "invalid_attachment", "附件为空或超过 8 MiB。")
    if _png(data):
        return "image/png", ""
    if _jpeg(data):
        return "image/jpeg", ""
    _require(b"\x00" not in data and len(data) <= MAX_TEXT_BYTES, "invalid_attachment", "仅支持有效 PNG/JPEG 或不超过 64 KiB 的 UTF-8 文本。")
    try:
        return "text/plain", data.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        raise LedgerError("invalid_attachment", "附件实际格式不受支持。", status=422) from None
def safe_title(name: str, media_type: str) -> str:
    cleaned = Path(name.replace("\\", "/")).name.strip()[:160]
    return cleaned if cleaned and not any(x in name for x in ("/", "\\", "://")) else "附件" + MEDIA_EXTENSIONS[media_type]
class AttachmentStore:
    def __init__(self, ledger: Ledger, settings: AppSettings) -> None:
        self.ledger, self.settings = ledger, settings
        self.root = (settings.attachments_dir or settings.root_dir / ".artifacts" / "private-attachments").resolve()
    def _path(self, handle: str, media_type: str) -> Path:
        return self.root / f"{handle}{MEDIA_EXTENSIONS[media_type]}"
    def create(self, session_id: str, data: bytes, name: str, *, check_owner: Callable[[], None] | None = None) -> dict[str, Any]:
        media_type, _ = detect_content(data)
        title = safe_title(name, media_type)
        if media_type == "text/plain" and title.lower().endswith((".md", ".markdown")):
            media_type = "text/markdown"
        handle = "att_" + secrets.token_urlsafe(24)
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        path, temp = self._path(handle, media_type), self.root / f".{handle}.tmp"
        try:
            for _ in range(2):
                if check_owner:
                    check_owner()
            fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            if check_owner:
                check_owner()
            os.replace(temp, path)
            path.chmod(0o600)
            if check_owner:
                check_owner()
            self.ledger.register_attachment(
                session_id, handle, media_type=media_type, size=len(data),
                digest=hashlib.sha256(data).hexdigest(), title=title,
                expires_at=utcnow() + timedelta(seconds=self.settings.attachment_ttl_s),
                check_owner=check_owner,
            )
        except Exception:
            temp.unlink(missing_ok=True)
            path.unlink(missing_ok=True)
            raise
        return {"handle": handle, "title": title, "media_type": media_type, "size": len(data)}
    def read(self, handle: str, *, session_id: str | None = None, worker: tuple[str, str, int, str] | None = None) -> tuple[dict[str, Any], bytes]:
        meta = (
            self.ledger.authorize_worker_attachment(*worker[:2], handle, worker[2], worker[3])
            if worker else self.ledger.attachment_meta(handle, session_id=session_id)
        )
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
        result = []
        for handle in handles:
            meta, data = self.read(handle, session_id=session_id)
            result.append(
                {"type": "text", "text": f"\n\n## 附件：{meta['title']}\n{data.decode('utf-8')}"}
                if meta["media_type"] in {"text/plain", "text/markdown"}
                else {"type": "image", "source": {"type": "base64", "media_type": meta["media_type"], "data": base64.b64encode(data).decode("ascii")}}
            )
        return result
    def expire(self) -> None:
        for handle in self.ledger.expire_attachments():
            for suffix in MEDIA_EXTENSIONS.values():
                (self.root / f"{handle}{suffix}").unlink(missing_ok=True)

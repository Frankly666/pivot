"""Private attachment metadata lives in existing settings; bytes never enter ledger."""
from __future__ import annotations

import hmac
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from pivot_ledger import schema as S
from pivot_ledger.types import LedgerError, sha256_text, utcnow


def register_attachment(db: Session, session_id: str, handle: str, *, media_type: str, size: int, digest: str, title: str, expires_at: datetime) -> None:
    if db.get(S.Setting, ("attachment", handle)):
        raise LedgerError("attachment_conflict", "附件标识冲突，请重试。", status=409)
    db.add(S.Setting(namespace="attachment", key=handle, value={"session_id": session_id, "media_type": media_type, "size": size, "digest": digest, "title": title, "expires_at": expires_at.isoformat(), "bound_message_id": None}, updated_at=utcnow()))


def bind_attachments(db: Session, session_id: str, client_id: str, refs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    bound: list[dict[str, Any]] = []
    for ref in refs:
        handle = ref["handle"]
        row = db.get(S.Setting, ("attachment", handle))
        meta = dict(row.value or {}) if row else {}
        if not row or meta.get("session_id") != session_id or datetime.fromisoformat(str(meta["expires_at"])) <= utcnow() or meta.get("bound_message_id"):
            raise LedgerError("invalid_attachment", "附件不存在、已过期或已绑定其他消息。", status=422)
        row.value = {**meta, "bound_message_id": client_id}
        row.updated_at = utcnow()
        bound.append({"handle": handle, "media_type": meta["media_type"], "size": meta["size"], "title": meta["title"]})
    return bound


def _bound_message(db: Session, handle: str, meta: dict[str, Any]) -> S.Message | None:
    # Client IDs are unique only within a session. Resolve exactly that owner row.
    row = db.scalar(select(S.Message).where(
        S.Message.session_id == meta["session_id"], S.Message.role == "user",
        S.Message.client_message_id == meta["bound_message_id"],
    ))
    if row and any(item.get("handle") == handle for block in row.blocks or []
                   if block.get("kind") == "attachments" for item in block.get("items", [])):
        return row
    return None


def attachment_meta(db: Session, handle: str, *, session_id: str | None = None, source_turn: str | None = None) -> dict[str, Any] | None:
    row = db.get(S.Setting, ("attachment", handle))
    meta = dict(row.value or {}) if row else None
    if not meta or session_id is not None and meta.get("session_id") != session_id:
        return None
    if meta.get("bound_message_id"):
        source = _bound_message(db, handle, meta)
        if source is None or (source_turn is not None and source.turn_id != source_turn):
            return None
    elif source_turn is not None:
        return None
    return meta


def expire_attachments(db: Session, now: datetime | None = None) -> list[str]:
    current = now or utcnow()
    rows = db.scalars(select(S.Setting).where(S.Setting.namespace == "attachment").with_for_update()).all()
    expired = []
    for row in rows:
        meta = dict(row.value or {})
        if not meta.get("bound_message_id") and datetime.fromisoformat(str(meta["expires_at"])) <= current:
            expired.append(row.key)
            db.delete(row)
    return expired


def authorize_worker_attachment(db: Session, worker_id: str, job_id: str, handle: str, fencing_token: int, lease: str) -> dict[str, Any]:
    job = db.get(S.Job, job_id)
    if not job:
        raise LedgerError("attachment_forbidden", "附件读取授权无效。", status=403)
    task = db.get(S.Task, job.task_id)
    expected = str(job.lease_token_hash or "") if job else ""
    if not job or job.worker_id != worker_id or job.state != "leased" or job.fencing_token != fencing_token or not job.lease_until or job.lease_until <= utcnow() or not expected or not hmac.compare_digest(expected, sha256_text(lease)) or not task or task.state not in {"queued", "working", "waiting"}:
        raise LedgerError("attachment_forbidden", "附件读取授权无效。", status=403)
    if not any(item.get("handle") == handle for item in (job.envelope or {}).get("attachments", [])):
        raise LedgerError("attachment_forbidden", "附件不属于该 Job。", status=403)
    meta = attachment_meta(db, handle, session_id=task.session_id, source_turn=task.created_by_turn)
    if not task.created_by_turn or not meta:
        raise LedgerError("attachment_forbidden", "附件未绑定该 Job 的源消息。", status=403)
    return meta

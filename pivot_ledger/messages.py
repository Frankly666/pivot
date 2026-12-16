"""Durable message receipts, per-message turns, and fenced execution ownership."""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select, tuple_
from sqlalchemy.orm import Session

from pivot_ledger import schema as S
from pivot_ledger.redact import redact_payload, redact_text
from pivot_ledger.types import LedgerError, MessageView, canonical_json, sha256_text, utcnow
from pivot_ledger.views import msg_to_view


@dataclass(frozen=True)
class AcceptedMessage:
    view: MessageView
    duplicate: bool


@dataclass(frozen=True)
class ClaimedTurn:
    message: MessageView
    owner: str
    attempt: int


def request_hash(text: str, task_ref: str | None, attachments: list[dict[str, Any]]) -> str:
    return sha256_text(canonical_json({"text": text, "task_ref": task_ref, "attachments": attachments}))


def _receipt(message: S.Message, duplicate: bool) -> dict[str, Any]:
    return {"message_id": message.id, "session_id": message.session_id, "client_message_id": message.client_message_id,
            "turn_id": message.turn_id, "status": message.status, "duplicate": duplicate}


def _idem(db: Session, key: str) -> dict[str, Any] | None:
    row = db.get(S.Idempotency, ("message_accept", key))
    return dict(row.result) if row else None


def _existing(db: Session, session_id: str, client_id: str, digest: str) -> AcceptedMessage | None:
    row = db.scalars(select(S.Message).where(S.Message.session_id == session_id, S.Message.client_message_id == client_id).with_for_update()).first()
    if row is None:
        return None
    saved = _idem(db, f"{session_id}:{client_id}") or {}
    if saved.get("request_hash") != digest:
        raise LedgerError("message_conflict", "同一 client_message_id 已用于不同内容；请保留原提交重试或新建消息。", status=409)
    return AcceptedMessage(msg_to_view(row), True)


def accept_message(db: Session, session_id: str, client_id: str, text: str, *, channel: str, peer_id: str | None, task_ref: str | None, attachments: list[dict[str, Any]] | None, model: str | None = None) -> AcceptedMessage:
    clean = redact_text(text, field="message.text")
    if not clean.strip() and not attachments:
        raise LedgerError("empty_message", "请输入指令或添加资料。", status=422)
    clean = clean.strip()
    refs = redact_payload(attachments or [], field="message.attachments")
    if len(refs) > 4 or any(set(ref) != {"handle"} or not isinstance(ref.get("handle"), str) for ref in refs):
        raise LedgerError("invalid_attachments", "附件引用格式或数量无效。", status=422)
    digest = request_hash(clean, task_ref, refs)
    # Serialize only short intake transactions in this session. This also
    # covers simultaneous first messages before a Session row exists.
    db.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(session_id, 0))))
    found = _existing(db, session_id, client_id, digest)
    if found:
        return found
    if task_ref:
        target = db.get(S.Task, task_ref)
        if target is None or target.session_id != session_id:
            raise LedgerError("invalid_task_ref", "任务不存在或无权引用。", status=404)
    from pivot_ledger.attachments import bind_attachments
    bound = bind_attachments(db, session_id, client_id, refs)
    now = utcnow()
    session = db.get(S.Session, session_id)
    if session is None:
        db.add(S.Session(session_id=session_id, channel=channel, peer_id=peer_id, created_at=now, updated_at=now))
    else:
        session.updated_at = now
    mid = f"msg_{uuid.uuid4().hex[:16]}"
    tid = f"trn_{mid.removeprefix('msg_')}"
    blocks = ([{"kind": "task_ref", "task_id": task_ref}] if task_ref else []) + ([{"kind": "attachments", "items": bound}] if bound else []) + ([{"kind": "model", "id": model}] if model else [])
    message = S.Message(id=mid, session_id=session_id, channel=channel, client_message_id=client_id, role="user", text=clean, blocks=blocks, status="pending", turn_id=tid, created_at=now)
    db.add(message)
    db.flush()
    db.add(S.Idempotency(scope="message_accept", key=f"{session_id}:{client_id}", result={"request_hash": digest, **_receipt(message, False)}, created_at=now))
    return AcceptedMessage(msg_to_view(message), False)


def _owner(db: Session, turn_id: str) -> S.Setting | None:
    return db.get(S.Setting, ("turn_owner", turn_id))


def claim_turn(db: Session, turn_id: str, owner: str, ttl_s: int = 300) -> ClaimedTurn | None:
    row = db.scalars(select(S.Message).where(S.Message.turn_id == turn_id, S.Message.role == "user").with_for_update()).first()
    if row is None:
        raise LedgerError("turn_not_found", "回合不存在。", status=404)
    if row.status in {"done", "failed", "aborted"}:
        return None
    now, meta = utcnow(), _owner(db, row.turn_id or "")
    if row.status != "processing":
        if meta is not None and datetime.fromisoformat(str((meta.value or {})["lease_until"])) > now:
            return None
        if meta is not None:
            db.delete(meta)
            meta = None
        predecessor = db.scalars(select(S.Message).where(
            S.Message.session_id == row.session_id, S.Message.role == "user",
            tuple_(S.Message.created_at, S.Message.id) < (row.created_at, row.id),
            S.Message.status.in_(("pending", "processing")),
        ).limit(1)).first()
        if predecessor is not None:
            return None
    if row.status == "processing" and meta is None:
        return None
    if row.status == "processing" and meta:
        values = dict(meta.value or {})
        if values.get("owner") != owner and datetime.fromisoformat(str(values["lease_until"])) > now:
            return None
        if datetime.fromisoformat(str(values["lease_until"])) > now:
            return None
        attempt = int(values.get("attempt", 0)) + 1
    else:
        attempt = int((meta.value or {}).get("attempt", 0)) + 1 if meta else 1
    values = {"owner": owner, "attempt": attempt, "lease_until": (now + timedelta(seconds=ttl_s)).isoformat()}
    if meta:
        meta.value, meta.updated_at = values, now
    else:
        db.add(S.Setting(namespace="turn_owner", key=row.turn_id or "", value=values, updated_at=now))
    row.status = "processing"
    db.flush()
    return ClaimedTurn(msg_to_view(row), owner, attempt)


def renew_turn_lease(db: Session, turn_id: str, owner: str, attempt: int, ttl_s: int = 300) -> bool:
    row = db.scalars(select(S.Message).where(S.Message.turn_id == turn_id, S.Message.role == "user").with_for_update()).first()
    if row is None or row.status != "processing":
        return False
    meta = _owner(db, turn_id)
    if meta is None or not owner_matches(db, row, owner, attempt):
        return False
    meta.value = {**dict(meta.value or {}), "lease_until": (utcnow() + timedelta(seconds=ttl_s)).isoformat()}
    meta.updated_at = utcnow()
    return True


def next_pending_turn(db: Session, session_id: str) -> str | None:
    row = db.scalars(select(S.Message).where(S.Message.session_id == session_id, S.Message.role == "user", S.Message.status == "pending").order_by(S.Message.created_at, S.Message.id).limit(1)).first()
    return row.turn_id if row else None


def recoverable_turns(db: Session) -> list[str]:
    rows = db.scalars(select(S.Message).where(S.Message.role == "user", S.Message.status.in_(("pending", "processing"))).order_by(S.Message.created_at, S.Message.id)).all()
    result = []
    for row in rows:
        if row.status == "pending":
            result.append(row.turn_id or "")
            continue
        owner = _owner(db, row.turn_id or "")
        if owner and datetime.fromisoformat(str(owner.value.get("lease_until"))) <= utcnow():
            result.append(row.turn_id or "")
    return [turn for turn in result if turn]


def owner_matches(db: Session, message: S.Message, owner: str, attempt: int) -> bool:
    meta = _owner(db, message.turn_id or "")
    return bool(meta and meta.value.get("owner") == owner and meta.value.get("attempt") == attempt and datetime.fromisoformat(str(meta.value["lease_until"])) > utcnow())

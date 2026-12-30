"""Owner-scoped, answer-only conversations. No work session id is accepted here."""
import asyncio, re
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any, Literal
from urllib.parse import unquote
from uuid import UUID
from fastapi import Depends, Header, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import and_, delete, or_, select
from pivot_app.api.contracts import AttachmentDto, AttachmentRefReq, TurnAbortResult
from pivot_app.attachments import AttachmentStore, MAX_ATTACHMENT_BYTES, detect_content
from pivot_app.model_catalog import selected_model
from pivot_ledger import schema as S
from pivot_ledger.types import LedgerError, MessageView, sha256_text, utcnow
from pivot_ledger.views import msg_to_view

CLOUD_THREAD_HEADER = "x-daily-thread"
CLOUD_DAILY_OWNER_ATTR = "daily_owner_context"
CLOUD_DAILY_MEDIA_TYPES = frozenset({"image/png", "image/jpeg"})
_INSTANCE_ID = re.compile(r"[0-9a-f]{32}")
_CLOUD_PREFIX = re.compile(r"daily:[0-9a-f]{64}:")

class Question(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_message_id: UUID
    text: str = Field(max_length=4000)
    attachments: list[AttachmentRefReq] = Field(default_factory=list, max_length=4)

class LocalQuestion(Question):
    text: str = Field(max_length=16000)
    mode: Literal["codex", "chat", "plan", "agent"] = "chat"
    model: str | None = Field(default=None, min_length=1, max_length=200)
    replace_from_message_id: str | None = Field(default=None, min_length=1, max_length=64)

class CloudQuestion(Question):
    thread: UUID

class CloudStop(BaseModel):
    model_config = ConfigDict(extra="forbid")
    thread: UUID
    turn_id: str = Field(min_length=1, max_length=128)

class ReconcileProposalReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    outcome: Literal["confirmed_applied", "confirmed_not_applied"]
    note: str = Field(default="", max_length=200)

class DailyThreadMetaReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str | None = Field(default=None, max_length=80)
    pinned: bool | None = None
    archived: bool | None = None

class DailyThreadMetaView(BaseModel):
    id: str
    title: str
    pinned: bool
    archived: bool
    updated_at: datetime

class DailyThreadDeleteView(BaseModel):
    id: str
    deleted: bool

def _daily_meta_map(db, base: str) -> dict[str, dict[str, Any]]:
    rows = db.scalars(select(S.Setting).where(S.Setting.namespace == "daily_meta", S.Setting.key.startswith(base)))
    return {r.key: dict(r.value or {}) for r in rows}

def _register_thread_actions(router, ledger, scope, local_write_only):
    @router.put("/daily/{thread}", response_model=DailyThreadMetaView)
    def update_thread_meta(req: DailyThreadMetaReq, sid=Depends(scope)):
        local_write_only()
        with ledger.readonly() as db:
            sess = db.get(S.Session, sid)
            if sess is None:
                raise HTTPException(status_code=404, detail="对话不存在")
            first_title = db.scalar(
                select(S.Message.text).where(S.Message.session_id == sid, S.Message.role == "user")
                .order_by(S.Message.created_at, S.Message.id).limit(1)
            )
            updated_at = sess.updated_at
        meta = dict(ledger.get_setting("daily_meta", sid) or {})
        if "title" in req.model_fields_set:
            meta["title"] = (req.title or "").strip()[:80] or None
        if "archived" in req.model_fields_set and req.archived is not None:
            meta["archived"] = bool(req.archived)
            if meta["archived"]:
                meta["pinned"] = False
        if "pinned" in req.model_fields_set and req.pinned is not None:
            meta["pinned"] = bool(req.pinned)
            if meta["pinned"]:
                meta["archived"] = False
        ledger.upsert_setting("daily_meta", sid, meta)
        return {
            "id": sid.rsplit(":", 1)[-1],
            "title": meta.get("title") or (first_title or "附件对话")[:56],
            "pinned": bool(meta.get("pinned")),
            "archived": bool(meta.get("archived")),
            "updated_at": updated_at,
        }

    @router.delete("/daily/{thread}", response_model=DailyThreadDeleteView)
    def delete_thread(sid=Depends(scope)):
        local_write_only()
        with ledger._tx() as db:
            m = db.execute(delete(S.Message).where(S.Message.session_id == sid)).rowcount or 0
            s = db.execute(delete(S.Session).where(S.Session.session_id == sid)).rowcount or 0
            db.execute(delete(S.Setting).where(S.Setting.namespace == "daily_meta", S.Setting.key == sid))
        return {"id": sid.rsplit(":", 1)[-1], "deleted": bool(m or s)}


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except LedgerError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message) from None


def cloud_owner_prefix(instance_id: str) -> str:
    if not isinstance(instance_id, str) or _INSTANCE_ID.fullmatch(instance_id) is None:
        raise ValueError("云端实例标识无效，必须是 32 位小写十六进制。")
    return "daily:" + sha256_text("pivot/daily-owner/v2:" + instance_id) + ":"


def bind_cloud_owner_context(app_state, instance_id: str) -> str:
    prefix = cloud_owner_prefix(instance_id)
    existing = getattr(app_state, CLOUD_DAILY_OWNER_ATTR, None)
    if existing is not None and existing != prefix:
        raise RuntimeError("云端日常对话归属上下文已绑定其他实例，拒绝覆盖。")
    setattr(app_state, CLOUD_DAILY_OWNER_ATTR, prefix)
    return prefix


def cloud_owner_prefix_from_state(app_state) -> str:
    prefix = getattr(app_state, CLOUD_DAILY_OWNER_ATTR, None)
    if not isinstance(prefix, str) or _CLOUD_PREFIX.fullmatch(prefix) is None:
        raise HTTPException(503, "云端日常对话尚未绑定实例归属。")
    return prefix


def cloud_thread_session(prefix: str, thread: UUID) -> str:
    if not isinstance(prefix, str) or _CLOUD_PREFIX.fullmatch(prefix) is None:
        raise ValueError("云端日常对话归属前缀无效。")
    return prefix + str(thread)


def owner_prefix(request: Request, settings, local_owner: str) -> str:
    if getattr(settings, "cloud_origin", "") or getattr(request.app.state, CLOUD_DAILY_OWNER_ATTR, None) is not None:
        from pivot_cloud.auth import require_cloud_owner
        require_cloud_owner(request, settings)
        return cloud_owner_prefix_from_state(request.app.state)
    return "daily:" + sha256_text(local_owner) + ":"


def _message_attachment_handles(blocks: Any) -> list[str]:
    return [
        str(item["handle"])
        for block in (blocks or [])
        if isinstance(block, dict) and block.get("kind") == "attachments"
        for item in (block.get("items") or [])
        if isinstance(item, dict) and isinstance(item.get("handle"), str)
    ]

async def _rewind_daily_from_message(ledger, runner, bus, sid: str, message_id: str, client_message_id: str, *, call) -> None:
    with ledger.readonly() as db:
        if db.scalar(select(S.Message.id).where(S.Message.session_id == sid, S.Message.client_message_id == client_message_id)):
            return
        target = db.get(S.Message, message_id)
        if target is None or target.session_id != sid or target.role != "user":
            raise HTTPException(status_code=404, detail="要编辑的消息不存在。")
        active_turns = [
            tid for tid in db.scalars(select(S.Message.turn_id).where(
                S.Message.session_id == sid, S.Message.role == "user",
                S.Message.status.in_(("pending", "processing")), S.Message.turn_id.is_not(None),
            )).all() if tid
        ]
    for tid in active_turns:
        try:
            await stop_daily(ledger, runner, bus, sid, tid, call=call)
        except HTTPException as exc:
            if exc.status_code not in (404, 409):
                raise
    with ledger._tx() as db:
        row = db.get(S.Message, message_id)
        if row is None or row.session_id != sid or row.role != "user":
            raise HTTPException(status_code=404, detail="要编辑的消息不存在。")
        expires_at = (utcnow() + timedelta(hours=1)).isoformat()
        for handle in _message_attachment_handles(row.blocks):
            att = db.get(S.Setting, ("attachment", handle))
            if att is not None and (att.value or {}).get("session_id") == sid:
                att.value = {**dict(att.value or {}), "bound_message_id": None, "expires_at": expires_at}
                att.updated_at = utcnow()
        db.execute(delete(S.Message).where(S.Message.session_id == sid, or_(
            S.Message.created_at > row.created_at,
            and_(S.Message.created_at == row.created_at, S.Message.id >= row.id),
        )))

async def ask_daily( ledger, runner, bus, settings, sid: str, req: Question, *, call=None,
    check_owner: Callable[[], None] | None = None, daily_mode: str | None = None, catalog=None, ) -> MessageView:
    call = call or _call
    if req.text.lstrip().startswith(("/安装", "/确认安装")):
        raise HTTPException(422, "请使用工作台的私有能力预览入口。")
    restricted = getattr(settings, "cloud_restricted", getattr(settings, "cloud_origin", ""))
    requested = getattr(req, "model", None)
    if requested is not None and (catalog is None or catalog.capability(requested) is None):
        raise HTTPException(status_code=422, detail="对话模型未通过当前模型目录验证，请刷新目录后重试。")
    accepted = await asyncio.to_thread( call, ledger.accept_message_with_receipt, sid, str(req.client_message_id), req.text,
        channel="web", attachments=[a.model_dump() for a in req.attachments], model=requested or selected_model(ledger, settings), model_override=requested,
        check_owner=check_owner, allowed_media_types=CLOUD_DAILY_MEDIA_TYPES if restricted else None, daily_mode=daily_mode, )
    row = accepted.view
    if not accepted.duplicate and row.status in ("pending", "processing"):
        bus.publish("message", {"message": row.model_dump(mode="json")}, session_id=sid)
        runner.schedule(row.turn_id, session_id=sid, channel="web")
    return row


async def save_attachment( ledger, settings, sid: str, body: bytes, name: str, *, images_only: bool = False,
    call=None, check_owner: Callable[[], None] | None = None, ) -> dict:
    call = call or _call
    if len(body) > MAX_ATTACHMENT_BYTES:
        raise HTTPException(413, "附件超过 8 MiB")
    if images_only and call(detect_content, body)[0] not in ("image/png", "image/jpeg"):
        raise HTTPException(422, "仅支持有效 PNG/JPEG 图片附件。")
    return await asyncio.to_thread(call, AttachmentStore(ledger, settings).create, sid, body, name, check_owner=check_owner)


async def stop_daily(ledger, runner, bus, sid: str, turn_id: str, *, call=None, check_owner: Callable[[], None] | None = None) -> dict:
    call = call or _call
    stopped, changed = await asyncio.to_thread(call, ledger.request_turn_stop_once, turn_id, sid, check_owner=check_owner)
    if changed:
        runner.request_stop(turn_id)
        bus.publish("message", {"message": stopped.model_dump(mode="json")}, session_id=sid, channel=stopped.channel)
        bus.publish("turn", {"phase": "end", "turn_id": turn_id, "status": "aborted", "task_ids": []}, session_id=sid, channel=stopped.channel)
        if sid.startswith("daily:") and stopped.channel == "web":
            bus.publish("runtime", {"daily_turn": {"phase": "end", "thread_id": sid.rsplit(":", 1)[-1], "turn_id": turn_id, "status": "aborted"}},
                        session_id="user:primary", channel="web")
        runner.claim_next(sid)
    return {"aborted": stopped.status == "aborted", "status": stopped.status, "turn_id": turn_id, "session_id": sid}


def _register_proposals(router, ledger, bus, settings, scope, local_write_only, call, catalog, plugins, local_worker):
    @router.post("/daily/{thread}/proposals/{proposal_id}/apply", response_model=dict[str, Any])
    async def apply_config_proposal(proposal_id: str, request: Request, sid=Depends(scope)):
        local_write_only()
        from pivot_app.daily_config import apply_proposal
        try:
            return await apply_proposal(ledger, bus, settings, catalog, plugins, local_worker, request, sid, proposal_id)
        except LedgerError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.message) from None

    @router.post("/daily/{thread}/proposals/{proposal_id}/dismiss", response_model=dict[str, Any])
    def dismiss_config_proposal(proposal_id: str, sid=Depends(scope)):
        local_write_only()
        from pivot_app.daily_config import dismiss_proposal
        return call(dismiss_proposal, ledger, bus, settings, sid, proposal_id)

    @router.post("/daily/{thread}/proposals/{proposal_id}/reconcile", response_model=dict[str, Any])
    def reconcile_config_proposal(proposal_id: str, req: ReconcileProposalReq, sid=Depends(scope)):
        local_write_only()
        from pivot_app.daily_config import reconcile_proposal
        return call(reconcile_proposal, ledger, bus, settings, sid, proposal_id, req.outcome, req.note)


def register(router, ledger, runner, bus, settings, owner, call, abort, *, catalog=None, plugins=None, local_worker=None):
    def prefix(request: Request, sid: str = Depends(owner)):
        return owner_prefix(request, settings, sid)
    def scope(thread: UUID, base=Depends(prefix)):
        return base + str(thread)
    def local_write_only():
        if getattr(settings, "cloud_restricted", getattr(settings, "cloud_origin", "")):
            raise HTTPException(403, "云端日常对话请使用受保护的专用入口。")

    @router.get("/daily", response_model=list[dict[str, Any]])
    def history(base=Depends(prefix)):
        with ledger.readonly() as db:
            meta_map = _daily_meta_map(db, base)
            first = ( select(S.Message.text).where( S.Message.session_id == S.Session.session_id, S.Message.role == "user"
                ).order_by(S.Message.created_at, S.Message.id).limit(1).scalar_subquery() )
            sessions = select(S.Session, first).where(S.Session.session_id.startswith(base))
            out = []
            for row, title in db.execute(sessions.order_by(S.Session.updated_at.desc())):
                meta = meta_map.get(row.session_id) or {}
                out.append(dict(
                    id=row.session_id[len(base):],
                    title=meta.get("title") or (title or "附件对话")[:56],
                    updated_at=row.updated_at,
                    pinned=bool(meta.get("pinned")),
                    archived=bool(meta.get("archived")),
                ))
            return out

    @router.get("/daily/{thread}", response_model=list[MessageView])
    def read(sid=Depends(scope)):
        with ledger.readonly() as db:
            return [msg_to_view(row) for row in db.scalars(select(S.Message).where(S.Message.session_id == sid).order_by(S.Message.created_at, S.Message.id))]

    @router.post("/daily/{thread}", response_model=MessageView)
    async def ask(req: LocalQuestion, sid=Depends(scope)):
        local_write_only()
        if req.replace_from_message_id:
            await _rewind_daily_from_message(ledger, runner, bus, sid, req.replace_from_message_id, str(req.client_message_id), call=call)
        return await ask_daily(ledger, runner, bus, settings, sid, req, call=call, daily_mode=None if req.mode == "chat" else req.mode, catalog=catalog)

    @router.post("/daily/{thread}/attachments", response_model=AttachmentDto)
    async def upload(request: Request, x_attachment_name: str = Header(default=""), sid=Depends(scope)):
        local_write_only()
        return await save_attachment(ledger, settings, sid, await request.body(), unquote(x_attachment_name), call=call)

    @router.post("/daily/{thread}/stop", response_model=TurnAbortResult)
    async def stop(turn_id: str, sid=Depends(scope)):
        local_write_only()
        return await stop_daily(ledger, runner, bus, sid, turn_id, call=call)

    @router.get("/daily/{thread}/stream", response_model=None, response_class=StreamingResponse, responses={200: {"content": {"text/event-stream": {}}}})
    async def stream(sid=Depends(scope), once: bool = False):
        return StreamingResponse( bus.subscribe(after_cursor=bus.cursor, epoch=bus.epoch, channel="web", session_id=sid, once=once),
            media_type="text/event-stream", )
    _register_thread_actions(router, ledger, scope, local_write_only)
    _register_proposals(router, ledger, bus, settings, scope, local_write_only, call, catalog, plugins, local_worker)

"""Local owner's drafts live outside the worker library, even after restart."""
from __future__ import annotations

import asyncio
import time
from collections import OrderedDict

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from pivot_app.api.capabilities import CapabilityView, _view
from pivot_app.api.draft_input import MAX_BYTES, DraftConfirm, DraftRequest, PublishSkill, ToolDraft, parse_draft
from pivot_app.api.workflow_imports import _body_schema, _stored, private_namespace, read_import_body
from pivot_app.capabilities import CapabilityStore, record_of, validate
from pivot_ledger import LedgerError, schema as S
from pivot_ledger.equipment import CAPABILITY_NS, capability_key
from pivot_ledger.types import utcnow

_PATH = "/capabilities/drafts"


def _check_name(db, namespace, plugins, draft):
    key = capability_key(draft.kind, draft.slug)
    # Workers merge equipment into the same directory as plugin skills.
    if draft.kind == "skill":
        for name in plugins.names():
            loaded = plugins.get(name)
            if loaded and any(draft.slug in (s, f"{name}--{s}") for s in loaded.manifest.skills):
                raise HTTPException(409, "与内置技能重名，请更名后重新预览。")
    if db.get(S.Setting, (CAPABILITY_NS, key)):
        raise HTTPException(409, "工作区已有此项，不会覆盖。")
    old = db.get(S.Setting, (namespace, key))
    if old and old.value.get("sha256") != draft.sha256:
        raise HTTPException(409, "已有同名私有草稿，请更名后重新预览。")
    return old


def _save(ledger, namespace, plugins, draft, *, create_only=False, before_write=None):
    with ledger._tx() as db:
        db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:scope, 0))"), {"scope": namespace})
        old = _check_name(db, namespace, plugins, draft)
        if old and create_only:
            raise HTTPException(409, "已有同名私有草稿，不会覆盖。")
        if not old:
            existing = db.scalars(select(S.Setting).where(S.Setting.namespace == namespace).limit(64)).all()
            if len(existing) >= 64:
                raise HTTPException(409, "私有草稿数量已达上限。")
            if before_write:
                before_write()
            db.add(S.Setting(namespace=namespace, key=capability_key(draft.kind, draft.slug),
                             value=draft.model_dump(mode="json"), updated_at=utcnow()))
    return draft


def _publish(ledger, settings, plugins, namespace, body, *, before_write=None):
    key = capability_key("skill", body.slug)
    with ledger._tx() as db:
        # Serialize content-addressed writes too; use INSERT, never the legacy upsert.
        db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:scope, 0))"), {"scope": CAPABILITY_NS})
        row = db.get(S.Setting, (namespace, key))
        if not row:
            raise HTTPException(404, "未找到对应的私有 Skill。")
        draft = parse_draft(DraftRequest(kind="skill", slug=body.slug, name=row.value["name"],
                                         content=row.value["content"]))
        if row.value != draft.model_dump(mode="json") or draft.sha256 != body.sha256:
            raise HTTPException(409, "草稿已变化，请重新查看。")
        _check_name(db, namespace, plugins, draft)
        parsed = validate({"name": draft.name, "summary": draft.summary, "content": draft.content,
                           "access_tier": "readonly", "auto_attach": False, "enabled": False},
                          kind="skill", slug=body.slug)
        record = record_of(parsed)
        store = CapabilityStore(ledger, settings)
        if before_write:
            before_write()
        digest = store.put(draft.content)
        if store.read(digest) != draft.content.encode():
            raise HTTPException(409, "正文校验失败，请重新确认。")
        now = utcnow()
        record.update(sha256=digest, source="user", updated_at=now.isoformat())
        if before_write:
            before_write()
        db.add(S.Setting(namespace=CAPABILITY_NS, key=key, value=record, updated_at=now))
        return _view(record)


def register_draft_routes(router: APIRouter, ledger, plugins, settings):
    previews = OrderedDict()

    def owner(request: Request, response: Response) -> str:
        return private_namespace(request, response, settings, "toolbox")

    @router.get(_PATH, response_model=list[ToolDraft])
    def drafts(namespace: str = Depends(owner)):
        try:
            return _stored(ledger, namespace)
        except SQLAlchemyError:
            raise HTTPException(503, "暂时无法查询私有草稿。") from None

    @router.post(_PATH + "/preview", response_model=ToolDraft, openapi_extra=_body_schema(DraftRequest))
    async def preview_draft(request: Request, namespace: str = Depends(owner)):
        draft = parse_draft(await read_import_body(request, DraftRequest, MAX_BYTES))

        def available():
            with ledger.readonly() as db:
                _check_name(db, namespace, plugins, draft)

        try:
            await asyncio.to_thread(available)
        except SQLAlchemyError:
            raise HTTPException(503, "暂时无法检查重名。") from None
        key = (namespace, draft.sha256)
        previews[key] = time.monotonic() + 600
        previews.move_to_end(key)
        if len(previews) > 32:
            previews.popitem(last=False)
        return draft

    @router.post(_PATH, response_model=ToolDraft, openapi_extra=_body_schema(DraftConfirm))
    async def save_draft(request: Request, namespace: str = Depends(owner)):
        body = await read_import_body(request, DraftConfirm, MAX_BYTES)
        if not body.confirm:
            raise HTTPException(422, "请明确确认保存私有草稿。")
        draft = parse_draft(body)
        if body.sha256 != draft.sha256 or previews.get((namespace, draft.sha256), 0) <= time.monotonic():
            raise HTTPException(409, "内容已变化或预览已过期，请重新预览。")
        try:
            return await asyncio.to_thread(_save, ledger, namespace, plugins, draft)
        except SQLAlchemyError:
            raise HTTPException(503, "暂时无法确认保存结果，请刷新私有草稿。") from None

    @router.post(_PATH + "/publish", response_model=CapabilityView, openapi_extra=_body_schema(PublishSkill))
    async def publish_skill(request: Request, namespace: str = Depends(owner)):
        body = await read_import_body(request, PublishSkill, 512)
        if not body.confirm:
            raise HTTPException(422, "请确认将只读 Skill 加入整个工作区，默认停用。")
        try:
            return await asyncio.to_thread(_publish, ledger, settings, plugins, namespace, body)
        except IntegrityError:
            raise HTTPException(409, "工作区已有此项，不会覆盖。") from None
        except (ValueError, KeyError, LedgerError, OSError, SQLAlchemyError):
            raise HTTPException(503, "暂时无法确认加入结果，请刷新工作区。") from None

"""Local owner's drafts live outside the worker library, even after restart."""
from __future__ import annotations

import asyncio
import re
import time
import weakref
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
CAPABILITY_VERSION_NS = "capability_version"
MAX_CAPABILITY_VERSION = 999_999_999
_VERSION = re.compile(r"[1-9][0-9]{0,8}")
_WORKSPACE_MANAGE_SCOPES: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()


def _set_workspace_manage_scope(ledger, scope: str) -> None:
    """Remember which cloud-manage scope belongs to this registered workspace."""
    if isinstance(scope, str) and scope:
        _WORKSPACE_MANAGE_SCOPES[ledger] = scope


def _workspace_manage_scope(ledger) -> str:
    return _WORKSPACE_MANAGE_SCOPES.get(ledger, "")


def _capability_version_row(db, key: str):
    row = db.get(S.Setting, (CAPABILITY_VERSION_NS, key))
    if row is None:
        return None, 0
    value = row.value if isinstance(row.value, dict) else {}
    stored = value.get("last_version")
    return row, stored if type(stored) is int and stored >= 1 else 0


def _save_capability_version(db, row, key: str, version: int, now) -> None:
    if row is None:
        db.add(S.Setting(namespace=CAPABILITY_VERSION_NS, key=key,
                         value={"last_version": version}, updated_at=now))
    else:
        row.value = {"last_version": version}
        row.updated_at = now


def _legacy_capability_versions(db, scope: str, slug: str) -> tuple[int, int]:
    """Highest receipt version and highest delete-receipt version for one skill in this workspace."""
    if not scope:
        return 0, 0
    highest = deleted = 0
    rows = db.scalars(select(S.Idempotency).where(S.Idempotency.scope == scope)).all()
    for row in rows:
        result = row.result if isinstance(row.result, dict) else {}
        response = result.get("response")
        if not isinstance(response, dict):
            continue
        action, state = result.get("action"), response.get("state")
        if response.get("kind") != "skill" or response.get("slug") != slug:
            continue
        raw = response.get("version")
        if not ((action == "delete" and state == "deleted")
                or (action in ("rename", "enable", "disable") and state == "managed")):
            continue
        if type(raw) is int and 1 <= raw <= MAX_CAPABILITY_VERSION:
            version = raw
        elif isinstance(raw, str) and _VERSION.fullmatch(raw):
            version = int(raw)
        else:
            continue
        highest = max(highest, version)
        if action == "delete":
            deleted = max(deleted, version)
    return highest, deleted


def _capability_version_ceiling(db, scope: str, key: str, slug: str,
                                current: int | None) -> tuple[object, int, bool]:
    """Return (high-water row, highest known version, reused)."""
    row, stored = _capability_version_row(db, key)
    receipt_max, deleted_max = _legacy_capability_versions(db, scope, slug)
    highest = max(stored, receipt_max, current or 0)
    reused = current is not None and deleted_max >= current
    return row, highest, reused


def _next_capability_version(highest: int) -> int:
    next_version = 1 if highest < 1 else highest + 1
    if next_version > MAX_CAPABILITY_VERSION:
        raise HTTPException(409, "能力版本已耗尽，无法继续操作。")
    return next_version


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
        if before_write:
            before_write()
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
            db.flush()
            if before_write:
                before_write()
        elif before_write:
            before_write()
    return draft


def _publish(ledger, settings, plugins, namespace, body, *, before_write=None, source="user"):
    if source not in ("user", "intranet-http"):
        raise ValueError("invalid capability source")
    key = capability_key("skill", body.slug)
    with ledger._tx() as db:
        # Serialize content-addressed writes too; use INSERT, never the legacy upsert.
        db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:scope, 0))"), {"scope": CAPABILITY_NS})
        if before_write:
            before_write()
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
        version_row, highest, _reused = _capability_version_ceiling(
            db, _workspace_manage_scope(ledger), key, body.slug, None)
        next_version = _next_capability_version(highest)
        store = CapabilityStore(ledger, settings)
        if before_write:
            before_write()
        digest = store.put(draft.content)
        if store.read(digest) != draft.content.encode():
            raise HTTPException(409, "正文校验失败，请重新确认。")
        now = utcnow()
        record.update(sha256=digest, source=source, version=next_version, updated_at=now.isoformat(),
                      access_tier="readonly", auto_attach=False, enabled=False)
        if before_write:
            before_write()
        db.add(S.Setting(namespace=CAPABILITY_NS, key=key, value=record, updated_at=now))
        _save_capability_version(db, version_row, key, next_version, now)
        db.flush()
        if before_write:
            before_write()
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

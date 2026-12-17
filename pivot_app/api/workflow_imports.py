"""Local owner's unregistered workflow declarations. Never install files or reload the registry."""
from __future__ import annotations

import asyncio
import hmac
import json
import time
from collections import OrderedDict

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError

from pivot_app.api.contracts import PluginView
from pivot_app.api.handback import local_owner
from pivot_app.plugin import PluginRegistry
from pivot_app.plugin.imports import MAX_MANIFEST_BYTES, preview_manifest
from pivot_app.settings import AppSettings
from pivot_ledger import Ledger, schema as S
from pivot_ledger.types import utcnow


class PreviewRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    manifest: str


class ImportRequest(PreviewRequest):
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    confirm: bool


def _body_schema(dto):
    return {"requestBody": {"required": True, "content": {"application/json": {"schema": dto.model_json_schema()}}}}


def _unique_fields(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("duplicate field")
    return dict(pairs)


async def read_import_body(request: Request, dto, limit: int):
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise HTTPException(415, "请提交 JSON 格式的清单。")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > limit * 6 + 512:  # allow JSON unicode escapes
            raise HTTPException(413, "请求过大。")
        data.extend(chunk)
    try:
        return dto.model_validate(json.loads(data.decode(), object_pairs_hook=_unique_fields))
    except (ValueError, RecursionError):
        raise HTTPException(422, "请检查清单内容、字段和确认信息。") from None


async def _read(request: Request, dto, plugins: PluginRegistry):
    body = await read_import_body(request, dto, MAX_MANIFEST_BYTES)
    try:
        size = len(body.manifest.encode())
    except UnicodeError:
        raise HTTPException(422, "请检查清单内容。") from None
    if size > MAX_MANIFEST_BYTES:
        raise HTTPException(413, "工作流清单不能超过 16 KiB。")
    try:
        view = await asyncio.to_thread(preview_manifest, body.manifest)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    if plugins.exists(view["name"]):
        raise HTTPException(409, "同名工作流已注册，不会覆盖。")
    return body, view


def _stored(ledger: Ledger, namespace: str) -> list[dict]:
    stmt = select(S.Setting).where(S.Setting.namespace == namespace).order_by(S.Setting.key)
    with ledger.readonly() as db:
        return [dict(row.value) for row in db.scalars(stmt).all()]


def _insert(ledger: Ledger, namespace: str, view: dict) -> dict:
    with ledger._tx() as db:
        # Serialize creation even for a name not yet present. No update or upsert.
        db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:scope, 0))"), {"scope": namespace})
        current = db.get(S.Setting, (namespace, view["name"]))
        if current:
            if current.value["sha256"] != view["sha256"]:
                raise HTTPException(409, "私有库已有同名工作流，请更名后重新预览。")
            return dict(current.value)
        db.add(S.Setting(namespace=namespace, key=view["name"], value=view, updated_at=utcnow()))
    return view


def private_namespace(request: Request, response: Response, settings: AppSettings, library: str) -> str:
    if not request.headers.get("host") or (request.method == "POST" and not request.headers.get("origin")):
        raise HTTPException(403, "仅限本机同源会话。")
    try:
        local_owner(request, settings)
    except HTTPException as exc:
        raise HTTPException(exc.status_code, "请从本机主人会话访问私有库。") from None
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Vary"] = "Cookie"
    digest = hmac.digest(settings.terminal_cookie.encode(), f"pivot/{library}-library/v1".encode(), "sha256")
    return library + "_" + digest.hex()[:48]


def register_workflow_imports(router: APIRouter, ledger: Ledger, plugins: PluginRegistry, settings: AppSettings) -> None:
    # Short-lived proof of a successful preview, scoped to this application and owner.
    # A restart invalidates confirmation only; saved declarations stay in the ledger.
    previews: OrderedDict[tuple[str, str], float] = OrderedDict()

    def owner(request: Request, response: Response) -> str:
        return private_namespace(request, response, settings, "workflow")

    @router.get("/plugins/imports", response_model=list[PluginView])
    def private_workflows(namespace: str = Depends(owner)):
        try:
            return _stored(ledger, namespace)
        except SQLAlchemyError:
            raise HTTPException(503, "暂时无法读取私有库，请稍后重试。") from None

    @router.post("/plugins/preview", response_model=PluginView, openapi_extra=_body_schema(PreviewRequest))
    async def preview_workflow(request: Request, namespace: str = Depends(owner)):
        _, view = await _read(request, PreviewRequest, plugins)
        key = (namespace, view["sha256"])
        previews[key] = time.monotonic() + 600
        previews.move_to_end(key)
        if len(previews) > 32:
            previews.popitem(last=False)
        return view

    @router.post("/plugins/import", response_model=PluginView, openapi_extra=_body_schema(ImportRequest))
    async def import_workflow(request: Request, namespace: str = Depends(owner)):
        body, view = await _read(request, ImportRequest, plugins)
        if not body.confirm:
            raise HTTPException(422, "请明确确认导入。")
        if body.sha256 != view["sha256"] or previews.get((namespace, body.sha256), 0) <= time.monotonic():
            raise HTTPException(409, "内容已变化或预览已失效，请重新预览。")
        try:
            return await asyncio.to_thread(_insert, ledger, namespace, view)
        except SQLAlchemyError:
            raise HTTPException(503, "暂时无法确认保存结果，请刷新私有库。") from None

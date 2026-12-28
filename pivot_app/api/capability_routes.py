"""Capability library routes (ADR-0006 §5): list/catalog, install, switches, delete."""
from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from pivot_app.api.takeover import _headers_of, local_only
from pivot_app.capabilities import CapabilityPatch, CapabilityStore, catalog, install, validate
from pivot_app.plugin import PluginRegistry
from pivot_app.settings import AppSettings
from pivot_ledger import Ledger, LedgerError, schema as S
from pivot_ledger.equipment import CAPABILITY_NS, EQUIPMENT_KINDS, capability_key

MAX_BODY_BYTES = 300 * 1024


class CapabilityView(BaseModel):
    """One library entry, or with `?catalog_only=true` one built-in offered for install."""

    model_config = ConfigDict(extra="forbid")
    kind: str
    slug: str
    name: str
    summary: str = ""
    category: str = ""
    access_tier: str = "readonly"
    executors: list[str] = Field(default_factory=list)
    requires: list[str] = Field(default_factory=list)
    auto_attach: bool = True
    enabled: bool = True
    sha256: str = ""
    source: str = "user"
    updated_at: str | None = None
    # Names only: a credential value never leaves the control plane (ADR-0006 §7).
    worker_env: dict[str,bool] = Field(default_factory=dict)
    missing_env_keys: list[str] = Field(default_factory=list)
    env_keys: list[str] = Field(default_factory=list)
    # Installing one starts a command on a Worker, so it is local_only until /user/* is authenticated.
    executable: bool = False
    # Catalog only: whether the built-in is already installed, and the text an install sends back.
    installed: bool | None = Field(default=None, exclude_if=lambda v: v is None)
    content: str | None = Field(default=None, exclude_if=lambda v: v is None)


class DeleteResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: str
    slug: str
    deleted: bool


def _is_http_only(body: dict[str, Any]) -> bool:
    """Judged on the raw request: an http server runs no local command, anything else might."""
    servers = body.get("mcp")
    return isinstance(servers, dict) and bool(servers) and all(isinstance(s, dict) and s.get("type") == "http" for s in servers.values())


def _executable(record: dict[str, Any]) -> bool:
    servers = record.get("mcp") if record.get("kind") == "mcp" else None
    return record.get("kind") == "tool" or any(s.get("type") == "stdio" for s in (servers or {}).values())


def _view(record: dict[str, Any], **extra: Any) -> dict[str, Any]:
    import os
    servers = record.get("mcp") or {}
    keys = sorted({name for server in servers.values() for name in (server.get('env') or {})})
    names = ("kind", "slug", "name", "summary", "category", "access_tier", "executors", "requires", "auto_attach", "enabled", "sha256", "source", "updated_at")
    fields = {k: record.get(k) for k in names}
    values = {k: v for k, v in fields.items() if v is not None}
    values.update({"enabled": bool(record.get("enabled", True)), "auto_attach": bool(record.get("auto_attach", True))})
    values.update({"executable": _executable(record), "env_keys": keys, "missing_env_keys": [k for k in keys if not os.environ.get(k)], **extra})
    return CapabilityView(**values).model_dump(mode="json")


def _read(ledger: Ledger, kind: str, slug: str) -> dict[str, Any] | None:
    with ledger.readonly() as db:
        row = db.get(S.Setting, (CAPABILITY_NS, capability_key(kind, slug)))
        return dict(row.value or {}) if row is not None else None


async def _body(request: Request) -> dict[str, Any]:
    raw = await request.body()
    if len(raw) > MAX_BODY_BYTES:
        raise HTTPException(status_code=413, detail="能力定义超过 256 KiB。")
    try:
        body = json.loads(raw)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="请求正文不是合法 JSON。") from exc
    if not isinstance(body, dict):
        raise HTTPException(status_code=422, detail="请求正文必须是 JSON 对象。")
    return body


def _list_capabilities_rows(ledger: Ledger, plugins: PluginRegistry, *, catalog_only: bool) -> list[dict[str, Any]]:
    if catalog_only:
        installed = {key for key, _ in _library(ledger)}
        return [{**entry, "executors": ["claude-code"], "installed": capability_key("skill", entry["slug"]) in installed} for entry in catalog(plugins)]
    from datetime import timedelta
    from pivot_ledger.types import utcnow

    with ledger.readonly() as db:
        workers = list(db.scalars(select(S.Worker).where(~S.Worker.paused, ~S.Worker.revoked, S.Worker.last_seen_at > utcnow() - timedelta(seconds=90))))
    rows = [_view({**record, "sha256": record.get("sha256") or ""}) for _key, record in _library(ledger)]
    for row in rows:
        for w in workers:
            known = w.labels.get("capability_env", {})
            if row["env_keys"] and isinstance(known, dict) and all(k in known for k in row["env_keys"]):
                row["worker_env"][w.name] = all(known[k] is True for k in row["env_keys"])
    return rows


def register_capability_routes(router: APIRouter, ledger: Ledger, plugins: PluginRegistry, settings: AppSettings) -> None:
    from pivot_app.api.capability_drafts import register_draft_routes

    register_draft_routes(router, ledger, plugins, settings)

    @router.get("/capabilities", response_model=list[CapabilityView])
    def list_capabilities(catalog_only: bool = False) -> list[dict[str, Any]]:
        return _list_capabilities_rows(ledger, plugins, catalog_only=catalog_only)

    @router.put("/capabilities/{kind}/{slug}", response_model=CapabilityView)
    async def put_capability(kind: str, slug: str, request: Request, x_command_id: str = Header(default="")) -> dict[str, Any]:
        if kind not in EQUIPMENT_KINDS:
            raise HTTPException(status_code=404, detail="未知能力类型")
        if not x_command_id.strip():
            raise HTTPException(status_code=422, detail="缺少 X-Command-Id")
        body = await _body(request)
        # /user/* has no authentication yet, and a stdio MCP or a local tool is a command a Worker will
        # start: until M3 lands it can only be installed from the loopback console (ADR-0006 §5). This comes
        # before any validation, so a public deployment answers 404 and reveals nothing about the definition.
        if kind == "tool" or kind == "mcp" and not _is_http_only(body):
            local_only(settings, _headers_of(request))
        try:
            parsed = validate(body, kind=kind, slug=slug)
            return _view(install(ledger, CapabilityStore(ledger, settings), kind, slug, parsed.model_dump(mode="json")))
        except LedgerError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.message) from exc

    @router.patch("/capabilities/{kind}/{slug}", response_model=CapabilityView)
    def patch_capability(kind: str, slug: str, body: CapabilityPatch, x_command_id: str = Header(default="")) -> dict[str, Any]:
        """Only the two switches. No definition changes here, so an unauthenticated caller may use it."""
        if not x_command_id.strip():
            raise HTTPException(status_code=422, detail="缺少 X-Command-Id")
        if kind not in EQUIPMENT_KINDS:
            raise HTTPException(status_code=404, detail="未知能力类型")
        record = _read(ledger, kind, slug)
        if record is None:
            raise HTTPException(status_code=404, detail="能力不存在")
        record.update(body.model_dump(exclude_unset=True))
        ledger.upsert_setting(CAPABILITY_NS, capability_key(kind, slug), record)
        return _view(record)

    @router.delete("/capabilities/{kind}/{slug}", response_model=DeleteResult)
    def delete_capability(kind: str, slug: str, x_command_id: str = Header(default="")) -> dict[str, Any]:
        """Drops the library row. The stored skill text stays: a job may still reference its digest."""
        if not x_command_id.strip():
            raise HTTPException(status_code=422, detail="缺少 X-Command-Id")
        deleted = ledger.delete_setting(CAPABILITY_NS, capability_key(kind, slug)) if kind in EQUIPMENT_KINDS else False
        return {"kind": kind, "slug": slug, "deleted": deleted}


def _library(ledger: Ledger) -> list[tuple[str, dict[str, Any]]]:
    with ledger.readonly() as db:
        return [(row.key, dict(row.value or {})) for row in db.scalars(select(S.Setting).where(S.Setting.namespace == CAPABILITY_NS).order_by(S.Setting.key)).all()]

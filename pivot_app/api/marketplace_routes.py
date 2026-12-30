"""Marketplace & live MCP inspection routes under /api/v1/user."""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field

from pivot_app.api.capability_routes import _view
from pivot_app.marketplace import (
    add_source,
    build_marketplace_snapshot,
    delete_source,
    install_marketplace_item,
    invalidate_source_cache,
    list_sources,
    set_update_policy,
)
from pivot_app.marketplace_plugins import uninstall_marketplace_plugin
from pivot_app.marketplace_publish import publish_to_source, set_source_token, unpublish_from_source
from pivot_app.mcp_client import list_enabled_mcp_servers
from pivot_ledger import LedgerError


class MarketplaceInstallReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item_id: str | None = Field(default=None, max_length=160)
    url: str | None = Field(default=None, max_length=500)
    definition: dict[str, Any] | None = None
    expected_kind: Literal["skill", "mcp", "plugin"] | None = None
    auto_enable: bool = True


class MarketplaceTokenReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    publish_token: str = Field(default="", max_length=512, repr=False)


class MarketplaceSourceReq(MarketplaceTokenReq):
    name: str = Field(min_length=1, max_length=48)
    kind: Literal["http", "local_dir"] = "http"
    location: str = Field(min_length=1, max_length=500)


class MarketplacePublishReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: str
    kind: Literal["skill", "mcp", "plugin"]
    slug: str
    name: str = ""
    version: str = ""
    summary: str = ""
    category: str = ""
    publisher: str = ""
    origin: Literal["", "installed", "workspace", "user_home"] = ""
    definition: dict[str, Any] | None = None


class MarketplacePolicyReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    update_policy: Literal["auto", "manual"]


def _require_workbench(settings: Any) -> None:
    if getattr(settings, "cloud_restricted", getattr(settings, "cloud_origin", "")):
        raise HTTPException(status_code=403, detail="受限云端暂不支持能力商城操作。")


def _call_ledger(fn: Any, *args: Any, **kwargs: Any) -> Any:
    try:
        return fn(*args, **kwargs)
    except LedgerError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message) from None


class _SourceRoute(APIRoute):
    """FastAPI validation errors can echo the entire body, including the credential."""
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request):
            try:
                return await handler(request)
            except RequestValidationError:
                raise HTTPException(422, "请检查目录源及发布参数。") from None

        return handle


def _register_source_routes(router: APIRouter, ledger: Any, plugins: Any, settings: Any, bus: Any) -> None:
    routes = APIRouter(prefix="/marketplace", route_class=_SourceRoute)

    @routes.post("/sources", response_model=dict[str, Any])
    def post_marketplace_source(req: MarketplaceSourceReq) -> dict[str, Any]:
        _require_workbench(settings)
        return _call_ledger(add_source, ledger, settings, **req.model_dump())

    @routes.delete("/sources/{source_id}", response_model=dict[str, Any])
    def delete_marketplace_source(source_id: str) -> dict[str, Any]:
        _require_workbench(settings)
        return {"id": source_id, "deleted": _call_ledger(delete_source, ledger, source_id, settings)}

    @routes.put("/sources/{source_id}/token", response_model=dict[str, Any])
    def put_marketplace_token(source_id: str, req: MarketplaceTokenReq) -> dict[str, Any]:
        _require_workbench(settings)
        src = next((s for s in list_sources(ledger) if s.get("id") == source_id), None)
        if src is None:
            raise HTTPException(404, "商城目录源不存在。")
        if src["kind"] == "local_dir":
            _call_ledger(set_source_token, settings, source_id, "")
            return {"id": source_id, "can_publish": True}
        saved = _call_ledger(set_source_token, settings, source_id, req.publish_token)
        return {"id": source_id, "can_publish": saved}

    @routes.post("/publish", response_model=dict[str, Any])
    def post_marketplace_publish(req: MarketplacePublishReq) -> dict[str, Any]:
        _require_workbench(settings)
        return _call_ledger(publish_to_source, ledger, plugins, settings, **req.model_dump(),
                            bus=bus, invalidate_cache=invalidate_source_cache)

    @routes.delete("/published/{source_id}/{kind}/{slug}", response_model=dict[str, Any])
    def delete_marketplace_published(source_id: str, kind: Literal["skill", "mcp", "plugin"], slug: str) -> dict[str, Any]:
        _require_workbench(settings)
        return _call_ledger(unpublish_from_source, ledger, settings, source_id=source_id, kind=kind,
                            slug=slug, bus=bus, invalidate_cache=invalidate_source_cache)

    router.include_router(routes)


def register_marketplace_routes(router: APIRouter, ledger: Any, plugins: Any, settings: Any, *, bus: Any = None) -> None:
    @router.get("/marketplace", response_model=dict[str, Any])
    def get_marketplace(force_refresh: bool = False) -> dict[str, Any]:
        _require_workbench(settings)
        return _call_ledger(build_marketplace_snapshot, ledger, plugins, settings, force_refresh=force_refresh)

    @router.post("/marketplace/install", response_model=dict[str, Any])
    def post_marketplace_install(req: MarketplaceInstallReq) -> dict[str, Any]:
        _require_workbench(settings)
        result = _call_ledger(
            install_marketplace_item,
            ledger,
            plugins,
            settings,
            item_id=req.item_id,
            url=req.url,
            definition=req.definition,
            expected_kind=req.expected_kind,
            auto_enable=req.auto_enable,
            bus=bus,
        )
        return {"capability": _view(result["capability"]), "item_id": result.get("item_id")}

    _register_source_routes(router, ledger, plugins, settings, bus)

    @router.delete("/marketplace/plugins/{slug}", response_model=dict[str, Any])
    def delete_marketplace_plugin(slug: str) -> dict[str, Any]:
        _require_workbench(settings)
        return _call_ledger(uninstall_marketplace_plugin, ledger, plugins, settings, slug=slug, bus=bus)

    @router.put("/marketplace/policy", response_model=dict[str, Any])
    def put_marketplace_policy(req: MarketplacePolicyReq) -> dict[str, Any]:
        _require_workbench(settings)
        return {"update_policy": set_update_policy(ledger, req.update_policy)}

    @router.get("/mcp/tools", response_model=list[dict[str, Any]])
    async def get_mcp_tools(force_refresh: bool = False) -> list[dict[str, Any]]:
        _require_workbench(settings)
        return await list_enabled_mcp_servers(ledger, force=force_refresh)

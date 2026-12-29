"""Marketplace & live MCP inspection routes under /api/v1/user."""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from pivot_app.api.capability_routes import _view
from pivot_app.marketplace import (
    add_source,
    build_marketplace_snapshot,
    delete_source,
    install_marketplace_item,
    set_update_policy,
)
from pivot_app.marketplace_plugins import uninstall_marketplace_plugin
from pivot_app.mcp_client import list_enabled_mcp_servers
from pivot_ledger import LedgerError


class MarketplaceInstallReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item_id: str | None = Field(default=None, max_length=160)
    url: str | None = Field(default=None, max_length=500)
    definition: dict[str, Any] | None = None
    auto_enable: bool = True


class MarketplaceSourceReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=48)
    kind: Literal["http", "local_dir"] = "http"
    location: str = Field(min_length=1, max_length=500)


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


def register_marketplace_routes(router: APIRouter, ledger: Any, plugins: Any, settings: Any, *, bus: Any = None) -> None:
    @router.get("/marketplace")
    def get_marketplace(force_refresh: bool = False) -> dict[str, Any]:
        _require_workbench(settings)
        return _call_ledger(build_marketplace_snapshot, ledger, plugins, settings, force_refresh=force_refresh)

    @router.post("/marketplace/install")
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
            auto_enable=req.auto_enable,
            bus=bus,
        )
        return {"capability": _view(result["capability"]), "item_id": result.get("item_id")}

    @router.post("/marketplace/sources")
    def post_marketplace_source(req: MarketplaceSourceReq) -> dict[str, Any]:
        _require_workbench(settings)
        return _call_ledger(add_source, ledger, settings, name=req.name, kind=req.kind, location=req.location)

    @router.delete("/marketplace/sources/{source_id}")
    def delete_marketplace_source(source_id: str) -> dict[str, Any]:
        _require_workbench(settings)
        return {"id": source_id, "deleted": delete_source(ledger, source_id)}

    @router.delete("/marketplace/plugins/{slug}")
    def delete_marketplace_plugin(slug: str) -> dict[str, Any]:
        _require_workbench(settings)
        return _call_ledger(uninstall_marketplace_plugin, ledger, plugins, settings, slug=slug, bus=bus)

    @router.put("/marketplace/policy")
    def put_marketplace_policy(req: MarketplacePolicyReq) -> dict[str, Any]:
        _require_workbench(settings)
        return {"update_policy": set_update_policy(ledger, req.update_policy)}

    @router.get("/mcp/tools")
    async def get_mcp_tools(force_refresh: bool = False) -> list[dict[str, Any]]:
        _require_workbench(settings)
        return await list_enabled_mcp_servers(ledger, force=force_refresh)

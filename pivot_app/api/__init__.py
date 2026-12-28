from __future__ import annotations
import hmac
import logging
from typing import Any
import httpx
from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from pivot_app.plugin import PluginRegistry
from pivot_app.settings import AppSettings
from pivot_ledger import Ledger, LedgerError
from pivot_ledger import schema as S
class JoinCodeReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ttl_s: int = Field(default=600, ge=30, le=86400)
    uses: int = Field(default=1, ge=1, le=100)
def _require_admin(token: str, settings: AppSettings) -> None:
    if not token or not hmac.compare_digest(token, settings.admin_token):
        raise HTTPException(status_code=401, detail="invalid admin token")
def make_admin_router(ledger: Ledger, plugins: PluginRegistry, settings: AppSettings) -> APIRouter:
    router = APIRouter(prefix="/api/v1/admin", tags=["admin"])
    @router.get("/channels")
    async def list_channels(x_admin_token: str = Header(default="")) -> list[dict[str, Any]]:
        _require_admin(x_admin_token, settings)
        with ledger.readonly() as db:
            rows = [
                {"name": r.key, **dict(r.value or {})}
                for r in db.query(S.Setting).filter(S.Setting.namespace == "channel").all()
            ]
        out: list[dict[str, Any]] = []
        async with httpx.AsyncClient(timeout=2.0) as cli:
            for ch in rows:
                addr = str(ch.get("addr") or "").rstrip("/")
                manifest: dict[str, Any] = {"name": ch["name"], "status": "offline"}
                if addr:
                    try:
                        r = await cli.get(f"http://{addr}/manifest")
                        if r.status_code == 200:
                            manifest = {**manifest, **r.json(), "status": "online"}
                    except Exception:
                        logging.getLogger(__name__).debug("channel probe failed for %s", ch["name"], exc_info=True)
                out.append(manifest)
        return out
    @router.post("/plugins/reload")
    def reload_plugins(x_admin_token: str = Header(default="")) -> dict[str, Any]:
        _require_admin(x_admin_token, settings)
        return plugins.reload()
    @router.post("/join-codes")
    def create_join_code(req: JoinCodeReq, x_admin_token: str = Header(default="")) -> dict[str, Any]:
        _require_admin(x_admin_token, settings)
        code = ledger.create_join_code(ttl_s=req.ttl_s, uses=req.uses)
        return {"join_code": code, "ttl_s": req.ttl_s, "uses": req.uses}
    @router.post("/workers/{worker_id}/revoke")
    def revoke_worker(worker_id: str, x_admin_token: str = Header(default="")) -> dict[str, Any]:
        _require_admin(x_admin_token, settings)
        try:
            return ledger.revoke_worker(worker_id)
        except LedgerError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.message)
    return router

from pivot_app.api.executors import make_executor_router, register_executor_routes
from pivot_app.api.user import make_user_router
from pivot_app.api.worker import make_worker_router
__all__ = ["make_admin_router", "make_executor_router", "make_user_router", "make_worker_router", "register_executor_routes"]

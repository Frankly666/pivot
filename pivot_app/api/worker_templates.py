"""User API for Worker templates (ADR-0007)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Path, Request
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute

from pivot_app.api.takeover import _headers_of, local_only
from pivot_app.api.user import _cloud_restricted
from pivot_app.settings import AppSettings
from pivot_app.sse import EventBus
from pivot_app.worker_templates import (
    WorkerTemplateDeleteResult,
    WorkerTemplatePatch,
    WorkerTemplateView,
    WorkerTemplateWrite,
    delete_worker_template,
    list_template_views,
    patch_worker_template,
    reset_worker_template,
    upsert_worker_template,
)
from pivot_ledger import Ledger, LedgerError
from pivot_ledger.worker_templates import TEMPLATE_SLUG_PATTERN

Slug = Annotated[str, Path(pattern=TEMPLATE_SLUG_PATTERN)]


class _TemplateRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request: Request):
            try:
                return await handler(request)
            except RequestValidationError as exc:
                # Invalid input can contain credentials. Return only the field location.
                field = ".".join(map(str, exc.errors()[0]["loc"]))
                raise HTTPException(422, f"请检查请求参数 {field}。") from None
            except LedgerError as exc:
                raise HTTPException(exc.status, exc.message) from None

        return handle


def register_worker_template_routes(
    router: APIRouter,
    ledger: Ledger,
    settings: AppSettings,
    *,
    bus: EventBus,
) -> None:
    def authorize(request: Request, x_command_id: str = Header(alias="X-Command-Id")) -> None:
        if _cloud_restricted(settings):
            raise HTTPException(403, "受限云端不支持修改 Worker 模板。")
        if not x_command_id.strip():
            raise HTTPException(422, "缺少 X-Command-Id")
        if getattr(settings, "owner_workbench", False):
            origin = request.headers.get("origin", "").strip().rstrip("/").lower()
            allowed = (getattr(settings, "cloud_origin", "") or "").strip().rstrip("/").lower()
            if origin and allowed and origin != allowed:
                raise HTTPException(403, "仅允许同源请求修改 Worker 模板。")
            return
        local_only(settings, _headers_of(request))

    def refreshed(result: dict[str, Any]) -> dict[str, Any]:
        bus.publish("runtime", {"worker_templates_refresh": True}, session_id="user:primary", channel="web")
        return result

    @router.get("/worker-templates", response_model=list[WorkerTemplateView])
    def get_worker_templates(enabled_only: bool = False) -> list[dict[str, Any]]:
        return list_template_views(ledger, enabled_only=enabled_only)

    writes = APIRouter(
        prefix="/worker-templates", dependencies=[Depends(authorize)], route_class=_TemplateRoute
    )

    @writes.put("/{slug}", response_model=WorkerTemplateView)
    def put_template(slug: Slug, body: WorkerTemplateWrite) -> dict[str, Any]:
        return refreshed(upsert_worker_template(ledger, slug, body.model_dump()))

    @writes.patch("/{slug}", response_model=WorkerTemplateView)
    def patch_template(slug: Slug, body: WorkerTemplatePatch) -> dict[str, Any]:
        return refreshed(patch_worker_template(ledger, slug, body.model_dump(exclude_none=True)))

    @writes.post("/{slug}/reset", response_model=WorkerTemplateView)
    def reset_template(slug: Slug) -> dict[str, Any]:
        return refreshed(reset_worker_template(ledger, slug))

    @writes.delete("/{slug}", response_model=WorkerTemplateDeleteResult)
    def delete_template(slug: Slug) -> dict[str, Any]:
        return refreshed(delete_worker_template(ledger, slug))

    router.include_router(writes)

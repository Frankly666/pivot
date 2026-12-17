"""Private Web automation controls. No public, IM, agent or Worker entry point."""
import asyncio
import logging
from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import SQLAlchemyError

from pivot_app.api.coding_projects import private_web
from pivot_ledger.schedule_clock import ScheduleDraft
from pivot_ledger.schedules import ScheduleStore
from pivot_ledger.types import LedgerError

OWNER = "user:primary"


class ScheduleRun(BaseModel):
    id: str
    version: int
    trigger: Literal["scheduled", "manual"]
    status: Literal["reminded", "changed", "unchanged", "failed", "skipped"]
    scheduled_at: datetime
    ran_at: datetime
    summary: str
    task_ids: list[str]
    notified: bool


class ScheduleView(BaseModel):
    id: str
    version: int
    draft: ScheduleDraft
    state: Literal["active", "paused", "archived", "completed"]
    next_run_at: datetime | None
    last_run: ScheduleRun | None
    unread_count: int


class ScheduleUnread(BaseModel):
    unread_count: int


class ScheduleList(BaseModel):
    items: list[ScheduleView]
    server_now: datetime


class ScheduleHistory(BaseModel):
    items: list[ScheduleRun]
    has_more: bool


class SchedulePreview(BaseModel):
    next_runs: list[datetime]


class ScheduleCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    draft: ScheduleDraft


class ScheduleEdit(ScheduleCreate):
    version: int = Field(strict=True, gt=0)


class ScheduleCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    version: int = Field(strict=True, gt=0)
    through_run_id: str | None = Field(default=None, pattern=r"^[1-9][0-9]{0,9}$")


class _PrivateRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request):
            try:
                return await handler(request)
            except RequestValidationError:
                # Do not reflect invalid private free-text drafts in FastAPI error bodies.
                raise HTTPException(422, "请检查时间、范围及提醒内容，勿填写敏感信息。") from None
            except LedgerError as exc:
                raise HTTPException(exc.status, exc.message) from None
            except SQLAlchemyError:
                raise HTTPException(503, "定时任务存储不可用，请联系管理员检查扩展表和权限。") from None
        return handle


def register_schedules(router, ledger, settings):
    store = ScheduleStore(ledger, OWNER)

    def authenticate(request: Request, response: Response):
        private_web(request, settings)
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["Vary"] = "Cookie"

    routes = APIRouter(prefix="/schedules", dependencies=[Depends(authenticate)], route_class=_PrivateRoute)

    @routes.get("", response_model=ScheduleList)
    def list_schedules():
        return dict(items=store.list(), server_now=store.clock())

    @routes.get("/unread", response_model=ScheduleUnread)
    def unread_schedules():
        return dict(unread_count=store.unread())

    @routes.post("/preview", response_model=SchedulePreview)
    def preview_schedule(draft: ScheduleDraft):
        return dict(next_runs=store.preview(draft))

    @routes.post("", response_model=ScheduleView)
    def create_schedule(body: ScheduleCreate):
        return store.command("create", body.request_id, draft=body.draft)

    @routes.put("/{plan_id}", response_model=ScheduleView)
    def edit_schedule(plan_id: UUID, body: ScheduleEdit):
        return store.command("edit", body.request_id, plan_id=str(plan_id), version=body.version, draft=body.draft)

    @routes.get("/{plan_id}/runs", response_model=ScheduleHistory)
    def schedule_runs(plan_id: UUID, before: int | None = Query(None, gt=0, le=2147483647)):
        return store.history(str(plan_id), before)

    @routes.post("/{plan_id}/{action}", response_model=ScheduleView)
    def schedule_command(plan_id: UUID, action: Literal["pause", "resume", "run", "skip", "archive", "read"],
                         body: ScheduleCommand):
        mark = int(body.through_run_id) if body.through_run_id else None
        if (action == "read") != bool(mark) or mark and mark > 2147483647:
            raise HTTPException(422, "请指定已查看的运行记录。")
        return store.command(action, body.request_id, plan_id=str(plan_id), version=body.version, through_run_id=mark)

    router.include_router(routes)


async def run_schedules(ledger, settings):
    if not settings.terminal_cookie or settings.public_origin or settings.host not in {"127.0.0.1", "localhost"}:
        return
    store = ScheduleStore(ledger, OWNER)
    while True:
        try:
            for _ in range(16):
                if not await asyncio.to_thread(store.tick):
                    break
        except Exception as exc:
            logging.warning("Schedule sweep failed (%s)", type(exc).__name__)
        await asyncio.sleep(10)

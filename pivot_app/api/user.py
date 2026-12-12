"""User API + SSE routes (03 §6, §6.1)."""

from __future__ import annotations

import asyncio
import uuid
from pathlib import Path
from urllib.parse import unquote
from typing import Any, Literal

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, Response as RawResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pivot_app.actions import ActionProjector, ActionReq, ActionResult, GateResolutionCard, TaskCard, bind, resolve_gate_action, run_action
from pivot_app.attachments import AttachmentStore, MAX_ATTACHMENT_BYTES
from pivot_app.model_catalog import ConsoleDto, ModelCatalog, SettingsView, same_origin_request, selected_model
from pivot_app.plugin import PluginRegistry
from pivot_app.plugin.loader import PluginManifest
from pivot_app.runner import TurnRunner
from pivot_app.settings import AppSettings
from pivot_app.sse import EventBus
from pivot_ledger import Ledger, LedgerError, TaskSpec
from pivot_ledger import schema as S
from pivot_ledger.types import GateView, MessageView
from pivot_ledger.views import get_task, list_tasks, list_workers, snapshot


class AttachmentRefReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    handle: str = Field(pattern=r"^att_[A-Za-z0-9_-]{32}$")


class PostMessageReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_message_id: str = Field(min_length=1, max_length=128)
    text: str = Field(default="", max_length=4000)
    task_ref: str | None = None
    attachments: list[AttachmentRefReq] = Field(default_factory=list, max_length=4)
    channel: str = "web"
    peer_id: str | None = None


class MessageReceipt(BaseModel):
    message_id: str
    session_id: str
    client_message_id: str
    turn_id: str | None = None
    status: str
    duplicate: bool


class TurnAbortResult(BaseModel):
    aborted: bool
    status: str
    turn_id: str
    session_id: str


class ActiveTurn(BaseModel):
    turn_id: str | None = None
    status: str
    message_id: str


class AttachmentDto(BaseModel):
    handle: str
    title: str
    media_type: str
    size: int


class WorkerView(BaseModel):
    id: str
    name: str
    labels: dict[str, Any] = Field(default_factory=dict)
    capacity: int
    revoked: bool
    paused: bool
    last_seen_at: str | None = None


class PluginView(PluginManifest):
    """The manifest itself is the contract; the registry adds only the frozen archive digest."""

    executor: str
    renderer: str
    sha256: str


class EventView(BaseModel):
    id: str
    kind: str
    summary: str
    actor: str
    occurred_at: str
    # Optional DiffStat fields mapped from ledger events.detail (JSONB). Absent when producer did not supply them.
    path: str | None = None
    additions: int | None = None
    deletions: int | None = None
    # Only present for an event whose producer forwarded a real `type=thinking` frame.
    # `thinking_duration_ms` is null when the provider did not report a span; no placeholder.
    thinking: str | None = None
    thinking_duration_ms: int | None = None


class TaskDetail(BaseModel):
    task: TaskCard
    events: list[EventView] = Field(default_factory=list)
    gates: list[GateView] = Field(default_factory=list)


class SnapshotView(BaseModel):
    session_id: str
    paused: bool
    active_turn: ActiveTurn | None = None
    messages: list[MessageView] = Field(default_factory=list)
    tasks: list[TaskCard] = Field(default_factory=list)
    gates: list[GateView] = Field(default_factory=list)
    preferences: dict[str, str | None] = Field(default_factory=dict)
    workers: list[WorkerView] = Field(default_factory=list)
    plugins: list[PluginView] = Field(default_factory=list)


class ResolveGateReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision_id: str = Field(min_length=1, max_length=128)
    decision: Literal["approve", "reject", "answer", "accept", "rework"]
    text: str | None = None


class PriorityReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    priority: int = Field(ge=0, le=3)


class FollowupReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plugin: str
    goal: str
    title: str = Field(max_length=60)
    command_id: str | None = None


class UiSchemaItem(BaseModel):
    key: str
    schema_: dict[str, Any] = Field(default_factory=dict, alias="schema")


class ChannelView(BaseModel):
    name: str
    addr: str | None = None
    status: str | None = None


class SettingsDto(SettingsView):
    paused: bool
    ui_schema: list[UiSchemaItem] = Field(default_factory=list)
    channels: list[ChannelView] = Field(default_factory=list)


class SettingsReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    paused: bool | None = None
    model: str | None = None
    ui_schema: dict[str, dict[str, Any]] | None = None


class WorkerPauseResult(BaseModel):
    id: str
    paused: bool
    revoked: bool


def derive_session_id(channel: str = Query(default="web"), peer_id: str | None = Query(default=None)) -> str:
    """Channel/peer pair -> owning session; every session-scoped route takes this one dependency."""
    if channel == "web":
        return "user:primary"
    if not peer_id:
        raise HTTPException(status_code=422, detail="peer_id required when channel != web")
    return f"im:{channel}:{peer_id}"


def _owned_task(ledger: Ledger, task_id: str, session_id: str) -> S.Task:
    with ledger.readonly() as db:
        task = db.get(S.Task, task_id)
        if task is None or task.session_id != session_id:
            raise HTTPException(status_code=404, detail="任务不存在或无权操作。")
        return task


def _register_chat_routes(router: APIRouter, ledger: Ledger, plugins: PluginRegistry, runner: TurnRunner, bus: EventBus, router_settings: AppSettings) -> None:
    @router.post("/messages", response_model=MessageReceipt)
    async def post_message(req: PostMessageReq, bg: BackgroundTasks) -> dict[str, Any]:
        sid = derive_session_id(req.channel, req.peer_id)
        with ledger.readonly() as db:
            existing = db.scalars(select(S.Message).where(S.Message.session_id == sid, S.Message.client_message_id == req.client_message_id)).first()
        mv = _call(ledger.accept_message, sid, req.client_message_id, req.text, channel=req.channel, peer_id=req.peer_id, task_ref=req.task_ref, attachments=[ref.model_dump() for ref in req.attachments], model=selected_model(ledger, router_settings))
        if existing is None:
            bus.publish("message", {"message": mv.model_dump(mode="json")}, session_id=sid, channel=req.channel)
        if mv.status in {"pending", "processing"} and mv.turn_id:
            runner.schedule(mv.turn_id, session_id=sid, channel=req.channel)
        return {"message_id": mv.id, "session_id": sid, "client_message_id": mv.client_message_id, "turn_id": mv.turn_id, "status": mv.status, "duplicate": existing is not None}

    @router.post("/turns/abort", response_model=TurnAbortResult)
    async def abort_turn(turn_id: str = Query(min_length=1), sid: str = Depends(derive_session_id)) -> dict[str, Any]:
        # async route: runner.schedule() needs the running loop, not FastAPI's thread pool.
        # The stop request goes through the ledger first; only it decides whether this route
        # publishes the aborted pair. process()'s cancel branch then commits without republishing.
        try:
            stopped = await asyncio.to_thread(_call, ledger.request_turn_stop, turn_id, sid)
        except HTTPException:
            raise
        runner.request_stop(turn_id)
        if stopped.status == "aborted":
            bus.publish("message", {"message": stopped.model_dump(mode="json")}, session_id=sid, channel=stopped.channel)
            bus.publish("turn", {"phase": "end", "turn_id": turn_id, "status": "aborted", "task_ids": []}, session_id=sid, channel=stopped.channel)
        runner.claim_next(sid)
        return {"aborted": stopped.status == "aborted", "status": stopped.status, "turn_id": turn_id, "session_id": sid}

    @router.get("/stream", response_class=StreamingResponse, responses={200: {"content": {"text/event-stream": {"schema": {"type": "string"}}}}})
    async def stream(after: int = Query(default=0, ge=0), channel: str = Query(default="web"), sid: str = Depends(derive_session_id), once: bool = Query(default=False)) -> StreamingResponse:
        return StreamingResponse(bus.subscribe(after_cursor=after, channel=channel, session_id=sid, once=once), media_type="text/event-stream")

    @router.get("/snapshot", response_model=SnapshotView)
    def get_snapshot(sid: str = Depends(derive_session_id)) -> dict[str, Any]:
        with ledger.readonly() as db:
            return _snapshot(db, sid, plugins, bind(bus, ledger, plugins))

    @router.get("/messages", response_model=list[MessageView])
    def get_messages(before: str | None = Query(default=None), sid: str = Depends(derive_session_id)) -> list[dict[str, Any]]:
        with ledger.readonly() as db:
            msgs = snapshot(db, sid)["messages"]
            return [m for m in msgs if m["id"] != before] if before else msgs


def _register_attachment_routes(router: APIRouter, ledger: Ledger, settings: AppSettings) -> None:
    @router.post("/attachments", response_model=AttachmentDto)
    async def upload_attachment(request: Request, x_attachment_name: str = Header(default=""), sid: str = Depends(derive_session_id)) -> dict[str, Any]:
        body = await request.body()
        if len(body) > MAX_ATTACHMENT_BYTES:
            raise HTTPException(status_code=413, detail="单份附件不得超过 8 MiB，消息合计不得超过 8 MiB。")
        return _call(AttachmentStore(ledger, settings).create, sid, body, unquote(x_attachment_name))

    @router.get("/attachments/{handle}", response_class=RawResponse, responses={200: {"content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}}}})
    def preview_attachment(handle: str, sid: str = Depends(derive_session_id)) -> Response:
        meta, data = _call(AttachmentStore(ledger, settings).read, handle, session_id=sid)
        return Response(content=data, media_type=str(meta["media_type"]), headers={"Content-Disposition": "inline", "Cache-Control": "private, no-store"})


def _call(fn: Any, *args: Any, **kwargs: Any) -> Any:
    """A LedgerError keeps its own HTTP status and message on every route, old and new."""
    try:
        return fn(*args, **kwargs)
    except LedgerError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message)


def _snapshot(db: Session, sid: str, plugins: PluginRegistry, projector: ActionProjector) -> dict[str, Any]:
    snap = snapshot(db, sid)
    snap["tasks"] = projector.cards(db, snap["tasks"])
    snap["workers"] = list_workers(db)
    snap["plugins"] = plugins.list_views()
    return snap


def _register_task_routes(router: APIRouter, ledger: Ledger, plugins: PluginRegistry, bus: EventBus, settings: AppSettings, projector: ActionProjector, runner: TurnRunner | None = None) -> None:
    @router.get("/tasks", response_model=list[TaskCard])
    def get_tasks(state: str | None = Query(default=None), limit: int = Query(default=50, ge=1, le=200), sid: str = Depends(derive_session_id)) -> list[TaskCard]:
        with ledger.readonly() as db:
            return projector.cards(db, list_tasks(db, state=state, limit=limit, session_id=sid))

    @router.get("/tasks/{task_id}", response_model=TaskDetail)
    def get_task_view(task_id: str, sid: str = Depends(derive_session_id)) -> dict[str, Any]:
        with ledger.readonly() as db:
            data = get_task(db, task_id, session_id=sid)
            if data is None:
                raise HTTPException(status_code=404, detail="task not found")
            return {**data, "task": projector.card(data["task"], data["gates"])}

    @router.post("/tasks/{task_id}/actions/{action_id}", response_model=ActionResult)
    def run_task_action(task_id: str, action_id: str, req: ActionReq, sid: str = Depends(derive_session_id)) -> ActionResult:
        return _call(run_action, projector, bus, ledger, plugins, task_id, action_id, req, sid)

    @router.post("/tasks/{task_id}/cancel", response_model=TaskCard)
    def cancel_task(task_id: str, x_command_id: str = Header(default=""), sid: str = Depends(derive_session_id)) -> TaskCard:
        _call(ledger.cancel_task, x_command_id or f"cmd_{uuid.uuid4().hex[:12]}", task_id, "user", sid)
        return projector.publish(bus, task_id)

    @router.post("/tasks/{task_id}/priority", response_model=TaskCard)
    def set_priority(task_id: str, req: PriorityReq, x_command_id: str = Header(default=""), sid: str = Depends(derive_session_id)) -> TaskCard:
        _owned_task(ledger, task_id, sid)
        _call(ledger.set_priority, x_command_id or f"cmd_{uuid.uuid4().hex[:12]}", task_id, req.priority)
        return projector.publish(bus, task_id)

    @router.post("/tasks/{task_id}/followup", response_model=TaskCard)
    def followup_task(task_id: str, req: FollowupReq, sid: str = Depends(derive_session_id)) -> TaskCard:
        _owned_task(ledger, task_id, sid)
        lp = plugins.get(req.plugin)
        if lp is None:
            raise HTTPException(status_code=422, detail=f"unknown plugin: {req.plugin}")
        created = _call(ledger.create_task, req.command_id or f"fu_{uuid.uuid4().hex[:12]}", TaskSpec(title=req.title, goal=req.goal, plugin=req.plugin, after_task=task_id, session_id=sid, access=lp.manifest.access, requires=tuple(lp.manifest.requires), plugin_sha256=lp.sha256, plugin_bundle_uri=f"/api/v1/worker/plugins/{lp.manifest.name}/{lp.sha256}.tar"))  # type: ignore[arg-type]
        return projector.publish(bus, created.id)

    @router.post("/gates/{gate_id}/resolve", response_model=GateResolutionCard)
    async def resolve_gate(gate_id: str, req: ResolveGateReq, sid: str = Depends(derive_session_id)) -> GateResolutionCard:
        # A session clarify answer becomes a turn; the ledger hands it to the runner right after
        # its transaction commits (bound scheduler, the app's own loop).
        return await asyncio.to_thread(_call, resolve_gate_action, projector, bus, ledger, req.decision_id, gate_id, req.decision, req.text, sid)

    @router.get("/artifacts/{sha256}", response_class=FileResponse, responses={200: {"content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}}}})
    def get_artifact(sha256: str, sid: str = Depends(derive_session_id)) -> FileResponse:
        with ledger.readonly() as db:
            task = db.scalars(select(S.Task).where(S.Task.session_id == sid, S.Task.artifacts.contains([{"sha256": sha256}]))).first()
        path = (settings.artifacts_dir or settings.root_dir / ".artifacts" / "blobs") / Path(sha256).name
        if task is None or not path.is_file():
            raise HTTPException(status_code=404, detail="artifact not found")
        return FileResponse(path)


def _settings_payload(ledger: Ledger, settings: AppSettings, catalog: ModelCatalog) -> dict[str, Any]:
    with ledger.readonly() as db:
        paused_row = db.get(S.Setting, ("runtime", "paused"))
        ui_rows = [{"key": r.key, "schema": dict(r.value or {})} for r in db.query(S.Setting).filter(S.Setting.namespace == "ui_schema").all()]
        ch_rows = [{"name": r.key, **dict(r.value or {})} for r in db.query(S.Setting).filter(S.Setting.namespace == "channel").all()]
        paused = bool((paused_row.value or {}).get("paused", False)) if paused_row else False
    model_view = SettingsView(model=selected_model(ledger, settings), model_catalog=catalog.current, model_console=catalog.console_dto())
    return {"paused": paused, **model_view.model_dump(mode="json"), "ui_schema": ui_rows, "channels": ch_rows}


def _update_settings(ledger: Ledger, bus: EventBus, settings: AppSettings, catalog: ModelCatalog, body: SettingsReq, command_id: str) -> dict[str, Any]:
    given = body.model_fields_set
    if "model" in given:
        if not isinstance(body.model, str) or catalog.current.state != "verified" or body.model not in {m.id for m in catalog.current.models}:
            raise HTTPException(status_code=422, detail="请刷新模型目录并选择已验证的模型；原选择未变。")
        ledger.upsert_setting("model", "router", {"id": body.model})
    if "paused" in given:
        ledger.set_runtime(command_id, paused=bool(body.paused))
        bus.publish("runtime", {"paused": bool(body.paused)})
    for k, v in (body.ui_schema or {}).items():
        ledger.upsert_setting("ui_schema", str(k), dict(v))
    return _settings_payload(ledger, settings, catalog)


def _workbench_response(request: Request, catalog: ModelCatalog) -> Response:
    """Never let a cross-site request, or any cache, receive an automatic console session."""
    response = Response(content=ConsoleDto(state="blocked", message="跨站请求不能触发 Magpie 自动登录；请从 Pivot2 同源页面打开工作台。").model_dump_json(), media_type="application/json")
    response.headers["Cache-Control"] = "no-store"
    if not same_origin_request(request.headers):
        response.status_code = 403
        return response
    view, sessions = catalog.console_response(request.headers, request.cookies)
    response = Response(content=view.model_dump_json(), media_type="application/json", headers={"Cache-Control": "no-store"})
    forwarded = request.headers.get("x-forwarded-proto", "").split(",")[0].strip()
    secure = forwarded == "https" or request.url.hostname not in {"127.0.0.1", "localhost", "::1"}
    for name, value, max_age in sessions:
        response.set_cookie(name, value, path="/magpie/", max_age=max_age, secure=secure, httponly=True, samesite="lax")
    return response


def _register_config_routes(router: APIRouter, ledger: Ledger, plugins: PluginRegistry, bus: EventBus, settings: AppSettings, catalog: ModelCatalog | None = None) -> None:
    catalog = catalog or ModelCatalog(settings)

    @router.get("/plugins", response_model=list[PluginView])
    def list_plugins() -> list[dict[str, Any]]:
        return plugins.list_views()

    @router.get("/preferences", response_model=dict[str, str | None])
    def get_preferences() -> dict[str, Any]:
        with ledger.readonly() as db:
            return snapshot(db, "user:primary")["preferences"]

    @router.put("/preferences", response_model=dict[str, str | None])
    def put_preferences(body: dict[str, str | None]) -> dict[str, Any]:
        for k, v in body.items():
            ledger.remember(f"pref_{uuid.uuid4().hex[:10]}", k, v)
        with ledger.readonly() as db:
            return snapshot(db, "user:primary")["preferences"]

    @router.get("/workbench", response_model=ConsoleDto)
    def get_workbench(request: Request) -> Response:
        return _workbench_response(request, catalog)

    @router.get("/settings", response_model=SettingsDto)
    def get_settings(refresh_models: bool = Query(default=False)) -> dict[str, Any]:
        if refresh_models:
            catalog.refresh()
        return _settings_payload(ledger, settings, catalog)

    @router.put("/settings", response_model=SettingsDto)
    def put_settings(body: SettingsReq, x_command_id: str = Header(default="")) -> dict[str, Any]:
        cid = x_command_id or f"cmd_{uuid.uuid4().hex[:12]}"
        return _update_settings(ledger, bus, settings, catalog, body, cid)

    @router.get("/workers", response_model=list[WorkerView])
    def get_workers() -> list[dict[str, Any]]:
        with ledger.readonly() as db:
            return list_workers(db)

    @router.post("/workers/{worker_id}/pause", response_model=WorkerPauseResult)
    def pause_worker(worker_id: str) -> dict[str, Any]:
        return ledger.set_worker_paused(worker_id, True)

    @router.post("/workers/{worker_id}/resume", response_model=WorkerPauseResult)
    def resume_worker(worker_id: str) -> dict[str, Any]:
        return ledger.set_worker_paused(worker_id, False)

    @router.api_route("/channels/{name}/{subpath:path}", methods=["GET", "POST", "PUT", "DELETE"], response_class=RawResponse, responses={200: {"content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}}}})
    async def proxy_channel(name: str, subpath: str, request: Request) -> Response:
        with ledger.readonly() as db:
            row = db.get(S.Setting, ("channel", name))
        if row is None or not (row.value or {}).get("addr"):
            raise HTTPException(status_code=404, detail=f"channel not configured: {name}")
        url = f"http://{str(row.value['addr']).rstrip('/')}/{subpath.lstrip('/')}"
        async with httpx.AsyncClient(timeout=10.0) as cli:
            resp = await cli.request(request.method, url, content=await request.body(), params=request.query_params)
        return Response(content=resp.content, status_code=resp.status_code, media_type=resp.headers.get("content-type"))


def make_user_router(ledger: Ledger, plugins: PluginRegistry, runner: TurnRunner, bus: EventBus, settings: AppSettings, catalog: ModelCatalog | None = None, terminals: Any | None = None) -> APIRouter:
    router = APIRouter(prefix="/api/v1/user", tags=["user"])
    _register_chat_routes(router, ledger, plugins, runner, bus, settings)
    _register_attachment_routes(router, ledger, settings)
    _register_task_routes(router, ledger, plugins, bus, settings, bind(bus, ledger, plugins), runner)
    _register_config_routes(router, ledger, plugins, bus, settings, catalog)
    from pivot_app.api.executors import register_executor_routes
    from pivot_app.api.takeover import register_takeover_routes
    from pivot_app.terminals import TerminalRegistry

    register_executor_routes(router, ledger)
    from pivot_app.api.capabilities import register_capability_routes

    register_capability_routes(router, ledger, plugins, settings)
    register_takeover_routes(router, ledger, settings, terminals or TerminalRegistry())
    return router

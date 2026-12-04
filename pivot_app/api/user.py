"""User API + SSE routes (03 §6, §6.1)."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

import httpx
from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from pivot_app.attachments import AttachmentStore, MAX_ATTACHMENT_BYTES
from pivot_app.model_catalog import ConsoleDto, ModelCatalog, SettingsView, same_origin_request, selected_model
from pivot_app.plugin import PluginRegistry
from pivot_app.runner import TurnRunner
from pivot_app.settings import AppSettings
from pivot_app.sse import EventBus
from pivot_ledger import Ledger, LedgerError, TaskSpec
from pivot_ledger import schema as S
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


class ResolveGateReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision_id: str = Field(min_length=1, max_length=128)
    decision: str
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


def derive_session_id(channel: str, peer_id: str | None) -> str:
    if channel == "web":
        return "user:primary"
    if not peer_id:
        raise HTTPException(status_code=422, detail="peer_id required when channel != web")
    return f"im:{channel}:{peer_id}"


def _register_chat_routes(router: APIRouter, ledger: Ledger, plugins: PluginRegistry, runner: TurnRunner, bus: EventBus, router_settings: AppSettings) -> None:
    @router.post("/messages")
    async def post_message(req: PostMessageReq, bg: BackgroundTasks) -> dict[str, Any]:
        sid = derive_session_id(req.channel, req.peer_id)
        try:
            with ledger.readonly() as db:
                existing = db.scalars(select(S.Message).where(S.Message.session_id == sid, S.Message.client_message_id == req.client_message_id)).first()
            mv = ledger.accept_message(sid, req.client_message_id, req.text, channel=req.channel, peer_id=req.peer_id, task_ref=req.task_ref, attachments=[ref.model_dump() for ref in req.attachments], model=selected_model(ledger, router_settings))
        except LedgerError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.message)
        if existing is None:
            bus.publish("message", {"message": mv.model_dump(mode="json")}, session_id=sid, channel=req.channel)
        if mv.status in {"pending", "processing"} and mv.turn_id:
            runner.schedule(mv.turn_id, session_id=sid, channel=req.channel)
        return {"message_id": mv.id, "session_id": sid, "client_message_id": mv.client_message_id, "turn_id": mv.turn_id, "status": mv.status, "duplicate": existing is not None}

    @router.post("/turns/abort")
    def abort_turn(turn_id: str = Query(min_length=1), channel: str = Query(default="web"), peer_id: str | None = Query(default=None)) -> dict[str, Any]:
        session_id = derive_session_id(channel, peer_id)
        try:
            mv = ledger.request_turn_stop(turn_id, session_id)
        except LedgerError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.message)
        runner.request_stop(turn_id)
        stopped = mv
        if stopped.status == "aborted":
            bus.publish("message", {"message": stopped.model_dump(mode="json")}, session_id=session_id, channel=stopped.channel)
            bus.publish("turn", {"phase": "end", "turn_id": turn_id, "status": "aborted", "task_ids": []}, session_id=session_id, channel=stopped.channel)
        return {"aborted": stopped.status == "aborted", "status": stopped.status, "turn_id": turn_id, "session_id": session_id}

    @router.get("/stream")
    async def stream(after: int = Query(default=0, ge=0), channel: str = Query(default="web"), peer_id: str | None = Query(default=None), once: bool = Query(default=False)) -> StreamingResponse:
        sid = derive_session_id(channel, peer_id)
        return StreamingResponse(bus.subscribe(after_cursor=after, channel=channel, session_id=sid, once=once), media_type="text/event-stream")

    @router.get("/snapshot")
    def get_snapshot(channel: str = Query(default="web"), peer_id: str | None = Query(default=None)) -> dict[str, Any]:
        sid = derive_session_id(channel, peer_id)
        with ledger.readonly() as db:
            snap = snapshot(db, sid)
            snap["workers"] = list_workers(db)
            snap["plugins"] = plugins.list_views()
            return snap

    @router.get("/messages")
    def get_messages(before: str | None = Query(default=None), channel: str = Query(default="web"), peer_id: str | None = Query(default=None)) -> list[dict[str, Any]]:
        sid = derive_session_id(channel, peer_id)
        with ledger.readonly() as db:
            msgs = snapshot(db, sid)["messages"]
            return [m for m in msgs if m["id"] != before] if before else msgs


def _register_attachment_routes(router: APIRouter, ledger: Ledger, settings: AppSettings) -> None:
    @router.post("/attachments")
    async def upload_attachment(request: Request, x_attachment_name: str = Header(default=""), channel: str = Query(default="web"), peer_id: str | None = Query(default=None)) -> dict[str, Any]:
        from urllib.parse import unquote
        body = await request.body()
        if len(body) > MAX_ATTACHMENT_BYTES:
            raise HTTPException(status_code=413, detail="单份附件不得超过 8 MiB，消息合计不得超过 8 MiB。")
        try:
            return AttachmentStore(ledger, settings).create(derive_session_id(channel, peer_id), body, unquote(x_attachment_name))
        except LedgerError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.message)

    @router.get("/attachments/{handle}")
    def preview_attachment(handle: str, channel: str = Query(default="web"), peer_id: str | None = Query(default=None)) -> Response:
        try:
            meta, data = AttachmentStore(ledger, settings).read(handle, session_id=derive_session_id(channel, peer_id))
            return Response(content=data, media_type=str(meta["media_type"]), headers={"Content-Disposition": "inline", "Cache-Control": "private, no-store"})
        except LedgerError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.message)


def _register_task_routes(router: APIRouter, ledger: Ledger, plugins: PluginRegistry, bus: EventBus, settings: AppSettings) -> None:
    @router.get("/tasks")
    def get_tasks(state: str | None = Query(default=None), limit: int = Query(default=50, ge=1, le=200), channel: str = Query(default="web"), peer_id: str | None = Query(default=None)) -> list[dict[str, Any]]:
        with ledger.readonly() as db:
            return [t.model_dump(mode="json") for t in list_tasks(db, state=state, limit=limit, session_id=derive_session_id(channel, peer_id))]

    @router.get("/tasks/{task_id}")
    def get_task_view(task_id: str, channel: str = Query(default="web"), peer_id: str | None = Query(default=None)) -> dict[str, Any]:
        with ledger.readonly() as db:
            data = get_task(db, task_id, session_id=derive_session_id(channel, peer_id))
            if data is None:
                raise HTTPException(status_code=404, detail="task not found")
            return data

    @router.post("/tasks/{task_id}/cancel")
    def cancel_task(task_id: str, x_command_id: str = Header(default=""), channel: str = Query(default="web"), peer_id: str | None = Query(default=None)) -> dict[str, Any]:
        try:
            tv = ledger.cancel_task(x_command_id or f"cmd_{uuid.uuid4().hex[:12]}", task_id, "user", derive_session_id(channel, peer_id))
            bus.publish("task", {"task": tv.model_dump(mode="json")}, session_id=tv.session_id, channel="web")
            return tv.model_dump(mode="json")
        except LedgerError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.message)

    @router.post("/tasks/{task_id}/priority")
    def set_priority(task_id: str, req: PriorityReq, x_command_id: str = Header(default="")) -> dict[str, Any]:
        tv = ledger.set_priority(x_command_id or f"cmd_{uuid.uuid4().hex[:12]}", task_id, req.priority)
        bus.publish("task", {"task": tv.model_dump(mode="json")}, session_id=tv.session_id, channel="web")
        return tv.model_dump(mode="json")

    @router.post("/tasks/{task_id}/followup")
    def followup_task(task_id: str, req: FollowupReq) -> dict[str, Any]:
        lp = plugins.get(req.plugin)
        if lp is None:
            raise HTTPException(status_code=422, detail=f"unknown plugin: {req.plugin}")
        tv = ledger.create_task(req.command_id or f"fu_{uuid.uuid4().hex[:12]}", TaskSpec(title=req.title, goal=req.goal, plugin=req.plugin, after_task=task_id, access=lp.manifest.access, requires=tuple(lp.manifest.requires), plugin_sha256=lp.sha256, plugin_bundle_uri=f"/api/v1/worker/plugins/{lp.manifest.name}/{lp.sha256}.tar"))  # type: ignore[arg-type]
        bus.publish("task", {"task": tv.model_dump(mode="json")}, session_id=tv.session_id, channel="web")
        return tv.model_dump(mode="json")

    @router.post("/gates/{gate_id}/resolve")
    def resolve_gate(gate_id: str, req: ResolveGateReq, channel: str = Query(default="web"), peer_id: str | None = Query(default=None)) -> dict[str, Any]:
        try:
            res = ledger.resolve_gate(req.decision_id, gate_id, "user", req.decision, req.text, derive_session_id(channel, peer_id))  # type: ignore[arg-type]
            bus.publish("gate", {"gate": res.gate.model_dump(mode="json")}, session_id=res.gate.session_id, channel="web")
            if res.task is not None:
                bus.publish("task", {"task": res.task.model_dump(mode="json")}, session_id=res.task.session_id, channel="web")
            return res.model_dump(mode="json")
        except LedgerError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.message)

    @router.get("/artifacts/{sha256}")
    def get_artifact(sha256: str, channel: str = Query(default="web"), peer_id: str | None = Query(default=None)) -> FileResponse:
        sid = derive_session_id(channel, peer_id)
        with ledger.readonly() as db:
            task = db.scalars(select(S.Task).where(S.Task.session_id == sid, S.Task.artifacts.contains([{"sha256": sha256}]))).first()
        if task is None:
            raise HTTPException(status_code=404, detail="artifact not found")
        path = (settings.artifacts_dir or settings.root_dir / ".artifacts" / "blobs") / Path(sha256).name
        if not path.is_file():
            raise HTTPException(status_code=404, detail="artifact not found")
        return FileResponse(path)


def _settings_payload(ledger: Ledger, settings: AppSettings, catalog: ModelCatalog) -> dict[str, Any]:
    with ledger.readonly() as db:
        paused_row = db.get(S.Setting, ("runtime", "paused"))
        ui_rows = [{"key": r.key, "schema": dict(r.value or {})} for r in db.query(S.Setting).filter(S.Setting.namespace == "ui_schema").all()]
        ch_rows = [{"name": r.key, **dict(r.value or {})} for r in db.query(S.Setting).filter(S.Setting.namespace == "channel").all()]
        paused = bool((paused_row.value or {}).get("paused", False)) if paused_row else False
    model_view = SettingsView(model=selected_model(ledger, settings), model_catalog=catalog.current, model_console=catalog.console)
    return {"paused": paused, **model_view.model_dump(mode="json"), "ui_schema": ui_rows, "channels": ch_rows}


def _update_settings(ledger: Ledger, bus: EventBus, settings: AppSettings, catalog: ModelCatalog, body: dict[str, Any], command_id: str) -> dict[str, Any]:
    if not set(body) <= {"paused", "model", "ui_schema"}:
        raise HTTPException(status_code=422, detail="unsupported settings field")
    if "model" in body:
        if not isinstance(body["model"], str):
            raise HTTPException(status_code=422, detail="model id required")
        if catalog.current.state != "verified" or body["model"] not in {m.id for m in catalog.current.models}:
            raise HTTPException(status_code=422, detail="请刷新模型目录并选择已验证的模型；原选择未变。")
        ledger.upsert_setting("model", "router", {"id": body["model"]})
    if "paused" in body:
        ledger.set_runtime(command_id, paused=bool(body["paused"]))
        bus.publish("runtime", {"paused": bool(body["paused"])})
    if "ui_schema" in body and isinstance(body["ui_schema"], dict):
        for k, v in body["ui_schema"].items():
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

    @router.get("/plugins")
    def list_plugins() -> list[dict[str, Any]]:
        return plugins.list_views()

    @router.get("/preferences")
    def get_preferences() -> dict[str, Any]:
        with ledger.readonly() as db:
            return snapshot(db, "user:primary")["preferences"]

    @router.put("/preferences")
    def put_preferences(body: dict[str, str | None]) -> dict[str, Any]:
        for k, v in body.items():
            ledger.remember(f"pref_{uuid.uuid4().hex[:10]}", k, v)
        with ledger.readonly() as db:
            return snapshot(db, "user:primary")["preferences"]

    @router.get("/workbench")
    def get_workbench(request: Request) -> Response:
        return _workbench_response(request, catalog)

    @router.get("/settings")
    def get_settings(refresh_models: bool = Query(default=False)) -> dict[str, Any]:
        if refresh_models:
            catalog.refresh()
        return _settings_payload(ledger, settings, catalog)

    @router.put("/settings")
    def put_settings(body: dict[str, Any], x_command_id: str = Header(default="")) -> dict[str, Any]:
        cid = x_command_id or f"cmd_{uuid.uuid4().hex[:12]}"
        return _update_settings(ledger, bus, settings, catalog, body, cid)

    @router.get("/workers")
    def get_workers() -> list[dict[str, Any]]:
        with ledger.readonly() as db:
            return list_workers(db)

    @router.post("/workers/{worker_id}/pause")
    def pause_worker(worker_id: str) -> dict[str, Any]:
        return ledger.set_worker_paused(worker_id, True)

    @router.post("/workers/{worker_id}/resume")
    def resume_worker(worker_id: str) -> dict[str, Any]:
        return ledger.set_worker_paused(worker_id, False)

    @router.api_route("/channels/{name}/{subpath:path}", methods=["GET", "POST", "PUT", "DELETE"])
    async def proxy_channel(name: str, subpath: str, request: Request) -> Response:
        with ledger.readonly() as db:
            row = db.get(S.Setting, ("channel", name))
        if row is None or not (row.value or {}).get("addr"):
            raise HTTPException(status_code=404, detail=f"channel not configured: {name}")
        url = f"http://{str(row.value['addr']).rstrip('/')}/{subpath.lstrip('/')}"
        async with httpx.AsyncClient(timeout=10.0) as cli:
            resp = await cli.request(request.method, url, content=await request.body(), params=request.query_params)
        return Response(content=resp.content, status_code=resp.status_code, media_type=resp.headers.get("content-type"))


def make_user_router(ledger: Ledger, plugins: PluginRegistry, runner: TurnRunner, bus: EventBus, settings: AppSettings, catalog: ModelCatalog | None = None) -> APIRouter:
    router = APIRouter(prefix="/api/v1/user", tags=["user"])
    _register_chat_routes(router, ledger, plugins, runner, bus, settings)
    _register_attachment_routes(router, ledger, settings)
    _register_task_routes(router, ledger, plugins, bus, settings)
    _register_config_routes(router, ledger, plugins, bus, settings, catalog)
    return router

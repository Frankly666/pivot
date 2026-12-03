"""User API + SSE routes (03 §6, §6.1)."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

import httpx
from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from pivot_app.plugin import PluginRegistry
from pivot_app.runner import TurnRunner
from pivot_app.settings import AppSettings
from pivot_app.sse import EventBus
from pivot_ledger import Ledger, LedgerError, TaskSpec
from pivot_ledger import schema as S
from pivot_ledger.views import get_task, list_tasks, list_workers, snapshot


class PostMessageReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_message_id: str = Field(min_length=1, max_length=128)
    text: str = Field(min_length=1, max_length=4000)
    task_ref: str | None = None
    attachments: list[dict[str, Any]] = Field(default_factory=list)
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


def _register_chat_routes(router: APIRouter, ledger: Ledger, plugins: PluginRegistry, runner: TurnRunner, bus: EventBus) -> None:
    @router.post("/messages")
    async def post_message(req: PostMessageReq, bg: BackgroundTasks) -> dict[str, Any]:
        sid = derive_session_id(req.channel, req.peer_id)
        mv = ledger.accept_message(sid, req.client_message_id, req.text, channel=req.channel, peer_id=req.peer_id, task_ref=req.task_ref, attachments=req.attachments)
        bus.publish("message", {"message": mv.model_dump(mode="json")}, session_id=sid, channel=req.channel)
        if mv.status == "pending":
            bg.add_task(runner.run_session, sid, channel=req.channel)
        return {"message_id": mv.id, "session_id": sid, "status": mv.status}

    @router.post("/turns/abort")
    def abort_turn(session_id: str = Query(default="user:primary")) -> dict[str, Any]:
        return {"aborted": runner.abort(session_id), "session_id": session_id}

    @router.get("/stream")
    async def stream(after: int = Query(default=0, ge=0), channel: str | None = Query(default=None), once: bool = Query(default=False)) -> StreamingResponse:
        return StreamingResponse(bus.subscribe(after_cursor=after, channel=channel, once=once), media_type="text/event-stream")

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


def _register_task_routes(router: APIRouter, ledger: Ledger, plugins: PluginRegistry, bus: EventBus, settings: AppSettings) -> None:
    @router.get("/tasks")
    def get_tasks(state: str | None = Query(default=None), limit: int = Query(default=50, ge=1, le=200)) -> list[dict[str, Any]]:
        with ledger.readonly() as db:
            return [t.model_dump(mode="json") for t in list_tasks(db, state=state, limit=limit)]

    @router.get("/tasks/{task_id}")
    def get_task_view(task_id: str) -> dict[str, Any]:
        with ledger.readonly() as db:
            data = get_task(db, task_id)
            if data is None:
                raise HTTPException(status_code=404, detail="task not found")
            return data

    @router.post("/tasks/{task_id}/cancel")
    def cancel_task(task_id: str, x_command_id: str = Header(default="")) -> dict[str, Any]:
        try:
            tv = ledger.cancel_task(x_command_id or f"cmd_{uuid.uuid4().hex[:12]}", task_id, "user")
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
    def resolve_gate(gate_id: str, req: ResolveGateReq) -> dict[str, Any]:
        try:
            res = ledger.resolve_gate(req.decision_id, gate_id, "user", req.decision, req.text)  # type: ignore[arg-type]
            bus.publish("gate", {"gate": res.gate.model_dump(mode="json")}, session_id=res.gate.session_id, channel="web")
            if res.task is not None:
                bus.publish("task", {"task": res.task.model_dump(mode="json")}, session_id=res.task.session_id, channel="web")
            return res.model_dump(mode="json")
        except LedgerError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.message)

    @router.get("/artifacts/{sha256}")
    def get_artifact(sha256: str) -> FileResponse:
        path = settings.artifacts_dir / Path(sha256).name
        if not path.is_file():
            raise HTTPException(status_code=404, detail="artifact not found")
        return FileResponse(path)


def _register_config_routes(router: APIRouter, ledger: Ledger, plugins: PluginRegistry, bus: EventBus, settings: AppSettings) -> None:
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

    @router.get("/settings")
    def get_settings() -> dict[str, Any]:
        with ledger.readonly() as db:
            paused_row = db.get(S.Setting, ("runtime", "paused"))
            ui_rows = [{"key": r.key, "schema": dict(r.value or {})} for r in db.query(S.Setting).filter(S.Setting.namespace == "ui_schema").all()]
            ch_rows = [{"name": r.key, **dict(r.value or {})} for r in db.query(S.Setting).filter(S.Setting.namespace == "channel").all()]
            return {"paused": bool((paused_row.value or {}).get("paused", False)) if paused_row else False, "model": settings.router_model, "ui_schema": ui_rows, "channels": ch_rows}

    @router.put("/settings")
    def put_settings(body: dict[str, Any], x_command_id: str = Header(default="")) -> dict[str, Any]:
        cid = x_command_id or f"cmd_{uuid.uuid4().hex[:12]}"
        if "paused" in body:
            ledger.set_runtime(cid, paused=bool(body["paused"]))
            bus.publish("runtime", {"paused": bool(body["paused"])})
        if "ui_schema" in body and isinstance(body["ui_schema"], dict):
            for k, v in body["ui_schema"].items():
                ledger.upsert_setting("ui_schema", str(k), dict(v))
        return get_settings()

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


def make_user_router(ledger: Ledger, plugins: PluginRegistry, runner: TurnRunner, bus: EventBus, settings: AppSettings) -> APIRouter:
    router = APIRouter(prefix="/api/v1/user", tags=["user"])
    _register_chat_routes(router, ledger, plugins, runner, bus)
    _register_task_routes(router, ledger, plugins, bus, settings)
    _register_config_routes(router, ledger, plugins, bus, settings)
    return router

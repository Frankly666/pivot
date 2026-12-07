"""Walker takeover: walkers list + short-ticket terminal WS relay (path B)."""

from __future__ import annotations

import asyncio
import json
import time
from functools import partial
from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from pivot_app.api.user import derive_session_id
from pivot_app.settings import AppSettings
from pivot_app.terminals import CAPABILITIES, TICKET_TTL_S, TerminalRegistry, utc_iso
from pivot_ledger import Ledger
from pivot_ledger import schema as S

_TERMINAL_STATES = frozenset({"done", "failed", "cancelled", "dead"})
_ACTIVE_STATES = frozenset({"pending", "leased"})


class WalkerDto(BaseModel):
    job_id: str
    worker_id: str | None
    worker_name: str | None
    executor: str
    state: str
    iteration: int
    access: str
    readonly_only: bool
    takeover_ready: bool
    reason: str | None = None


class TerminalReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    job_id: str | None = None
    worker_id: str | None = None


class TerminalSessionDto(BaseModel):
    terminal_id: str
    ws_url: str
    expires_at: str


class TerminalSyncReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    frames_out: list[dict[str, Any]] = []
    acks: list[dict[str, Any]] = []


def local_only(settings: AppSettings, request_host: str = "") -> None:
    """A preview domain never exposes a writable shell; loopback/local sessions only."""
    if settings.host in {"127.0.0.1", "localhost", "::1"} and not settings.public_origin:
        return
    origin = urlsplit(settings.public_origin).hostname or "" if settings.public_origin else ""
    if request_host.split(":", 1)[0] in {"127.0.0.1", "localhost", "::1"} and origin in {"127.0.0.1", "localhost", "::1"}:
        return
    raise HTTPException(status_code=404, detail="终端仅在本地会话可用")


def job_rows(db: Session, task_id: str) -> list[S.Job]:
    return list(db.scalars(select(S.Job).where(S.Job.task_id == task_id).order_by(S.Job.created_at.desc())).all())


def walker_view(db: Session, job: S.Job, task: S.Task) -> dict[str, Any]:
    worker = db.get(S.Worker, job.worker_id) if job.worker_id else None
    env = dict(job.envelope or {})
    ready, reason = True, None
    if not job.worker_id or worker is None:
        ready, reason = False, "该轮任务还没有执行机"
    elif worker.revoked or worker.paused:
        ready, reason = False, "执行机已暂停或撤销"
    elif job.state not in _ACTIVE_STATES | _TERMINAL_STATES:
        ready, reason = False, "该轮任务状态不可接管"
    return {
        "job_id": job.id, "worker_id": job.worker_id, "worker_name": worker.name if worker else None,
        "executor": str(env.get("executor") or ""), "state": job.state, "iteration": job.iteration,
        "access": str(env.get("access") or task.access),
        "readonly_only": bool((worker.labels or {}).get("readonly_only", False)) if worker else False,
        "takeover_ready": ready, "reason": reason,
    }


def walker_list(db: Session, task_id: str) -> list[dict[str, Any]]:
    task = db.get(S.Task, task_id)
    if task is None:
        return []
    rows = job_rows(db, task_id)
    latest_terminal = max((r.iteration for r in rows if r.state in _TERMINAL_STATES and r.worker_id), default=-1)
    selected = [r for r in rows if r.state in _ACTIVE_STATES or r.iteration >= latest_terminal and r.worker_id]
    return [walker_view(db, job, task) for job in selected]


def pick_job(db: Session, task_id: str, req: TerminalReq) -> tuple[S.Job, S.Task, S.Worker]:
    task = db.get(S.Task, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    rows = [j for j in job_rows(db, task_id) if j.worker_id]
    job = next((j for j in rows if j.id == req.job_id), None) if req.job_id else (rows[0] if rows else None)
    if (job is None or job.state not in _ACTIVE_STATES | _TERMINAL_STATES
            or req.worker_id and job.worker_id != req.worker_id):
        raise HTTPException(status_code=404, detail="该任务没有可接管的工作机")
    worker = db.get(S.Worker, job.worker_id)
    if worker is None or worker.revoked or worker.paused:
        raise HTTPException(status_code=409, detail="执行机已暂停或撤销")
    if job.state in _ACTIVE_STATES and not (worker.labels or {}).get("terminal"):
        raise HTTPException(status_code=409, detail="该执行机尚未启用交互接管")
    return job, task, worker


def register_takeover_routes(router: APIRouter, ledger: Ledger, settings: AppSettings, terminals: TerminalRegistry) -> None:
    @router.get("/tasks/{task_id}/walkers", response_model=list[WalkerDto])
    def get_walkers(task_id: str, sid: str = Depends(derive_session_id)) -> list[dict[str, Any]]:
        with ledger.readonly() as db:
            if _owned(db, task_id, sid) is None:
                raise HTTPException(status_code=404, detail="任务不存在或无权操作。")
            return walker_list(db, task_id)

    @router.post("/tasks/{task_id}/terminals", response_model=TerminalSessionDto)
    def create_terminal(task_id: str, req: TerminalReq, request: Request, sid: str = Depends(derive_session_id)) -> dict[str, Any]:
        local_only(settings, request.headers.get("host", ""))
        with ledger.readonly() as db:
            if _owned(db, task_id, sid) is None:
                raise HTTPException(status_code=404, detail="任务不存在或无权操作。")
            job, task, worker = pick_job(db, task_id, req)
            env = dict(job.envelope or {})
            access = str(env.get("access") or task.access)
            readonly_only = bool((worker.labels or {}).get("readonly_only", False))
            if readonly_only and access != "readonly":
                raise HTTPException(status_code=403, detail="该执行机只接只读任务")
        session, ticket = terminals.create(
            session_id=sid, task_id=task_id, job_id=job.id, worker_id=worker.id,
            access=access, readonly_only=readonly_only, claude_session_id=str(env.get("session_id") or "") or None,
        )
        return {"terminal_id": session.terminal_id,
                "ws_url": f"/api/v1/user/terminals/{session.terminal_id}?ticket={ticket}",
                "expires_at": utc_iso(time.time() + TICKET_TTL_S)}

    @router.delete("/terminals/{terminal_id}")
    def close_terminal(terminal_id: str, sid: str = Depends(derive_session_id)) -> dict[str, Any]:
        sess = terminals.get(terminal_id)
        if sess is None:
            return {"closed": False}
        if sess.session_id != sid:
            raise HTTPException(status_code=404, detail="终端不存在或无权操作。")
        return {"closed": terminals.close(terminal_id)}
    router.add_api_websocket_route("/terminals/{terminal_id}", partial(_terminal_ws, settings, terminals))


async def _terminal_ws(settings: AppSettings, terminals: TerminalRegistry, ws: WebSocket, terminal_id: str, ticket: str = Query(default="")) -> None:
    sid = derive_session_id(ws.query_params.get("channel", "web"), ws.query_params.get("peer_id"))
    try:
        local_only(settings, ws.headers.get("host", ""))
    except HTTPException:
        await ws.close(code=4404)
        return
    sess = terminals.connect(terminal_id, ticket, sid)
    if sess is None:
        await ws.close(code=4401)
        return
    await ws.accept()
    try:
        while True:
            frame = await terminals.receive(sess)
            if frame is not None:
                await ws.send_text(json.dumps(frame, ensure_ascii=False))
            if time.time() > sess.expires_at:
                terminals.close(terminal_id)
                await ws.close(code=4000)
                break
            raw = await _read_input(ws)
            if raw is None:
                break
            _handle_input(terminals, sess, raw)
    except WebSocketDisconnect:
        pass
    finally:
        terminals.disconnect(terminal_id)


def _owned(db: Session, task_id: str, sid: str) -> S.Task | None:
    task = db.get(S.Task, task_id)
    return task if task is not None and task.session_id == sid else None


async def _read_input(ws: WebSocket) -> str | None:
    """One browser message without blocking the output pump; None means the socket closed."""
    try:
        return await asyncio.wait_for(ws.receive_text(), 0.05)
    except asyncio.TimeoutError:
        return ""
    except WebSocketDisconnect:
        return None


def _handle_input(terminals: TerminalRegistry, sess: Any, raw: str) -> None:
    if not raw:
        return
    try:
        frame = json.loads(raw)
    except ValueError:
        return
    if not isinstance(frame, dict):
        return
    kind = frame.get("type")
    if kind == "input" and isinstance(frame.get("data"), str):
        terminals.accept_input(sess, frame["data"][:4096])
    elif kind == "resize":
        terminals.accept_input(sess, "", "resize", cols=int(frame.get("cols") or 80), rows=int(frame.get("rows") or 24))


def register_worker_sync(router: APIRouter, ledger: Ledger, terminals: TerminalRegistry) -> None:
    @router.post("/terminals/sync")
    async def sync_terminals(request: Request) -> dict[str, Any]:
        from pivot_app.api.worker import _auth_worker

        wid, body = await _auth_worker(request, ledger)
        req = TerminalSyncReq.model_validate_json(body or b"{}")
        terminals.push_frames(wid, req.frames_out)
        _close_dead_sessions(ledger, wid, terminals)
        return {
            "commands": terminals.pop_commands(wid),
            "frames_in": terminals.pop_frames_in(wid),
            "frames_out": terminals.pop_frames_out(wid),
            "capabilities": dict(CAPABILITIES),
        }


def _close_dead_sessions(ledger: Ledger, worker_id: str, terminals: TerminalRegistry) -> None:
    """Cancel/pause/revoke, or a Job becoming terminal *after* takeover, ends the bypass PTY.

    A Job that was already terminal when the session opened is a valid sibling resume; only a
    later state change (job updated_at > session created_at) counts as the Job ending under us.
    """
    with ledger.readonly() as db:
        worker = db.get(S.Worker, worker_id)
        if worker is not None and (worker.revoked or worker.paused):
            terminals.close_for_worker(worker_id)
        dead = list(db.scalars(select(S.Job).where(S.Job.worker_id == worker_id, S.Job.state.in_(tuple(_TERMINAL_STATES)))).all())
    for job in dead:
        stamp = job.updated_at.timestamp()
        for sess in list(terminals.all_for_job(job.id)):
            if stamp > sess.created_at:
                terminals.close(sess.terminal_id)

"""Walker takeover: walkers list + short-ticket terminal WS relay (path B)."""

from __future__ import annotations

import asyncio
import json
import re
import time
from functools import partial
from typing import Any, Literal
from pivot_app.api.handback import ReturnRequest, owner, record, request_return
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from pivot_app.api.user import derive_session_id
from pivot_app.model_catalog import same_origin_request
from pivot_app.settings import AppSettings
from pivot_app.terminals import (CAPABILITIES, MAX_SESSIONS_PER_TASK, MAX_SESSIONS_PER_WORKER,
                                 TICKET_TTL_S, TerminalRegistry, utc_iso)
from pivot_ledger import Ledger
from pivot_ledger import schema as S
from pivot_ledger.placement import executor_available

_TERMINAL_STATES = frozenset({"done", "failed", "cancelled", "dead"})
_ACTIVE_STATES = frozenset({"leased", "blocked"})
_LOOPBACK = {"127.0.0.1", "localhost", "::1"}
_STATE_ORDER = {"leased": 0, "blocked": 0, "done": 1, "failed": 2, "cancelled": 3, "dead": 4}
_GOAL_PREAMBLE = re.compile(
    r"^\s*(?:【[^】]{0,40}只读[^】]{0,40}】|只读任务[^。\n]*[。]?\s*|严禁修改[^。\n]*[。]?\s*|禁止修改[^。\n]*[。]?\s*|项目根\s*[:：]\s*[^\s。；]+[。；\s]*)+"
)


def _goal_hint(goal: str) -> str | None:
    cleaned = " ".join(_GOAL_PREAMBLE.sub("", goal).split())
    return (cleaned[:47] + "…" if len(cleaned) > 48 else cleaned) if cleaned else None


class WalkerDto(BaseModel):
    workspace_path: str | None = None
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
    resume_ready: bool = False
    shell_ready: bool = True
    role_label: str | None = None
    step_id: str | None = None
    parent_job_ids: list[str] = Field(default_factory=list)
    goal_hint: str | None = None


class TerminalReq(BaseModel):
    mode: Literal["view", "pause", "resume"] = "view"
    model_config = ConfigDict(extra="forbid")
    job_id: str | None = None
    worker_id: str | None = None
    # Fresh ticket for an existing live session after a WS drop within IDLE_SESSION_TTL_S.
    reissue: str | None = None


class TerminalSessionDto(BaseModel):
    terminal_id: str
    ws_url: str
    expires_at: str


class TerminalSyncReq(BaseModel):
    model_config = ConfigDict(extra="forbid")
    frames_out: list[dict[str, Any]] = []
    acks: list[dict[str, Any]] = []


def _loopback_only(settings: AppSettings) -> bool:
    """Preview / public_origin / non-loopback deployments never expose a writable shell."""
    return settings.host in _LOOPBACK and not settings.public_origin


def local_only(settings: AppSettings, headers: Any = None) -> None:
    """Loopback deployment only, plus the shared same-origin check on every surface."""
    if not _loopback_only(settings):
        raise HTTPException(status_code=404, detail="终端仅在本地会话可用")
    if isinstance(headers, str):  # legacy direct call with only a Host value
        headers = {"host": headers}
    headers = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
    host = headers.get("host", "").strip().lower()
    if host and host.split(":", 1)[0] not in _LOOPBACK and host != "testserver":
        # testserver is the in-process TestClient's Host; a real preview Host stays 404.
        raise HTTPException(status_code=404, detail="终端仅在本地会话可用")
    # WS upgrades and non-browser clients may omit sec-fetch-site; only that header
    # is defaulted, Origin/Referer/Host still go through the shared checker verbatim.
    origin = headers.get("origin", "").strip()
    if origin:
        try:
            parsed = urlsplit(origin)
            origin_host = parsed.netloc.lower() if parsed.port is None else f"{parsed.hostname.lower()}:{parsed.port}"
        except ValueError:
            origin_host = ""
        if origin_host != host or parsed.scheme != (headers.get("x-forwarded-proto", "").split(",")[0].strip() or "http").lower():
            raise HTTPException(status_code=403, detail="仅允许同源请求打开终端")
    if host and not same_origin_request({"sec-fetch-site": "same-origin", **headers}):
        raise HTTPException(status_code=403, detail="仅允许同源请求打开终端")


def _headers_of(request: Any) -> dict[str, str]:
    return {str(k).lower(): str(v) for k, v in request.headers.items()}


def job_rows(db: Session, task_id: str) -> list[S.Job]:
    return list(db.scalars(select(S.Job).where(S.Job.task_id == task_id).order_by(S.Job.created_at.desc())).all())


def walker_view(db: Session, job: S.Job, task: S.Task) -> dict[str, Any]:
    worker = db.get(S.Worker, job.worker_id) if job.worker_id else None
    env = dict(job.envelope or {})
    ready, reason = True, None
    if not job.worker_id or worker is None:
        ready, reason = False, "该轮任务还没有执行机"
    elif job.state=="dead":
        ready, reason = False, "作业已结束"
    elif worker.revoked or worker.paused:
        ready, reason = False, "执行机已暂停或撤销"
    elif not worker.last_seen_at or time.time()-worker.last_seen_at.timestamp()>100:
        ready,reason=False,'执行节点离线'
    elif job.state not in _ACTIVE_STATES | _TERMINAL_STATES:
        ready, reason = False, "该轮任务状态不可接管"
    elif not (worker.labels or {}).get("terminal"):
        # Same rule as pick_job: without terminal capability the walker is not ready.
        ready, reason = False, "该执行机尚未启用交互接管"
    elif not job.workspace_path:
        ready, reason = False, "该作业未启动，无工作区会话可接管"
    resume_ready = bool(worker and _can_resume(db, task, job, worker))
    shell_ready = bool(worker and (worker.labels or {}).get("os") != "darwin")
    if ready and not shell_ready and not resume_ready:
        if job.state in _ACTIVE_STATES:
            reason = (
                "作业正在执行，暂不支持接入实时命令行；完成后可恢复 Claude Code 原会话。"
                if env.get("executor") == "claude-code" and job.iteration == task.iteration
                else "作业正在执行，当前节点暂不支持接入实时命令行。"
            )
        elif job.state != "done":
            reason = "当前节点不支持独立终端，仅已完成且保留原会话的作业可恢复。"
        elif env.get("executor") != "claude-code":
            reason = "当前节点不支持独立终端，仅 Claude Code 已完成作业可恢复原会话。"
        elif job.iteration != task.iteration:
            reason = "当前节点不支持独立终端，仅当前轮次已完成的作业可恢复原会话。"
        else:
            reason = "当前作业暂不支持交互接入。"
    return {
        "workspace_path":job.workspace_path, "job_id": job.id, "worker_id": job.worker_id, "worker_name": worker.name if worker else None,
        "executor": str(env.get("executor") or ""), "state": job.state, "iteration": job.iteration,
        "access": str(env.get("access") or task.access),
        "readonly_only": bool((worker.labels or {}).get("readonly_only", False)) if worker else False,
        "takeover_ready": ready, "reason": reason,
        "resume_ready": resume_ready,
        "shell_ready": shell_ready,
        "role_label": (job.role_label or "").strip() or None,
        "step_id": (job.step_id or "").strip() or None,
        "parent_job_ids": list(dict.fromkeys(str(x) for x in (env.get("parent_job_ids") or ([job.parent_job_id] if job.parent_job_id else [])) if x)),
        "goal_hint": _goal_hint(str(env.get("goal") or "")),
    }


def walker_list(db: Session, task_id: str) -> list[dict[str, Any]]:
    task = db.get(S.Task, task_id)
    if task is None:
        return []
    rows = job_rows(db, task_id)
    latest_terminal = max((r.iteration for r in rows if r.state in _TERMINAL_STATES and r.worker_id), default=-1)
    selected = [r for r in rows if r.state in _ACTIVE_STATES or r.iteration >= latest_terminal and r.worker_id]
    selected.sort(key=lambda r: _STATE_ORDER.get(r.state, 9))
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
    if not (worker.labels or {}).get("terminal"):
        raise HTTPException(status_code=409, detail="该执行机尚未启用交互接管")
    if job.state == "dead" or not job.workspace_path:
        raise HTTPException(status_code=409, detail="该作业未启动，无工作区会话可接管")
    return job, task, worker


def _terminal_dto(sess: Any, ticket: str) -> dict[str, Any]:
    return {"terminal_id": sess.terminal_id,
            "ws_url": f"/api/v1/user/terminals/{sess.terminal_id}?ticket={ticket}",
            "expires_at": utc_iso(time.time() + TICKET_TTL_S)}


def _can_resume(db: Session, task: S.Task, job: S.Job, worker: S.Worker) -> bool:
    """Only the current completed Claude job, never an active process or a different iteration."""
    env, labels = job.envelope or {}, worker.labels or {}
    paused = db.get(S.Setting, ("runtime", "paused"))
    policy = db.get(S.Setting, ("runtime", "policy"))
    worktree_ok = task.access == env.get("access") == "worktree" and not labels.get("readonly_only")
    darwin_readonly_ok = task.access == env.get("access") == "readonly" and labels.get("os") == "darwin"
    return bool(
        job.task_id == task.id and job.worker_id == worker.id and job.iteration == task.iteration
        and job.state == "done" and task.state != "cancelled" and job.workspace_path
        and (worktree_ok or darwin_readonly_ok) and env.get("executor") == "claude-code"
        and not worker.paused and not worker.revoked
        and labels.get("terminal") is True and executor_available(labels.get("executor:claude-code"))
        and worker.last_seen_at and 0 <= time.time() - worker.last_seen_at.timestamp() <= 100
        and not (paused and (paused.value or {}).get("paused"))
        and (not policy or task.access in (policy.value or {}).get("allowed_access", [task.access]))
    )


def _validate_terminal_mode(db: Session, task: S.Task, job: S.Job, worker: S.Worker, req: TerminalReq, access: str, readonly_only: bool) -> None:
    if readonly_only and access != "readonly":
        raise HTTPException(status_code=403, detail="该执行机只接只读任务")
    if not worker.last_seen_at or time.time() - worker.last_seen_at.timestamp() > 100:
        raise HTTPException(409, '执行节点离线')
    if req.mode == 'pause' and job.state not in ('blocked', 'leased'):
        raise HTTPException(409, '作业已结束')
    if req.mode != "resume" and (worker.labels or {}).get("os") == "darwin":
        raise HTTPException(403, "macOS 本机节点目前仅支持打开 Claude Code 会话，暂不支持独立 shell")
    if req.mode == "resume" and (not req.job_id or not req.worker_id or not _can_resume(db, task, job, worker)):
        raise HTTPException(403, "此作业当前不能恢复 Claude Code 原会话")


def register_takeover_routes(router: APIRouter, ledger: Ledger, settings: AppSettings, terminals: TerminalRegistry) -> None:
    @router.get("/tasks/{task_id}/walkers", response_model=list[WalkerDto])
    def get_walkers(task_id: str, request: Request, sid: str = Depends(derive_session_id)) -> list[dict[str, Any]]:
        owner(request,settings)
        with ledger.readonly() as db:
            if _owned(db, task_id, sid) is None:
                raise HTTPException(status_code=404, detail="任务不存在或无权操作。")
            return walker_list(db, task_id)

    @router.post("/tasks/{task_id}/terminals", response_model=TerminalSessionDto)
    def create_terminal(task_id: str, req: TerminalReq, request: Request, sid: str = Depends(derive_session_id)) -> dict[str, Any]:
        owner(request,settings)
        with ledger.readonly() as db:
            if _owned(db, task_id, sid) is None:
                raise HTTPException(status_code=404, detail="任务不存在或无权操作。")
            job, task, worker = pick_job(db, task_id, req)
            env = dict(job.envelope or {})
            access = str(env.get("access") or task.access)
            readonly_only = bool((worker.labels or {}).get("readonly_only", False))
            _validate_terminal_mode(db, task, job, worker, req, access, readonly_only)
            fencing_token = int(job.fencing_token or 0)
            lease_until = job.lease_until.timestamp() if job.lease_until else None
        opened = terminals.create(
            session_id=sid, task_id=task_id, job_id=job.id, worker_id=worker.id,
            access=access, readonly_only=readonly_only, claude_session_id=str(env.get("session_id") or "") or None,
            mode=req.mode,workspace_path=job.workspace_path,
            fencing_token=fencing_token, lease_until=lease_until, reissue=req.reissue or "",
            model=str(env.get("model") or "") or None,
        )
        if opened is None:
            if req.reissue:
                raise HTTPException(status_code=404, detail="交互会话已结束，请重新进入工作机")
            if req.mode == "resume":
                raise HTTPException(429, "原会话已打开或终端配额已满，请先关闭已有连接")
            raise HTTPException(status_code=429, detail=f"会话配额已满（每任务 {MAX_SESSIONS_PER_TASK}、每执行机 {MAX_SESSIONS_PER_WORKER}）")
        session, ticket = opened
        return _terminal_dto(session, ticket)

    @router.post('/terminals/{terminal_id}/return')
    async def hand_back(terminal_id: str, body: ReturnRequest, request: Request, sid: str=Depends(derive_session_id)):
        owner(request,settings)
        return await request_return(terminals,terminal_id,sid,body)

    @router.delete("/terminals/{terminal_id}")
    def close_terminal(terminal_id: str, request: Request, sid: str = Depends(derive_session_id)) -> dict[str, Any]:
        owner(request,settings)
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
        owner(ws,settings)
    except HTTPException as exc:
        await ws.close(code=4404 if exc.status_code == 404 else 4403)
        return
    sess = terminals.connect(terminal_id, ticket, sid)
    if sess is None:
        await ws.close(code=4401)
        return
    await ws.accept()

    async def inbound():
        while True:
            _handle_input(terminals,sess,await ws.receive_text())

    async def outbound():
        while time.time()<sess.expires_at:
            frame = await terminals.receive(sess)
            if frame:
                await ws.send_text(json.dumps(frame,ensure_ascii=False))
                if frame.get('type')=='exit':
                    return
        terminals.close(terminal_id)
        await ws.close(code=4000)

    pumps = [asyncio.create_task(inbound()),asyncio.create_task(outbound())]
    try:
        done,_ = await asyncio.wait(pumps,return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    except (WebSocketDisconnect, asyncio.CancelledError):
        pass
    finally:
        terminals.disconnect(terminal_id)
        for task in pumps:
            task.cancel()
        from contextlib import suppress
        with suppress(asyncio.CancelledError):
            await asyncio.gather(*pumps,return_exceptions=True)


def _owned(db: Session, task_id: str, sid: str) -> S.Task | None:
    task = db.get(S.Task, task_id)
    return task if task is not None and task.session_id == sid else None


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
        terminals.apply_acks(wid, req.acks)
        if terminals.all_sessions():
            _close_dead_sessions(ledger, wid, terminals)
        for frame in req.frames_out:
            if frame.get('type')=='returned':
                returning = terminals.get(frame.get('terminal_id'))
                record(ledger,terminals,wid,frame)
                if returning and returning.returned:
                    bus = request.app.state.bus
                    with ledger.readonly() as db:
                        from pivot_ledger.views import gate_to_view
                        for gate in db.scalars(select(S.Gate).where(S.Gate.job_id==returning.job_id,S.Gate.resolved_by=='owner')):
                            bus.publish('gate',{'gate':gate_to_view(gate).model_dump(mode='json')},session_id=returning.session_id)
                    bus.projector.publish(bus,returning.task_id,gates=True)
        terminals.push_frames(wid, req.frames_out, fencing=_job_fencing(ledger, wid, terminals))
        commands = terminals.pop_commands(wid)
        return {
            "commands": commands,
            "live":[s.terminal_id for s in terminals.all_sessions() if s.worker_id==wid],
            "frames_in": terminals.pop_frames_in(wid),
            "frames_out": terminals.pop_frames_out(wid),
            "capabilities": dict(CAPABILITIES),
        }


def _job_fencing(ledger: Ledger, worker_id: str, terminals: TerminalRegistry) -> dict[str, tuple[int, bool]]:
    """Live fencing per session Job: (token, still-live-or-valid-sibling).

    A terminal-but-valid sibling resume (done/failed) stays usable; a superseded
    or dead Job, or an advanced fencing token, closes every session bound to it.
    """
    jobs = {s.job_id for s in terminals.all_sessions() if s.worker_id == worker_id}
    if not jobs:
        return {}
    with ledger.readonly() as db:
        rows = list(db.scalars(select(S.Job).where(S.Job.id.in_(jobs))).all())
        return {j.id: (int(j.fencing_token or 0), j.state not in {"dead", "cancelled"}) for j in rows}


def _close_dead_sessions(ledger: Ledger, worker_id: str, terminals: TerminalRegistry) -> None:
    """Cancel/pause/revoke, or a Job becoming terminal *after* takeover, ends the bypass PTY.

    A Job that was already terminal when the session opened is a valid sibling resume; only a
    later state change (job updated_at > session created_at) counts as the Job ending under us.
    """
    with ledger.readonly() as db:
        worker = db.get(S.Worker, worker_id)
        if worker is not None and (worker.revoked or worker.paused):
            terminals.close_for_worker(worker_id)
        runtime = db.get(S.Setting, ("runtime", "paused"))
        if runtime is not None and bool((runtime.value or {}).get("paused", False)):
            terminals.close_for_worker(worker_id)
        for sess in terminals.all_sessions():
            if sess.worker_id != worker_id or sess.mode != "resume":
                continue
            task = _owned(db, sess.task_id, sess.session_id)
            job = db.get(S.Job, sess.job_id)
            if (not task or not job or not worker or not _can_resume(db, task, job, worker)
                    or sess.claude_session_id != (str(job.envelope.get("session_id") or "") or None)
                    or sess.workspace_path != job.workspace_path or sess.fencing_token != job.fencing_token):
                terminals.close(sess.terminal_id)
        dead = list(db.scalars(select(S.Job).where(S.Job.worker_id == worker_id, S.Job.state.in_(tuple(_TERMINAL_STATES)))).all())
    for job in dead:
        stamp = job.updated_at.timestamp()
        for sess in list(terminals.all_for_job(job.id)):
            if stamp > sess.created_at:
                terminals.close(sess.terminal_id)

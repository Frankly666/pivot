from __future__ import annotations
import asyncio
import json
import re
import time
from contextlib import suppress
from functools import partial
from typing import Any, Literal
from urllib.parse import urlsplit
from fastapi import APIRouter, Depends, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from pydantic import ConfigDict, Field, create_model
from sqlalchemy import select
from sqlalchemy.orm import Session
from pivot_app.api.handback import ReturnRequest, owner, record, request_return
from pivot_app.api.user import derive_session_id
from pivot_app.model_catalog import same_origin_request
from pivot_app.settings import AppSettings
from pivot_app.terminals import CAPABILITIES, MAX_SESSIONS_PER_TASK, MAX_SESSIONS_PER_WORKER, TICKET_TTL_S, TerminalRegistry, utc_iso
from pivot_ledger import Ledger
from pivot_ledger import schema as S
from pivot_ledger.placement import executor_available
_TERMINAL_STATES = frozenset({"done", "failed", "cancelled", "dead"})
_ACTIVE_STATES = frozenset({"leased", "blocked"})
_LOOPBACK = {"127.0.0.1", "localhost", "::1"}
_STATE_ORDER = {
    state: rank for rank, states in enumerate(("leased blocked", "done", "failed", "cancelled", "dead"))
    for state in states.split()
}
_GOAL_PREAMBLE = re.compile(
    r"^\s*(?:【[^】]{0,40}只读[^】]{0,40}】|只读任务[^。\n]*[。]?\s*|"
    r"严禁修改[^。\n]*[。]?|禁止修改[^。\n]*[。]?|项目根\s*[:：]\s*[^\s。；]+[。；\s]*)+"
)
_goal_hint = lambda goal: (lambda text: text[:47] + "…" if len(text) > 48 else text or None)(" ".join(_GOAL_PREAMBLE.sub("", goal).split()))
def _ensure(*checks: tuple[bool, int, str]) -> None:
    for failed, code, detail in checks:
        if failed:
            raise HTTPException(code, detail)
WalkerDto = create_model( "WalkerDto", workspace_path=(str | None, None), job_id=(str, ...), worker_id=(str | None, ...), worker_name=(str | None, ...),
    executor=(str, ...), state=(str, ...), iteration=(int, ...), access=(str, ...), readonly_only=(bool, ...), takeover_ready=(bool, ...),
    reason=(str | None, None), resume_ready=(bool, False), shell_ready=(bool, True), role_label=(str | None, None), step_id=(str | None, None),
    parent_job_ids=(list[str], Field(default_factory=list)), goal_hint=(str | None, None))
TerminalReq = create_model( "TerminalReq", mode=(Literal["view", "pause", "resume"], "view"), job_id=(str | None, None), worker_id=(str | None, None),
    reissue=(str | None, None), __config__=ConfigDict(extra="forbid"))
TerminalSessionDto = create_model("TerminalSessionDto", terminal_id=(str, ...), ws_url=(str, ...), expires_at=(str, ...))
TerminalSyncReq = create_model(
    "TerminalSyncReq", frames_out=(list[dict[str, Any]], []), acks=(list[dict[str, Any]], []), __config__=ConfigDict(extra="forbid"))
_loopback_only = lambda settings: settings.host in _LOOPBACK and not settings.public_origin
def local_only(settings: AppSettings, headers: Any = None) -> None:
    _ensure((not _loopback_only(settings), 404, "终端仅在本地会话可用"))
    headers = {str(k).lower(): str(v) for k, v in ({"host": headers} if isinstance(headers, str) else headers or {}).items()}
    host, origin = headers.get("host", "").strip().lower(), headers.get("origin", "").strip()
    _ensure((bool(host and host.split(":", 1)[0] not in _LOOPBACK and host != "testserver"), 404, "终端仅在本地会话可用"))
    if origin:
        try:
            parsed = urlsplit(origin)
            origin_host = parsed.netloc.lower() if parsed.port is None else f"{parsed.hostname.lower()}:{parsed.port}"
        except ValueError:
            origin_host, parsed = "", None
        _ensure((origin_host != host or parsed is None or parsed.scheme != (
            headers.get("x-forwarded-proto", "").split(",")[0].strip() or "http").lower(), 403, "仅允许同源请求打开终端"))
    _ensure((bool(host and not same_origin_request({"sec-fetch-site": "same-origin", **headers})), 403, "仅允许同源请求打开终端"))
_headers_of = lambda request: {str(k).lower(): str(v) for k, v in request.headers.items()}
job_rows = lambda db, task_id: list(db.scalars(select(S.Job).where(S.Job.task_id == task_id).order_by(S.Job.created_at.desc())).all())
def walker_view(db: Session, job: S.Job, task: S.Task) -> dict[str, Any]:
    worker = db.get(S.Worker, job.worker_id) if job.worker_id else None
    env, labels = dict(job.envelope or {}), (worker.labels or {}) if worker else {}
    checks = ((not job.worker_id or worker is None, "该轮任务还没有执行机"), (job.state == "dead", "作业已结束"),
              (bool(worker and (worker.revoked or worker.paused)), "执行机已暂停或撤销"),
              (bool(worker and (not worker.last_seen_at or time.time() - worker.last_seen_at.timestamp() > 100)), "执行节点离线"),
              (job.state not in _ACTIVE_STATES | _TERMINAL_STATES, "该轮任务状态不可接管"),
              (bool(worker and not labels.get("terminal")), "该执行机尚未启用交互接管"),
              (not job.workspace_path, "该作业未启动，无工作区会话可接管"))
    ready, reason = next(((False, text) for failed, text in checks if failed), (True, None))
    resume_ready, shell_ready = bool(worker and _can_resume(db, task, job, worker)), bool(worker and labels.get("os") != "darwin")
    if ready and not shell_ready and not resume_ready:
        if job.state in _ACTIVE_STATES:
            reason = "作业正在执行，暂不支持接入实时命令行；完成后可恢复 Claude Code 原会话。"
            if env.get("executor") != "claude-code" or job.iteration != task.iteration:
                reason = "作业正在执行，当前节点暂不支持接入实时命令行。"
        elif job.state != "done":
            reason = "当前节点不支持独立终端，仅已完成且保留原会话的作业可恢复。"
        elif env.get("executor") != "claude-code":
            reason = "当前节点不支持独立终端，仅 Claude Code 已完成作业可恢复原会话。"
        elif job.iteration != task.iteration:
            reason = "当前节点不支持独立终端，仅当前轮次已完成的作业可恢复原会话。"
        else:
            reason = "当前作业暂不支持交互接入。"
    return {"workspace_path": job.workspace_path, "job_id": job.id, "worker_id": job.worker_id, "worker_name": worker.name if worker else None,
            "executor": str(env.get("executor") or ""), "state": job.state, "iteration": job.iteration, "access": str(env.get("access") or task.access),
            "readonly_only": bool(labels.get("readonly_only", False)), "takeover_ready": ready, "reason": reason, "resume_ready": resume_ready,
            "shell_ready": shell_ready, "role_label": (job.role_label or "").strip() or None, "step_id": (job.step_id or "").strip() or None,
            "parent_job_ids": list(dict.fromkeys(str(x) for x in (env.get("parent_job_ids") or ([job.parent_job_id] if job.parent_job_id else [])) if x)),
            "goal_hint": _goal_hint(str(env.get("goal") or ""))}
def walker_list(db: Session, task_id: str) -> list[dict[str, Any]]:
    return (lambda task: [] if task is None else (lambda rows, latest: [walker_view(db, row, task) for row in sorted(
        (r for r in rows if r.state in _ACTIVE_STATES or r.iteration >= latest and r.worker_id), key=lambda r: _STATE_ORDER.get(r.state, 9))])(
        job_rows(db, task_id), max((r.iteration for r in job_rows(db, task_id)
                                   if r.state in _TERMINAL_STATES and r.worker_id), default=-1)))(db.get(S.Task, task_id))
def pick_job(db: Session, task_id: str, req: TerminalReq) -> tuple[S.Job, S.Task, S.Worker]:
    task = db.get(S.Task, task_id)
    _ensure((task is None, 404, "任务不存在"))
    rows = [j for j in job_rows(db, task_id) if j.worker_id]
    job = next((j for j in rows if j.id == req.job_id), None) if req.job_id else (rows[0] if rows else None)
    _ensure((job is None or job.state not in _ACTIVE_STATES | _TERMINAL_STATES
             or req.worker_id and job.worker_id != req.worker_id, 404, "该任务没有可接管的工作机"))
    worker = db.get(S.Worker, job.worker_id)
    _ensure((worker is None or worker.revoked or worker.paused, 409, "执行机已暂停或撤销"),
            (not (worker.labels or {}).get("terminal"), 409, "该执行机尚未启用交互接管"),
            (job.state == "dead" or not job.workspace_path, 409, "该作业未启动，无工作区会话可接管"))
    return job, task, worker
def _terminal_dto(sess, ticket):
    return {"terminal_id": sess.terminal_id,
            "ws_url": f"/api/v1/user/terminals/{sess.terminal_id}?ticket={ticket}",
            "expires_at": utc_iso(time.time() + TICKET_TTL_S)}
_can_resume = lambda db, task, job, worker: (lambda env, labels, paused, policy: bool(
    job.task_id == task.id and job.worker_id == worker.id and job.iteration == task.iteration
    and job.state == "done" and task.state != "cancelled" and job.workspace_path
    and (task.access == env.get("access") == "worktree" and not labels.get("readonly_only")
         or task.access == env.get("access") == "readonly" and labels.get("os") == "darwin")
    and env.get("executor") == "claude-code" and not worker.paused and not worker.revoked and labels.get("terminal") is True
    and executor_available(labels.get("executor:claude-code")) and worker.last_seen_at and 0 <= time.time() - worker.last_seen_at.timestamp() <= 100
    and not (paused and (paused.value or {}).get("paused")) and (not policy or task.access in (policy.value or {}).get("allowed_access", [task.access]))
))(job.envelope or {}, worker.labels or {}, db.get(S.Setting, ("runtime", "paused")), db.get(S.Setting, ("runtime", "policy")))
_validate_terminal_mode = lambda db, task, job, worker, req, access, readonly_only: _ensure(
    (readonly_only and access != "readonly", 403, "该执行机只接只读任务"),
    (not worker.last_seen_at or time.time() - worker.last_seen_at.timestamp() > 100, 409, "执行节点离线"),
    (req.mode == "pause" and job.state not in _ACTIVE_STATES, 409, "作业已结束"),
    (req.mode != "resume" and (worker.labels or {}).get("os") == "darwin", 403,
     "macOS 本机节点目前仅支持打开 Claude Code 会话，暂不支持独立 shell"),
    (req.mode == "resume" and (not req.job_id or not req.worker_id or not _can_resume(db, task, job, worker)),
     403, "此作业当前不能恢复 Claude Code 原会话"))
def register_takeover_routes(router: APIRouter, ledger: Ledger, settings: AppSettings, terminals: TerminalRegistry) -> None:
    @router.get("/tasks/{task_id}/walkers", response_model=list[WalkerDto])
    def get_walkers(task_id: str, request: Request, sid: str = Depends(derive_session_id)) -> list[dict[str, Any]]:
        owner(request, settings)
        with ledger.readonly() as db:
            _ensure((_owned(db, task_id, sid) is None, 404, "任务不存在或无权操作。"))
            return walker_list(db, task_id)
    @router.post("/tasks/{task_id}/terminals", response_model=TerminalSessionDto)
    def create_terminal(task_id: str, req: TerminalReq, request: Request, sid: str = Depends(derive_session_id)) -> dict[str, Any]:
        owner(request, settings)
        with ledger.readonly() as db:
            _ensure((_owned(db, task_id, sid) is None, 404, "任务不存在或无权操作。"))
            job, task, worker = pick_job(db, task_id, req)
            env, labels = dict(job.envelope or {}), worker.labels or {}
            access, readonly_only = str(env.get("access") or task.access), bool(labels.get("readonly_only", False))
            _validate_terminal_mode(db, task, job, worker, req, access, readonly_only)
            fencing_token, lease_until = int(job.fencing_token or 0), job.lease_until.timestamp() if job.lease_until else None
        opened = terminals.create(
            session_id=sid, task_id=task_id, job_id=job.id, worker_id=worker.id,
            access=access, readonly_only=readonly_only,
            claude_session_id=str(env.get("session_id") or "") or None, mode=req.mode,
            workspace_path=job.workspace_path, fencing_token=fencing_token,
            lease_until=lease_until, reissue=req.reissue or "",
            model=str(env.get("model") or "") or None,
        )
        if opened is None:
            code, message = ((404, "交互会话已结束，请重新进入工作机") if req.reissue else
                             (429, "原会话已打开或终端配额已满，请先关闭已有连接") if req.mode == "resume" else
                             (429, f"会话配额已满（每任务 {MAX_SESSIONS_PER_TASK}、每执行机 {MAX_SESSIONS_PER_WORKER}）"))
            raise HTTPException(code, message)
        session, ticket = opened
        return _terminal_dto(session, ticket)
    @router.post('/terminals/{terminal_id}/return', response_model=dict[str, bool])
    async def hand_back(terminal_id: str, body: ReturnRequest, request: Request, sid: str = Depends(derive_session_id)):
        owner(request, settings)
        return await request_return(terminals, terminal_id, sid, body)
    @router.delete("/terminals/{terminal_id}", response_model=dict[str, Any])
    def close_terminal(terminal_id: str, request: Request, sid: str = Depends(derive_session_id)) -> dict[str, Any]:
        owner(request, settings)
        sess = terminals.get(terminal_id)
        if sess is None:
            return {"closed": False}
        _ensure((sess.session_id != sid, 404, "终端不存在或无权操作。"))
        return {"closed": terminals.close(terminal_id)}
    router.add_api_websocket_route("/terminals/{terminal_id}", partial(_terminal_ws, settings, terminals))
async def _terminal_ws(settings: AppSettings, terminals: TerminalRegistry, ws: WebSocket, terminal_id: str, ticket: str = Query(default="")) -> None:
    sid = derive_session_id(ws.query_params.get("channel", "web"), ws.query_params.get("peer_id"))
    try:
        owner(ws, settings)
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
            _handle_input(terminals, sess, await ws.receive_text())
    async def outbound():
        while time.time() < sess.expires_at:
            frame = await terminals.receive(sess)
            if frame:
                await ws.send_text(json.dumps(frame, ensure_ascii=False))
                if frame.get("type") == "exit":
                    return
        terminals.close(terminal_id)
        await ws.close(code=4000)
    pumps = [asyncio.create_task(fn()) for fn in (inbound, outbound)]
    try:
        done, _ = await asyncio.wait(pumps, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    except (WebSocketDisconnect, asyncio.CancelledError):
        pass
    finally:
        terminals.disconnect(terminal_id)
        for task in pumps:
            task.cancel()
        with suppress(asyncio.CancelledError):
            await asyncio.gather(*pumps, return_exceptions=True)
_owned = lambda db, task_id, sid: (lambda task: task if task is not None and task.session_id == sid else None)(db.get(S.Task, task_id))
def _handle_input(terminals: TerminalRegistry, sess: Any, raw: str) -> None:
    if raw:
        with suppress(ValueError):
            frame = json.loads(raw)
            if isinstance(frame, dict) and frame.get("type") == "input" and isinstance(frame.get("data"), str):
                terminals.accept_input(sess, frame["data"][:4096])
            elif isinstance(frame, dict) and frame.get("type") == "resize":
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
            if frame.get("type") == "returned":
                returning = terminals.get(frame.get("terminal_id"))
                record(ledger, terminals, wid, frame)
                if returning and returning.returned:
                    bus = request.app.state.bus
                    with ledger.readonly() as db:
                        from pivot_ledger.views import gate_to_view
                        for gate in db.scalars(select(S.Gate).where(S.Gate.job_id == returning.job_id, S.Gate.resolved_by == "owner")):
                            bus.publish("gate", {"gate": gate_to_view(gate).model_dump(mode="json")}, session_id=returning.session_id)
                    bus.projector.publish(bus, returning.task_id, gates=True)
        terminals.push_frames(wid, req.frames_out, fencing=_job_fencing(ledger, wid, terminals))
        return {"commands": terminals.pop_commands(wid),
                "live": [s.terminal_id for s in terminals.all_sessions() if s.worker_id == wid],
                "frames_in": terminals.pop_frames_in(wid), "frames_out": terminals.pop_frames_out(wid),
                "capabilities": dict(CAPABILITIES)}
def _job_fencing(ledger: Ledger, worker_id: str, terminals: TerminalRegistry) -> dict[str, tuple[int, bool]]:
    jobs = {s.job_id for s in terminals.all_sessions() if s.worker_id == worker_id}
    if not jobs:
        return {}
    with ledger.readonly() as db:
        return {j.id: (int(j.fencing_token or 0), j.state not in {"dead", "cancelled"})
                for j in db.scalars(select(S.Job).where(S.Job.id.in_(jobs))).all()}
def _close_dead_sessions(ledger: Ledger, worker_id: str, terminals: TerminalRegistry) -> None:
    with ledger.readonly() as db:
        worker, runtime = db.get(S.Worker, worker_id), db.get(S.Setting, ("runtime", "paused"))
        if worker is not None and (worker.revoked or worker.paused):
            terminals.close_for_worker(worker_id)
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

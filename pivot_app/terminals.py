"""In-memory terminal session registry for the walker takeover slice.

Path B: a bypass interactive session in the Job's own workspace, relayed over
the Worker's outbound frame channel. Nothing here touches the Job ledger.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import secrets
import threading
import time
from dataclasses import dataclass, field
from typing import Any

TICKET_TTL_S = 30
SESSION_TTL_S = 900
IDLE_SESSION_TTL_S = 60
CAPABILITIES = {"terminal": True}
MAX_SESSIONS_PER_TASK = 2
MAX_SESSIONS_PER_WORKER = 2
MAX_FRAMES_IN = 256           # browser key strokes waiting for the Worker's next sync
MAX_FRAMES_OUT = 256          # best-effort ack'd outbound frames (e.g. close on a stale session)
MAX_COMMANDS = 64             # commands queued for one Worker between syncs


def utc_iso(ts: float) -> str:
    from datetime import datetime, timezone

    return datetime.fromtimestamp(ts, timezone.utc).isoformat()


def ticket_hash(ticket: str) -> str:
    return hashlib.sha256(ticket.encode("utf-8")).hexdigest()


def verify_ticket(raw: str, digest: str) -> bool:
    return bool(digest) and hmac.compare_digest(ticket_hash(raw), digest)


@dataclass
class TerminalSession:
    terminal_id: str
    session_id: str
    task_id: str
    job_id: str
    worker_id: str
    access: str
    readonly_only: bool
    expires_at: float
    mode: str = 'view'
    workspace_path: str = ''
    ticket_deadline: float = 0
    note: str | None = None
    returned: bool = False
    received_output: bool = False
    sent_at: float = 0
    ticket_digest: str = ""
    state: str = "opening"
    claude_session_id: str | None = None
    model: str | None = None
    # Ledger identity captured on create: frames/commands are only trusted while the live Job agrees.
    fencing_token: int = 0
    lease_until: float | None = None
    created_at: float = field(default_factory=time.time)
    last_active: float = field(default_factory=time.time)
    output: asyncio.Queue[dict[str, Any]] = field(default_factory=asyncio.Queue)


class TerminalRegistry:
    """Sessions, short tickets, commands to Workers and outbound PTY frames.

    Acks are best-effort: a Worker may acknowledge an outbound frame by its
    `ack` id (or by terminal_id/seq), and duplicate outbound frames are dropped.
    No durability is promised on either side of the outbound-only channel; the
    bounded buffers cap memory instead of pretending the channel is reliable.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._sessions: dict[str, TerminalSession] = {}
        self._commands: dict[str, list[dict[str, Any]]] = {}
        self._frames_in: dict[str, list[dict[str, Any]]] = {}
        self._frames_out: dict[str, dict[str, list[dict[str, Any]]]] = {}
        self._acked: set[str] = set()  # bounded by MAX_FRAMES_OUT: one id per queued frame

    def bind(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    # -- lifecycle ---------------------------------------------------------
    def create(self, *, session_id: str, task_id: str, job_id: str, worker_id: str, access: str, readonly_only: bool,
               claude_session_id: str | None, fencing_token: int = 0, lease_until: float | None = None,
               mode: str = "view", workspace_path: str = "", reissue: str = "", now: float | None = None, ttl_s: float = SESSION_TTL_S,
               quotas: bool = True, model: str | None = None) -> tuple[TerminalSession, str] | None:
        """Create a session, or reissue a fresh single-use ticket for a live existing one.

        `reissue` is a terminal_id: within the 60s disconnect window the same owner,
        task/job/worker and fencing may mint a new ticket without a second PTY.
        Returns None when the quota is exhausted or the reissue target is not live.
        """
        stamp = time.time() if now is None else now
        with self._lock:
            existing = self._sessions.get(reissue) if reissue else None
            if reissue:
                if (existing is None or existing.state == "closed" or existing.session_id != session_id
                        or existing.task_id != task_id or existing.job_id != job_id or existing.worker_id != worker_id
                        or existing.mode != mode or existing.access != access or existing.readonly_only != readonly_only
                        or existing.workspace_path != workspace_path or existing.claude_session_id != claude_session_id
                        or existing.fencing_token != fencing_token or stamp > existing.expires_at
                        or (existing.state != "connected" and stamp - existing.last_active >= IDLE_SESSION_TTL_S)):
                    return None
            elif mode == "resume" and any(s.job_id == job_id and s.mode == mode for s in self._sessions.values()):
                return None  # Reconnect by ticket; never launch two CLIs on one native conversation.
            elif any(s.job_id==job_id and 'pause' in (mode,s.mode) and s.state!='ready' for s in self._sessions.values()):
                return None
            else:
                for prior in list(self._sessions.values()):
                    if (prior.job_id==job_id and prior.state=='ready' and prior.session_id==session_id
                            and 'pause' in (mode,prior.mode)):
                        self._end(prior)
                if quotas and not self._quota_ok(task_id, worker_id):
                    return None
            ticket = secrets.token_urlsafe(24)
            digest = ticket_hash(ticket)
            if existing is not None:
                existing.ticket_deadline = stamp + TICKET_TTL_S
                existing.ticket_digest = digest
                existing.last_active = stamp
                return existing, ticket
            sess = TerminalSession(
                terminal_id=f"trm_{secrets.token_hex(8)}", ticket_digest=digest,
                session_id=session_id, task_id=task_id, job_id=job_id, worker_id=worker_id,
                access=access, readonly_only=readonly_only, expires_at=stamp + ttl_s,
                mode=mode, workspace_path=workspace_path, ticket_deadline=stamp+TICKET_TTL_S,
                claude_session_id=claude_session_id,
                model=model,
                fencing_token=fencing_token, lease_until=lease_until,
            )
            sess.created_at = sess.last_active = stamp
            self._sessions[sess.terminal_id] = sess
            self._queue(sess, "open_terminal")
            return sess, ticket

    def _quota_ok(self, task_id: str, worker_id: str) -> bool:
        sessions = list(self._sessions.values())
        return (sum(s.task_id == task_id for s in sessions) < MAX_SESSIONS_PER_TASK
                and sum(s.worker_id == worker_id for s in sessions) < MAX_SESSIONS_PER_WORKER)

    def get(self, terminal_id: str) -> TerminalSession | None:
        with self._lock:
            return self._sessions.get(terminal_id)

    def all_for_job(self, job_id: str) -> list[TerminalSession]:
        with self._lock:
            return [s for s in self._sessions.values() if s.job_id == job_id]

    def all_sessions(self) -> list[TerminalSession]:
        with self._lock:
            return list(self._sessions.values())

    def _queue(self, sess: TerminalSession, kind: str) -> None:
        sess.sent_at = time.time()
        cmds = self._commands.setdefault(sess.worker_id, [])
        if len(cmds) >= MAX_COMMANDS:
            return
        cmds.append({
            "kind": kind,
            "payload": {
                "terminal_id": sess.terminal_id, "task_id": sess.task_id, "job_id": sess.job_id,
                "mode":sess.mode,"workspace_path":sess.workspace_path,"leased":sess.lease_until is not None,
                "access": sess.access, "readonly_only": sess.readonly_only,
                "claude_session_id": sess.claude_session_id,
                **({"model": sess.model} if sess.model else {}),
                "fencing_token": sess.fencing_token, "lease_until": sess.lease_until,
            },
        })

    def request_return(self,sess):
        with self._lock:
            if self._sessions.get(sess.terminal_id) is sess:
                self._queue(sess,'return_terminal')

    def _push(self, sess: TerminalSession, frame: dict[str, Any]) -> None:
        loop = self._loop
        if loop is not None:
            loop.call_soon_threadsafe(sess.output.put_nowait, frame)

    def _end(self, sess: TerminalSession) -> None:
        if sess.mode == "resume":
            # A close before the first Worker sync must not start the CLI just to stop it.
            pending = self._commands.get(sess.worker_id, [])
            pending[:] = [c for c in pending if c["payload"]["terminal_id"] != sess.terminal_id]
        self._queue(sess, "close_terminal")
        self._frames_in.pop(sess.terminal_id, None)
        if sess.worker_id in self._frames_out:
            self._frames_out[sess.worker_id].pop(sess.terminal_id, None)
        self._sessions.pop(sess.terminal_id, None)
        sess.state = "closed"
        self._push(sess, {"type": "exit", "reason": "closed"})

    def close(self, terminal_id: str) -> bool:
        with self._lock:
            sess = self._sessions.get(terminal_id)
            if sess is None:
                return False
            self._end(sess)
            return True

    def close_for_job(self, job_id: str) -> int:
        with self._lock:
            victims = [s for s in self._sessions.values() if s.job_id == job_id]
            for sess in victims:
                self._end(sess)
            return len(victims)

    def close_for_worker(self, worker_id: str) -> int:
        with self._lock:
            victims = [s for s in self._sessions.values() if s.worker_id == worker_id]
            for sess in victims:
                self._end(sess)
            return len(victims)

    def expire(self, now: float | None = None) -> list[str]:
        stamp = time.time() if now is None else now
        with self._lock:
            victims = [s for s in self._sessions.values() if s.expires_at <= stamp
                       or (s.state != "connected" and stamp - s.last_active >= IDLE_SESSION_TTL_S)]
            for sess in victims:
                self._end(sess)
            return [s.terminal_id for s in victims]

    def connect(self, terminal_id: str, ticket: str, session_id: str, *, now: float | None = None) -> TerminalSession | None:
        stamp = time.time() if now is None else now
        with self._lock:
            sess = self._sessions.get(terminal_id)
            if (sess is None or sess.session_id != session_id or not verify_ticket(ticket, sess.ticket_digest)
                    or stamp > sess.ticket_deadline or stamp > sess.expires_at or sess.state not in {"opening", "ready", "connected"}):
                return None
            sess.state = "connected"
            sess.last_active = stamp
            sess.ticket_digest = ""  # single-use ticket: the WS itself is the remaining capability
            return sess

    def disconnect(self, terminal_id: str) -> None:
        with self._lock:
            sess = self._sessions.get(terminal_id)
            if sess is not None and sess.state != "closed":
                sess.state = "ready"
                sess.last_active = time.time()

    # -- worker sync -------------------------------------------------------
    def pop_commands(self, worker_id: str) -> list[dict[str, Any]]:
        with self._lock:
            for sess in self._sessions.values():
                if sess.worker_id!=worker_id or time.time()-sess.sent_at<1.5 or sess.state=="ready":
                    continue
                if sess.note is not None:
                    self._queue(sess,'return_terminal')
                elif not sess.received_output and not any(c["payload"]["terminal_id"]==sess.terminal_id for c in self._commands.get(worker_id,[])):
                    self._queue(sess,'open_terminal')
            return self._commands.pop(worker_id, [])

    def apply_acks(self, worker_id: str, acks: list[dict[str, Any]]) -> None:
        """Drop already-consumed outbound frames; ack ids are best-effort hints."""
        with self._lock:
            if len(self._acked) >= MAX_FRAMES_OUT:
                self._acked.clear()
            for ack in acks[:MAX_FRAMES_OUT]:
                key = str(ack.get("ack") or ack.get("id") or "")
                if key:
                    self._acked.add(key)
                tid = str(ack.get("terminal_id") or "")
                pending = self._frames_out.get(worker_id, {}).get(tid)
                if not pending:
                    continue
                seq = str(ack["seq"]) if ack.get("seq") is not None else None
                self._frames_out[worker_id][tid] = [f for f in pending if seq is None or str(f.get("seq")) != seq]
                if not self._frames_out[worker_id][tid]:
                    del self._frames_out[worker_id][tid]

    def _queued_out(self, worker_id: str, tid: str, frame: dict[str, Any]) -> bool:
        out = self._frames_out.setdefault(worker_id, {})
        pending = out.setdefault(tid, [])
        seq = ack_seq = str(ack_seq_raw) if (ack_seq_raw := frame.get("seq")) is not None else str(len(pending))
        stamped = {"seq": seq, **frame, "ack": f"{tid}:{ack_seq}"}
        if stamped["ack"] in self._acked:  # outbound frame the Worker already consumed
            self._acked.discard(stamped["ack"])
            return False
        if sum(len(v) for v in out.values()) >= MAX_FRAMES_OUT:
            return False
        pending.append(stamped)
        return True

    def push_frames(self, worker_id: str, frames: list[dict[str, Any]], *, fencing: dict[str, tuple[int, bool]] | None = None) -> None:
        """Fan out a Worker's PTY frames, dropping stale-fencing sessions' output.

        `fencing` maps job_id -> (live fencing_token, job_is_live). A mismatch or
        dead/superseded Job closes the session instead of relaying its frames.
        """
        with self._lock:
            live = {s.terminal_id: s for s in self._sessions.values() if s.worker_id == worker_id}
            stale: list[TerminalSession] = []
            for sess in live.values():
                current = (fencing or {}).get(sess.job_id)
                if current is not None and (not current[1] or current[0] != sess.fencing_token):
                    stale.append(sess)
            for sess in stale:
                self._end(sess)
                live.pop(sess.terminal_id, None)
            for frame in frames:
                tid = str(frame.get("terminal_id") or "")
                sess = live.get(tid)
                if sess is None:
                    self._queued_out(worker_id, tid, {"type": "close", "reason": "session_gone"})
                    continue
                sess.last_active = time.time()
                kind = frame.get("type")
                if kind in ("output","error","ready"):
                    sess.received_output=True
                if kind == "output":
                    self._push(sess, {"type": "output", "data": str(frame.get("data") or "")})
                elif kind == "exit":
                    self._push(sess, {"type": "exit", "code": frame.get("code")})
                    self._end(sess)
                    live.pop(tid, None)
                elif kind == "ready":
                    if sess.state in {"opening", "ready", "connected"}:
                        self._push(sess, {"type": "ready"})
                elif kind == "error":
                    self._push(sess, {"type": "error", "message": str(frame.get("message") or "终端不可用")})

    def pop_frames_in(self, worker_id: str, limit: int = 64) -> list[dict[str, Any]]:
        with self._lock:
            tids = [s.terminal_id for s in self._sessions.values() if s.worker_id == worker_id]
            frames: list[dict[str, Any]] = []
            for tid in tids:
                pending = self._frames_in.get(tid) or []
                take, self._frames_in[tid] = pending[:limit], pending[limit:]
                frames.extend({"terminal_id": tid, **f} for f in take)
            return frames

    def pop_frames_out(self, worker_id: str, limit: int = 64) -> list[dict[str, Any]]:
        with self._lock:
            out = self._frames_out.setdefault(worker_id, {})
            frames: list[dict[str, Any]] = []
            for tid in list(out):
                pending = out[tid]
                frames.extend({"terminal_id": tid, **f} for f in pending[:limit])
                out[tid] = pending[limit:]
                if not out[tid]:
                    del out[tid]
            return frames

    def accept_input(self, sess: TerminalSession, text: str, kind: str = "input", **extra: Any) -> None:
        frame: dict[str, Any] = {"type": kind, "data": text, **extra}
        with self._lock:
            if self._sessions.get(sess.terminal_id) is not sess:
                return
            pending = self._frames_in.setdefault(sess.terminal_id, [])
            if len(pending) >= MAX_FRAMES_IN:
                return
            sess.last_active = time.time()
            pending.append(frame)

    # -- browser fan-out ---------------------------------------------------
    async def receive(self, sess: TerminalSession, timeout: float = 1.0) -> dict[str, Any] | None:
        """One browser frame, or None to re-check the session/expiry clock."""
        try:
            return await asyncio.wait_for(sess.output.get(), timeout)
        except asyncio.TimeoutError:
            return None

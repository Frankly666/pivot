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
    ticket_digest: str = ""
    state: str = "opening"
    claude_session_id: str | None = None
    created_at: float = field(default_factory=time.time)
    last_active: float = field(default_factory=time.time)
    output: asyncio.Queue[dict[str, Any]] = field(default_factory=asyncio.Queue)


class TerminalRegistry:
    """Sessions, short tickets, commands to Workers and outbound PTY frames."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._sessions: dict[str, TerminalSession] = {}
        self._commands: dict[str, list[dict[str, Any]]] = {}
        self._frames_in: dict[str, list[dict[str, Any]]] = {}
        self._frames_out: dict[str, dict[str, list[dict[str, Any]]]] = {}

    def bind(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    # -- lifecycle ---------------------------------------------------------
    def create(self, *, session_id: str, task_id: str, job_id: str, worker_id: str, access: str, readonly_only: bool, claude_session_id: str | None, now: float | None = None, ttl_s: float = SESSION_TTL_S) -> tuple[TerminalSession, str]:
        ticket = secrets.token_urlsafe(24)
        stamp = time.time() if now is None else now
        sess = TerminalSession(
            terminal_id=f"trm_{secrets.token_hex(8)}", ticket_digest=ticket_hash(ticket),
            session_id=session_id, task_id=task_id, job_id=job_id, worker_id=worker_id,
            access=access, readonly_only=readonly_only, expires_at=stamp + ttl_s,
            claude_session_id=claude_session_id,
        )
        sess.created_at = sess.last_active = stamp
        with self._lock:
            self._sessions[sess.terminal_id] = sess
            self._queue(sess, "open_terminal")
        return sess, ticket

    def get(self, terminal_id: str) -> TerminalSession | None:
        with self._lock:
            return self._sessions.get(terminal_id)

    def all_for_job(self, job_id: str) -> list[TerminalSession]:
        with self._lock:
            return [s for s in self._sessions.values() if s.job_id == job_id]

    def _queue(self, sess: TerminalSession, kind: str) -> None:
        self._commands.setdefault(sess.worker_id, []).append({
            "kind": kind,
            "payload": {
                "terminal_id": sess.terminal_id, "task_id": sess.task_id, "job_id": sess.job_id,
                "access": sess.access, "readonly_only": sess.readonly_only,
                "claude_session_id": sess.claude_session_id,
            },
        })

    def _push(self, sess: TerminalSession, frame: dict[str, Any]) -> None:
        loop = self._loop
        if loop is not None:
            loop.call_soon_threadsafe(sess.output.put_nowait, frame)

    def _end(self, sess: TerminalSession) -> None:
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
                    or stamp > sess.expires_at or sess.state not in {"opening", "ready", "connected"}):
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
            return self._commands.pop(worker_id, [])

    def push_frames(self, worker_id: str, frames: list[dict[str, Any]]) -> None:
        with self._lock:
            live = {s.terminal_id: s for s in self._sessions.values() if s.worker_id == worker_id}
            out = self._frames_out.setdefault(worker_id, {})
            for frame in frames:
                tid = str(frame.get("terminal_id") or "")
                sess = live.get(tid)
                if sess is None:
                    out.setdefault(tid, []).append({"type": "close", "reason": "session_gone"})
                    continue
                sess.last_active = time.time()
                kind = frame.get("type")
                if kind == "output":
                    self._push(sess, {"type": "output", "data": str(frame.get("data") or "")})
                elif kind == "exit":
                    self._push(sess, {"type": "exit", "code": frame.get("code")})
                    self._end(sess)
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
            sess.last_active = time.time()
            self._frames_in.setdefault(sess.terminal_id, []).append(frame)

    # -- browser fan-out ---------------------------------------------------
    async def receive(self, sess: TerminalSession, timeout: float = 1.0) -> dict[str, Any] | None:
        """One browser frame, or None to re-check the session/expiry clock."""
        try:
            return await asyncio.wait_for(sess.output.get(), timeout)
        except asyncio.TimeoutError:
            return None

from __future__ import annotations
import asyncio, hashlib, hmac, secrets, threading, time
from datetime import datetime, timezone
from typing import Any
TICKET_TTL_S, SESSION_TTL_S, IDLE_SESSION_TTL_S = 30, 900, 60
CAPABILITIES = {"terminal": True}
MAX_SESSIONS_PER_TASK = MAX_SESSIONS_PER_WORKER = 2
MAX_FRAMES_IN = MAX_FRAMES_OUT = 256
MAX_COMMANDS = 64
def utc_iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat()
def ticket_hash(ticket: str) -> str:
    return hashlib.sha256(ticket.encode()).hexdigest()
def verify_ticket(raw: str, digest: str) -> bool:
    return bool(digest) and hmac.compare_digest(ticket_hash(raw), digest)
_DEFAULT_SESSION = {"terminal_id":"", "session_id":"", "task_id":"", "job_id":"", "worker_id":"", "access":"", "readonly_only":False, "expires_at":0, "mode":"view", "workspace_path":"", "ticket_deadline":0, "note":None, "returned":False, "received_output":False, "sent_at":0, "ticket_digest":"", "state":"opening", "claude_session_id":None, "model":None, "fencing_token":0, "lease_until":None}
class TerminalSession:
    def __init__(self, **values: Any) -> None:
        self.__dict__.update(_DEFAULT_SESSION | {"created_at":time.time(), "last_active":time.time(), "output":asyncio.Queue()} | values)
class TerminalRegistry:
    def __init__(self) -> None:
        self.__dict__.update(_lock=threading.Lock(), _loop=None, _sessions={}, _commands={}, _frames_in={}, _frames_out={}, _acked=set())
    def _rows(self, key: str, value: str) -> list[TerminalSession]:
        return [s for s in self._sessions.values() if getattr(s, key) == value]
    def _quota_ok(self, task: str, worker: str) -> bool:
        rows = self._sessions.values()
        return sum(s.task_id == task for s in rows) < MAX_SESSIONS_PER_TASK and sum(s.worker_id == worker for s in rows) < MAX_SESSIONS_PER_WORKER
    def _valid_reissue(self, s, values, stamp) -> bool:
        keys = ("session_id", "task_id", "job_id", "worker_id", "mode", "access", "readonly_only", "workspace_path", "claude_session_id", "fencing_token")
        return bool(s and s.state != "closed" and all(getattr(s, k) == values[k] for k in keys) and stamp <= s.expires_at and (s.state == "connected" or stamp - s.last_active < IDLE_SESSION_TTL_S))
    def create(self, *, session_id: str, task_id: str, job_id: str, worker_id: str, access: str, readonly_only: bool, claude_session_id: str | None, fencing_token: int = 0, lease_until: float | None = None, mode: str = "view", workspace_path: str = "", reissue: str = "", now: float | None = None, ttl_s: float = SESSION_TTL_S, quotas: bool = True, model: str | None = None) -> tuple[TerminalSession, str] | None:
        stamp = time.time() if now is None else now
        values = locals()
        with self._lock:
            old = self._sessions.get(reissue) if reissue else None
            if reissue and not self._valid_reissue(old, values, stamp): return None
            rows = list(self._sessions.values())
            if not reissue and (mode == "resume" and any(s.job_id == job_id and s.mode == mode for s in rows) or any(s.job_id == job_id and "pause" in (mode, s.mode) and s.state != "ready" for s in rows)): return None
            if not reissue:
                for prior in rows:
                    if prior.job_id == job_id and prior.state == "ready" and prior.session_id == session_id and "pause" in (mode, prior.mode): self._end(prior)
                if quotas and not self._quota_ok(task_id, worker_id): return None
            ticket = secrets.token_urlsafe(24)
            if old is not None:
                old.ticket_deadline, old.ticket_digest, old.last_active = stamp + TICKET_TTL_S, ticket_hash(ticket), stamp
                return old, ticket
            sess = TerminalSession(**{k: values[k] for k in ("session_id", "task_id", "job_id", "worker_id", "access", "readonly_only", "claude_session_id", "fencing_token", "lease_until", "mode", "workspace_path", "model")}, terminal_id=f"trm_{secrets.token_hex(8)}", expires_at=stamp + ttl_s, ticket_deadline=stamp + TICKET_TTL_S, ticket_digest=ticket_hash(ticket), created_at=stamp, last_active=stamp)
            self._sessions[sess.terminal_id] = sess
            self._queue(sess, "open_terminal")
            return sess, ticket
    def _queue(self, sess: TerminalSession, kind: str) -> None:
        sess.sent_at = time.time()
        cmds = self._commands.setdefault(sess.worker_id, [])
        if len(cmds) >= MAX_COMMANDS: return
        payload = {k:getattr(sess, k) for k in ("terminal_id", "task_id", "job_id", "mode", "workspace_path", "access", "readonly_only", "claude_session_id", "fencing_token", "lease_until")}
        payload["leased"] = sess.lease_until is not None
        if sess.model: payload["model"] = sess.model
        cmds.append({"kind":kind, "payload":payload})
    def request_return(self, sess: TerminalSession) -> None:
        with self._lock:
            if self._sessions.get(sess.terminal_id) is sess: self._queue(sess, "return_terminal")
    def _push(self, sess, frame) -> None:
        if self._loop is not None: self._loop.call_soon_threadsafe(sess.output.put_nowait, frame)
    def _end(self, sess) -> None:
        if sess.mode == "resume": self._commands.get(sess.worker_id, [])[:] = [c for c in self._commands.get(sess.worker_id, []) if c["payload"]["terminal_id"] != sess.terminal_id]
        self._queue(sess, "close_terminal")
        self._frames_in.pop(sess.terminal_id, None)
        self._frames_out.get(sess.worker_id, {}).pop(sess.terminal_id, None)
        self._sessions.pop(sess.terminal_id, None)
        sess.state = "closed"
        self._push(sess, {"type":"exit", "reason":"closed"})
    def close(self, terminal_id: str) -> bool:
        with self._lock:
            sess = self._sessions.get(terminal_id)
            if sess is None: return False
            self._end(sess)
            return True
    def _close_where(self, key: str, value: str) -> int:
        with self._lock:
            rows = self._rows(key, value)
            for sess in rows: self._end(sess)
            return len(rows)
    def expire(self, now: float | None = None) -> list[str]:
        stamp = time.time() if now is None else now
        with self._lock:
            rows = [s for s in self._sessions.values() if s.expires_at <= stamp or s.state != "connected" and stamp - s.last_active >= IDLE_SESSION_TTL_S]
            for sess in rows: self._end(sess)
            return [s.terminal_id for s in rows]
    def connect(self, terminal_id: str, ticket: str, session_id: str, *, now: float | None = None) -> TerminalSession | None:
        stamp = time.time() if now is None else now
        with self._lock:
            sess = self._sessions.get(terminal_id)
            valid = sess and sess.session_id == session_id and verify_ticket(ticket, sess.ticket_digest) and stamp <= sess.ticket_deadline and stamp <= sess.expires_at and sess.state in {"opening", "ready", "connected"}
            if not valid: return None
            sess.state, sess.last_active, sess.ticket_digest = "connected", stamp, ""
            return sess
    def disconnect(self, terminal_id: str) -> None:
        with self._lock:
            sess = self._sessions.get(terminal_id)
            if sess is not None and sess.state != "closed": sess.state, sess.last_active = "ready", time.time()
    def pop_commands(self, worker_id: str) -> list[dict[str, Any]]:
        with self._lock:
            now = time.time()
            for sess in self._sessions.values():
                if sess.worker_id != worker_id or now - sess.sent_at < 1.5 or sess.state == "ready": continue
                if sess.note is not None: self._queue(sess, "return_terminal")
                elif not sess.received_output and not any(c["payload"]["terminal_id"] == sess.terminal_id for c in self._commands.get(worker_id, [])): self._queue(sess, "open_terminal")
            return self._commands.pop(worker_id, [])
    def apply_acks(self, worker_id: str, acks: list[dict[str, Any]]) -> None:
        with self._lock:
            if len(self._acked) >= MAX_FRAMES_OUT: self._acked.clear()
            for ack in acks[:MAX_FRAMES_OUT]:
                key = str(ack.get("ack") or ack.get("id") or "")
                if key: self._acked.add(key)
                tid, pending = str(ack.get("terminal_id") or ""), self._frames_out.get(worker_id, {}).get(str(ack.get("terminal_id") or ""))
                if not pending: continue
                seq = str(ack["seq"]) if ack.get("seq") is not None else None
                self._frames_out[worker_id][tid] = [f for f in pending if seq is None or str(f.get("seq")) != seq]
                if not self._frames_out[worker_id][tid]: del self._frames_out[worker_id][tid]
    def _queued_out(self, worker_id: str, tid: str, frame: dict[str, Any]) -> bool:
        out = self._frames_out.setdefault(worker_id, {})
        pending = out.setdefault(tid, [])
        seq, stamped = str(frame.get("seq", len(pending))), {"seq":str(frame.get("seq", len(pending))), **frame}
        stamped["ack"] = f"{tid}:{seq}"
        if stamped["ack"] in self._acked:
            self._acked.discard(stamped["ack"])
            return False
        if sum(map(len, out.values())) >= MAX_FRAMES_OUT: return False
        pending.append(stamped)
        return True
    def _frame(self, sess, frame) -> None:
        kind = frame.get("type")
        sess.last_active = time.time()
        if kind in ("output", "error", "ready"): sess.received_output = True
        if kind == "output": self._push(sess, {"type":"output", "data":str(frame.get("data") or "")})
        elif kind == "exit":
            self._push(sess, {"type":"exit", "code":frame.get("code")})
            self._end(sess)
        elif kind == "ready" and sess.state in {"opening", "ready", "connected"}: self._push(sess, {"type":"ready"})
        elif kind == "error": self._push(sess, {"type":"error", "message":str(frame.get("message") or "终端不可用")})
    def push_frames(self, worker_id: str, frames: list[dict[str, Any]], *, fencing: dict[str, tuple[int, bool]] | None = None) -> None:
        with self._lock:
            live = {s.terminal_id:s for s in self._rows("worker_id", worker_id)}
            for sess in list(live.values()):
                current = (fencing or {}).get(sess.job_id)
                if current is not None and (not current[1] or current[0] != sess.fencing_token):
                    self._end(sess)
                    live.pop(sess.terminal_id, None)
            for frame in frames:
                tid, sess = str(frame.get("terminal_id") or ""), live.get(str(frame.get("terminal_id") or ""))
                if sess is None: self._queued_out(worker_id, tid, {"type":"close", "reason":"session_gone"})
                else: self._frame(sess, frame)
    def _pop(self, store, worker_id: str, limit: int) -> list[dict[str, Any]]:
        frames = []
        for tid in [s.terminal_id for s in self._rows("worker_id", worker_id)]:
            pending = store.get(tid, [])
            store[tid] = pending[limit:]
            frames.extend({"terminal_id":tid, **f} for f in pending[:limit])
        return frames
    def pop_frames_out(self, worker_id: str, limit: int = 64) -> list[dict[str, Any]]:
        with self._lock:
            out, frames = self._frames_out.setdefault(worker_id, {}), []
            for tid, pending in list(out.items()):
                frames.extend({"terminal_id":tid, **f} for f in pending[:limit])
                out[tid] = pending[limit:]
                if not out[tid]: del out[tid]
            return frames
    def accept_input(self, sess: TerminalSession, text: str, kind: str = "input", **extra: Any) -> None:
        with self._lock:
            if self._sessions.get(sess.terminal_id) is not sess: return
            pending = self._frames_in.setdefault(sess.terminal_id, [])
            if len(pending) >= MAX_FRAMES_IN: return
            sess.last_active = time.time()
            pending.append({"type":kind, "data":text, **extra})
    bind = lambda self, loop: setattr(self, "_loop", loop)
    get = lambda self, terminal_id: self._sessions.get(terminal_id)
    all_for_job = lambda self, job_id: self._rows("job_id", job_id)
    all_sessions = lambda self: list(self._sessions.values())
    close_for_job = lambda self, job_id: self._close_where("job_id", job_id)
    close_for_worker = lambda self, worker_id: self._close_where("worker_id", worker_id)
    pop_frames_in = lambda self, worker_id, limit=64: self._pop(self._frames_in, worker_id, limit)
    async def receive(self, sess: TerminalSession, timeout: float = 1.0) -> dict[str, Any] | None:
        try: return await asyncio.wait_for(sess.output.get(), timeout)
        except asyncio.TimeoutError: return None

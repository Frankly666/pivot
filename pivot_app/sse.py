from __future__ import annotations
import asyncio
import json
import threading
import uuid
from collections import deque
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Literal
def _try_get_running_loop() -> asyncio.AbstractEventLoop | None:
    try:
        return asyncio.get_running_loop()
    except RuntimeError: return None
@dataclass(frozen=True)
class SseEvent:
    cursor: int
    event: str  # message | task | gate | turn | runtime | heartbeat
    channel: str
    session_id: str
    data: dict[str, Any]
    _wire_with_id: str | None = field(default=None, init=False, repr=False, compare=False)
    _wire_no_id: str | None = field(default=None, init=False, repr=False, compare=False)
    def format_sse(self, *, include_id: bool = True) -> str:
        cached = self._wire_with_id if include_id else self._wire_no_id
        if cached is not None:
            return cached
        payload = json.dumps(
            {"cursor": self.cursor, "session_id": self.session_id, "channel": self.channel, **self.data},
            ensure_ascii=False,
        )
        event_id = f"id: {self.cursor}\n" if include_id else ""
        result = f"{event_id}event: {self.event}\ndata: {payload}\n\n"
        object.__setattr__(self, "_wire_with_id" if include_id else "_wire_no_id", result)
        return result
Waiter = tuple[asyncio.AbstractEventLoop, asyncio.Event, deque[SseEvent] | None, deque[SseEvent] | None, deque[SseEvent] | None, str | None, str | None]
class EventBus:
    def __init__(self, maxlen: int = 500) -> None:
        self._lock = threading.Lock()
        self.epoch = uuid.uuid4().hex
        self._cursor = 0
        self._history: deque[SseEvent] = deque(maxlen=maxlen)
        self._waiters: list[Waiter] = []
    @property
    def cursor(self):
        with self._lock:
            return self._cursor
    def publish(self, event: str, data: dict[str, Any], *, session_id: str = "user:primary", channel: str = "web") -> SseEvent:
        with self._lock:
            self._cursor += 1
            ev = SseEvent(self._cursor, event, channel, session_id, {**data, "epoch": self.epoch})
            self._history.append(ev)
            waiters = []
            for item in self._waiters:
                loop, flag, durable, activity, status_q, waiter_session, waiter_channel = item
                if durable is not None and self._matches(ev, waiter_session, waiter_channel):
                    durable.append(ev)
                    waiters.append(item)
        self._wake(waiters)
        return ev
    def _wake(self, waiters) -> None:
        current_loop = _try_get_running_loop()
        for loop, flag, *_ in waiters:
            if flag.is_set(): continue
            if loop is current_loop:
                flag.set()
                continue
            try:
                loop.call_soon_threadsafe(flag.set)
            except RuntimeError:
                continue
    def publish_lookup_activity(self, turn_id: str, activity_id: str, phase: Literal["begin", "done", "failed"]) -> None:
        with self._lock:
            ev = SseEvent(self._cursor, "turn_activity", "web", "user:primary", {
                "epoch": self.epoch, "kind": "lookup", "phase": phase,
                "turn_id": turn_id, "activity_id": activity_id,
            })
            waiters = [item for item in self._waiters if item[3] is not None]
            for _, _, _, queue, _, *_ in waiters:
                queue.append(ev)
        self._wake(waiters)
    def publish_turn_status(self, session_id: str, channel: str, payload: dict[str, Any]) -> None:
        if channel != "web":
            return
        with self._lock:
            ev = SseEvent(self._cursor, "turn_status", channel, session_id, {"epoch": self.epoch, **payload})
            waiters = [item for item in self._waiters if item[4] is not None
                       and item[5] in (None, session_id) and item[6] in (None, channel)]
            for item in waiters:
                item[4].append(ev)
        self._wake(waiters)
    def after(self, cursor: int, *, channel: str | None = None, session_id: str | None = None) -> list[SseEvent]:
        with self._lock:
            items = [e for e in self._history if e.cursor > cursor]
        if channel or session_id:
            items = [e for e in items if e.event in {"runtime", "heartbeat"} or (
                channel in {None, e.channel} and session_id in {None, e.session_id})]
        return items
    @staticmethod
    def _matches(event: SseEvent, session_id: str | None, channel: str | None) -> bool:
        return event.event in {"runtime", "heartbeat"} or (
            channel in (None, event.channel) and session_id in (None, event.session_id)
        )
    def _drain(self, cursor: int, epoch: str | None, channel: str | None, session_id: str | None,
               durable: deque[SseEvent], activity: deque[SseEvent] | None,
               status_q: deque[SseEvent] | None) -> tuple[int, bool, list[SseEvent]]:
        with self._lock:
            end = self._cursor
            gap = cursor > end or (epoch is not None and epoch != self.epoch)
            gap = gap or (self._history and cursor < self._history[0].cursor - 1)
            pending = [*durable]
            durable.clear()
            if activity:
                pending.extend(activity)
                activity.clear()
            if status_q:
                pending.extend(status_q)
                status_q.clear()
            if len(pending) > 1:
                pending.sort(key=lambda event: event.cursor)
        return end, bool(gap), pending
    @staticmethod
    def _heartbeat(cursor: int, channel: str | None, session_id: str | None, epoch: str) -> str:
        return SseEvent(cursor, "heartbeat", channel or "web", session_id or "user:primary",
                        {"ok": True, "epoch": epoch}).format_sse()
    def _register_subscriber(self, cursor: int, epoch: str | None, channel: str | None,
                             session_id: str | None, once: bool, work_activity: bool
                             ) -> tuple[asyncio.Event, deque[SseEvent], deque[SseEvent] | None, deque[SseEvent] | None]:
        loop = asyncio.get_running_loop()
        flag = asyncio.Event()
        activity = deque(maxlen=128) if work_activity and channel == "web" and session_id == "user:primary" and not once else None
        status_q = deque(maxlen=128) if not once and channel in (None, "web") else None
        durable = deque(maxlen=self._history.maxlen or 500)
        with self._lock:
            durable.extend(event for event in self._history
                           if event.cursor > cursor and self._matches(event, session_id, channel))
            if not once:
                self._waiters.append((loop, flag, durable, activity, status_q, session_id, channel))
        return flag, durable, activity, status_q
    async def subscribe(
        self,
        *,
        after_cursor: int = 0,
        epoch: str | None = None,
        channel: str | None = None,
        session_id: str | None = None,
        once: bool = False,
        work_activity: bool = False,
    ) -> AsyncIterator[str]:
        cur = after_cursor
        flag, durable, activity, status_q = self._register_subscriber(cur, epoch, channel, session_id, once, work_activity)
        try:
            while True:
                flag.clear()
                end, gap, pending = self._drain(cur, epoch, channel, session_id, durable, activity, status_q)
                cur = end
                if gap:
                    yield SseEvent(cur, "resync_required", channel or "web", session_id or "user:primary", {"epoch": self.epoch}).format_sse()
                    return
                for ev in pending:
                    yield ev.format_sse(include_id=ev.event not in {"turn_activity", "turn_status"})
                if once:
                    yield SseEvent(cur, "heartbeat", channel or "web", session_id or "user:primary", {"epoch": self.epoch, "ok": True}).format_sse()
                    return
                try:
                    await asyncio.wait_for(flag.wait(), timeout=15.0)
                except asyncio.TimeoutError:
                    yield self._heartbeat(cur, channel, session_id, self.epoch)
        finally:
            if not once:
                with self._lock:
                    self._waiters = [item for item in self._waiters if item[1] is not flag]

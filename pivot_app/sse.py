"""SSE event bus for user channels and Web console."""

from __future__ import annotations

import asyncio
import json
import threading
import uuid
from collections import deque
from dataclasses import dataclass
from typing import Any, AsyncIterator, Literal


@dataclass(frozen=True)
class SseEvent:
    cursor: int
    event: str  # message | task | gate | turn | runtime | heartbeat
    channel: str
    session_id: str
    data: dict[str, Any]

    def format_sse(self, *, include_id: bool = True) -> str:
        payload = json.dumps(
            {"cursor": self.cursor, "session_id": self.session_id, "channel": self.channel, **self.data},
            ensure_ascii=False,
        )
        event_id = f"id: {self.cursor}\n" if include_id else ""
        return f"{event_id}event: {self.event}\ndata: {payload}\n\n"


class EventBus:
    """Thread-safe bounded replay buffer + async subscriber wakeups."""

    def __init__(self, maxlen: int = 500) -> None:
        self._lock = threading.Lock()
        self.epoch = uuid.uuid4().hex
        self._cursor = 0
        self._history: deque[SseEvent] = deque(maxlen=maxlen)
        self._waiters: list[tuple[asyncio.AbstractEventLoop, asyncio.Event, deque[SseEvent] | None, deque[SseEvent] | None, str | None, str | None]] = []

    @property
    def cursor(self):
        with self._lock:
            return self._cursor

    def publish(self, event: str, data: dict[str, Any], *, session_id: str = "user:primary", channel: str = "web") -> SseEvent:
        with self._lock:
            self._cursor += 1
            ev = SseEvent(cursor=self._cursor, event=event, channel=channel, session_id=session_id, data={**data, "epoch": self.epoch})
            self._history.append(ev)
            waiters = list(self._waiters)
        self._wake(waiters)
        return ev

    @staticmethod
    def _wake(waiters) -> None:
        for loop, flag, *_ in waiters:
            try:
                loop.call_soon_threadsafe(flag.set)
            except RuntimeError:
                # A disconnected consumer can close its loop after it was copied.
                continue

    def publish_lookup_activity(self, turn_id: str, activity_id: str, phase: Literal["begin", "done", "failed"]) -> None:
        """Fan out only to current Work subscribers, not the shared replay buffer."""
        with self._lock:
            ev = SseEvent(self._cursor, "turn_activity", "web", "user:primary", {
                "epoch": self.epoch, "kind": "lookup", "phase": phase,
                "turn_id": turn_id, "activity_id": activity_id,
            })
            waiters = [item for item in self._waiters if item[2] is not None]
            for _, _, queue, *_ in waiters:
                queue.append(ev)
        self._wake(waiters)

    def publish_turn_status(self, session_id: str, channel: str, payload: dict[str, Any]) -> None:
        """Fan out ephemeral turn progress to matching web subscribers without bumping cursor."""
        if channel != "web":
            return
        with self._lock:
            ev = SseEvent(self._cursor, "turn_status", channel, session_id, {"epoch": self.epoch, **payload})
            waiters = [
                item for item in self._waiters
                if item[3] is not None and item[4] in (None, session_id) and item[5] in (None, channel)
            ]
            for item in waiters:
                item[3].append(ev)
        self._wake(waiters)

    def after(self, cursor: int, *, channel: str | None = None, session_id: str | None = None) -> list[SseEvent]:
        with self._lock:
            items = [e for e in self._history if e.cursor > cursor]
        if channel or session_id:
            items = [e for e in items if e.event in {"runtime", "heartbeat"} or (channel in {None, e.channel} and session_id in {None, e.session_id})]
        return items

    async def subscribe(self, *, after_cursor: int = 0, epoch: str | None = None, channel: str | None = None, session_id: str | None = None, once: bool = False, work_activity: bool = False) -> AsyncIterator[str]:
        cur = after_cursor
        loop = asyncio.get_running_loop()
        flag = asyncio.Event()
        # A subscriber's registration under the publish lock is its explicit
        # activity cutoff. There is no queue for other scopes or snapshot reads.
        activity = deque(maxlen=128) if work_activity and channel == "web" and session_id == "user:primary" and not once else None
        status_q = deque(maxlen=128) if not once and channel in (None, "web") else None
        with self._lock:
            self._waiters.append((loop, flag, activity, status_q, session_id, channel))
        try:
            while True:
                flag.clear()
                with self._lock:
                    end = self._cursor
                    gap = cur > end or (epoch is not None and epoch != self.epoch) or (
                        self._history and cur < self._history[0].cursor - 1)
                    pending = [e for e in self._history if e.cursor > cur and (
                        e.event in {"runtime", "heartbeat"} or
                        (channel in (None, e.channel) and session_id in (None, e.session_id)))]
                    if activity:
                        pending.extend(activity)
                        activity.clear()
                    if status_q:
                        pending.extend(status_q)
                        status_q.clear()
                    if len(pending) > 1:
                        # At the same durable cursor, the durable event was first.
                        pending.sort(key=lambda event: event.cursor)
                cur = end
                if gap:
                    yield SseEvent(cur, "resync_required", channel or "web", session_id or "user:primary",
                                   {"epoch": self.epoch}).format_sse()
                    return
                for ev in pending:
                    yield ev.format_sse(include_id=ev.event not in {"turn_activity", "turn_status"})
                if once:
                    yield SseEvent(cur, "heartbeat", channel or "web", session_id or "user:primary",
                                   {"epoch": self.epoch, "ok": True}).format_sse()
                    return
                try:
                    await asyncio.wait_for(flag.wait(), timeout=15.0)
                except asyncio.TimeoutError:
                    yield SseEvent(cursor=cur, event="heartbeat", channel=channel or "web", session_id=session_id or "user:primary", data={"ok": True, "epoch": self.epoch}).format_sse()
        finally:
            with self._lock:
                self._waiters = [item for item in self._waiters if item[1] is not flag]

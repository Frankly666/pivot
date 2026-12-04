"""SSE event bus for user channels and Web console (6 event types, 03 §6.2)."""

from __future__ import annotations

import asyncio
import json
import threading
from collections import deque
from dataclasses import dataclass
from typing import Any, AsyncIterator


@dataclass(frozen=True)
class SseEvent:
    cursor: int
    event: str  # message | task | gate | turn | runtime | heartbeat
    channel: str
    session_id: str
    data: dict[str, Any]

    def format_sse(self) -> str:
        payload = json.dumps(
            {"cursor": self.cursor, "session_id": self.session_id, "channel": self.channel, **self.data},
            ensure_ascii=False,
        )
        return f"id: {self.cursor}\nevent: {self.event}\ndata: {payload}\n\n"


class EventBus:
    """Thread-safe bounded replay buffer + async subscriber wakeups."""

    def __init__(self, maxlen: int = 500) -> None:
        self._lock = threading.Lock()
        self._cursor = 0
        self._history: deque[SseEvent] = deque(maxlen=maxlen)
        self._waiters: list[tuple[asyncio.AbstractEventLoop, asyncio.Event]] = []

    def publish(self, event: str, data: dict[str, Any], *, session_id: str = "user:primary", channel: str = "web") -> SseEvent:
        with self._lock:
            self._cursor += 1
            ev = SseEvent(cursor=self._cursor, event=event, channel=channel, session_id=session_id, data=data)
            self._history.append(ev)
            waiters = list(self._waiters)
        for loop, flag in waiters:
            if not loop.is_closed():
                loop.call_soon_threadsafe(flag.set)
        return ev

    def after(self, cursor: int, *, channel: str | None = None, session_id: str | None = None) -> list[SseEvent]:
        with self._lock:
            items = [e for e in self._history if e.cursor > cursor]
        if channel or session_id:
            items = [e for e in items if e.event in {"runtime", "heartbeat"} or (channel in {None, e.channel} and session_id in {None, e.session_id})]
        return items

    async def subscribe(self, *, after_cursor: int = 0, channel: str | None = None, session_id: str | None = None, once: bool = False) -> AsyncIterator[str]:
        cur = after_cursor
        for ev in self.after(cur, channel=channel, session_id=session_id):
            cur = ev.cursor
            yield ev.format_sse()
        if once:
            yield SseEvent(cursor=cur, event="heartbeat", channel=channel or "web", session_id="user:primary", data={"ok": True}).format_sse()
            return
        loop = asyncio.get_running_loop()
        flag = asyncio.Event()
        with self._lock:
            self._waiters.append((loop, flag))
        try:
            while True:
                pending = self.after(cur, channel=channel, session_id=session_id)
                if pending:
                    for ev in pending:
                        cur = ev.cursor
                        yield ev.format_sse()
                    continue
                flag.clear()
                try:
                    await asyncio.wait_for(flag.wait(), timeout=15.0)
                except asyncio.TimeoutError:
                    yield SseEvent(cursor=cur, event="heartbeat", channel=channel or "web", session_id="user:primary", data={"ok": True}).format_sse()
        finally:
            with self._lock:
                self._waiters = [(lp, fl) for lp, fl in self._waiters if fl is not flag]

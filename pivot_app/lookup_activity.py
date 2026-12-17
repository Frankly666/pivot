"""Live, best-effort projection of the actual built-in Work lookup."""

from __future__ import annotations

import re
import threading
import uuid
from dataclasses import replace
from datetime import datetime
from typing import Literal

from sqlalchemy import select

from pivot_app.sse import EventBus
from pivot_ledger import Ledger, schema as S
from pivot_ledger.types import utcnow
from pivot_loop import Tool, ToolCtx, ToolResult
from pivot_tools.lookup import LookupInput


class LookupActivity:
    """One claimed root turn; closing it invalidates the still-running tool threads."""

    def __init__(self, ledger: Ledger, bus: EventBus, turn_id: str, message_id: str, owner: str, attempt: int):
        self._ledger, self._bus = ledger, bus
        self._turn, self._message = turn_id, message_id
        self._owner, self._attempt = owner, attempt
        self._lock = threading.Lock()
        self._closed = False

    def close(self) -> None:
        with self._lock:
            self._closed = True

    def instrument(self, lookup: Tool) -> Tool:
        # This method wraps only the captured instance from make_lookup_tool.
        # The loop still validates input before running the original synchronous
        # handler inside its existing to_thread; provider tool_start is not evidence.
        if lookup.name != "lookup" or lookup.input_model is not LookupInput or not lookup.read_only:
            return lookup
        original = lookup.handler

        def handle(ctx: ToolCtx, validated: LookupInput) -> ToolResult:
            try:
                activity_id = uuid.uuid4().hex
            except Exception:
                return original(ctx, validated)
            began = self._emit(activity_id, "begin")
            try:
                result = original(ctx, validated)
            except Exception:
                if began:
                    self._emit(activity_id, "failed")
                raise
            if began and isinstance(result, ToolResult):
                self._emit(activity_id, "failed" if result.is_error else "done")
            return result

        return replace(lookup, handler=handle)

    def _lease_deadline(self) -> datetime | None:
        # One current read of the actual source message and owner-setting row.
        # A turn ID or owner alone is not authority to emit Work dialogue activity.
        with self._ledger.readonly() as db:
            result = db.execute(
                select(S.Message.blocks, S.Setting.value)
                .join(S.Setting, (S.Setting.namespace == "turn_owner") & (S.Setting.key == S.Message.turn_id))
                .where(S.Message.id == self._message, S.Message.turn_id == self._turn,
                       S.Message.session_id == "user:primary", S.Message.channel == "web",
                       S.Message.role == "user", S.Message.status == "processing", S.Message.task_id.is_(None))
            ).one_or_none()
        if result is None:
            return None
        blocks, lease = result
        if (not isinstance(blocks, list)
                or any(not isinstance(block, dict) or block.get("kind") == "task_ref" for block in blocks)):
            return None
        if (not isinstance(lease, dict) or lease.get("owner") != self._owner
                or type(lease.get("attempt")) is not int or lease["attempt"] != self._attempt):
            return None
        deadline = datetime.fromisoformat(lease["lease_until"])
        return deadline if deadline.tzinfo is not None else None

    def _emit(self, activity_id: str, phase: Literal["begin", "done", "failed"]) -> bool:
        try:
            with self._lock:
                if self._closed or not re.fullmatch(r"trn_[a-f0-9]{16}", self._turn):
                    return False
            deadline = self._lease_deadline()
            # Never hold a lock around a DB read. Stop/cancellation can close
            # the observer even if that read or the tool thread is still in flight.
            with self._lock:
                if self._closed or deadline is None or deadline <= utcnow():
                    return False
                self._bus.publish_lookup_activity(self._turn, activity_id, phase)
                return True
        except Exception:
            # Telemetry cannot change lookup output or publish a database/tool error.
            return False

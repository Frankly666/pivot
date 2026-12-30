"""pivot_loop: pure stateless turn loop independent of ledger/plugins."""
from __future__ import annotations

import asyncio
import inspect
import uuid
from collections.abc import AsyncIterator, Callable, Sequence
from typing import Any

from pivot_loop.types import SteeringQueue, StreamFn, Tool, ToolCtx, ToolResult, TurnEvent

TEXT_STOPS = ("", "end_turn", "stop", "stop_sequence")


def _get(ev: Any, key: str, default: Any = None) -> Any:
    return ev.get(key, default) if isinstance(ev, dict) else getattr(ev, key, default)


async def _exec(tool: Tool | None, ctx: ToolCtx, raw: dict[str, Any]) -> ToolResult:
    if tool is None:
        return ToolResult(content=f"unknown tool: {ctx.call_id}", is_error=True)
    try:
        result = await asyncio.to_thread(tool.handler, ctx, tool.input_model.model_validate(raw))
        result = await result if inspect.isawaitable(result) else result
        return result if isinstance(result, ToolResult) else ToolResult(content=str(result))
    except Exception as exc:
        return ToolResult(content=f"{type(exc).__name__}: {exc}", is_error=True)


def _live(callback: Callable[[TurnEvent], None] | None, event: TurnEvent) -> TurnEvent:
    if callback:
        callback(event)
    return event


async def _round(system, convo, schemas, stream_fn, cancel, usage, callback, max_tool_batch: int = 16):
    emitted, blocks, calls, text, ended = [], [], [], [], False
    async for ev in stream_fn(system, convo, schemas):
        if cancel and cancel.is_set():
            return emitted, blocks, calls, "", "aborted"
        kind = _get(ev, "kind", "")
        if kind == "error":
            return emitted, blocks, calls, "", str(_get(ev, "error", "stream_error"))
        if ended:
            return emitted, blocks, calls, "", "IncompleteModelStream"
        if kind == "text_delta":
            value = str(_get(ev, "text", ""))
            if value:
                text.append(value)
                emitted.append(_live(callback, TurnEvent(kind="text_delta", text=value)))
        elif kind in {"thinking_delta", "thinking_duration"}:
            emitted.append(_live(callback, TurnEvent(kind=kind, text=_get(ev, "text", ""),
                                                     thinking_duration_ms=_get(ev, "thinking_duration_ms"))))
        elif kind == "tool_use":
            if len(calls) >= max_tool_batch:
                return emitted, blocks, calls, "", "tool_batch_limit"
            cid = str(_get(ev, "tool_call_id", "") or f"tc_{uuid.uuid4().hex[:8]}")
            name, inp = str(_get(ev, "tool_name", "")), dict(_get(ev, "tool_input", {}) or {})
            calls.append((cid, name, inp))
            blocks.append({"type": "tool_use", "id": cid, "name": name, "input": inp})
        elif kind == "message_end":
            reason = _get(ev, "stop_reason") or ""
            if reason not in TEXT_STOPS and not (reason == "tool_use" and calls):
                return emitted, blocks, calls, "", "IncompleteModelStream"
            ended = True
            value = _get(ev, "usage", {}) or {}
            usage["input_tokens"] += int(value.get("input_tokens", 0) or 0)
            usage["output_tokens"] += int(value.get("output_tokens", 0) or 0)
    if not ended:
        return emitted, blocks, calls, "", "IncompleteModelStream"
    full = "".join(text)
    if full:
        blocks.insert(0, {"type": "text", "text": full})
    return emitted, blocks, calls, full, None


async def run_turn(system: str, messages: list[dict[str, Any]], tools: Sequence[Tool], stream_fn: StreamFn,
                   steering: SteeringQueue | None = None, *, cancel_event: asyncio.Event | None = None,
                   max_rounds: int = 8, max_tool_batch: int = 16, on_live: Callable[[TurnEvent], None] | None = None) -> AsyncIterator[TurnEvent]:
    """Run model -> parallel tool calls -> repeat until stop or abort."""
    turn_id, tool_map = f"trn_{uuid.uuid4().hex[:12]}", {t.name: t for t in tools}
    schemas, convo = [t.schema() for t in tools], [dict(m) for m in messages]
    usage = {"input_tokens": 0, "output_tokens": 0}
    for _ in range(max_rounds):
        if cancel_event and cancel_event.is_set():
            yield TurnEvent(kind="error", error="aborted")
            return
        emitted, blocks, calls, full, error = await _round(
            system, convo, schemas, stream_fn, cancel_event, usage, on_live, max_tool_batch=max_tool_batch,
        )
        for item in emitted:
            yield item
        if cancel_event and cancel_event.is_set():
            yield TurnEvent(kind="error", error="aborted")
            return
        if error:
            yield TurnEvent(kind="error", error=error)
            return
        if not calls:
            yield TurnEvent(kind="turn_end", text=full, usage=usage)
            return
        convo.append({"role": "assistant", "content": blocks})
        for cid, name, inp in calls:
            yield TurnEvent(kind="tool_start", tool_call_id=cid, tool_name=name, tool_input=inp)
        if cancel_event and cancel_event.is_set():
            yield TurnEvent(kind="error", error="aborted")
            return
        results = await asyncio.gather(*(_exec(tool_map.get(name), ToolCtx(turn_id, cid), inp)
                                         for cid, name, inp in calls))
        convo.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": cid, "content": res.content, "is_error": res.is_error}
            for (cid, name, _), res in zip(calls, results)
        ]})
        for (cid, name, _), res in zip(calls, results):
            yield TurnEvent(kind="tool_end", tool_call_id=cid, tool_name=name, result=res)
        if steering:
            convo.extend(steering.drain())
    yield TurnEvent(kind="error", error="max_rounds_exceeded")

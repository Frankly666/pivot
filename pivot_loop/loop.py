"""pivot_loop: pure stateless turn loop independent of ledger/plugins."""

from __future__ import annotations

import asyncio
import inspect
import uuid
from collections.abc import AsyncIterator, Callable, Sequence
from typing import Any

from pivot_loop.types import SteeringQueue, StreamFn, Tool, ToolCtx, ToolResult, TurnEvent

# Scripted streams may omit stop_reason, but never the explicit end marker.
TEXT_STOPS = ("", "end_turn", "stop", "stop_sequence")


def _ev_get(ev: Any, key: str, default: Any = None) -> Any:
    return ev.get(key, default) if isinstance(ev, dict) else getattr(ev, key, default)


async def _exec_tool(tool: Tool | None, ctx: ToolCtx, raw_input: dict[str, Any]) -> ToolResult:
    if tool is None:
        return ToolResult(content=f"unknown tool: {ctx.call_id}", is_error=True)
    try:
        parsed = tool.input_model.model_validate(raw_input)
        res = await asyncio.to_thread(tool.handler, ctx, parsed)
        if inspect.isawaitable(res):
            res = await res
        return res if isinstance(res, ToolResult) else ToolResult(content=str(res))
    except Exception as exc:
        return ToolResult(content=f"{type(exc).__name__}: {exc}", is_error=True)


def _emit_live(on_live: Callable[[TurnEvent], None] | None, event: TurnEvent) -> TurnEvent:
    if on_live is not None:
        on_live(event)
    return event


async def _run_one_round(
    system: str,
    convo: list[dict[str, Any]],
    tool_schemas: list[dict[str, Any]],
    stream_fn: StreamFn,
    cancel_event: asyncio.Event | None,
    total_usage: dict[str, int],
    on_live: Callable[[TurnEvent], None] | None = None,
) -> tuple[list[TurnEvent], list[dict[str, Any]], list[tuple[str, str, dict[str, Any]]], str, str | None]:
    emitted: list[TurnEvent] = []
    blocks: list[dict[str, Any]] = []
    calls: list[tuple[str, str, dict[str, Any]]] = []
    text_buf: list[str] = []
    ended = False
    async for ev in stream_fn(system, convo, tool_schemas):
        if cancel_event is not None and cancel_event.is_set():
            return emitted, blocks, calls, "", "aborted"
        kind = _ev_get(ev, "kind", "")
        if kind == "error":
            return emitted, blocks, calls, "", str(_ev_get(ev, "error", "stream_error"))
        if ended:
            # Do not accept another response, tool call or usage record after the boundary.
            return emitted, blocks, calls, "", "IncompleteModelStream"
        if kind == "text_delta":
            txt = str(_ev_get(ev, "text", ""))
            if txt:
                text_buf.append(txt)
                emitted.append(_emit_live(on_live, TurnEvent(kind="text_delta", text=txt)))
        elif kind in {"thinking_delta", "thinking_duration"}:
            emitted.append(_emit_live(on_live, TurnEvent(kind=kind, text=_ev_get(ev, "text", ""),
                                                         thinking_duration_ms=_ev_get(ev, "thinking_duration_ms"))))
        elif kind == "tool_use":
            if len(calls) >= 4:
                return emitted, blocks, calls, "", "tool_batch_limit"
            cid = str(_ev_get(ev, "tool_call_id", "") or f"tc_{uuid.uuid4().hex[:8]}")
            cname = str(_ev_get(ev, "tool_name", ""))
            cinput = dict(_ev_get(ev, "tool_input", {}) or {})
            calls.append((cid, cname, cinput))
            blocks.append({"type": "tool_use", "id": cid, "name": cname, "input": cinput})
        elif kind == "message_end":
            reason = _ev_get(ev, "stop_reason") or ""
            if reason not in TEXT_STOPS and not (reason == "tool_use" and calls):
                return emitted, blocks, calls, "", "IncompleteModelStream"
            ended = True
            u = _ev_get(ev, "usage", {}) or {}
            total_usage["input_tokens"] += int(u.get("input_tokens", 0) or 0)
            total_usage["output_tokens"] += int(u.get("output_tokens", 0) or 0)
    # A transport can close cleanly after any delta, even a perfectly valid JSON
    # object. Only commit a round once the provider explicitly finished it.
    if not ended:
        return emitted, blocks, calls, "", "IncompleteModelStream"
    full_text = "".join(text_buf)
    if full_text:
        blocks.insert(0, {"type": "text", "text": full_text})
    return emitted, blocks, calls, full_text, None


async def run_turn(
    system: str,
    messages: list[dict[str, Any]],
    tools: Sequence[Tool],
    stream_fn: StreamFn,
    steering: SteeringQueue | None = None,
    *,
    cancel_event: asyncio.Event | None = None,
    max_rounds: int = 8,
    on_live: Callable[[TurnEvent], None] | None = None,
) -> AsyncIterator[TurnEvent]:
    """Run model -> parallel tool calls -> repeat until stop or abort."""
    turn_id = f"trn_{uuid.uuid4().hex[:12]}"
    tool_map = {t.name: t for t in tools}
    tool_schemas = [t.schema() for t in tools]
    convo = [dict(m) for m in messages]
    usage: dict[str, int] = {"input_tokens": 0, "output_tokens": 0}

    for _ in range(max_rounds):
        if cancel_event is not None and cancel_event.is_set():
            yield TurnEvent(kind="error", error="aborted")
            return
        emitted, blocks, calls, full_text, err = await _run_one_round(
            system, convo, tool_schemas, stream_fn, cancel_event, usage, on_live
        )
        for ev in emitted:
            yield ev
        if cancel_event is not None and cancel_event.is_set():
            yield TurnEvent(kind="error", error="aborted")
            return
        if err is not None:
            yield TurnEvent(kind="error", error=err)
            return
        if not calls:
            yield TurnEvent(kind="turn_end", text=full_text, usage=usage)
            return
        convo.append({"role": "assistant", "content": blocks})
        for cid, cname, cinput in calls:
            yield TurnEvent(kind="tool_start", tool_call_id=cid, tool_name=cname, tool_input=cinput)
        if cancel_event is not None and cancel_event.is_set():
            yield TurnEvent(kind="error", error="aborted")
            return
        results = await asyncio.gather(
            *[_exec_tool(tool_map.get(cname), ToolCtx(turn_id=turn_id, call_id=cid), cinput) for cid, cname, cinput in calls]
        )
        tool_msgs: list[dict[str, Any]] = []
        for (cid, cname, _), res in zip(calls, results):
            yield TurnEvent(kind="tool_end", tool_call_id=cid, tool_name=cname, result=res)
            tool_msgs.append({"type": "tool_result", "tool_use_id": cid, "content": res.content, "is_error": res.is_error})
        convo.append({"role": "user", "content": tool_msgs})
        if steering is not None:
            convo.extend(steering.drain())

    yield TurnEvent(kind="error", error="max_rounds_exceeded")

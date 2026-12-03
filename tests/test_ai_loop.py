"""Tests for pivot_ai and pivot_loop pure layers."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

from pydantic import BaseModel

from pivot_ai import StreamEvent
from pivot_loop import SteeringQueue, Tool, ToolCtx, ToolResult, run_turn


class _EchoIn(BaseModel):
    value: str


def test_single_tool_call_and_turn_end():
    calls = 0

    async def fake_stream(system: str, messages: list[dict[str, Any]], schemas: list[dict[str, Any]]) -> AsyncIterator[StreamEvent]:
        nonlocal calls
        calls += 1
        if calls == 1:
            yield StreamEvent(kind="tool_use", tool_call_id="tc1", tool_name="echo", tool_input={"value": "hi"})
            yield StreamEvent(kind="message_end", usage={"input_tokens": 10, "output_tokens": 5})
        else:
            yield StreamEvent(kind="text_delta", text="done: ")
            yield StreamEvent(kind="text_delta", text="hi")
            yield StreamEvent(kind="message_end", usage={"input_tokens": 20, "output_tokens": 4})

    tool = Tool(
        name="echo",
        description="echo value",
        input_model=_EchoIn,
        handler=lambda ctx, inp: ToolResult(content=f"echo={inp.value}", details={"raw": inp.value}),
    )

    async def collect():
        return [ev async for ev in run_turn("sys", [{"role": "user", "content": "go"}], [tool], fake_stream)]

    events = asyncio.run(collect())
    kinds = [e.kind for e in events]
    assert kinds == ["tool_start", "tool_end", "text_delta", "text_delta", "turn_end"]
    assert events[1].result and events[1].result.details == {"raw": "hi"}
    assert events[-1].text == "done: hi"
    assert events[-1].usage == {"input_tokens": 30, "output_tokens": 9}


def test_parallel_tools_and_steering():
    round_no = 0
    seen_msgs: list[list[dict[str, Any]]] = []
    steering = SteeringQueue()

    async def fake_stream(system: str, messages: list[dict[str, Any]], schemas: list[dict[str, Any]]) -> AsyncIterator[StreamEvent]:
        nonlocal round_no
        round_no += 1
        seen_msgs.append(list(messages))
        if round_no == 1:
            steering.push("extra instruction")
            yield StreamEvent(kind="tool_use", tool_call_id="t1", tool_name="echo", tool_input={"value": "a"})
            yield StreamEvent(kind="tool_use", tool_call_id="t2", tool_name="echo", tool_input={"value": "b"})
            yield StreamEvent(kind="message_end")
        else:
            yield StreamEvent(kind="text_delta", text="ok")
            yield StreamEvent(kind="message_end")

    async def async_echo(ctx: ToolCtx, inp: _EchoIn) -> ToolResult:
        await asyncio.sleep(0.01)
        return ToolResult(content=inp.value.upper())

    tool = Tool(name="echo", description="echo", input_model=_EchoIn, handler=async_echo)
    events = asyncio.run(
        asyncio.wait_for(
            (lambda: _gather(run_turn("sys", [{"role": "user", "content": "run"}], [tool], fake_stream, steering)))(),
            timeout=2.0,
        )
    )
    assert [e.kind for e in events].count("tool_end") == 2
    assert any(m.get("content") == "extra instruction" for m in seen_msgs[1])


async def _gather(ait):
    return [x async for x in ait]


def test_stream_error_and_abort():
    async def err_stream(system: str, messages: list[dict[str, Any]], schemas: list[dict[str, Any]]) -> AsyncIterator[StreamEvent]:
        yield StreamEvent(kind="error", error="upstream_down")

    events = asyncio.run(_gather(run_turn("sys", [], [], err_stream)))
    assert len(events) == 1 and events[0].kind == "error" and events[0].error == "upstream_down"

    ev_abort = asyncio.Event()
    ev_abort.set()

    async def never_stream(system: str, messages: list[dict[str, Any]], schemas: list[dict[str, Any]]) -> AsyncIterator[StreamEvent]:
        yield StreamEvent(kind="text_delta", text="should not run")

    events2 = asyncio.run(_gather(run_turn("sys", [], [], never_stream, cancel_event=ev_abort)))
    assert len(events2) == 1 and events2[0].error == "aborted"

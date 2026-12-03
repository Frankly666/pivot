"""T4 touchstone: pivot_loop works completely isolated without pivot_ledger or pivot_app."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any


class _FakeModel:
    def __init__(self, value: str) -> None:
        self.value = value

    @classmethod
    def model_json_schema(cls) -> dict[str, Any]:
        return {"type": "object", "properties": {"value": {"type": "string"}}, "required": ["value"]}

    @classmethod
    def model_validate(cls, data: Any) -> "_FakeModel":
        return cls(str(data["value"]))


def run_isolated_smoke() -> None:
    from pivot_loop import Tool, ToolResult, run_turn

    calls = 0

    async def fake_stream(system: str, messages: list[dict[str, Any]], schemas: list[dict[str, Any]]) -> AsyncIterator[dict[str, Any]]:
        nonlocal calls
        calls += 1
        if calls == 1:
            yield {"kind": "tool_use", "tool_call_id": "iso1", "tool_name": "ping", "tool_input": {"value": "ok"}}
            yield {"kind": "message_end"}
        else:
            yield {"kind": "text_delta", "text": "isolated-ok"}
            yield {"kind": "message_end"}

    tool = Tool(
        name="ping",
        description="ping",
        input_model=_FakeModel,
        handler=lambda ctx, inp: ToolResult(content=f"pong:{inp.value}"),
    )

    async def _collect():
        return [e async for e in run_turn("sys", [{"role": "user", "content": "ping"}], [tool], fake_stream)]

    events = asyncio.run(_collect())
    assert events[-1].kind == "turn_end" and events[-1].text == "isolated-ok"


def test_t4_layer_isolation():
    run_isolated_smoke()

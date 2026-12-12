"""pivot_loop: zero-dependency tool loop types and protocols."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol


@dataclass(frozen=True)
class ToolCtx:
    turn_id: str
    call_id: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ToolResult:
    content: str
    details: dict[str, Any] | None = None
    is_error: bool = False


class InputModelLike(Protocol):
    @classmethod
    def model_json_schema(cls) -> dict[str, Any]: ...

    @classmethod
    def model_validate(cls, data: Any) -> Any: ...


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    input_model: type[Any]
    handler: Callable[[ToolCtx, Any], Any]
    read_only: bool = True

    def schema(self) -> dict[str, Any]:
        raw = self.input_model.model_json_schema()
        return {"name": self.name, "description": self.description, "input_schema": raw}


@dataclass(frozen=True)
class TurnEvent:
    kind: Literal["thinking_delta", "thinking_duration", "text_delta", "tool_start", "tool_end", "turn_end", "error"]
    text: str = ""
    thinking_duration_ms: int | None = None
    tool_call_id: str = ""
    tool_name: str = ""
    tool_input: dict[str, Any] = field(default_factory=dict)
    result: ToolResult | None = None
    usage: dict[str, Any] = field(default_factory=dict)
    error: str = ""


class SteeringQueue:
    """In-flight message queue checked between tool batches."""

    def __init__(self) -> None:
        self._items: list[dict[str, Any]] = []

    def push(self, content: str) -> None:
        self._items.append({"role": "user", "content": content})

    def drain(self) -> list[dict[str, Any]]:
        out = list(self._items)
        self._items.clear()
        return out


StreamFn = Callable[[str, list[dict[str, Any]], list[dict[str, Any]]], AsyncIterator[Any]]

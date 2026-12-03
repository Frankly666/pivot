"""pivot_ai: StreamFn protocol and Anthropic Messages streaming client."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from typing import Any, Literal


@dataclass(frozen=True)
class StreamEvent:
    kind: Literal["text_delta", "tool_use", "message_end", "error"]
    text: str = ""
    tool_call_id: str = ""
    tool_name: str = ""
    tool_input: dict[str, Any] = field(default_factory=dict)
    stop_reason: str = ""
    usage: dict[str, Any] = field(default_factory=dict)
    error: str = ""


StreamFn = Callable[
    [str, list[dict[str, Any]], list[dict[str, Any]]],
    AsyncIterator[StreamEvent],
]

__all__ = ["StreamEvent", "StreamFn"]

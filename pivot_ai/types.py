"""pivot_ai: StreamFn protocol and Anthropic Messages streaming client."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from typing import Any, Literal


@dataclass(frozen=True)
class StreamEvent:
    """One frame of the model stream. `thinking_delta` is the provider's own thinking
    text; `thinking_duration_ms` is only ever copied from a provider frame that carries it.
    Neither is ever derived from body text or from a wall clock."""
    kind: Literal["text_delta", "thinking_delta", "thinking_duration", "tool_use", "message_end", "error"]
    text: str = ""
    tool_call_id: str = ""
    tool_name: str = ""
    tool_input: dict[str, Any] = field(default_factory=dict)
    stop_reason: str = ""
    usage: dict[str, Any] = field(default_factory=dict)
    error: str = ""
    thinking_duration_ms: int | None = None


StreamFn = Callable[
    [str, list[dict[str, Any]], list[dict[str, Any]]],
    AsyncIterator[StreamEvent],
]

__all__ = ["StreamEvent", "StreamFn"]

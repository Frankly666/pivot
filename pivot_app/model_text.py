"""Completion boundary for single-round model calls with no tools."""
from collections.abc import Callable
from typing import Any

from pivot_ai import StreamFn
from pivot_loop.loop import TEXT_STOPS

TIMEOUT_ERRORS = {"TimeoutError", "APITimeoutError", "ReadTimeout", "ConnectTimeout", "WriteTimeout", "PoolTimeout"}
MODEL_ERRORS = {
    "APIStatusError", "APIConnectionError", "AuthenticationError", "PermissionDeniedError",
    "NotFoundError", "RateLimitError", "BadRequestError", "InternalServerError",
    "InvalidModelOutput", "UpstreamDisconnected", "JSONDecodeError",
}


class TextStreamError(ValueError):
    """A model failure category, never the upstream body."""

    def __init__(self, reason: str):
        category = reason.partition(":")[0].strip()
        if category not in MODEL_ERRORS | TIMEOUT_ERRORS | {"IncompleteModelStream", "max_tokens"}:
            category = "ModelError"
        super().__init__(category)


async def complete_text(
    stream: StreamFn, system: str, messages: list[dict[str, Any]],
    *, preview: Callable[[list[str]], None] | None = None,
    on_thinking: Callable[[], None] | None = None,
) -> tuple[str, dict[str, Any]]:
    """Preview deltas immediately, but wait for a single normal end *and* clean EOF."""
    parts, end = [], None
    try:
        async for frame in stream(system, messages, []):
            if frame.kind == "error" or getattr(frame, "error", ""):
                raise TextStreamError(frame.error)
            if end is not None:
                raise TextStreamError("IncompleteModelStream")
            if frame.kind == "text_delta" and isinstance(frame.text, str):
                parts.append(frame.text)
                if preview:
                    preview(parts)
            elif frame.kind == "message_end":
                reason = getattr(frame, "stop_reason", "")
                if reason not in TEXT_STOPS:
                    raise TextStreamError("max_tokens" if reason == "max_tokens" else "IncompleteModelStream")
                end = frame
            elif frame.kind == "thinking_delta":
                if on_thinking and isinstance(frame.text, str) and frame.text:
                    on_thinking()
            elif frame.kind != "thinking_duration":
                raise TextStreamError("IncompleteModelStream")
    except TextStreamError:
        raise
    except Exception as exc:
        raise TextStreamError(type(exc).__name__) from None
    text = "".join(parts)
    usage = getattr(end, "usage", {})
    if end is None or not text.strip() or not isinstance(usage, dict):
        raise TextStreamError("IncompleteModelStream")
    return text, usage

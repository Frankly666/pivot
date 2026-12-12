"""Anthropic Messages streaming client targeting local Magpie or configured gateway."""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from typing import Any

import anthropic

from pivot_ai.types import StreamEvent, StreamFn


def safe_error_name(exc: BaseException) -> str:
    """Only the exception type name: upstream bodies/headers/credentials never leak."""
    return type(exc).__name__


def _tool_error(info: dict[str, Any]) -> StreamEvent:
    return StreamEvent(kind="error", error="JSONDecodeError", tool_call_id=info.get("id", ""), tool_name=info.get("name", ""))


def translate_event(ev: Any, active_tool: dict[int, dict[str, Any]], json_buf: dict[int, list[str]]) -> StreamEvent | None:
    etype = getattr(ev, "type", "")
    idx = getattr(ev, "index", 0)
    if etype == "content_block_start":
        cb = getattr(ev, "content_block", None)
        if cb is not None and getattr(cb, "type", "") == "tool_use":
            active_tool[idx] = {
                "id": getattr(cb, "id", "") or f"toolu_{uuid.uuid4().hex[:10]}",
                "name": getattr(cb, "name", ""),
                "input": dict(getattr(cb, "input", {}) or {}),
            }
            json_buf[idx] = []
        return None
    if etype == "content_block_delta":
        delta = getattr(ev, "delta", None)
        dtype = getattr(delta, "type", "")
        if dtype == "text_delta":
            txt = getattr(delta, "text", "")
            return StreamEvent(kind="text_delta", text=txt) if txt else None
        if dtype == "thinking_delta":
            txt = getattr(delta, "thinking", "")
            return StreamEvent(kind="thinking_delta", text=txt) if txt else None
        if dtype == "input_json_delta" and idx in json_buf:
            json_buf[idx].append(str(getattr(delta, "partial_json", "") or ""))
        return None
    if etype == "content_block_stop" and idx in active_tool:
        info = active_tool.pop(idx)
        raw = "".join(json_buf.pop(idx, [])).strip()
        if not raw:
            return StreamEvent(kind="tool_use", tool_call_id=info["id"], tool_name=info["name"], tool_input=info["input"])
        try:
            parsed = json.loads(raw)
        except (json.JSONDecodeError, TypeError, ValueError):
            return _tool_error(info)
        if not isinstance(parsed, dict):
            return _tool_error(info)
        return StreamEvent(kind="tool_use", tool_call_id=info["id"], tool_name=info["name"], tool_input=parsed)
    return None


_translate_event = translate_event  # backwards-compatible alias

_ANONYMOUS_API_KEY = "anonymous"


def _thinking_duration_frame(ev: Any) -> StreamEvent | None:
    """A provider-reported thinking span, only when the stream frame carries one."""
    dur = getattr(ev, "thinking_duration_ms", None)
    if isinstance(dur, (int, float)) and not isinstance(dur, bool) and dur >= 0:
        return StreamEvent(kind="thinking_duration", thinking_duration_ms=int(dur))
    return None


def make_anthropic_stream_fn(
    *,
    base_url: str = "http://127.0.0.1:3425",
    api_key: str = "pivot-local-token",
    model: str = "cursor/grok-4.7@500k",
    max_tokens: int = 4096,
    timeout: float = 90.0,
) -> StreamFn:
    """Return a StreamFn backed by AsyncAnthropic streaming messages API.

    An empty api_key means the configured gateway accepts anonymous calls; the SDK
    needs an explicit non-secret constructor marker (and an Omit on the auth header)
    so it neither fails before sending nor picks up an ambient credential.
    """
    client = anthropic.AsyncAnthropic(
        base_url=base_url.rstrip("/"), api_key=api_key or _ANONYMOUS_API_KEY, timeout=timeout
    )
    if not api_key:
        client._custom_headers.update({"Authorization": anthropic.Omit()})

    async def _stream(
        system: str,
        messages: list[dict[str, Any]],
        tool_schemas: list[dict[str, Any]],
    ) -> AsyncIterator[StreamEvent]:
        kwargs: dict[str, Any] = {
            "model": model,
            "max_tokens": max(2048, max_tokens),
            "system": system,
            "messages": messages,
        }
        if tool_schemas:
            kwargs["tools"] = tool_schemas
        try:  # Safe category only: upstream bodies may include sensitive request details.
            async with client.messages.stream(**kwargs) as stream:
                active_tool: dict[int, dict[str, Any]] = {}
                json_buf: dict[int, list[str]] = {}
                async for ev in stream:
                    for out in (translate_event(ev, active_tool, json_buf), _thinking_duration_frame(ev)):
                        if out is not None:
                            yield out
                final = await stream.get_final_message()
                usage_obj = getattr(final, "usage", None)
                yield StreamEvent(
                    kind="message_end",
                    stop_reason=str(getattr(final, "stop_reason", "") or "end_turn"),
                    usage={
                        "input_tokens": getattr(usage_obj, "input_tokens", 0) or 0,
                        "output_tokens": getattr(usage_obj, "output_tokens", 0) or 0,
                    },
                )
        except Exception as exc:
            # Safe category only: upstream bodies may include sensitive request details.
            yield StreamEvent(kind="error", error=safe_error_name(exc))

    return _stream


__all__ = ["make_anthropic_stream_fn", "safe_error_name", "translate_event"]

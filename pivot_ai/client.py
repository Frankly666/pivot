"""Anthropic Messages streaming client targeting local Magpie or configured gateway."""

from __future__ import annotations

import json
import os
import re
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
    model: str = "workbuddy/hy4std",
    max_tokens: int = 4096,
    timeout: float = 90.0,
    pinned: bool = False,
) -> StreamFn:
    """Return a StreamFn backed by AsyncAnthropic streaming messages API.

    An empty api_key means the configured gateway accepts anonymous calls; the SDK
    needs an explicit non-secret constructor marker (and an Omit on the auth header)
    so it neither fails before sending nor picks up an ambient credential.
    """
    if pinned:
        if (not api_key or not re.fullmatch(r"http://127\.0\.0\.1:[1-9][0-9]{0,4}", base_url)
                or int(base_url.rsplit(":", 1)[1]) > 65535 or os.getenv("ANTHROPIC_CUSTOM_HEADERS")):
            raise ValueError("invalid pinned gateway")
    client = None if pinned else anthropic.AsyncAnthropic(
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
        connection = client
        transport = None
        try:  # Safe category only: upstream bodies may include sensitive request details.
            if pinned:
                transport = anthropic.DefaultAsyncHttpxClient(trust_env=False, follow_redirects=False, timeout=timeout)
                connection = anthropic.AsyncAnthropic(
                    base_url=base_url, api_key=api_key, timeout=timeout, max_retries=0, http_client=transport,
                )
            async with connection.messages.stream(**kwargs) as stream:
                active_tool: dict[int, dict[str, Any]] = {}
                json_buf: dict[int, list[str]] = {}
                stopped, started = False, False
                open_blocks: set[int] = set()
                async for ev in stream:
                    kind = getattr(ev, "type", "")
                    if pinned:
                        if kind == "message_start":
                            if started or getattr(getattr(ev, "message", None), "model", None) != model:
                                yield StreamEvent(kind="error", error="UnexpectedModelRoute")
                                return
                            started = True
                        elif not started:
                            yield StreamEvent(kind="error", error="UnexpectedModelRoute")
                            return
                    if kind == "content_block_start":
                        open_blocks.add(ev.index)
                    elif kind == "content_block_stop":
                        open_blocks.discard(ev.index)
                    elif kind == "message_stop":
                        stopped = True
                    for out in (translate_event(ev, active_tool, json_buf), _thinking_duration_frame(ev)):
                        if out is not None:
                            yield out
                # The SDK exposes the partial snapshot even at a clean socket EOF,
                # including a stop_reason received in an earlier message_delta.
                if not stopped or open_blocks:
                    yield StreamEvent(kind="error", error="IncompleteModelStream")
                    return
                final = await stream.get_final_message()
                usage_obj = getattr(final, "usage", None)
                yield StreamEvent(
                    kind="message_end",
                    stop_reason=str(getattr(final, "stop_reason", "") or ""),
                    usage={
                        "input_tokens": getattr(usage_obj, "input_tokens", 0) or 0,
                        "output_tokens": getattr(usage_obj, "output_tokens", 0) or 0,
                    },
                )
        except Exception as exc:
            # Safe category only: upstream bodies may include sensitive request details.
            yield StreamEvent(kind="error", error=safe_error_name(exc))
        finally:
            if transport is not None:
                await transport.aclose()

    return _stream


__all__ = ["make_anthropic_stream_fn", "safe_error_name", "translate_event"]

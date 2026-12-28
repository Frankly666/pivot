import json, os, re, uuid
from collections.abc import AsyncIterator
from typing import Any
import anthropic
from pivot_ai.types import StreamEvent, StreamFn
def safe_error_name(exc: BaseException) -> str:
    return type(exc).__name__
def _tool_error(info: dict[str, Any]) -> StreamEvent:
    return StreamEvent(kind="error", error="JSONDecodeError", tool_call_id=info.get("id", ""),
                       tool_name=info.get("name", ""))
def translate_event(ev: Any, active: dict[int, dict[str, Any]], buffers: dict[int, list[str]]) -> StreamEvent | None:
    kind, index = getattr(ev, "type", ""), getattr(ev, "index", 0)
    if kind == "content_block_start" and getattr((block := getattr(ev, "content_block", None)), "type", "") == "tool_use":
            active[index] = {"id": getattr(block, "id", "") or f"toolu_{uuid.uuid4().hex[:10]}",
                             "name": getattr(block, "name", ""), "input": dict(getattr(block, "input", {}) or {})}
            buffers[index] = []
    if kind == "content_block_start": return None
    if kind == "content_block_delta":
        delta = getattr(ev, "delta", None)
        dtype = getattr(delta, "type", "")
        text = getattr(delta, {"text_delta": "text", "thinking_delta": "thinking"}.get(dtype, ""), "")
        if dtype == "input_json_delta" and index in buffers:
            buffers[index].append(str(getattr(delta, "partial_json", "") or ""))
        if text:
            return StreamEvent(kind=dtype, text=text)
        return None
    if kind != "content_block_stop" or index not in active:
        return None
    info = active.pop(index)
    raw = "".join(buffers.pop(index, [])).strip()
    if not raw:
        return StreamEvent(kind="tool_use", tool_call_id=info["id"], tool_name=info["name"], tool_input=info["input"])
    try:
        value = json.loads(raw)
    except (json.JSONDecodeError, TypeError, ValueError):
        return _tool_error(info)
    if isinstance(value, dict):
        return StreamEvent(kind="tool_use", tool_call_id=info["id"], tool_name=info["name"], tool_input=value)
    return _tool_error(info)
_translate_event = translate_event
def _thinking_duration(ev: Any) -> StreamEvent | None:
    value = getattr(ev, "thinking_duration_ms", None)
    if isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0:
        return StreamEvent(kind="thinking_duration", thinking_duration_ms=int(value))
    return None
async def _consume_stream(stream: Any, *, model: str, pinned: bool) -> AsyncIterator[StreamEvent]:
    active: dict[int, dict[str, Any]] = {}
    buffers: dict[int, list[str]] = {}
    started = stopped = False
    open_blocks: set[int] = set()
    async for ev in stream:
        kind = getattr(ev, "type", "")
        if pinned and (not started or kind == "message_start"):
            valid = kind == "message_start" and not started and getattr(getattr(ev, "message", None), "model", None) == model
            if not valid:
                yield StreamEvent(kind="error", error="UnexpectedModelRoute")
                return
            started = True
        if kind == "content_block_start":
            open_blocks.add(ev.index)
        elif kind == "content_block_stop":
            open_blocks.discard(ev.index)
        elif kind == "message_stop":
            stopped = True
        for result in (translate_event(ev, active, buffers), _thinking_duration(ev)):
            if result is not None: yield result
    if not stopped or open_blocks:
        yield StreamEvent(kind="error", error="IncompleteModelStream")
        return
    final = await stream.get_final_message()
    usage = getattr(final, "usage", None)
    yield StreamEvent(kind="message_end", stop_reason=str(getattr(final, "stop_reason", "") or ""),
                      usage={"input_tokens": getattr(usage, "input_tokens", 0) or 0,
                             "output_tokens": getattr(usage, "output_tokens", 0) or 0})
def make_anthropic_stream_fn(*, base_url: str = "http://127.0.0.1:3425", api_key: str = "pivot-local-token",
                             model: str = "workbuddy/hy4std", max_tokens: int = 4096,
                             timeout: float = 90.0, pinned: bool = False) -> StreamFn:
    port = base_url.rsplit(":", 1)[1]
    invalid = not api_key or not re.fullmatch(r"http://127\.0\.0\.1:[1-9]\d{0,4}", base_url) or int(port) > 65535 or os.getenv("ANTHROPIC_CUSTOM_HEADERS")
    if pinned and invalid: raise ValueError("invalid pinned gateway")
    client = None if pinned else anthropic.AsyncAnthropic(base_url=base_url.rstrip("/"), api_key=api_key or "anonymous", timeout=timeout)
    if not pinned and not api_key: client._custom_headers.update({"Authorization": anthropic.Omit()})
    async def _stream(system: str, messages: list[dict[str, Any]], schemas: list[dict[str, Any]]) -> AsyncIterator[StreamEvent]:
        kwargs: dict[str, Any] = {"model": model, "max_tokens": max(2048, max_tokens), "system": system, "messages": messages}
        if schemas: kwargs["tools"] = schemas
        transport = None
        try:
            connection = client
            if pinned:
                transport = anthropic.DefaultAsyncHttpxClient(trust_env=False, follow_redirects=False, timeout=timeout)
                connection = anthropic.AsyncAnthropic(base_url=base_url, api_key=api_key, timeout=timeout, max_retries=0, http_client=transport)
            async with connection.messages.stream(**kwargs) as stream:
                async for frame in _consume_stream(stream, model=model, pinned=pinned):
                    yield frame
        except Exception as exc:
            yield StreamEvent(kind="error", error=safe_error_name(exc))
        finally:
            if transport is not None: await transport.aclose()
    return _stream
__all__ = ["make_anthropic_stream_fn", "safe_error_name", "translate_event"]

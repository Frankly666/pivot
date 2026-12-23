"""Cloud model verification stream probe and Anthropic SSE validation."""

from __future__ import annotations

import json
import secrets

import httpx

from pivot_app.local_worker import target_gateway

PROBE_REASON_CODES = frozenset({
    "timeout", "gateway_unavailable", "upstream_rejected", "not_event_stream", "too_large",
    "invalid_stream", "model_mismatch", "unsupported_content", "incomplete_answer", "answer_mismatch",
})
_PROBE_HTTP_TIMEOUT = 30
_PROBE_TOTAL_TIMEOUT = 36
_PROBE_MAX_BYTES = 32768


class ProbeError(ValueError):
    def __init__(self, code: str):
        if code not in PROBE_REASON_CODES:
            code = "invalid_stream"
        super().__init__(code)
        self.code = code


def _reject_json_constant(_value: str):
    raise ValueError("invalid JSON constant")


def _object(raw: str) -> dict:
    def unique(items):
        result = dict(items)
        if len(items) != len(result):
            raise ValueError("duplicate field")
        return result

    result = json.loads(raw, object_pairs_hook=unique, parse_constant=_reject_json_constant)
    if not isinstance(result, dict):
        raise ValueError("expected object")
    return result


def _frame_event(lines: list[str]) -> tuple[str, str] | None:
    event: str | None = None
    data: list[str] = []
    for line in lines:
        if not line or line.startswith(":"):
            continue
        field, sep, value = line.partition(":")
        if not sep:
            value = ""
        elif value.startswith(" "):
            value = value[1:]
        if field == "event":
            event = value
        elif field == "data":
            data.append(value)
    if event is None and not data:
        return None
    if not event or not data:
        raise ProbeError("invalid_stream")
    return event, "\n".join(data)


def _stream_error_code(payload: dict) -> str:
    error = payload.get("error")
    if not isinstance(error, dict) or not isinstance(error.get("type"), str):
        return "invalid_stream"
    if error["type"] in ("overloaded_error", "api_error"):
        return "gateway_unavailable"
    return "upstream_rejected"


def _check_answer(text: str, challenge: dict) -> None:
    value = text.strip()
    if value.startswith("```"):
        lines = value.splitlines()
        opener = lines[0].strip().lower()
        if (len(lines) < 3 or not opener.startswith("```")
                or opener[3:].strip() not in ("", "json") or lines[-1].strip() != "```"):
            raise ProbeError("answer_mismatch")
        value = "\n".join(lines[1:-1]).strip()
    try:
        answer = _object(value)
    except (ValueError, RecursionError):
        raise ProbeError("answer_mismatch") from None
    if answer != challenge:
        raise ProbeError("answer_mismatch")


class _StreamChecker:
    def __init__(self, model: str) -> None:
        self.model = model
        self.phase = "start"
        self.blocks = 0
        self.active: tuple[int, str] | None = None
        self.text_seen = False
        self.text_complete = False
        self.chunks: list[str] = []

    def _on_message_start(self, payload: dict) -> None:
        message = payload.get("message")
        if self.phase != "start" or not isinstance(message, dict):
            raise ProbeError("invalid_stream")
        if message.get("model") != self.model:
            raise ProbeError("model_mismatch")
        if message.get("role") != "assistant" or message.get("type") != "message" or message.get("content") != []:
            raise ProbeError("invalid_stream")
        self.phase = "blocks"

    def _on_block_start(self, payload: dict) -> None:
        index, block = payload.get("index"), payload.get("content_block")
        if self.phase != "blocks" or self.active is not None or type(index) is not int or index != self.blocks or not isinstance(block, dict):
            raise ProbeError("invalid_stream")
        kind = block.get("type")
        if not isinstance(kind, str):
            raise ProbeError("invalid_stream")
        if kind == "text":
            if self.text_seen:
                raise ProbeError("unsupported_content")
            if block.get("text") != "":
                raise ProbeError("invalid_stream")
            self.text_seen = True
        elif kind == "thinking":
            if self.text_seen:
                raise ProbeError("unsupported_content")
            if not isinstance(block.get("thinking"), str) or ("signature" in block and not isinstance(block["signature"], str)):
                raise ProbeError("invalid_stream")
        elif kind == "redacted_thinking":
            if self.text_seen:
                raise ProbeError("unsupported_content")
            if not isinstance(block.get("data"), str):
                raise ProbeError("invalid_stream")
        else:
            raise ProbeError("unsupported_content")
        self.active = (index, kind)
        self.blocks += 1

    def _on_block_delta(self, payload: dict) -> None:
        index, delta = payload.get("index"), payload.get("delta")
        if self.phase != "blocks" or self.active is None or type(index) is not int or index != self.active[0] or not isinstance(delta, dict):
            raise ProbeError("invalid_stream")
        kind = delta.get("type")
        if not isinstance(kind, str):
            raise ProbeError("invalid_stream")
        if self.active[1] == "text":
            if kind != "text_delta":
                raise ProbeError("unsupported_content")
            if not isinstance(delta.get("text"), str):
                raise ProbeError("invalid_stream")
            self.chunks.append(delta["text"])
        elif self.active[1] == "thinking":
            if kind == "thinking_delta":
                if not isinstance(delta.get("thinking"), str):
                    raise ProbeError("invalid_stream")
            elif kind == "signature_delta":
                if not isinstance(delta.get("signature"), str):
                    raise ProbeError("invalid_stream")
            else:
                raise ProbeError("unsupported_content")
        else:
            raise ProbeError("unsupported_content")

    def _on_block_stop(self, payload: dict) -> None:
        index = payload.get("index")
        if self.phase != "blocks" or self.active is None or type(index) is not int or index != self.active[0]:
            raise ProbeError("invalid_stream")
        if self.active[1] == "text":
            self.text_complete = True
        self.active = None

    def _on_message_delta(self, payload: dict) -> None:
        delta = payload.get("delta")
        if self.phase != "blocks" or self.active is not None or not isinstance(delta, dict):
            raise ProbeError("invalid_stream")
        if delta.get("stop_reason") != "end_turn" or not self.text_complete:
            raise ProbeError("incomplete_answer")
        self.phase = "delta"

    def handle_frame(self, frame: list[str]) -> None:
        parsed = _frame_event(frame)
        if parsed is None:
            if self.phase == "stopped" and any(not line.startswith(":") for line in frame):
                raise ProbeError("invalid_stream")
            return
        event, data = parsed
        try:
            payload = _object(data)
        except (ValueError, RecursionError):
            raise ProbeError("invalid_stream") from None
        if payload.get("type") != event or self.phase == "stopped":
            raise ProbeError("invalid_stream")
        if event == "ping":
            return
        if event == "error":
            raise ProbeError(_stream_error_code(payload))
        handlers = {
            "message_start": self._on_message_start,
            "content_block_start": self._on_block_start,
            "content_block_delta": self._on_block_delta,
            "content_block_stop": self._on_block_stop,
            "message_delta": self._on_message_delta,
        }
        if event in handlers:
            handlers[event](payload)
        elif event == "message_stop":
            if self.phase != "delta":
                raise ProbeError("invalid_stream")
            self.phase = "stopped"
        else:
            raise ProbeError("invalid_stream")


def _check_stream(raw: bytes, model: str, challenge: dict) -> None:
    """Require one complete Anthropic Messages stream ending in plain answer text."""
    try:
        stream = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise ProbeError("invalid_stream") from None
    if stream.startswith("\ufeff"):
        stream = stream[1:]
    lines = stream.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    checker = _StreamChecker(model)
    frame: list[str] = []
    for line in lines:
        if line == "":
            if frame:
                checker.handle_frame(frame)
                frame = []
        else:
            frame.append(line)
    if frame and checker.phase == "stopped" and any(not line.startswith(":") for line in frame):
        raise ProbeError("invalid_stream")
    if checker.phase != "stopped":
        raise ProbeError("incomplete_answer")
    _check_answer("".join(checker.chunks), challenge)


async def _probe(settings, model: str) -> None:
    challenge = {"kind": "answer", "text": secrets.token_hex(8)}
    data = {
        "model": model,
        "stream": True,
        "max_tokens": 512,
        "messages": [{"role": "user", "content": "Return only this exact JSON object: " + json.dumps(challenge)}],
    }
    headers = {
        "Authorization": "Bearer " + settings.model_api_key,
        "anthropic-version": "2023-06-01",
        "accept": "text/event-stream",
        "accept-encoding": "identity",
    }
    try:
        url = target_gateway(settings.model_gateway_url) + "/v1/messages"
        async with httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=_PROBE_HTTP_TIMEOUT) as client:
            async with client.stream("POST", url, json=data, headers=headers) as response:
                if response.status_code != 200:
                    if 400 <= response.status_code < 500:
                        raise ProbeError("upstream_rejected")
                    raise ProbeError("gateway_unavailable")
                mime = response.headers.get("content-type", "").partition(";")[0].strip().lower()
                if mime != "text/event-stream":
                    raise ProbeError("not_event_stream")
                body = bytearray()
                async for chunk in response.aiter_raw():
                    if len(body) + len(chunk) > _PROBE_MAX_BYTES:
                        raise ProbeError("too_large")
                    body.extend(chunk)
    except ProbeError:
        raise
    except (httpx.TimeoutException, TimeoutError):
        raise ProbeError("timeout") from None
    except (httpx.HTTPError, httpx.StreamError, httpx.InvalidURL, OSError, ValueError):
        raise ProbeError("gateway_unavailable") from None
    _check_stream(bytes(body), model, challenge)

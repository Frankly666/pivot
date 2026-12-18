"""Authenticated cloud setup. No management proxy, provider login, or host execution."""

from __future__ import annotations

import asyncio
import json
import re
import secrets
from datetime import timedelta

import httpx
from fastapi import HTTPException, Request
from sqlalchemy import select, text

from pivot_app.local_worker import target_gateway
from pivot_app.model_catalog import CLOUD_CONTRACT, cloud_route_id
from pivot_ledger import schema as S
from pivot_ledger.types import utcnow

CLOUD_ROUTES = (("GET", "/api/v1/user/cloud/status"), ("POST", "/api/v1/user/cloud/verify"))
_COMMAND = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")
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

    phase = "start"
    blocks = 0
    active: tuple[int, str] | None = None
    text_seen = False
    text_complete = False
    chunks: list[str] = []

    def handle_frame(frame: list[str]) -> None:
        nonlocal phase, blocks, active, text_seen, text_complete
        parsed = _frame_event(frame)
        if parsed is None:
            if phase == "stopped" and any(not line.startswith(":") for line in frame):
                raise ProbeError("invalid_stream")
            return
        event, data = parsed
        try:
            payload = _object(data)
        except (ValueError, RecursionError):
            raise ProbeError("invalid_stream") from None
        if payload.get("type") != event:
            raise ProbeError("invalid_stream")
        if phase == "stopped":
            raise ProbeError("invalid_stream")
        if event == "ping":
            return
        if event == "error":
            raise ProbeError(_stream_error_code(payload))
        if event == "message_start":
            if phase != "start":
                raise ProbeError("invalid_stream")
            message = payload.get("message")
            if not isinstance(message, dict):
                raise ProbeError("invalid_stream")
            if message.get("model") != model:
                raise ProbeError("model_mismatch")
            if (message.get("role") != "assistant" or message.get("type") != "message"
                    or message.get("content") != []):
                raise ProbeError("invalid_stream")
            phase = "blocks"
            return
        if event == "content_block_start":
            if phase != "blocks" or active is not None:
                raise ProbeError("invalid_stream")
            index = payload.get("index")
            if type(index) is not int or index != blocks:
                raise ProbeError("invalid_stream")
            block = payload.get("content_block")
            if not isinstance(block, dict):
                raise ProbeError("invalid_stream")
            kind = block.get("type")
            if not isinstance(kind, str):
                raise ProbeError("invalid_stream")
            if kind == "text":
                if text_seen:
                    raise ProbeError("unsupported_content")
                if block.get("text") != "":
                    raise ProbeError("invalid_stream")
                text_seen = True
            elif kind == "thinking":
                if text_seen:
                    raise ProbeError("unsupported_content")
                if not isinstance(block.get("thinking"), str):
                    raise ProbeError("invalid_stream")
                if "signature" in block and not isinstance(block["signature"], str):
                    raise ProbeError("invalid_stream")
            elif kind == "redacted_thinking":
                if text_seen:
                    raise ProbeError("unsupported_content")
                if not isinstance(block.get("data"), str):
                    raise ProbeError("invalid_stream")
            else:
                raise ProbeError("unsupported_content")
            active = (index, kind)
            blocks += 1
            return
        if event == "content_block_delta":
            if phase != "blocks" or active is None:
                raise ProbeError("invalid_stream")
            index = payload.get("index")
            if type(index) is not int or index != active[0]:
                raise ProbeError("invalid_stream")
            delta = payload.get("delta")
            if not isinstance(delta, dict):
                raise ProbeError("invalid_stream")
            kind = delta.get("type")
            if not isinstance(kind, str):
                raise ProbeError("invalid_stream")
            if active[1] == "text":
                if kind != "text_delta":
                    raise ProbeError("unsupported_content")
                text = delta.get("text")
                if not isinstance(text, str):
                    raise ProbeError("invalid_stream")
                chunks.append(text)
            elif active[1] == "thinking":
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
            return
        if event == "content_block_stop":
            if phase != "blocks" or active is None:
                raise ProbeError("invalid_stream")
            index = payload.get("index")
            if type(index) is not int or index != active[0]:
                raise ProbeError("invalid_stream")
            if active[1] == "text":
                text_complete = True
            active = None
            return
        if event == "message_delta":
            if phase != "blocks" or active is not None:
                raise ProbeError("invalid_stream")
            delta = payload.get("delta")
            if not isinstance(delta, dict):
                raise ProbeError("invalid_stream")
            if delta.get("stop_reason") != "end_turn":
                raise ProbeError("incomplete_answer")
            if not text_complete:
                raise ProbeError("incomplete_answer")
            phase = "delta"
            return
        if event == "message_stop":
            if phase != "delta":
                raise ProbeError("invalid_stream")
            phase = "stopped"
            return
        raise ProbeError("invalid_stream")

    frame: list[str] = []
    for line in lines:
        if line == "":
            if frame:
                handle_frame(frame)
                frame = []
        else:
            frame.append(line)
    if frame and phase == "stopped" and any(not line.startswith(":") for line in frame):
        raise ProbeError("invalid_stream")
    if phase != "stopped":
        raise ProbeError("incomplete_answer")
    _check_answer("".join(chunks), challenge)


async def _probe(settings, model: str) -> None:
    challenge = {"kind": "answer", "text": secrets.token_hex(8)}
    data = {
        "model": model, "stream": True, "max_tokens": 512,
        "messages": [{"role": "user", "content": "Return only this exact JSON object: " + json.dumps(challenge)}],
    }
    headers = {"Authorization": "Bearer " + settings.model_api_key, "anthropic-version": "2023-06-01",
               "accept": "text/event-stream", "accept-encoding": "identity"}
    try:
        url = target_gateway(settings.model_gateway_url) + "/v1/messages"
        async with httpx.AsyncClient(trust_env=False, follow_redirects=False,
                                     timeout=_PROBE_HTTP_TIMEOUT) as client:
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
    except httpx.TimeoutException:
        raise ProbeError("timeout") from None
    except TimeoutError:
        raise ProbeError("timeout") from None
    except (httpx.HTTPError, httpx.StreamError, httpx.InvalidURL, OSError):
        raise ProbeError("gateway_unavailable") from None
    except ValueError:
        raise ProbeError("gateway_unavailable") from None
    _check_stream(bytes(body), model, challenge)


class CloudBusiness:
    """Single owner instance. A directory listing is not an inference receipt."""

    def __init__(self, ledger, settings, catalog, instance):
        self.ledger, self.settings, self.catalog = ledger, settings, catalog
        self.catalog.cloud_instance = instance
        self.scope = "cloud-probe:" + instance
        self.lock = asyncio.Lock()

    async def resume(self):
        # No credential setup, model call or Worker launch on service startup.
        await asyncio.to_thread(self.catalog.refresh)

    def status(self):
        selected, verified = self.catalog.cloud_selection(self.ledger)
        directory = self.catalog.current
        return {"catalog_state": directory.state, "selected": selected, "verified_at": verified,
                "models": [m.id for m in directory.models if cloud_route_id(m.id)] if directory.state == "verified" else [],
                "worker": "unavailable"}

    def _reserve(self, command: str, model: str) -> None:
        # Durable before network I/O: an interrupted command must not spend twice.
        with self.ledger._tx() as db:
            db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:s, 0))"), {"s": self.scope})
            if db.get(S.Idempotency, (self.scope, command)) is not None:
                raise HTTPException(409, "该次验证已受理，不会重复调用。请刷新查看结果。")
            latest = db.scalar(select(S.Idempotency.created_at).where(
                S.Idempotency.scope == self.scope).order_by(S.Idempotency.created_at.desc()).limit(1))
            if latest and latest + timedelta(seconds=20) > utcnow():
                raise HTTPException(429, "刚刚已发起验证。请稍后再试。")
            self.ledger._idem_put(db, self.scope, command, {"model": model, "contract": CLOUD_CONTRACT})

    async def verify(self, device, command: str, model: str):
        if self.lock.locked():
            raise HTTPException(409, "已有验证进行中，请稍后刷新。")
        async with self.lock:
            await asyncio.to_thread(self.catalog.refresh)
            timestamp = utcnow().isoformat()
            signature = self.catalog.cloud_signature(model, timestamp)
            if not signature:
                raise HTTPException(409, "目录中没有可验证的这条模型线路，请刷新后重新选择。")
            if not device.active:
                raise HTTPException(403, "会话已失效。")
            await asyncio.to_thread(self._reserve, command, model)
            if not device.active:
                raise HTTPException(403, "会话已失效。")
            try:
                async with asyncio.timeout(_PROBE_TOTAL_TIMEOUT):
                    await _probe(self.settings, model)
            except TimeoutError:
                raise HTTPException(422, "timeout") from None
            except ProbeError as exc:
                code = exc.code if exc.code in PROBE_REASON_CODES else "invalid_stream"
                raise HTTPException(422, code) from None
            except httpx.TimeoutException:
                raise HTTPException(422, "timeout") from None
            except (httpx.HTTPError, httpx.StreamError, httpx.InvalidURL, OSError):
                raise HTTPException(422, "gateway_unavailable") from None
            except (ValueError, RecursionError):
                raise HTTPException(422, "invalid_stream") from None
            await asyncio.to_thread(self.catalog.refresh)
            if signature != self.catalog.cloud_signature(model, timestamp):
                raise HTTPException(409, "模型目录已变化，未保存线路。")
            if not device.active:
                raise HTTPException(403, "会话已失效。")
            proof = {"instance": self.catalog.cloud_instance, "contract": CLOUD_CONTRACT,
                     "verified_at": timestamp, "signature": signature}
            # One row, one commit. No await between final grant check and write.
            self.ledger.upsert_setting("model", "router", {"id": model, "cloud": proof})
            return self.status()


def register_cloud_business(app, *, settings, state, config, catalog):
    from pivot_cloud.auth import require_cloud_owner

    business = CloudBusiness(app.state.ledger, settings, catalog, config["instance_id"])
    app.state.cloud_business = business

    @app.get(CLOUD_ROUTES[0][1])
    def status(request: Request):
        require_cloud_owner(request, settings)
        return business.status()

    @app.post(CLOUD_ROUTES[1][1])
    async def verify(request: Request):
        device = require_cloud_owner(request, settings)
        command = request.headers.get("x-command-id", "")
        if (request.headers.getlist("x-pivot-intent") != ["cloud"]
                or request.headers.getlist("x-command-id") != [command] or not _COMMAND.fullmatch(command)
                or request.headers.get("content-type", "").partition(";")[0].strip().lower() != "application/json"
                or request.query_params):
            raise HTTPException(400, "请从模型设置页明确发起验证。")
        raw = await request.body()
        try:
            data = _object(raw.decode("utf-8")) if len(raw) <= 512 else {}
        except (ValueError, RecursionError):
            data = {}
        if (set(data) != {"model", "confirm"} or data.get("confirm") != "test-and-select"
                or not cloud_route_id(data.get("model"))):
            raise HTTPException(400, "请选择明确的 Magpie 模型，并确认本次验证。")
        return await business.verify(device, command, data["model"])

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


def _object(raw: str) -> dict:
    def unique(items):
        result = dict(items)
        if len(items) != len(result):
            raise ValueError("duplicate field")
        return result

    result = json.loads(raw, object_pairs_hook=unique)
    if not isinstance(result, dict):
        raise ValueError("expected object")
    return result


def _check_stream(raw: bytes, model: str, challenge: dict) -> None:
    """Require the requested Messages route and one complete, text-only answer."""
    frames = raw.decode("utf-8").replace("\r\n", "\n")
    if not frames.endswith("\n\n"):
        raise ValueError("incomplete stream")
    order = ["message_start", "content_block_start", "content_block_delta",
             "content_block_stop", "message_delta", "message_stop"]
    phase, chunks = 0, []
    for frame in frames.split("\n\n"):
        if not frame or frame.startswith(":") and "\n" not in frame:
            continue
        lines = frame.split("\n")
        if len(lines) != 2 or not lines[0].startswith("event:") or not lines[1].startswith("data:"):
            raise ValueError("invalid SSE frame")
        event = lines[0][6:].strip()
        payload = _object(lines[1][5:])
        if payload.get("type") != event:
            raise ValueError("incorrect SSE type")
        if event == "ping" and phase < len(order):
            continue
        if event == "content_block_delta" and phase == 3:
            phase = 2
        if phase >= len(order) or event != order[phase]:
            raise ValueError("unexpected event")
        if event.startswith("content_block_") and (type(payload.get("index")) is not int or payload["index"] != 0):
            raise ValueError("unexpected block")
        if event == "message_start":
            value = payload.get("message")
            if (not isinstance(value, dict) or value.get("role") != "assistant" or value.get("type") != "message"
                    or value.get("model") != model or value.get("content") != []):
                raise ValueError("unexpected route")
        elif event == "content_block_start":
            if payload.get("content_block") != {"type": "text", "text": ""}:
                raise ValueError("not plain text")
        elif event == "content_block_delta":
            delta = payload.get("delta")
            if not isinstance(delta, dict) or delta.get("type") != "text_delta" or not isinstance(delta.get("text"), str):
                raise ValueError("not plain text")
            chunks.append(delta["text"])
        elif event == "message_delta":
            delta = payload.get("delta")
            if not isinstance(delta, dict) or delta.get("stop_reason") != "end_turn":
                raise ValueError("incomplete answer")
        phase += 1
    if phase != len(order) or _object("".join(chunks)) != challenge:
        raise ValueError("invalid answer")


async def _probe(settings, model: str) -> None:
    challenge = {"kind": "answer", "text": secrets.token_hex(8)}
    data = {
        "model": model, "stream": True, "max_tokens": 96,
        "messages": [{"role": "user", "content": "Return only this exact JSON object: " + json.dumps(challenge)}],
    }
    url = target_gateway(settings.model_gateway_url) + "/v1/messages"
    headers = {"Authorization": "Bearer " + settings.model_api_key, "anthropic-version": "2023-06-01",
               "accept": "text/event-stream", "accept-encoding": "identity"}
    async with httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=8) as client:
        async with client.stream("POST", url, json=data, headers=headers) as response:
            mime = response.headers.get("content-type", "").partition(";")[0].strip().lower()
            if response.status_code != 200 or mime != "text/event-stream":
                raise ValueError("not SSE")
            body = bytearray()
            async for chunk in response.aiter_raw():
                if len(body) + len(chunk) > 32768:
                    raise ValueError("oversized stream")
                body.extend(chunk)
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
                async with asyncio.timeout(9):
                    await _probe(self.settings, model)
            except (httpx.HTTPError, ValueError, OSError, RecursionError, TimeoutError):
                raise HTTPException(422, "未获得所选模型的完整兼容回复，原选择未变。请检查 Magpie 配置。") from None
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

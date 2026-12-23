"""Authenticated cloud setup. No management proxy, provider login, or host execution."""

from __future__ import annotations

import asyncio
import re
from datetime import timedelta
from urllib.parse import unquote
from uuid import UUID

import httpx
from fastapi import HTTPException, Request
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from pivot_app.api.capability_drafts import _set_workspace_manage_scope
from pivot_app.attachments import MAX_ATTACHMENT_BYTES
from pivot_app.cloud_caps import (
    _capability_snapshot,
    _manage_capability as _manage_capability,
    _manage_fields,
)
from pivot_app.cloud_executors import _executor_status_snapshot, _node_state as _node_state
from pivot_app.cloud_stream import (
    PROBE_REASON_CODES,
    ProbeError as ProbeError,
    _PROBE_TOTAL_TIMEOUT,
    _check_stream as _check_stream,
    _object,
    _probe,
)
from pivot_app.model_catalog import CLOUD_CONTRACT, cloud_route_id
from pivot_ledger import LedgerError, schema as S
from pivot_ledger.types import canonical_json, sha256_text, utcnow

_CLOUD_STATUS = "/api/v1/user/cloud/status"
_CLOUD_VERIFY = "/api/v1/user/cloud/verify"
_CLOUD_CAPABILITIES = "/api/v1/user/cloud/capabilities"
_CLOUD_CAPABILITIES_MANAGE = "/api/v1/user/cloud/capabilities/manage"
_EXECUTOR_STATUS = "/api/v1/user/cloud/executor-status"
_CLOUD_DAILY_SEND = "/api/v1/user/cloud/daily/send"
_CLOUD_DAILY_STOP = "/api/v1/user/cloud/daily/stop"
_CLOUD_DAILY_ATTACHMENTS = "/api/v1/user/cloud/daily/attachments"
CLOUD_ROUTES = (
    ("GET", _CLOUD_STATUS),
    ("POST", _CLOUD_VERIFY),
    ("GET", _CLOUD_CAPABILITIES),
    ("POST", _CLOUD_CAPABILITIES_MANAGE),
    ("GET", _EXECUTOR_STATUS),
    ("POST", _CLOUD_DAILY_SEND),
    ("POST", _CLOUD_DAILY_STOP),
    ("POST", _CLOUD_DAILY_ATTACHMENTS),
)
_COMMAND = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")
_MANAGE_MAX_BYTES = 16 * 1024
_DAILY_JSON_LIMIT = 65536


def _daily_intent(request: Request) -> None:
    if request.headers.getlist("x-pivot-intent") != ["cloud"]:
        raise HTTPException(403, "请从云端工作台明确发起对话。")


def _daily_query(request: Request) -> None:
    if request.query_params or request.scope.get("query_string") or request.url.query:
        raise HTTPException(400, "云端对话接口不接受查询参数。")


def _daily_json_type(request: Request) -> None:
    types = request.headers.getlist("content-type")
    if len(types) != 1 or types[0].split(";")[0].strip().lower() != "application/json":
        raise HTTPException(400, "云端对话接口仅接受 JSON。")


async def _daily_json(request: Request) -> dict:
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > _DAILY_JSON_LIMIT:
            raise HTTPException(413, "请求内容过大。")
        data.extend(chunk)
    try:
        return _object(data.decode("utf-8"))
    except (ValueError, RecursionError):
        raise HTTPException(400, "请求内容格式无效。") from None


async def _daily_attachment_bytes(request: Request) -> bytes:
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_ATTACHMENT_BYTES:
            raise HTTPException(413, "附件超过 8 MiB")
        body.extend(chunk)
    return bytes(body)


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


def _register_cloud_cap_manage_route(app, settings, manage_scope: str, require_cloud_owner) -> None:
    @app.post(_CLOUD_CAPABILITIES_MANAGE)
    async def manage_cloud_capability(request: Request):
        device = require_cloud_owner(request, settings)
        if not settings.cloud_origin or settings.intranet_ingress_uid is None:
            raise HTTPException(403, "仅受保护的内网主人工作台可以管理能力。")

        def check_owner():
            if not device.active:
                raise HTTPException(403, "主人会话已失效。")

        check_owner()
        if request.scope.get("query_string") or request.url.query:
            raise HTTPException(400, "管理请求不接受查询参数。")
        if request.headers.getlist("x-pivot-intent") != ["cloud"]:
            raise HTTPException(403, "请从工作台明确发起管理操作。")
        command = request.headers.get("x-command-id", "")
        if request.headers.getlist("x-command-id") != [command] or not _COMMAND.fullmatch(command):
            raise HTTPException(400, "缺少有效的命令标识。")
        if request.headers.getlist("content-type") != ["application/json"]:
            raise HTTPException(415, "需要严格的 JSON 请求。")
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw) + len(chunk) > _MANAGE_MAX_BYTES:
                raise HTTPException(413, "管理请求过大。")
            raw.extend(chunk)
        check_owner()
        try:
            body = _object(bytes(raw).decode("utf-8"))
        except (ValueError, RecursionError, UnicodeError):
            raise HTTPException(422, "管理请求格式无效。") from None
        try:
            action, _kind, slug, version, name = _manage_fields(body)
            payload_hash = sha256_text(canonical_json(body))
        except (ValueError, RecursionError, UnicodeError):
            raise HTTPException(422, "管理请求字段无效。") from None
        check_owner()
        try:
            return await run_in_threadpool(_manage_capability, app.state.ledger, manage_scope, command, action, slug, version, name, payload_hash, check_owner=check_owner)
        except HTTPException:
            raise
        except IntegrityError:
            raise HTTPException(409, "请求已处理，请重新读取核对。") from None
        except (SQLAlchemyError, LedgerError, OSError, ValueError, TypeError, KeyError, RecursionError):
            raise HTTPException(503, "能力管理暂不可用，请稍后重试。") from None


def _register_cloud_model_routes(app, settings, business: CloudBusiness, require_cloud_owner) -> None:
    @app.get(_CLOUD_STATUS)
    def status(request: Request):
        require_cloud_owner(request, settings)
        return business.status()

    @app.post(_CLOUD_VERIFY)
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
        if set(data) != {"model", "confirm"} or data.get("confirm") != "test-and-select" or not cloud_route_id(data.get("model")):
            raise HTTPException(400, "请选择明确的 Magpie 模型，并确认本次验证。")
        return await business.verify(device, command, data["model"])

    @app.get(_CLOUD_CAPABILITIES)
    def cloud_capabilities(request: Request):
        require_cloud_owner(request, settings)
        if request.scope.get("query_string") or request.url.query:
            raise HTTPException(400, "能力目录不接受查询参数。")
        intranet = bool(settings.cloud_origin and settings.intranet_ingress_uid is not None)
        try:
            return _capability_snapshot(app.state.ledger, app.state.plugins, can_manage=intranet)
        except HTTPException:
            raise
        except (SQLAlchemyError, LedgerError, OSError, ValueError, TypeError, KeyError, RecursionError):
            raise HTTPException(503, "能力目录暂不可用，请稍后重试。") from None

    @app.get(_EXECUTOR_STATUS)
    def executor_status(request: Request):
        require_cloud_owner(request, settings)
        if request.scope.get("query_string") or request.url.query:
            raise HTTPException(400, "节点状态不接受查询参数。")
        try:
            return _executor_status_snapshot(app.state.ledger)
        except (SQLAlchemyError, OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
            raise HTTPException(503, "节点状态暂不可用，请稍后重试。") from None


def _register_cloud_daily_routes(app, settings, daily_api, require_cloud_owner) -> None:
    def daily_ctx(request: Request):
        device = require_cloud_owner(request, settings)
        def check_owner():
            if not device.active:
                raise HTTPException(403, "主人会话已失效。")
        _daily_intent(request)
        _daily_query(request)
        return check_owner, daily_api.cloud_owner_prefix_from_state(app.state)

    @app.post(_CLOUD_DAILY_SEND)
    async def daily_send(request: Request):
        check_owner, prefix = daily_ctx(request)
        _daily_json_type(request)
        data = await _daily_json(request)
        check_owner()
        try:
            question = daily_api.CloudQuestion.model_validate(data)
        except ValueError:
            raise HTTPException(422, "云端对话字段无效，且不接受任务、模型或渠道字段。") from None
        return await daily_api.ask_daily(app.state.ledger, app.state.runner, app.state.bus, settings, daily_api.cloud_thread_session(prefix, question.thread), question, check_owner=check_owner)

    @app.post(_CLOUD_DAILY_STOP)
    async def daily_stop(request: Request):
        check_owner, prefix = daily_ctx(request)
        _daily_json_type(request)
        data = await _daily_json(request)
        check_owner()
        try:
            stop = daily_api.CloudStop.model_validate(data)
        except ValueError:
            raise HTTPException(422, "云端停止请求字段无效，且不接受任务、模型或渠道字段。") from None
        return await daily_api.stop_daily(app.state.ledger, app.state.runner, app.state.bus, daily_api.cloud_thread_session(prefix, stop.thread), stop.turn_id, check_owner=check_owner)

    @app.post(_CLOUD_DAILY_ATTACHMENTS)
    async def daily_attachment(request: Request):
        check_owner, prefix = daily_ctx(request)
        if request.headers.getlist("content-type") != ["application/octet-stream"]:
            raise HTTPException(400, "附件必须使用原始二进制上传。")
        threads = request.headers.getlist(daily_api.CLOUD_THREAD_HEADER)
        if len(threads) != 1:
            raise HTTPException(400, "需要唯一的 X-Daily-Thread 线程标识。")
        try:
            thread = UUID(threads[0])
        except ValueError:
            raise HTTPException(400, "线程标识无效。") from None
        names = request.headers.getlist("x-attachment-name")
        if len(names) != 1:
            raise HTTPException(400, "需要唯一的 X-Attachment-Name 附件名称。")
        body = await _daily_attachment_bytes(request)
        check_owner()
        return await daily_api.save_attachment(app.state.ledger, settings, daily_api.cloud_thread_session(prefix, thread), body, unquote(names[0]), images_only=True, check_owner=check_owner)


def register_cloud_business(app, *, settings, state, config, catalog):
    from pivot_cloud.auth import require_cloud_owner
    from pivot_app.api import daily as daily_api

    if not isinstance(config, dict):
        raise ValueError("云端启动配置无效。")
    daily_api.bind_cloud_owner_context(app.state, config.get("instance_id"))
    business = CloudBusiness(app.state.ledger, settings, catalog, config["instance_id"])
    app.state.cloud_business = business
    instance = str(config.get("instance_id", ""))
    manage_scope = "cloud-manage:" + instance
    if len(manage_scope) > 64:
        manage_scope = "cloud-manage:" + sha256_text(manage_scope)[:32]
    _set_workspace_manage_scope(app.state.ledger, manage_scope)
    _register_cloud_model_routes(app, settings, business, require_cloud_owner)
    _register_cloud_cap_manage_route(app, settings, manage_scope, require_cloud_owner)
    _register_cloud_daily_routes(app, settings, daily_api, require_cloud_owner)

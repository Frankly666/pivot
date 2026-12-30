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
import pivot_app.cloud_stream as _cloud_stream
from pivot_app.cloud_stream import ( PROBE_REASON_CODES, ProbeError, _PROBE_TOTAL_TIMEOUT, _capability_snapshot, _executor_status_snapshot, _manage_capability,
    _manage_fields, _object, _probe, )
_check_stream = _cloud_stream._check_stream
_node_state = _cloud_stream._node_state
from pivot_app.api.capability_drafts import _set_workspace_manage_scope
from pivot_app.attachments import MAX_ATTACHMENT_BYTES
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
CLOUD_ROUTES = tuple((method, path) for method, path in ( ("GET", _CLOUD_STATUS), ("POST", _CLOUD_VERIFY), ("GET", _CLOUD_CAPABILITIES),
    ("POST", _CLOUD_CAPABILITIES_MANAGE), ("GET", _EXECUTOR_STATUS), ("POST", _CLOUD_DAILY_SEND),
    ("POST", _CLOUD_DAILY_STOP), ("POST", _CLOUD_DAILY_ATTACHMENTS), ))
_COMMAND = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")
_MANAGE_MAX_BYTES, _DAILY_JSON_LIMIT = 16 * 1024, 65536
def _abort(condition: bool, status: int, message: str) -> None:
    if condition:
        raise HTTPException(status, message)
def _daily_intent(request: Request) -> None:
    _abort(request.headers.getlist("x-pivot-intent") != ["cloud"], 403, "请从云端工作台明确发起对话。")
def _daily_query(request: Request) -> None:
    _abort(bool(request.query_params or request.scope.get("query_string") or request.url.query), 400, "云端对话接口不接受查询参数。")
def _daily_json_type(request: Request) -> None:
    types = request.headers.getlist("content-type")
    _abort(len(types) != 1 or types[0].split(";")[0].strip().lower() != "application/json", 400, "云端对话接口仅接受 JSON。")
async def _read_limited(request: Request, limit: int, message: str) -> bytes:
    body = bytearray()
    async for chunk in request.stream():
        _abort(len(body) + len(chunk) > limit, 413, message)
        body.extend(chunk)
    return bytes(body)
async def _daily_json(request: Request) -> dict:
    try:
        return _object((await _read_limited(request, _DAILY_JSON_LIMIT, "请求内容过大。")).decode("utf-8"))
    except (ValueError, RecursionError, UnicodeError):
        raise HTTPException(400, "请求内容格式无效。") from None
async def _daily_attachment_bytes(request: Request) -> bytes:
    return await _read_limited(request, MAX_ATTACHMENT_BYTES, "附件超过 8 MiB")
def _owner_guard(device):
    def check_owner():
        _abort(not device.active, 403, "主人会话已失效。")
    return check_owner
class CloudBusiness:
    def __init__(self, ledger, settings, catalog, instance):
        self.ledger, self.settings, self.catalog = ledger, settings, catalog
        self.catalog.cloud_instance, self.scope, self.lock = instance, "cloud-probe:" + instance, asyncio.Lock()
    async def resume(self):
        await asyncio.to_thread(self.catalog.refresh)
    def status(self):
        selected, verified, directory = (*self.catalog.cloud_selection(self.ledger), self.catalog.current)
        models = [m.id for m in directory.models if cloud_route_id(m.id)] if directory.state == "verified" else []
        return {"catalog_state": directory.state, "selected": selected, "verified_at": verified, "models": models, "worker": "unavailable"}
    def _reserve(self, command: str, model: str) -> None:
        with self.ledger._tx() as db:
            db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:s, 0))"), {"s": self.scope})
            _abort(db.get(S.Idempotency, (self.scope, command)) is not None, 409, "该次验证已受理，不会重复调用。请刷新查看结果。")
            latest = db.scalar(select(S.Idempotency.created_at).where(S.Idempotency.scope == self.scope).order_by(S.Idempotency.created_at.desc()).limit(1))
            _abort(bool(latest and latest + timedelta(seconds=20) > utcnow()), 429, "刚刚已发起验证。请稍后再试。")
            self.ledger._idem_put(db, self.scope, command, {"model": model, "contract": CLOUD_CONTRACT})
    async def verify(self, device, command: str, model: str):
        _abort(self.lock.locked(), 409, "已有验证进行中，请稍后刷新。")
        async with self.lock:
            await asyncio.to_thread(self.catalog.refresh)
            timestamp = utcnow().isoformat()
            signature = self.catalog.cloud_signature(model, timestamp)
            _abort(not signature, 409, "目录中没有可验证的这条模型线路，请刷新后重新选择。")
            guard = _owner_guard(device)
            guard()
            await asyncio.to_thread(self._reserve, command, model)
            guard()
            try:
                async with asyncio.timeout(_PROBE_TOTAL_TIMEOUT):
                    await _probe(self.settings, model)
            except TimeoutError:
                raise HTTPException(422, "timeout") from None
            except ProbeError as exc:
                raise HTTPException(422, exc.code if exc.code in PROBE_REASON_CODES else "invalid_stream") from None
            except httpx.TimeoutException:
                raise HTTPException(422, "timeout") from None
            except (httpx.HTTPError, httpx.StreamError, httpx.InvalidURL, OSError):
                raise HTTPException(422, "gateway_unavailable") from None
            except (ValueError, RecursionError):
                raise HTTPException(422, "invalid_stream") from None
            await asyncio.to_thread(self.catalog.refresh)
            _abort(signature != self.catalog.cloud_signature(model, timestamp), 409, "模型目录已变化，未保存线路。")
            guard()
            proof = {"instance": self.catalog.cloud_instance, "contract": CLOUD_CONTRACT, "verified_at": timestamp, "signature": signature}
            self.ledger.upsert_setting("model", "router", {"id": model, "cloud": proof})
            return self.status()
def _request_command(request: Request, *, content_type: str = "application/json") -> str:
    command = request.headers.get("x-command-id", "")
    valid = request.headers.getlist("x-pivot-intent") == ["cloud"] and request.headers.getlist("x-command-id") == [command]
    valid = valid and bool(_COMMAND.fullmatch(command)) and request.headers.getlist("content-type") == [content_type]
    _abort(not valid or bool(request.scope.get("query_string") or request.url.query), 400, "管理请求参数无效。")
    return command
def _decode(raw: bytes, message: str) -> dict:
    try:
        return _object(raw.decode("utf-8"))
    except (ValueError, RecursionError, UnicodeError):
        raise HTTPException(422, message) from None
def _service_call(call, message: str, errors=(SQLAlchemyError, LedgerError, OSError, ValueError, TypeError, KeyError, RecursionError)):
    try:
        return call()
    except HTTPException:
        raise
    except errors:
        raise HTTPException(503, message) from None
def _register_cloud_cap_manage_route(app, settings, manage_scope: str, require_cloud_owner) -> None:
    @app.post(_CLOUD_CAPABILITIES_MANAGE)
    async def manage_cloud_capability(request: Request):
        device = require_cloud_owner(request, settings)
        _abort(not settings.cloud_origin or settings.intranet_ingress_uid is None, 403, "仅受保护的内网主人工作台可以管理能力。")
        guard = _owner_guard(device)
        guard()
        command = _request_command(request)
        raw = await _read_limited(request, _MANAGE_MAX_BYTES, "管理请求过大。")
        guard()
        body = _decode(raw, "管理请求格式无效。")
        try:
            action, _kind, slug, version, name = _manage_fields(body)
            payload_hash = sha256_text(canonical_json(body))
        except (ValueError, RecursionError, UnicodeError):
            raise HTTPException(422, "管理请求字段无效。") from None
        guard()
        try:
            return await run_in_threadpool( _manage_capability, app.state.ledger, manage_scope, command, action, slug, version, name,
                payload_hash, check_owner=guard, )
        except HTTPException:
            raise
        except IntegrityError:
            raise HTTPException(409, "请求已处理，请重新读取核对。") from None
        except (SQLAlchemyError, LedgerError, OSError, ValueError, TypeError, KeyError, RecursionError):
            raise HTTPException(503, "能力管理暂不可用，请稍后重试。") from None
def _register_cloud_model_routes(app, settings, business: CloudBusiness, require_cloud_owner) -> None:
    async def endpoint(request: Request):
        path = request.scope.get("path")
        if path == _CLOUD_STATUS:
            require_cloud_owner(request, settings)
            return business.status()
        if path == _CLOUD_VERIFY:
            device = require_cloud_owner(request, settings)
            command = request.headers.get("x-command-id", "")
            valid = request.headers.getlist("x-pivot-intent") == ["cloud"] and request.headers.getlist("x-command-id") == [command]
            valid = valid and bool(_COMMAND.fullmatch(command)) and request.headers.get("content-type", "").partition(";")[0].strip().lower() == "application/json"
            _abort(not valid or bool(request.query_params), 400, "请从模型设置页明确发起验证。")
            raw = await request.body()
            try:
                data = _object(raw.decode("utf-8")) if len(raw) <= 512 else {}
            except (ValueError, RecursionError, UnicodeError):
                data = {}
            _abort( set(data) != {"model", "confirm"} or data.get("confirm") != "test-and-select"
                or not cloud_route_id(data.get("model")), 400, "请选择明确的 Magpie 模型，并确认本次验证。", )
            return await business.verify(device, command, data["model"])
        require_cloud_owner(request, settings)
        _abort(bool(request.scope.get("query_string") or request.url.query), 400, "节点状态不接受查询参数。")
        if path == _CLOUD_CAPABILITIES:
            can_manage = bool(settings.cloud_origin and settings.intranet_ingress_uid is not None)
            return _service_call( lambda: _capability_snapshot(app.state.ledger, app.state.plugins, can_manage=can_manage), "能力目录暂不可用，请稍后重试。", )
        errors = (SQLAlchemyError, OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError)
        return _service_call(lambda: _executor_status_snapshot(app.state.ledger), "节点状态暂不可用，请稍后重试。", errors)
    for path, method in ((_CLOUD_STATUS, "GET"), (_CLOUD_VERIFY, "POST"), (_CLOUD_CAPABILITIES, "GET"), (_EXECUTOR_STATUS, "GET")):
        app.add_api_route(path, endpoint, methods=[method])
def _register_cloud_daily_routes(app, settings, daily_api, require_cloud_owner) -> None:
    def daily_ctx(request: Request):
        device = require_cloud_owner(request, settings)
        _daily_intent(request)
        _daily_query(request)
        return _owner_guard(device), daily_api.cloud_owner_prefix_from_state(app.state)
    async def parse_daily(request: Request, model, message):
        _daily_json_type(request)
        try:
            return model.model_validate(await _daily_json(request))
        except ValueError:
            raise HTTPException(422, message) from None
    async def endpoint(request: Request):
        guard, prefix = daily_ctx(request)
        path = request.scope.get("path")
        if path == _CLOUD_DAILY_SEND:
            question = await parse_daily(request, daily_api.CloudQuestion, "云端对话字段无效，且不接受任务、模型或渠道字段。")
            guard()
            session = daily_api.cloud_thread_session(prefix, question.thread)
            return await daily_api.ask_daily(app.state.ledger, app.state.runner, app.state.bus, settings, session, question, check_owner=guard)
        if path == _CLOUD_DAILY_STOP:
            stop = await parse_daily(request, daily_api.CloudStop, "云端停止请求字段无效，且不接受任务、模型或渠道字段。")
            guard()
            session = daily_api.cloud_thread_session(prefix, stop.thread)
            return await daily_api.stop_daily(app.state.ledger, app.state.runner, app.state.bus, session, stop.turn_id, check_owner=guard)
        _abort(request.headers.getlist("content-type") != ["application/octet-stream"], 400, "附件必须使用原始二进制上传。")
        threads, names = request.headers.getlist(daily_api.CLOUD_THREAD_HEADER), request.headers.getlist("x-attachment-name")
        _abort(len(threads) != 1 or len(names) != 1, 400, "需要唯一的线程和附件名称。")
        try:
            thread = UUID(threads[0])
        except ValueError:
            raise HTTPException(400, "线程标识无效。") from None
        body = await _daily_attachment_bytes(request)
        guard()
        session = daily_api.cloud_thread_session(prefix, thread)
        return await daily_api.save_attachment(app.state.ledger, settings, session, body, unquote(names[0]), images_only=True, check_owner=guard)
    for path in (_CLOUD_DAILY_SEND, _CLOUD_DAILY_STOP, _CLOUD_DAILY_ATTACHMENTS):
        app.add_api_route(path, endpoint, methods=["POST"])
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

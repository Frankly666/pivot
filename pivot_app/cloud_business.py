"""Authenticated cloud setup. No management proxy, provider login, or host execution."""

from __future__ import annotations

import asyncio
import json
import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import unquote
from uuid import UUID

import httpx
from fastapi import HTTPException, Request
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from pivot_app.api.capability_drafts import (
    MAX_CAPABILITY_VERSION,
    _capability_version_ceiling,
    _save_capability_version,
    _set_workspace_manage_scope,
)
from pivot_app.api.capabilities import _library
from pivot_app.attachments import MAX_ATTACHMENT_BYTES
from pivot_app.capabilities import catalog as builtin_catalog
from pivot_app.local_worker import target_gateway
from pivot_app.model_catalog import CLOUD_CONTRACT, cloud_route_id
from pivot_ledger import LedgerError, schema as S
from pivot_ledger.equipment import CAPABILITY_NS, capability_key
from pivot_ledger.placement import executor_available
from pivot_ledger.redact import has_credential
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
from pivot_app.executor_catalog import DEFAULT_EXECUTORS

_EXECUTOR_CLASSES = DEFAULT_EXECUTORS.ids()
_EXECUTOR_WINDOW = timedelta(seconds=90)
_COMMAND = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")
_MANAGE_MAX_BYTES = 16 * 1024
_INTRANET_SOURCE = "intranet-http"
_CAPABILITY_SOURCES = frozenset({"builtin", "user", _INTRANET_SOURCE})
_CAPABILITY_TIERS = frozenset({"readonly", "worktree", "external"})
_SLUG = re.compile(r"[a-z][a-z0-9-]{1,39}")
_CATALOG_SLUG = re.compile(r"[a-z][a-z0-9-]{0,63}")
_VERSION = re.compile(r"[1-9][0-9]{0,8}")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_DISPLAY_SECRET = re.compile(
    r"(?:password|passwd|token|secret|api[_-]?key|authorization|cookie|口令|密码|密钥|令牌)['\"]?\s*[:=：]"
    r"|\b[A-Z0-9_]*(?:TOKEN|PASSWORD|PASSWD|SECRET|API_KEY)[A-Z0-9_]*\s*[:=]"
    r"|(?:bearer|basic)\s+\S+|-----BEGIN [A-Z ]*PRIVATE KEY-----|[a-z][a-z0-9+.-]*://",
    re.I,
)
_DISPLAY_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")
PROBE_REASON_CODES = frozenset({
    "timeout", "gateway_unavailable", "upstream_rejected", "not_event_stream", "too_large",
    "invalid_stream", "model_mismatch", "unsupported_content", "incomplete_answer", "answer_mismatch",
})
_PROBE_HTTP_TIMEOUT = 30
_PROBE_TOTAL_TIMEOUT = 36
_PROBE_MAX_BYTES = 32768
_DAILY_JSON_LIMIT = 65536


class ProbeError(ValueError):
    def __init__(self, code: str):
        if code not in PROBE_REASON_CODES:
            code = "invalid_stream"
        super().__init__(code)
        self.code = code


def _reject_json_constant(_value: str):
    raise ValueError("invalid JSON constant")


def _display_text(value: Any, fallback: str, limit: int) -> str:
    if not isinstance(value, str):
        return fallback
    text = value.strip()
    if not text or len(text) > limit * 4:
        return fallback
    if _DISPLAY_CONTROL.search(text) or _DISPLAY_SECRET.search(text) or has_credential(text):
        return fallback
    return text[:limit]


def _strict_name(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError
    name = value.strip()
    if (not name or len(name) > 60 or _DISPLAY_CONTROL.search(name)
            or "<" in name or ">" in name
            or _DISPLAY_SECRET.search(name) or has_credential(name)):
        raise ValueError
    return name


def _version_text(value: Any) -> str:
    return str(value) if type(value) is int and value >= 1 else ""


def _eligible_managed_skill(value: dict[str, Any]) -> bool:
    return (
        value.get("kind") == "skill"
        and value.get("source") == _INTRANET_SOURCE
        and value.get("access_tier") == "readonly"
        and value.get("auto_attach") is False
        and type(value.get("enabled")) is bool
        and type(value.get("version")) is int
        and value["version"] >= 1
    )


def _workspace_capability(record: dict[str, Any], *, can_manage: bool) -> dict[str, Any] | None:
    kind, slug = record.get("kind"), record.get("slug")
    if kind not in ("skill", "mcp", "tool") or not isinstance(slug, str) or not _SLUG.fullmatch(slug):
        return None
    source = record.get("source")
    if source not in _CAPABILITY_SOURCES:
        source = "unknown"
    tier = record.get("access_tier")
    if tier not in _CAPABILITY_TIERS:
        tier = "readonly"
    enabled = bool(record.get("enabled", False))
    actions: list[str] = []
    if can_manage and _eligible_managed_skill(record):
        actions = ["rename", "disable" if enabled else "enable", "delete"]
    executable = kind == "tool"
    if kind == "mcp":
        servers = record.get("mcp")
        executable = isinstance(servers, dict) and any(
            isinstance(server, dict) and server.get("type") == "stdio" for server in servers.values()
        )
    return {
        "kind": kind,
        "slug": slug,
        "name": _display_text(record.get("name"), slug, 60),
        "summary": _display_text(record.get("summary"), "", 200),
        "status": "enabled" if enabled else "disabled",
        "enabled": enabled,
        "auto_attach": bool(record.get("auto_attach", False)),
        "access_tier": tier,
        "source": source,
        "version": _version_text(record.get("version")),
        "allowed_actions": actions,
        "executable": executable,
    }


def _catalog_capability(entry: dict[str, Any], installed: dict[str, Any] | None) -> dict[str, Any] | None:
    kind, slug = entry.get("kind"), entry.get("slug")
    if kind != "skill" or not isinstance(slug, str) or not _CATALOG_SLUG.fullmatch(slug):
        return None
    version = entry.get("sha256")
    if not isinstance(version, str) or not _SHA256.fullmatch(version):
        version = ""
    return {
        "kind": kind,
        "slug": slug,
        "name": _display_text(entry.get("name"), slug, 60),
        "summary": _display_text(entry.get("summary"), "", 200),
        "status": "installed" if installed is not None else "available",
        "enabled": bool(installed.get("enabled", False)) if installed is not None else False,
        "auto_attach": False,
        "installed": installed is not None,
        "access_tier": "readonly",
        "source": "builtin",
        "version": version,
        "allowed_actions": [],
        "executable": False,
    }


def _capability_snapshot(ledger, plugins, *, can_manage: bool) -> dict[str, Any]:
    rows = _library(ledger)
    by_key = {key: record for key, record in rows if isinstance(record, dict)}
    workspace = []
    for _key, record in rows:
        if not isinstance(record, dict):
            continue
        item = _workspace_capability(record, can_manage=can_manage)
        if item is not None:
            workspace.append(item)
    catalog = []
    for entry in builtin_catalog(plugins):
        if not isinstance(entry, dict):
            continue
        slug = entry.get("slug")
        installed = by_key.get(capability_key("skill", slug)) if isinstance(slug, str) else None
        item = _catalog_capability(entry, installed)
        if item is not None:
            catalog.append(item)
    return {"catalog": catalog, "workspace": workspace, "can_manage": can_manage, "can_draft": can_manage}


def _manage_fields(body: dict[str, Any]) -> tuple[str, str, str, str, str | None]:
    action = body.get("action")
    if not isinstance(action, str) or action not in ("rename", "enable", "disable", "delete"):
        raise ValueError
    kind = body.get("kind")
    if not isinstance(kind, str):
        raise ValueError
    if kind != "skill":
        if kind in ("mcp", "tool", "plugin"):
            raise HTTPException(403, "仅支持管理内网发布的只读 Skill。")
        raise ValueError
    slug, version = body.get("slug"), body.get("version")
    if not isinstance(slug, str) or not _SLUG.fullmatch(slug):
        raise ValueError
    if not isinstance(version, str) or not _VERSION.fullmatch(version):
        raise ValueError
    common = {"action", "kind", "slug", "version"}
    if action == "rename":
        if set(body) != common | {"name"}:
            raise ValueError
        name = _strict_name(body.get("name"))
    elif action in ("enable", "disable"):
        if set(body) != common:
            raise ValueError
        name = None
    else:
        if set(body) != common | {"confirm"} or body.get("confirm") is not True:
            raise ValueError
        name = None
    return action, kind, slug, version, name


def _manage_capability(ledger, scope: str, command: str, action: str, slug: str, version: str,
                       name: str | None, payload_hash: str, *, check_owner=None) -> dict[str, Any]:
    key = capability_key("skill", slug)

    def guard() -> None:
        if check_owner is not None:
            check_owner()

    conflict: HTTPException | None = None
    response: dict[str, Any] | None = None
    with ledger._tx() as db:
        guard()
        db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:s, 0))"),
                   {"s": f"{scope}:{command}"})
        guard()
        prior = db.get(S.Idempotency, (scope, command))
        if prior is not None:
            guard()
            saved = dict(prior.result or {})
            if saved.get("payload_hash") != payload_hash or saved.get("action") != action:
                conflict = HTTPException(409, "该命令标识已用于其他管理请求。")
            else:
                saved_response = saved.get("response")
                if not isinstance(saved_response, dict):
                    conflict = HTTPException(409, "该命令已处理，请重新读取工作台。")
                else:
                    guard()
                    response = saved_response
        else:
            db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:s, 0))"),
                       {"s": CAPABILITY_NS})
            guard()
            row = db.execute(
                select(S.Setting).where(S.Setting.namespace == CAPABILITY_NS, S.Setting.key == key)
                .with_for_update()
            ).scalar_one_or_none()
            guard()
            if row is None:
                conflict = HTTPException(404, "未找到对应的内网发布 Skill。")
            else:
                value = dict(row.value or {})
                if not _eligible_managed_skill(value):
                    conflict = HTTPException(403, "仅支持管理内网发布的只读 Skill。")
                else:
                    current = value["version"]
                    version_row, highest, reused = _capability_version_ceiling(
                        db, scope, key, slug, current)
                    now = utcnow()
                    if reused:
                        # A legacy delete receipt at or above the current row version means this
                        # slug reused an old number. Commit a fresh isolated number, then tell the
                        # caller to re-read instead of applying a possibly stale request.
                        if highest >= MAX_CAPABILITY_VERSION:
                            conflict = HTTPException(409, "能力版本已耗尽，无法继续操作。")
                        else:
                            isolated = highest + 1
                            guard()
                            row.value = {**value, "version": isolated}
                            _save_capability_version(db, version_row, key, isolated, now)
                            db.flush()
                            guard()
                            conflict = HTTPException(409, "能力记录已更新，请重新读取后再试。")
                    elif str(current) != version:
                        conflict = HTTPException(409, "能力记录已更新，请重新读取后再试。")
                    elif highest >= MAX_CAPABILITY_VERSION:
                        conflict = HTTPException(409, "能力版本已耗尽，无法继续操作。")
                    else:
                        next_version = highest + 1
                        guard()
                        if action == "rename":
                            updated = {**value, "name": name, "version": next_version,
                                       "updated_at": now.isoformat()}
                            row.value = updated
                            row.updated_at = now
                            capability = _workspace_capability(updated, can_manage=True)
                            if capability is None:
                                raise HTTPException(403, "仅支持管理内网发布的只读 Skill。")
                            result = {"state": "managed", "kind": "skill", "slug": slug,
                                      "version": str(next_version), "capability": capability}
                        elif action in ("enable", "disable"):
                            updated = {**value, "enabled": action == "enable", "version": next_version,
                                       "updated_at": now.isoformat()}
                            row.value = updated
                            row.updated_at = now
                            capability = _workspace_capability(updated, can_manage=True)
                            if capability is None:
                                raise HTTPException(403, "仅支持管理内网发布的只读 Skill。")
                            result = {"state": "managed", "kind": "skill", "slug": slug,
                                      "version": str(next_version), "capability": capability}
                        else:
                            db.delete(row)
                            result = {"state": "deleted", "kind": "skill", "slug": slug,
                                      "version": str(next_version), "capability": None}
                        _save_capability_version(db, version_row, key, next_version, now)
                        db.add(S.Idempotency(scope=scope, key=command,
                                             result={"payload_hash": payload_hash, "action": action,
                                                     "response": result},
                                             created_at=now))
                        db.flush()
                        guard()
                        response = result
    if conflict is not None:
        raise conflict
    return response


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


def _utc_value(value) -> datetime | None:
    if not isinstance(value, datetime):
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _reports_adapter(labels: dict, class_id: str) -> bool:
    return executor_available(labels.get("executor:" + class_id))


def _node_state(worker: S.Worker, labels: dict, now: datetime) -> str:
    if worker.revoked:
        return "revoked"
    if worker.paused:
        return "paused"
    seen = _utc_value(worker.last_seen_at)
    if seen is None:
        return "pending_report"
    if seen > now or now - seen > _EXECUTOR_WINDOW:
        return "stale"
    if labels.get("coordinator_v1") is not True:
        return "pending_report"
    if any(_reports_adapter(labels, class_id) for class_id in _EXECUTOR_CLASSES):
        return "online"
    return "unclassified"


def _latest_valid_report(rows, now: datetime, class_id: str | None = None) -> datetime | None:
    latest = None
    for worker, labels, seen in rows:
        if worker.revoked or seen is None or seen > now:
            continue
        if labels.get("coordinator_v1") is not True:
            continue
        if class_id is not None and not _reports_adapter(labels, class_id):
            continue
        if latest is None or seen > latest:
            latest = seen
    return latest


def _partial_reason(rows, class_id: str) -> str:
    active = [row for row in rows if not row[0].revoked]
    if not active:
        return "revoked"
    if any(state == "paused" and _reports_adapter(labels, class_id)
           for _worker, labels, state, _seen in active):
        return "paused"
    if any(state in ("online", "unclassified") for _worker, _labels, state, _seen in active):
        return "missing_adapter"
    if any(state == "pending_report" for _worker, _labels, state, _seen in active):
        return "pending_report"
    if any(state == "stale" for _worker, _labels, state, _seen in active):
        return "stale"
    if any(state == "paused" for _worker, _labels, state, _seen in active):
        return "paused"
    return "revoked"


def _executor_status_snapshot(ledger, *, now: datetime | None = None) -> dict:
    current = _utc_value(now) or utcnow()
    with ledger.readonly() as db:
        workers = list(db.scalars(select(S.Worker).order_by(S.Worker.created_at, S.Worker.id)))
    rows = []
    counts = {
        "total": 0, "online": 0, "pending_report": 0, "stale": 0,
        "paused": 0, "revoked": 0, "unclassified": 0,
    }
    online_expiries = []
    for worker in workers:
        labels = worker.labels if isinstance(worker.labels, dict) else {}
        seen = _utc_value(worker.last_seen_at)
        state = _node_state(worker, labels, current)
        rows.append((worker, labels, state, seen))
        counts["total"] += 1
        counts[state] += 1
        if state == "online" and seen is not None:
            online_expiries.append(seen + _EXECUTOR_WINDOW)

    executors = []
    for class_id in _EXECUTOR_CLASSES:
        online_nodes = sum(
            1 for _worker, labels, state, _seen in rows
            if state == "online" and _reports_adapter(labels, class_id)
        )
        last_report = _latest_valid_report(
            [(worker, labels, seen) for worker, labels, _state, seen in rows],
            current,
            class_id,
        )
        if not rows:
            state, reason = "unconfigured", "no_registration"
        elif online_nodes:
            state, reason = "online", None
        else:
            state, reason = "partial", _partial_reason(rows, class_id)
        executors.append({
            "id": class_id,
            "state": state,
            "reason": reason,
            "online_nodes": online_nodes,
            "last_report_at": last_report.isoformat() if last_report is not None else None,
        })

    valid_until = current + _EXECUTOR_WINDOW
    if online_expiries:
        valid_until = min(valid_until, min(online_expiries))
    latest = _latest_valid_report(
        [(worker, labels, seen) for worker, labels, _state, seen in rows],
        current,
    )
    overall = ("unconfigured" if not rows
               else "online" if any(item["state"] == "online" for item in executors)
               else "partial")
    return {
        "checked_at": current.isoformat(),
        "valid_until": valid_until.isoformat(),
        "state": overall,
        "last_report_at": latest.isoformat() if latest is not None else None,
        "nodes": counts,
        "executors": executors,
    }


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
        if (set(data) != {"model", "confirm"} or data.get("confirm") != "test-and-select"
                or not cloud_route_id(data.get("model"))):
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
            return await run_in_threadpool(
                _manage_capability, app.state.ledger, manage_scope, command, action, slug, version, name,
                payload_hash, check_owner=check_owner,
            )
        except HTTPException:
            raise
        except IntegrityError:
            raise HTTPException(409, "请求已处理，请重新读取核对。") from None
        except (SQLAlchemyError, LedgerError, OSError, ValueError, TypeError, KeyError, RecursionError):
            raise HTTPException(503, "能力管理暂不可用，请稍后重试。") from None

    @app.get(_EXECUTOR_STATUS)
    def executor_status(request: Request):
        require_cloud_owner(request, settings)
        if request.scope.get("query_string") or request.url.query:
            raise HTTPException(400, "节点状态不接受查询参数。")
        try:
            return _executor_status_snapshot(app.state.ledger)
        except (SQLAlchemyError, OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
            raise HTTPException(503, "节点状态暂不可用，请稍后重试。") from None

    def daily_owner_check(device):
        def check_owner():
            if not device.active:
                raise HTTPException(403, "主人会话已失效。")
        return check_owner

    @app.post(_CLOUD_DAILY_SEND)
    async def daily_send(request: Request):
        device = require_cloud_owner(request, settings)
        check_owner = daily_owner_check(device)
        prefix = daily_api.cloud_owner_prefix_from_state(app.state)
        _daily_intent(request)
        _daily_query(request)
        _daily_json_type(request)
        data = await _daily_json(request)
        check_owner()
        try:
            question = daily_api.CloudQuestion.model_validate(data)
        except ValueError:
            raise HTTPException(422, "云端对话字段无效，且不接受任务、模型或渠道字段。") from None
        sid = daily_api.cloud_thread_session(prefix, question.thread)
        return await daily_api.ask_daily(app.state.ledger, app.state.runner, app.state.bus,
                                         settings, sid, question, check_owner=check_owner)

    @app.post(_CLOUD_DAILY_STOP)
    async def daily_stop(request: Request):
        device = require_cloud_owner(request, settings)
        check_owner = daily_owner_check(device)
        prefix = daily_api.cloud_owner_prefix_from_state(app.state)
        _daily_intent(request)
        _daily_query(request)
        _daily_json_type(request)
        data = await _daily_json(request)
        check_owner()
        try:
            stop = daily_api.CloudStop.model_validate(data)
        except ValueError:
            raise HTTPException(422, "云端停止请求字段无效，且不接受任务、模型或渠道字段。") from None
        sid = daily_api.cloud_thread_session(prefix, stop.thread)
        return await daily_api.stop_daily(app.state.ledger, app.state.runner, app.state.bus, sid,
                                          stop.turn_id, check_owner=check_owner)

    @app.post(_CLOUD_DAILY_ATTACHMENTS)
    async def daily_attachment(request: Request):
        device = require_cloud_owner(request, settings)
        check_owner = daily_owner_check(device)
        prefix = daily_api.cloud_owner_prefix_from_state(app.state)
        _daily_intent(request)
        _daily_query(request)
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
        sid = daily_api.cloud_thread_session(prefix, thread)
        return await daily_api.save_attachment(app.state.ledger, settings, sid, body,
                                               unquote(names[0]), images_only=True, check_owner=check_owner)

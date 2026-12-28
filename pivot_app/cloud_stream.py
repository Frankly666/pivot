from __future__ import annotations
import json, re, secrets
from datetime import UTC, datetime, timedelta
from typing import Any
import httpx
from fastapi import HTTPException
from sqlalchemy import select, text
from pivot_app.local_worker import target_gateway
from pivot_app.api.capability_routes import _library
from pivot_app.api.capability_drafts import MAX_CAPABILITY_VERSION, _capability_version_ceiling, _save_capability_version
from pivot_app.capabilities import catalog as builtin_catalog
from pivot_app.executor_catalog import ALL_EXECUTOR_IDS, DEFAULT_EXECUTORS
from pivot_ledger import schema as S
from pivot_ledger.equipment import CAPABILITY_NS, capability_key
from pivot_ledger.placement import executor_available
from pivot_ledger.redact import has_credential
from pivot_ledger.types import utcnow
PROBE_REASON_CODES = frozenset({"timeout", "gateway_unavailable", "upstream_rejected", "not_event_stream",
    "too_large", "invalid_stream", "model_mismatch", "unsupported_content", "incomplete_answer", "answer_mismatch"})
_PROBE_HTTP_TIMEOUT = 30
_PROBE_TOTAL_TIMEOUT = 36
_PROBE_MAX_BYTES = 32768
_BLOCK_VALIDATORS = { "text": lambda block: block.get("text") == "", "thinking": lambda block: isinstance(block.get("thinking"), str)
    and ("signature" not in block or isinstance(block["signature"], str)), "redacted_thinking": lambda block: isinstance(block.get("data"), str), }
class ProbeError(ValueError):
    def __init__(self, code: str):
        if code not in PROBE_REASON_CODES:
            code = "invalid_stream"
        super().__init__(code)
        self.code = code
_need = lambda condition, code="invalid_stream": None if condition else (_ for _ in ()).throw(ProbeError(code))
_reject_json_constant = lambda _value: (_ for _ in ()).throw(ValueError("invalid JSON constant"))
def _need_all(*checks):
    for condition, code in checks:
        _need(condition, code)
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
    _need(event and data)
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
        _need(len(lines) >= 3 and opener.startswith("```") and opener[3:].strip() in ("", "json") and lines[-1].strip() == "```", "answer_mismatch")
        value = "\n".join(lines[1:-1]).strip()
    try:
        answer = _object(value)
    except (ValueError, RecursionError):
        raise ProbeError("answer_mismatch") from None
    _need(answer == challenge, "answer_mismatch")
class _StreamChecker:
    def __init__(self, model: str) -> None:
        self.model, self.phase, self.blocks = model, "start", 0
        self.active: tuple[int, str] | None = None
        self.text_seen = self.text_complete = False
        self.chunks: list[str] = []
    def _on_message_start(self, payload: dict) -> None:
        message = payload.get("message")
        _need(self.phase == "start" and isinstance(message, dict))
        _need(message.get("model") == self.model, "model_mismatch")
        _need(message.get("role") == "assistant" and message.get("type") == "message" and message.get("content") == [])
        self.phase = "blocks"
    def _on_block_start(self, payload: dict) -> None:
        index, block = payload.get("index"), payload.get("content_block")
        _need(self.phase == "blocks" and self.active is None and type(index) is int and index == self.blocks and isinstance(block, dict))
        kind = block.get("type")
        _need(isinstance(kind, str))
        _need(kind in _BLOCK_VALIDATORS, "unsupported_content")
        _need_all((not self.text_seen, "unsupported_content"), (_BLOCK_VALIDATORS[kind](block), "invalid_stream"))
        if kind == "text":
            self.text_seen = True
        self.active = (index, kind)
        self.blocks += 1
    def _on_block_delta(self, payload: dict) -> None:
        index, delta = payload.get("index"), payload.get("delta")
        _need(self.phase == "blocks" and self.active is not None and type(index) is int and index == self.active[0] and isinstance(delta, dict))
        kind = delta.get("type")
        _need(isinstance(kind, str))
        if self.active[1] == "text":
            _need_all((kind == "text_delta", "unsupported_content"), (isinstance(delta.get("text"), str), "invalid_stream"))
            self.chunks.append(delta["text"])
        elif self.active[1] == "thinking":
            _need(kind in ("thinking_delta", "signature_delta"), "unsupported_content")
            _need(isinstance(delta.get("thinking" if kind == "thinking_delta" else "signature"), str))
        else:
            raise ProbeError("unsupported_content")
    def _on_block_stop(self, payload: dict) -> None:
        index = payload.get("index")
        _need(self.phase == "blocks" and self.active is not None and type(index) is int and index == self.active[0])
        if self.active[1] == "text":
            self.text_complete = True
        self.active = None
    def _on_message_delta(self, payload: dict) -> None:
        delta = payload.get("delta")
        _need(self.phase == "blocks" and self.active is None and isinstance(delta, dict))
        _need(delta.get("stop_reason") == "end_turn" and self.text_complete, "incomplete_answer")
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
        _need(payload.get("type") == event and self.phase != "stopped")
        if event == "ping":
            return
        if event == "error":
            raise ProbeError(_stream_error_code(payload))
        handlers = { "message_start": self._on_message_start, "content_block_start": self._on_block_start, "content_block_delta": self._on_block_delta,
            "content_block_stop": self._on_block_stop, "message_delta": self._on_message_delta, }
        if event in handlers:
            handlers[event](payload)
        elif event == "message_stop":
            if self.phase != "delta":
                raise ProbeError("invalid_stream")
            self.phase = "stopped"
        else:
            raise ProbeError("invalid_stream")
def _check_stream(raw: bytes, model: str, challenge: dict) -> None:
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
    data = {"model": model, "stream": True, "max_tokens": 512,
            "messages": [{"role": "user", "content": "Return only this exact JSON object: " + json.dumps(challenge)}]}
    headers = {"Authorization": "Bearer " + settings.model_api_key, "anthropic-version": "2023-06-01",
               "accept": "text/event-stream", "accept-encoding": "identity"}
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

_INTRANET_SOURCE = "intranet-http"
_CAPABILITY_SOURCES = frozenset({"builtin", "user", _INTRANET_SOURCE})
_CAPABILITY_TIERS = frozenset({"readonly", "worktree", "external"})
_SLUG, _CATALOG_SLUG = re.compile(r"[a-z][a-z0-9-]{1,39}"), re.compile(r"[a-z][a-z0-9-]{0,63}")
_VERSION, _SHA256 = re.compile(r"[1-9][0-9]{0,8}"), re.compile(r"[0-9a-f]{64}")
_DISPLAY_SECRET = re.compile( r"(?:password|passwd|token|secret|api[_-]?key|authorization|cookie|口令|密码|密钥|令牌)['\"]?\s*[:=：]"
    r"|\b[A-Z0-9_]*(?:TOKEN|PASSWORD|PASSWD|SECRET|API_KEY)[A-Z0-9_]*\s*[:=]"
    r"|(?:bearer|basic)\s+\S+|-----BEGIN [A-Z ]*PRIVATE KEY-----|[a-z][a-z0-9+.-]*://", re.I, )
_DISPLAY_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")
def _invalid(condition: bool) -> None:
    if condition: raise ValueError
def _display_text(value: Any, fallback: str, limit: int) -> str:
    if not isinstance(value, str): return fallback
    value = value.strip()
    return fallback if (not value or len(value) > limit * 4 or _DISPLAY_CONTROL.search(value)
                        or _DISPLAY_SECRET.search(value) or has_credential(value)) else value[:limit]
def _strict_name(value: Any) -> str:
    if not isinstance(value, str): raise ValueError
    value = value.strip()
    _invalid(not value or len(value) > 60 or _DISPLAY_CONTROL.search(value) or "<" in value
             or ">" in value or _DISPLAY_SECRET.search(value) or has_credential(value))
    return value
def _eligible_managed_skill(value: dict[str, Any]) -> bool:
    eligible = ( value.get("kind") == "skill" and value.get("source") == _INTRANET_SOURCE
        and value.get("access_tier") == "readonly" and value.get("auto_attach") is False
        and type(value.get("enabled")) is bool and type(value.get("version")) is int and value["version"] >= 1 )
    return eligible
def _base_capability(record: dict[str, Any], *, installed: bool = False) -> dict[str, Any]:
    slug, enabled = record["slug"], bool(record.get("enabled", False)) if installed else False
    return { "kind": record["kind"], "slug": slug, "name": _display_text(record.get("name"), slug, 60),
        "summary": _display_text(record.get("summary"), "", 200), "status": "installed" if installed else "available", "enabled": enabled,
        "auto_attach": bool(record.get("auto_attach", False)) if installed else False,
        "installed": installed, "access_tier": record.get("access_tier", "readonly"),
        "source": record.get("source", "builtin"), "version": record.get("version", ""), "allowed_actions": [], "executable": False, }
def _workspace_capability(record: dict[str, Any], *, can_manage: bool) -> dict[str, Any] | None:
    kind, slug = record.get("kind"), record.get("slug")
    if kind not in {"skill", "mcp", "tool"} or not isinstance(slug, str) or not _SLUG.fullmatch(slug):
        return None
    source = record.get("source") if record.get("source") in _CAPABILITY_SOURCES else "unknown"
    tier = record.get("access_tier") if record.get("access_tier") in _CAPABILITY_TIERS else "readonly"
    enabled = bool(record.get("enabled", False))
    actions = ["rename", "disable" if enabled else "enable", "delete"] if can_manage and _eligible_managed_skill(record) else []
    servers = record.get("mcp")
    executable = kind == "tool" or (kind == "mcp" and isinstance(servers, dict)
        and any(isinstance(server, dict) and server.get("type") == "stdio" for server in servers.values()))
    item = _base_capability({**record, "kind": kind, "slug": slug, "source": source, "access_tier": tier}, installed=True)
    item.update({ "status": "enabled" if enabled else "disabled", "auto_attach": bool(record.get("auto_attach", False)),
        "version": str(record.get("version")) if type(record.get("version")) is int and record.get("version") >= 1 else "",
        "allowed_actions": actions, "executable": executable, })
    return item
def _catalog_capability(entry: dict[str, Any], installed: dict[str, Any] | None) -> dict[str, Any] | None:
    if entry.get("kind") != "skill" or not isinstance(entry.get("slug"), str) or not _CATALOG_SLUG.fullmatch(entry["slug"]): return None
    version = entry.get("sha256") if isinstance(entry.get("sha256"), str) and _SHA256.fullmatch(entry["sha256"]) else ""
    item = _base_capability({**entry, "version": version, "source": "builtin", "access_tier": "readonly"}, installed=installed is not None)
    return item
def _capability_snapshot(ledger, plugins, *, can_manage: bool) -> dict[str, Any]:
    rows, catalog = _library(ledger), []
    by_key = {key: value for key, value in rows if isinstance(value, dict)}
    workspace = [item for _, value in rows if isinstance(value, dict) and (item := _workspace_capability(value, can_manage=can_manage)) is not None]
    for entry in builtin_catalog(plugins):
        if isinstance(entry, dict):
            slug = entry.get("slug")
            item = _catalog_capability(entry, by_key.get(capability_key("skill", slug)) if isinstance(slug, str) else None)
            if item is not None: catalog.append(item)
    return {"catalog": catalog, "workspace": workspace, "can_manage": can_manage, "can_draft": can_manage}
def _manage_fields(body: dict[str, Any]) -> tuple[str, str, str, str, str | None]:
    action, kind, slug, version = (body.get(key) for key in ("action", "kind", "slug", "version"))
    _invalid(not isinstance(action, str) or action not in {"rename", "enable", "disable", "delete"} or not isinstance(kind, str))
    if kind != "skill":
        if kind in {"mcp", "tool", "plugin"}:
            raise HTTPException(403, "仅支持管理内网发布的只读 Skill。")
        raise ValueError
    _invalid(not isinstance(slug, str) or not _SLUG.fullmatch(slug) or not isinstance(version, str) or not _VERSION.fullmatch(version))
    common = {"action", "kind", "slug", "version"}
    if action == "rename":
        _invalid(set(body) != common | {"name"})
        name = _strict_name(body.get("name"))
    elif action in {"enable", "disable"}:
        _invalid(set(body) != common)
        name = None
    else:
        _invalid(set(body) != common | {"confirm"} or body.get("confirm") is not True)
        name = None
    return action, kind, slug, version, name
def _apply_managed_skill_action(db, row, value: dict[str, Any], action: str, slug: str, name: str | None, next_version: int, now) -> dict[str, Any]:
    if action == "delete":
        db.delete(row)
        return {"state": "deleted", "kind": "skill", "slug": slug, "version": str(next_version), "capability": None}
    updated = {**value, **({"name": name} if action == "rename" else {"enabled": action == "enable"}), "version": next_version, "updated_at": now.isoformat()}
    row.value, row.updated_at = updated, now
    capability = _workspace_capability(updated, can_manage=True)
    if capability is None: raise HTTPException(403, "仅支持管理内网发布的只读 Skill。")
    return {"state": "managed", "kind": "skill", "slug": slug, "version": str(next_version), "capability": capability}
def _replay_managed_command(prior, payload_hash: str, action: str, guard) -> tuple[dict[str, Any] | None, HTTPException | None]:
    guard()
    saved = dict(prior.result or {})
    if saved.get("payload_hash") != payload_hash or saved.get("action") != action: return None, HTTPException(409, "该命令标识已用于其他管理请求。")
    if not isinstance(saved.get("response"), dict): return None, HTTPException(409, "该命令已处理，请重新读取工作台。")
    guard()
    return saved["response"], None
def _manage_capability( ledger, scope: str, command: str, action: str, slug: str, version: str, name: str | None, payload_hash: str, *, check_owner=None,
) -> dict[str, Any]:
    key, guard, conflict, response = capability_key("skill", slug), check_owner or (lambda: None), None, None
    with ledger._tx() as db:
        guard()
        db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:s, 0))"), {"s": f"{scope}:{command}"})
        guard()
        prior = db.get(S.Idempotency, (scope, command))
        if prior is not None:
            response, conflict = _replay_managed_command(prior, payload_hash, action, guard)
        else:
            db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:s, 0))"), {"s": CAPABILITY_NS})
            guard()
            row = db.execute(select(S.Setting).where(S.Setting.namespace == CAPABILITY_NS, S.Setting.key == key).with_for_update()).scalar_one_or_none()
            guard()
            value = dict(row.value or {}) if row is not None else {}
            if row is None:
                conflict = HTTPException(404, "未找到对应的内网发布 Skill。")
            elif not _eligible_managed_skill(value):
                conflict = HTTPException(403, "仅支持管理内网发布的只读 Skill。")
            else:
                current = value["version"]
                version_row, highest, reused = _capability_version_ceiling(db, scope, key, slug, current)
                now = utcnow()
                if reused:
                    if highest >= MAX_CAPABILITY_VERSION:
                        conflict = HTTPException(409, "能力版本已耗尽，无法继续操作。")
                    else:
                        guard()
                        row.value = {**value, "version": highest + 1}
                        _save_capability_version(db, version_row, key, highest + 1, now)
                        db.flush()
                        guard()
                        conflict = HTTPException(409, "能力记录已更新，请重新读取后再试。")
                elif str(current) != version or highest >= MAX_CAPABILITY_VERSION:
                    conflict = HTTPException( 409, "能力记录已更新，请重新读取后再试。" if str(current) != version else "能力版本已耗尽，无法继续操作。", )
                else:
                    next_version = highest + 1
                    guard()
                    response = _apply_managed_skill_action(db, row, value, action, slug, name, next_version, now)
                    _save_capability_version(db, version_row, key, next_version, now)
                    db.add(S.Idempotency(scope=scope, key=command, result={"payload_hash": payload_hash, "action": action, "response": response}, created_at=now))
                    db.flush()
                    guard()
    if conflict is not None: raise conflict
    return response
_EXECUTOR_CLASSES = DEFAULT_EXECUTORS.ids()
_EXECUTOR_WINDOW = timedelta(seconds=90)
def _utc_value(value) -> datetime | None:
    if not isinstance(value, datetime): return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
def _node_state(worker, labels: dict, now: datetime):
    if worker.revoked: return "revoked"
    if worker.paused: return "paused"
    seen = _utc_value(worker.last_seen_at)
    if seen is None or seen > now or now - seen > _EXECUTOR_WINDOW: return "pending_report" if seen is None else "stale"
    if labels.get("coordinator_v1") is not True: return "pending_report"
    return "online" if any(executor_available(labels.get(f"executor:{class_id}")) for class_id in ALL_EXECUTOR_IDS) else "unclassified"
def _latest_valid_report(rows, now: datetime, class_id: str | None = None) -> datetime | None:
    latest = max( (seen for worker, labels, seen in rows if not worker.revoked and seen is not None and seen <= now
         and labels.get("coordinator_v1") is True and (class_id is None or executor_available(labels.get(f"executor:{class_id}")))), default=None, )
    return latest
def _partial_reason(rows, class_id: str) -> str:
    active = [row for row in rows if not row[0].revoked]
    if not active: return "revoked"
    checks = ( ("paused", any(state == "paused" and executor_available(labels.get(f"executor:{class_id}")) for _w, labels, state, _s in active)),
        ("missing_adapter", any(state in ("online", "unclassified") for _w, _l, state, _s in active)),
        ("pending_report", any(state == "pending_report" for _w, _l, state, _s in active)), ("stale", any(state == "stale" for _w, _l, state, _s in active)), )
    return next((reason for reason, matched in checks if matched), "revoked")
def _executor_class_entry(rows: list, current: datetime, class_id: str) -> dict:
    online_nodes = sum(1 for _w, labels, state, _s in rows if state == "online" and executor_available(labels.get(f"executor:{class_id}")))
    last_report = _latest_valid_report(((w, labels, seen) for w, labels, _st, seen in rows), current, class_id)
    state, reason = (("unconfigured", "no_registration") if not rows else ("online", None) if online_nodes else ("partial", _partial_reason(rows, class_id)))
    return {"id": class_id, "state": state, "reason": reason, "online_nodes": online_nodes, "last_report_at": last_report.isoformat() if last_report else None}
def _executor_status_snapshot(ledger, *, now: datetime | None = None) -> dict:
    current = _utc_value(now) or utcnow()
    with ledger.readonly() as db:
        workers = list(db.scalars(select(S.Worker).order_by(S.Worker.created_at, S.Worker.id)))
    rows = [(worker, labels, _node_state(worker, labels, current), _utc_value(worker.last_seen_at))
            for worker in workers for labels in ((worker.labels if isinstance(worker.labels, dict) else {}),)]
    counts = { "total": len(rows), **{state: sum(item[2] == state for item in rows)
           for state in ("online", "pending_report", "stale", "paused", "revoked", "unclassified")}, }
    expiries = [seen + _EXECUTOR_WINDOW for _w, _labels, state, seen in rows if state == "online" and seen is not None]
    executors = [_executor_class_entry(rows, current, class_id) for class_id in _EXECUTOR_CLASSES]
    valid_until = min(current + _EXECUTOR_WINDOW, min(expiries)) if expiries else current + _EXECUTOR_WINDOW
    latest = _latest_valid_report(((w, labels, seen) for w, labels, _state, seen in rows), current)
    overall = "unconfigured" if not rows else ("online" if any(item["state"] == "online" for item in executors) else "partial")
    return { "checked_at": current.isoformat(), "valid_until": valid_until.isoformat(),
        "state": overall, "last_report_at": latest.isoformat() if latest else None, "nodes": counts, "executors": executors, }

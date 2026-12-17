"""Owner-scoped proposals. Nothing here registers a plugin or executes an installer."""
from __future__ import annotations

import json
import re
import secrets
import threading
import time
from typing import Any, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request, Response
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from pivot_app.api.capability_drafts import _check_name, _publish, _save
from pivot_app.api.draft_input import DraftRequest, PublishSkill, ToolDraft, parse_draft
from pivot_app.api.workflow_imports import _stored, private_namespace
from pivot_app.plugin import PluginRegistry
from pivot_app.settings import AppSettings
from pivot_ledger import Ledger, LedgerError, schema as S
from pivot_ledger.redact import redact_payload
from pivot_ledger.types import canonical_json, sha256_text, utcnow

_ACTION = Literal["preview", "confirm", "list", "publish-skill"]
_NAME = re.compile(r"[a-z][a-z0-9-]{0,47}")
_URL = re.compile(r"https://(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}(?:/[a-z0-9_-]{1,32}){0,5}/?")
_UNSAFE = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u202a-\u202e\u2066-\u2069]|"
    r"(?:password|passwd|token|secret|api[_-]?key|authorization|cookie|口令|密码|密钥|令牌)['\"]?\s*[:=：]|"
    r"(?:bearer|basic)\s+\S+|https?://[^\s/]*@|(?:^|\n)\s*(?:command|env|headers|hooks|allowed-tools|scripts?)\s*:|"
    r"(?:^|\n)\s*(?:~{3}|`{3}|#!|---)|<(?:script|iframe)\b", re.I
)


def _unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError
    return dict(pairs)


async def _body(request: Request) -> dict:
    if request.headers.getlist("content-type") != ["application/json"]:
        raise HTTPException(415, "需要 JSON。")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > 16384:
            raise HTTPException(413, "草稿过大。")
        data.extend(chunk)
    body = json.loads(data.decode(), object_pairs_hook=_unique)
    if not isinstance(body, dict):
        raise ValueError
    return body


def _draft(body: dict) -> dict:
    if set(body) != {"kind", "name", "spec"} or redact_payload(body) != body:
        raise ValueError
    kind, name, spec = body["kind"], body["name"], body["spec"]
    if (not isinstance(name, str) or not _NAME.fullmatch(name) or not isinstance(spec, dict)
            or not isinstance(kind, str) or not spec):
        raise ValueError
    for value in spec.values():
        if not isinstance(value, str) or not value.strip() or _UNSAFE.search(value):
            raise ValueError
        value.encode()
    if kind == "plugin":
        try:
            from pivot_app.plugin_drafts import build_plugin_draft
        except ImportError:
            raise HTTPException(503, "缺少插件草稿模块。") from None
        spec = build_plugin_draft(name, spec)
    elif kind == "mcp":
        if set(spec) != {"url"} or not _URL.fullmatch(spec["url"]):
            raise ValueError
        host = urlsplit(spec["url"]).hostname or ""
        if len(host) > 253 or host.endswith((".localhost", ".local", ".internal", ".lan", ".arpa", ".onion")):
            raise ValueError
    elif kind == "skill":
        if set(spec) != {"content"}:
            raise ValueError
    elif kind == "tool":
        if set(spec) != {"summary"} or len(spec["summary"]) > 300:
            raise ValueError
    else:
        raise ValueError
    return dict(kind=kind, name=name, spec=spec, enabled=False, auto_attach=False, access_tier="readonly")


def _prepare(body):
    draft = _draft(body)
    kind, name, spec = draft["kind"], draft["name"], draft["spec"]
    if kind in {"skill", "mcp"}:
        if kind == "skill" and name in ("capability-install", "plugin-author"):
            raise HTTPException(409, "与内置技能重名，不会覆盖。")
        content = spec["content"] if kind == "skill" else canonical_json({"mcpServers": {name: spec}})
        item = parse_draft(DraftRequest(kind=kind, slug=name, name=name, content=content))
        return draft, item, item.sha256
    return draft, None, sha256_text(canonical_json(draft))


def _as_command(value):
    item = ToolDraft.model_validate(value)
    spec = ({"content": item.content} if item.kind == "skill"
            else json.loads(item.content)["mcpServers"][item.slug])
    return dict(kind=item.kind, name=item.slug, spec=spec, enabled=False, auto_attach=False,
                access_tier="readonly", sha256=item.sha256)


def _available(db, plugins, namespace, draft):
    kind, name = draft["kind"], draft["name"]
    key = f"{kind}:{name}"
    if ((kind == "plugin" and plugins.exists(name)) or db.get(S.Setting, ("capability", key))
            or db.get(S.Setting, (namespace, key))):
        raise HTTPException(409, "已有同名项目，不会覆盖。")
    return key


def register_conversation_drafts(router: APIRouter, ledger: Ledger, cfg: AppSettings, plugins: PluginRegistry):
    # Process-local, short lived, read-only previews. A restart invalidates all tickets.
    pending: dict[str, tuple[float, str, dict, str]] = {}
    lock = threading.Lock()

    def process(action, namespace, designs, body):
        if action == "preview":
            draft, item, digest = _prepare(body)
            with ledger.readonly() as db:
                if item is None:
                    _available(db, plugins, designs, draft)
                elif _check_name(db, namespace, plugins, item):
                    raise HTTPException(409, "已有同名私有草稿，不会覆盖。")
            with lock:
                now = time.monotonic()
                for token in [k for k, v in pending.items() if v[0] <= now]:
                    pending.pop(token)
                if len(pending) >= 64:
                    raise HTTPException(429, "预览过多，请稍后重试。")
                token = secrets.token_urlsafe(24)
                pending[token] = (now + 300, namespace, body, digest)
            return dict(state="preview", id=token, sha256=digest, draft=draft, expires_in=300)
        if action == "list" and not body:
            library = [_as_command(row) for row in _stored(ledger, namespace)]
            return {"drafts": library + _stored(ledger, designs)}
        digest = body.get("sha256")
        if not isinstance(digest, str) or not re.fullmatch("[a-f0-9]{64}", digest):
            raise ValueError
        if action == "confirm" and set(body) == {"id", "sha256"} and isinstance(body["id"], str):
            with lock:
                ticket = pending.get(body["id"])
                if not ticket or ticket[0] <= time.monotonic() or ticket[1] != namespace or ticket[3] != digest:
                    raise HTTPException(409, "预览已过期或不匹配，请重新预览。")
                pending.pop(body["id"])
            draft, item, current = _prepare(ticket[2])
            if current != digest:
                raise HTTPException(409, "草稿已变化。")
            if item is not None:
                _save(ledger, namespace, plugins, item, create_only=True)
            else:
                # The typed ToolDraft library cannot store plugin designs or tool descriptions.
                with ledger._tx() as db:
                    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:ns, 0))"), {"ns": designs})
                    key = _available(db, plugins, designs, draft)
                    existing = db.scalars(select(S.Setting.key).where(S.Setting.namespace == designs).limit(64))
                    if len(existing.all()) >= 64:
                        raise HTTPException(409, "私有库已满。")
                    db.add(S.Setting(namespace=designs, key=key,
                                     value={**draft, "sha256": digest}, updated_at=utcnow()))
            return dict(state="private", sha256=digest, enabled=False)
        if (action == "publish-skill" and set(body) == {"name", "sha256", "confirm"}
                and body["confirm"] is True and isinstance(body["name"], str) and _NAME.fullmatch(body["name"])):
            if body["name"] in ("capability-install", "plugin-author"):
                raise HTTPException(409, "与内置技能重名，不会覆盖。")
            published = _publish(ledger, cfg, plugins, namespace,
                                 PublishSkill(slug=body["name"], sha256=digest, confirm=True))
            # The confirmation pins the original draft, not the content-only artifact hash.
            return dict(state="workspace", sha256=digest, enabled=published["enabled"])
        raise ValueError

    @router.post("/capability-drafts/{action}", response_model=dict[str, Any])
    async def capability_drafts(action: _ACTION, request: Request, response: Response):
        if (request.url.query or len(request.headers.getlist("host")) != 1
                or len(request.headers.getlist("origin")) != 1
                or request.headers.getlist("sec-fetch-site") not in ([], ["same-origin"])):
            raise HTTPException(403, "请从同源工作台进入。")
        namespace = private_namespace(request, response, cfg, "toolbox")
        designs = private_namespace(request, response, cfg, "designs")
        try:
            body = await _body(request)
            return await run_in_threadpool(process, action, namespace, designs, body)
        except (ValueError, RecursionError):
            raise HTTPException(422, "草稿或确认格式无效；请移除凭据、命令和不支持的字段。") from None
        except IntegrityError:
            raise HTTPException(409, "已有同名项目，不会覆盖。") from None
        except (KeyError, LedgerError, OSError, SQLAlchemyError):
            raise HTTPException(503, "私有库暂不可用，请刷新核对。") from None

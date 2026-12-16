"""Owner-scoped proposals. Nothing here registers a plugin or executes an installer."""
from __future__ import annotations

import hmac
import json
import re
import secrets
import threading
import time
from typing import Any, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from pivot_app.plugin import PluginRegistry
from pivot_app.settings import AppSettings
from pivot_ledger import Ledger, schema as S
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


def _owner(request: Request, cfg: AppSettings) -> tuple[str, str]:
    # A trusted ingress authenticates the owner, strips client assertions and
    # supplies an opaque session id plus the server-side secret on this path only.
    # Neither an Origin, a chat peer id nor a Magpie cookie is authentication.
    headers, origin = request.headers, cfg.public_origin
    target = urlsplit(origin)
    if (not target.hostname or target.scheme not in ("http", "https") or target.username is not None
            or origin != f"{target.scheme}://{target.netloc}" or headers.getlist("host") != [target.netloc]
            or headers.getlist("origin") != [origin] or headers.getlist("sec-fetch-site") not in ([], ["same-origin"])
            or request.url.query):
        raise HTTPException(403, "请从受信任的同源工作台进入。")
    session = headers.getlist("x-pivot-owner-session")
    supplied = headers.getlist("x-admin-token")
    secret = cfg.admin_token.encode()
    if (len(secret) < 32 or len(supplied) != 1 or not hmac.compare_digest(secret, supplied[0].encode())
            or len(session) != 1 or not re.fullmatch(r"[A-Za-z0-9_-]{8,128}", session[0])):
        raise HTTPException(401, "需要已验证的主人会话，请勿在对话中输入凭据。")
    namespace = "draft_" + hmac.digest(secret, b"pivot/private-library/v1", "sha256").hex()[:48]
    return namespace, hmac.digest(secret, session[0].encode(), "sha256").hex()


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


def _available(db, plugins, namespace, draft):
    kind, name = draft["kind"], draft["name"]
    key = f"{kind}:{name}"
    collision = kind == "plugin" and plugins.exists(name)
    if kind == "skill":
        collision = name in ("capability-install", "plugin-author")
        for plugin in plugins.names():
            loaded = plugins.get(plugin)
            if loaded and any(name in (slug, f"{plugin}--{slug}") for slug in loaded.manifest.skills):
                collision = True
    if (collision or db.get(S.Setting, ("capability", key))
            or namespace and db.get(S.Setting, (namespace, key))):
        raise HTTPException(409, "已有同名项目，不会覆盖。")
    return key


def _insert(db, namespace, key, value):
    db.add(S.Setting(namespace=namespace, key=key, value=value, updated_at=utcnow()))


def register_capability_routes(router: APIRouter, ledger: Ledger, cfg: AppSettings, plugins: PluginRegistry):
    # Process-local, short lived, read-only previews. A restart invalidates all tickets.
    pending: dict[str, tuple[float, str, dict, str]] = {}
    lock = threading.Lock()

    def process(action, namespace, session, body):
        if action == "preview":
            draft = _draft(body)
            with ledger.readonly() as db:
                _available(db, plugins, namespace, draft)
            digest = sha256_text(canonical_json(draft))
            with lock:
                now = time.monotonic()
                for token in [k for k, v in pending.items() if v[0] <= now]:
                    pending.pop(token)
                if len(pending) >= 64:
                    raise HTTPException(429, "预览过多，请稍后重试。")
                token = secrets.token_urlsafe(24)
                pending[token] = (now + 300, session, body, digest)
            return dict(state="preview", id=token, sha256=digest, draft=draft, expires_in=300)
        if action == "list" and not body:
            with ledger.readonly() as db:
                rows = db.scalars(select(S.Setting).where(S.Setting.namespace == namespace).order_by(S.Setting.key))
                return {"drafts": [row.value for row in rows]}
        digest = body.get("sha256")
        if not isinstance(digest, str) or not re.fullmatch("[a-f0-9]{64}", digest):
            raise ValueError
        if action == "confirm" and set(body) == {"id", "sha256"} and isinstance(body["id"], str):
            with lock:
                ticket = pending.get(body["id"])
                if not ticket or ticket[0] <= time.monotonic() or ticket[1] != session or ticket[3] != digest:
                    raise HTTPException(409, "预览已过期或不匹配，请重新预览。")
                pending.pop(body["id"])
            draft = _draft(ticket[2])
            if sha256_text(canonical_json(draft)) != digest:
                raise HTTPException(409, "草稿已变化。")
            with ledger._tx() as db:
                db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:ns, 0))"), {"ns": namespace})
                key = _available(db, plugins, namespace, draft)
                if len(db.scalars(select(S.Setting.key).where(S.Setting.namespace == namespace).limit(64)).all()) >= 64:
                    raise HTTPException(409, "私有库已满。")
                _insert(db, namespace, key, {**draft, "sha256": digest})
            return dict(state="private", sha256=digest, enabled=False)
        if (action == "publish-skill" and set(body) == {"name", "sha256", "confirm"}
                and body["confirm"] is True and isinstance(body["name"], str) and _NAME.fullmatch(body["name"])):
            name = body["name"]
            with ledger._tx() as db:
                row = db.get(S.Setting, (namespace, "skill:" + name), with_for_update=True)
                if row is None:
                    raise HTTPException(404, "未找到私有 Skill。")
                draft = _draft(dict(kind="skill", name=name, spec=row.value.get("spec")))
                if row.value != {**draft, "sha256": digest} or sha256_text(canonical_json(draft)) != digest:
                    raise HTTPException(409, "草稿已变化。")
                key = _available(db, plugins, None, draft)
                _insert(db, "capability", key, {**draft, "slug": name, "sha256": digest})
            return dict(state="workspace", sha256=digest, enabled=False)
        raise ValueError

    @router.post("/capability-drafts/{action}", response_model=dict[str, Any])
    async def capability_drafts(action: _ACTION, request: Request) -> JSONResponse:
        namespace, session = _owner(request, cfg)
        try:
            body = await _body(request)
            result = await run_in_threadpool(process, action, namespace, session, body)
            return JSONResponse(result, headers={"Cache-Control": "private, no-store"})
        except (ValueError, RecursionError):
            raise HTTPException(422, "草稿或确认格式无效；请移除凭据、命令和不支持的字段。") from None
        except IntegrityError:
            raise HTTPException(409, "已有同名项目，不会覆盖。") from None
        except SQLAlchemyError:
            raise HTTPException(503, "私有库暂不可用，请刷新核对。") from None

"""Owner-scoped proposals. Nothing here registers a plugin or executes an installer."""
from __future__ import annotations

import json
import re
import secrets
import threading
import time
from typing import Any, Literal, NamedTuple
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request, Response
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from pivot_app.api.capability_drafts import _check_name, _publish, _save
from pivot_app.api.draft_input import DraftRequest, PublishSkill, ToolDraft, _FIELD as _SKILL_FIELD, parse_draft
from pivot_app.api.workflow_imports import _stored, private_namespace
from pivot_app.plugin import PluginRegistry
from pivot_app.settings import AppSettings
from pivot_ledger import Ledger, LedgerError, schema as S
from pivot_ledger.redact import redact_payload
from pivot_ledger.types import canonical_json, sha256_text, utcnow

_ACTION = Literal["preview", "confirm", "list", "publish-skill"]
_COMMAND = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")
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


def _unsafe_skill(content: str) -> bool:
    lines = content.strip().splitlines()
    if not lines or lines[0].strip() != "---":
        return bool(_UNSAFE.search(content))
    try:
        end = lines.index("---", 1)
    except ValueError:
        return True
    fields = set()
    for line in lines[1:end]:
        match = _SKILL_FIELD.fullmatch(line)
        if not match or match[1] in fields or _UNSAFE.search(match[2]):
            return True
        fields.add(match[1])
    body = "\n".join(lines[end + 1:])
    return not body.strip() or bool(_UNSAFE.search(body))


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
    if kind == "skill":
        content = spec.get("content")
        if set(spec) != {"content"} or not isinstance(content, str) or not content.strip():
            raise ValueError
        content.encode()
        if _unsafe_skill(content):
            raise ValueError
    else:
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


class _Preview(NamedTuple):
    expires: float
    namespace: str
    command: str
    body: dict
    digest: str | None  # None = eligible Skill names/digests from a private list, never a draft.


def register_conversation_drafts(router: APIRouter, ledger: Ledger, cfg: AppSettings, plugins: PluginRegistry):
    # Process-local, short lived, read-only previews. A restart invalidates all tickets.
    pending: dict[str, _Preview] = {}
    lock = threading.Lock()

    def issue(namespace, command, body, digest):
        with lock:
            now = time.monotonic()
            for token in [k for k, v in pending.items() if v.expires <= now]:
                pending.pop(token)
            if len(pending) >= 64:
                raise HTTPException(429, "预览过多，请稍后重试。")
            token = secrets.token_urlsafe(24)
            pending[token] = _Preview(now + 300, namespace, command, body, digest)
            return token

    def consume(token, namespace, command, digest, *, skill=None):
        with lock:
            ticket = pending.get(token)
            if (not ticket or ticket.expires <= time.monotonic() or ticket.namespace != namespace
                    or ticket.command != command
                    or (skill is None and ticket.digest != digest)
                    or (skill is not None and (ticket.digest is not None or ticket.body.get(skill) != digest))):
                raise HTTPException(409, "预览已过期或不匹配，请重新预览。")
            return pending.pop(token).body

    def process(action, namespace, designs, body, command, check_owner, source):
        check_owner()
        if action == "preview":
            draft, item, digest = _prepare(body)
            check_owner()
            with ledger.readonly() as db:
                if item is None:
                    _available(db, plugins, designs, draft)
                elif _check_name(db, namespace, plugins, item):
                    raise HTTPException(409, "已有同名私有草稿，不会覆盖。")
            check_owner()
            token = issue(namespace, command, body, digest)
            check_owner()
            return dict(state="preview", id=token, sha256=digest, draft=draft, expires_in=300)
        if action == "list" and not body:
            library = [_as_command(row) for row in _stored(ledger, namespace)]
            designs_rows = _stored(ledger, designs)
            check_owner()
            result = {"drafts": library + designs_rows}
            if command:
                skills = {row["name"]: row["sha256"] for row in library if row["kind"] == "skill"}
                if skills:
                    result["id"] = issue(namespace, command, skills, None)
            check_owner()
            return result
        digest = body.get("sha256")
        if not isinstance(digest, str) or not re.fullmatch("[a-f0-9]{64}", digest):
            raise ValueError
        if action == "confirm" and set(body) == {"id", "sha256"} and isinstance(body["id"], str):
            check_owner()
            draft, item, current = _prepare(consume(body["id"], namespace, command, digest))
            if current != digest:
                raise HTTPException(409, "草稿已变化。")
            if item is not None:
                _save(ledger, namespace, plugins, item, create_only=True, before_write=check_owner)
            else:
                # The typed ToolDraft library cannot store plugin designs or tool descriptions.
                with ledger._tx() as db:
                    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:ns, 0))"), {"ns": designs})
                    check_owner()
                    key = _available(db, plugins, designs, draft)
                    existing = db.scalars(select(S.Setting.key).where(S.Setting.namespace == designs).limit(64))
                    if len(existing.all()) >= 64:
                        raise HTTPException(409, "私有库已满。")
                    check_owner()
                    db.add(S.Setting(namespace=designs, key=key,
                                     value={**draft, "sha256": digest}, updated_at=utcnow()))
                    db.flush()
                    check_owner()
            check_owner()
            return dict(state="private", sha256=digest, enabled=False)
        fields = {"name", "sha256", "confirm"}
        if command:
            fields.add("id")
        if (action == "publish-skill" and set(body) == fields
                and body["confirm"] is True and isinstance(body["name"], str) and _NAME.fullmatch(body["name"])):
            if body["name"] in ("capability-install", "plugin-author"):
                raise HTTPException(409, "与内置技能重名，不会覆盖。")
            check_owner()
            if command:
                if not isinstance(body["id"], str):
                    raise ValueError
                consume(body["id"], namespace, command, digest, skill=body["name"])
            check_owner()
            published = _publish(ledger, cfg, plugins, namespace,
                                 PublishSkill(slug=body["name"], sha256=digest, confirm=True),
                                 before_write=check_owner, source=source)
            check_owner()
            # The confirmation pins the original draft, not the content-only artifact hash.
            return dict(
                state="workspace",
                sha256=digest,
                content_sha256=published["sha256"],
                kind=published["kind"],
                slug=published["slug"],
                name=published["name"],
                enabled=published["enabled"],
                auto_attach=published["auto_attach"],
                access_tier=published["access_tier"],
                executable=published["executable"],
                source=published["source"],
            )
        raise ValueError

    @router.post("/capability-drafts/{action}", response_model=dict[str, Any])
    async def capability_drafts(action: _ACTION, request: Request, response: Response):
        if (request.url.query or len(request.headers.getlist("host")) != 1
                or len(request.headers.getlist("origin")) != 1
                or request.headers.getlist("sec-fetch-site") not in ([], ["same-origin"])):
            raise HTTPException(403, "请从同源工作台进入。")
        command, device = "", None

        def check_owner():
            if device is not None and not device.active:
                raise HTTPException(403, "主人会话已失效。")

        if cfg.cloud_origin:
            from pivot_cloud.auth import require_cloud_owner

            device = require_cloud_owner(request, cfg)
            check_owner()
            libraries = request.scope.get("pivot.intranet_drafts")
            command = request.headers.get("x-command-id", "")
            # Never authenticate by browser-provided IDs. The protected connector
            # reauthenticates on every request; this ID only binds the review pair.
            if (cfg.intranet_ingress_uid is None or not libraries
                    or request.headers.getlist("x-pivot-intent") != ["cloud"]
                    or request.headers.getlist("x-command-id") != [command] or not _COMMAND.fullmatch(command)):
                raise HTTPException(403, "请从受保护的内网主人入口重新预览。")
            namespace, designs = libraries
            source = "intranet-http"
            response.headers["Cache-Control"] = "private, no-store"
        else:
            namespace = private_namespace(request, response, cfg, "toolbox")
            designs = private_namespace(request, response, cfg, "designs")
            source = "user"
        try:
            body = await _body(request)
            check_owner()
            return await run_in_threadpool(process, action, namespace, designs, body, command, check_owner, source)
        except (ValueError, RecursionError):
            raise HTTPException(422, "草稿或确认格式无效；请移除凭据、命令和不支持的字段。") from None
        except IntegrityError:
            raise HTTPException(409, "已有同名项目，不会覆盖。") from None
        except (KeyError, LedgerError, OSError, SQLAlchemyError):
            raise HTTPException(503, "私有库暂不可用，请刷新核对。") from None

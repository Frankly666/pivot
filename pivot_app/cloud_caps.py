"""Cloud capability snapshot and intranet-managed skill mutation helpers."""

from __future__ import annotations

import re
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select, text

from pivot_app.api.capabilities import _library
from pivot_app.api.capability_drafts import (
    MAX_CAPABILITY_VERSION,
    _capability_version_ceiling,
    _save_capability_version,
)
from pivot_app.capabilities import catalog as builtin_catalog
from pivot_ledger import schema as S
from pivot_ledger.equipment import CAPABILITY_NS, capability_key
from pivot_ledger.redact import has_credential
from pivot_ledger.types import utcnow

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


def _display_text(value: Any, fallback: str, limit: int) -> str:
    if not isinstance(value, str):
        return fallback
    text_val = value.strip()
    if not text_val or len(text_val) > limit * 4:
        return fallback
    if _DISPLAY_CONTROL.search(text_val) or _DISPLAY_SECRET.search(text_val) or has_credential(text_val):
        return fallback
    return text_val[:limit]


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


def _apply_managed_skill_action(
    db, row, value: dict[str, Any], action: str, slug: str, name: str | None, next_version: int, now
) -> dict[str, Any]:
    if action == "rename":
        updated = {**value, "name": name, "version": next_version, "updated_at": now.isoformat()}
    elif action in ("enable", "disable"):
        updated = {**value, "enabled": action == "enable", "version": next_version, "updated_at": now.isoformat()}
    else:
        db.delete(row)
        return {"state": "deleted", "kind": "skill", "slug": slug, "version": str(next_version), "capability": None}
    row.value = updated
    row.updated_at = now
    capability = _workspace_capability(updated, can_manage=True)
    if capability is None:
        raise HTTPException(403, "仅支持管理内网发布的只读 Skill。")
    return {"state": "managed", "kind": "skill", "slug": slug, "version": str(next_version), "capability": capability}


def _replay_managed_command(prior, payload_hash: str, action: str, guard) -> tuple[dict[str, Any] | None, HTTPException | None]:
    guard()
    saved = dict(prior.result or {})
    if saved.get("payload_hash") != payload_hash or saved.get("action") != action:
        return None, HTTPException(409, "该命令标识已用于其他管理请求。")
    if not isinstance(saved.get("response"), dict):
        return None, HTTPException(409, "该命令已处理，请重新读取工作台。")
    guard()
    return saved["response"], None


def _manage_capability(ledger, scope: str, command: str, action: str, slug: str, version: str,
                       name: str | None, payload_hash: str, *, check_owner=None) -> dict[str, Any]:
    key, guard = capability_key("skill", slug), check_owner or (lambda: None)
    conflict: HTTPException | None = None
    response: dict[str, Any] | None = None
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
                    conflict = HTTPException(409, "能力记录已更新，请重新读取后再试。" if str(current) != version else "能力版本已耗尽，无法继续操作。")
                else:
                    next_version = highest + 1
                    guard()
                    result = _apply_managed_skill_action(db, row, value, action, slug, name, next_version, now)
                    _save_capability_version(db, version_row, key, next_version, now)
                    db.add(S.Idempotency(scope=scope, key=command, result={"payload_hash": payload_hash, "action": action, "response": result}, created_at=now))
                    db.flush()
                    guard()
                    response = result
    if conflict is not None:
        raise conflict
    return response

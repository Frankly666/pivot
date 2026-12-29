"""Multi-source Skill & MCP Marketplace Registry engine (zero-server & remote Hub ready)."""
from __future__ import annotations

import hashlib, json, os, re, time, uuid
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx
import yaml
from sqlalchemy import select

from pivot_app.capabilities import CapabilityStore, catalog as builtin_plugin_skills, install as install_cap, validate as validate_cap
from pivot_app.marketplace_assets import (
    MARKETPLACE_SOURCE_NS, _is_public_https_url, _safe_local_dir, local_items, parse_frontmatter,
)
from pivot_app.marketplace_publish import (
    delete_source_token, discover_local_skills, has_source_token, http_request_public, set_source_token,
)
from pivot_app.marketplace_builtin import BUILTIN_CATALOG_ID, BUILTIN_CATALOG_NAME, BUILTIN_MARKETPLACE_ITEMS, MARKETPLACE_CATEGORIES
from pivot_app.mcp_client import invalidate_mcp_cache
from pivot_app.marketplace_plugins import MARKETPLACE_PLUGIN_NS, install_marketplace_plugin
from pivot_ledger import LedgerError, schema as S
from pivot_ledger.equipment import CAPABILITY_NS, ACCESS_TIERS, capability_key, tier_rank
from pivot_ledger.types import utcnow

MARKETPLACE_POLICY_NS = "marketplace_policy"
_MAX_REMOTE_BYTES = 8 * 1024 * 1024
_CACHE_TTL_S = 300.0
_REMOTE_CACHE: dict[str, tuple[float, list[dict[str, Any]], str | None]] = {}
_CACHE_GEN: dict[str, int] = {}
_SLUG_RE = re.compile(r"^[a-z][a-z0-9-]{1,39}$")


def get_update_policy(ledger: Any) -> Literal["auto", "manual"]:
    row = ledger.get_setting(MARKETPLACE_POLICY_NS, "default")
    val = (row or {}).get("update_policy") if isinstance(row, dict) else None
    return "manual" if val == "manual" else "auto"


def set_update_policy(ledger: Any, policy: str) -> Literal["auto", "manual"]:
    # Unknown policy falls back to stricter "manual" (aligned with Orca update policy).
    normalized: Literal["auto", "manual"] = "auto" if policy == "auto" else "manual"
    ledger.upsert_setting(MARKETPLACE_POLICY_NS, "default", {"update_policy": normalized, "updated_at": utcnow().isoformat()})
    return normalized


def invalidate_source_cache(source_id: str) -> None:
    _CACHE_GEN[source_id] = _CACHE_GEN.get(source_id, 0) + 1
    _REMOTE_CACHE.pop(source_id, None)


def can_publish(settings: Any, src: dict[str, Any]) -> bool:
    return src.get("kind") == "local_dir" or (
        src.get("kind") == "http" and has_source_token(settings, str(src.get("id") or ""))
    )


def list_sources(ledger: Any) -> list[dict[str, Any]]:
    with ledger.readonly() as db:
        rows = db.scalars(select(S.Setting).where(S.Setting.namespace == MARKETPLACE_SOURCE_NS).order_by(S.Setting.key)).all()
    fields = ("id", "name", "kind", "location", "enabled", "created_at")
    return [{k: r.value[k] for k in fields if k in r.value} for r in rows]


def add_source(ledger: Any, settings: Any, *, name: str, kind: Literal["http", "local_dir"],
               location: str, publish_token: str = "") -> dict[str, Any]:
    clean_name = name.strip()[:48]
    if kind not in ("http", "local_dir"):
        raise LedgerError("invalid_source", "目录源类型无效。", status=422)
    if not clean_name:
        raise LedgerError("invalid_source", "请填写目录源名称。", status=422)
    clean_loc = _is_public_https_url(location) if kind == "http" else str(_safe_local_dir(settings, location))
    if kind == "local_dir" and not Path(clean_loc).is_dir():
        raise LedgerError("invalid_source", f"目录不存在：{clean_loc}", status=422)
    source_id = "src_" + uuid.uuid4().hex[:10]
    record = {"id": source_id, "name": clean_name, "kind": kind, "location": clean_loc, "enabled": True, "created_at": utcnow().isoformat()}
    if publish_token:
        set_source_token(settings, source_id, publish_token)
    try:
        ledger.upsert_setting(MARKETPLACE_SOURCE_NS, source_id, record)
    except Exception:
        if publish_token:
            delete_source_token(settings, source_id)
        raise
    invalidate_source_cache(source_id)
    return {**record, "count": 0, "error": None, "can_publish": can_publish(settings, record)}


def delete_source(ledger: Any, source_id: str, settings: Any = None) -> bool:
    invalidate_source_cache(source_id)
    if settings is not None:
        delete_source_token(settings, source_id)
    return ledger.delete_setting(MARKETPLACE_SOURCE_NS, source_id)


def _normalize_slug(raw: str) -> str:
    slug = re.sub(r"[^a-z0-9-]+", "-", raw.lower()).strip("-")[:40]
    if not slug or not slug[0].isalpha():
        slug = "cap-" + (slug or uuid.uuid4().hex[:6])[:35]
    return slug[:40].rstrip("-")


def _normalize_entry(raw: dict[str, Any], catalog_id: str, catalog_name: str, source_default_url: str = "") -> dict[str, Any] | None:
    kind = str(raw.get("kind") or "")
    if kind not in {"skill", "mcp", "tool", "plugin"}:
        return None
    payload = raw.get("payload") if isinstance(raw.get("payload"), dict) else raw
    plugin_yaml = payload.get("plugin_yaml") if kind == "plugin" else None
    if kind == "plugin" and isinstance(plugin_yaml, str):
        try:
            plugin_yaml = yaml.safe_load(plugin_yaml)
        except yaml.YAMLError:
            return None
    if kind == "plugin" and (not isinstance(plugin_yaml, dict) or plugin_yaml.get("apiVersion") != "pivot.plugin/v1"):
        return None
    slug = str(raw.get("slug") or "") or _normalize_slug(str(raw.get("name") or (plugin_yaml or {}).get("name") or ""))
    if not _SLUG_RE.fullmatch(slug) or (kind == "plugin" and plugin_yaml.get("name") != slug):
        return None
    tier = str(raw.get("access_tier") or (plugin_yaml or {}).get("access") or "readonly")
    if tier not in ACCESS_TIERS:
        tier = "readonly"
    mcp_val = payload.get("mcp") if kind == "mcp" and isinstance(payload.get("mcp"), dict) else None
    content = str(payload.get("content") or "") if kind == "skill" else None
    if kind == "skill" and not content.strip():
        return None
    if kind == "mcp" and not mcp_val:
        return None
    files = payload.get("files") if kind == "plugin" and isinstance(payload.get("files"), dict) else {}
    plugin_digest = json.dumps({"plugin_yaml": plugin_yaml, "files": files}, ensure_ascii=False, sort_keys=True)
    env_keys = sorted({str(k) for srv in (mcp_val or {}).values() if isinstance(srv, dict) for k in {**(srv.get("env") or {}), **(srv.get("headers") or {})}})
    digest_input = plugin_digest if kind == "plugin" else (content or json.dumps(mcp_val or {}, sort_keys=True))
    sha = str(raw.get("sha256") or "") or hashlib.sha256(digest_input.encode("utf-8")).hexdigest()
    return {
        "id": str(raw.get("id") or f"{catalog_id}/{slug}"),
        "catalog_id": catalog_id,
        "catalog_name": catalog_name,
        "kind": kind,
        "slug": slug,
        "name": str(raw.get("name") or (plugin_yaml or {}).get("name") or slug)[:60],
        "version": str(raw.get("version") or (plugin_yaml or {}).get("version") or "1.0.0")[:32],
        "publisher": str(raw.get("publisher") or catalog_id)[:40],
        "verified": bool(raw.get("verified", catalog_id == BUILTIN_CATALOG_ID)),
        "category": str(raw.get("category") or "integration")[:32],
        "featured": bool(raw.get("featured", False)),
        "summary": str(raw.get("summary") or "")[:200],
        "access_tier": tier,
        "permissions": [str(p)[:24] for p in (raw.get("permissions") or [])][:6],
        "env_keys": env_keys,
        "source_url": str(raw.get("source_url") or source_default_url)[:300],
        "cover_url": str(raw.get("cover_url") or "")[:300] or None,
        "install_count": raw.get("install_count") if source_default_url and type(raw.get("install_count")) is int else None,
        "added_at": str(raw.get("added_at") or ""),
        "sha256": sha,
        "content": content,
        "mcp": mcp_val,
        "command": str(payload.get("command") or "") or None if kind == "tool" else None,
        "args": list(payload.get("args") or []) if kind == "tool" else [],
        "plugin_yaml": plugin_yaml,
        "files": files,
    }


def _scan_local_source(src: dict[str, Any], settings: Any) -> tuple[list[dict[str, Any]], str | None]:
    try:
        base = _safe_local_dir(settings, src["location"])
        if not base.is_dir():
            return [], "本机目录不存在"
        return [item for raw in local_items(base) if (item := _normalize_entry(raw, src["id"], src["name"]))], None
    except (LedgerError, OSError, ValueError, TypeError, RecursionError):
        return [], "本机目录或索引无效"


def _fetch_http_source(
    src: dict[str, Any], *, force_refresh: bool, settings: Any = None, http_transport: httpx.BaseTransport | None = None,
) -> tuple[list[dict[str, Any]], str | None]:
    sid = str(src["id"])
    cached = _REMOTE_CACHE.get(sid)
    if not force_refresh and cached and cached[0] > time.monotonic():
        return cached[1], cached[2]
    gen = _CACHE_GEN.get(sid, 0)
    try:
        url = str(src["location"])
        resp = http_request_public("GET", url, settings, timeout=8.0, http_transport=http_transport)
        if not resp.is_success or len(resp.content) > _MAX_REMOTE_BYTES:
            err = f"HTTP {resp.status_code}" if not resp.is_success else "目录文件超过 8 MiB"
            if _CACHE_GEN.get(sid, 0) == gen:
                _REMOTE_CACHE[sid] = (time.monotonic() + 60.0, [], err)
            return [], err
        data = json.loads(resp.text)
        raw_items = data.get("items") if isinstance(data, dict) else []
        items = [norm for raw in (raw_items or [])[:1000] if isinstance(raw, dict) and (norm := _normalize_entry(raw, sid, src["name"], url))]
        if _CACHE_GEN.get(sid, 0) == gen:
            _REMOTE_CACHE[sid] = (time.monotonic() + _CACHE_TTL_S, items, None)
        return items, None
    except (httpx.HTTPError, httpx.InvalidURL, LedgerError, ValueError, TypeError, RecursionError) as exc:
        err = exc.message if isinstance(exc, LedgerError) else f"远程目录不可用（{type(exc).__name__}）"
        if _CACHE_GEN.get(sid, 0) == gen:
            _REMOTE_CACHE[sid] = (time.monotonic() + 60.0, [], err)
        return [], err


def _source_host(url: str) -> str:
    return urlsplit(url).hostname.lower() if url and urlsplit(url).hostname else ""


def _item_key(item: dict[str, Any]) -> str:
    return f"{item['catalog_id']}/{item['kind']}/{item['slug']}"


def _enrich_item(item: dict[str, Any], installed_map: dict[str, dict[str, Any]], plugins: Any) -> dict[str, Any]:
    key = capability_key(item["kind"], item["slug"])
    raw_rec = installed_map.get(key)
    item_key = _item_key(item)
    matches_source = bool(raw_rec and (
        raw_rec.get("marketplace_key") == item_key
        or (not raw_rec.get("marketplace_key") and (
            not raw_rec.get("catalog_id") or raw_rec.get("catalog_id") == item["catalog_id"]
        ))
    ))
    rec = raw_rec if matches_source else None
    loaded = plugins.get(item["slug"]) if item["kind"] == "plugin" and plugins else None
    builtin_plugin = bool(loaded and plugins.is_builtin(item["slug"])) if loaded else False
    if item["kind"] == "plugin" and loaded and raw_rec is None:
        rec = {"version": loaded.manifest.version, "sha256": loaded.sha256, "enabled": True, "auto_attach": True}
    executable = item["kind"] == "tool" or (item["kind"] == "mcp" and any(isinstance(s, dict) and s.get("type") == "stdio" for s in (item.get("mcp") or {}).values()))
    review_required = bool(item["kind"] == "plugin" or not item["verified"] or executable or item["access_tier"] != "readonly" or item["env_keys"])
    env_status = {k: bool(os.environ.get(k)) for k in item["env_keys"]}
    same_origin = bool(rec and (rec.get("marketplace_key") == item_key or (not rec.get("marketplace_key") and rec.get("marketplace_id") == item["id"])))
    update_available = bool(same_origin and item.get("version") and rec and rec.get("version") and rec.get("version") != item.get("version"))
    hold: str | None = None
    if update_available and rec is not None:
        if tier_rank(item["access_tier"]) > tier_rank(str(rec.get("access_tier") or "readonly")):
            hold = "access"
        elif rec.get("source_url") and item.get("source_url") and _source_host(str(rec["source_url"])) != _source_host(str(item["source_url"])):
            hold = "repository"
    return {
        **{k: v for k, v in item.items() if k not in {"content"}},
        "preview": (item["content"][:1800] if item["kind"] == "skill" and item.get("content") else
                    json.dumps(item["plugin_yaml"], ensure_ascii=False, indent=2) if item["kind"] == "plugin" else
                    json.dumps({"mcpServers": item.get("mcp") or {}}, ensure_ascii=False, indent=2)),
        "executable": executable,
        "review_required": review_required,
        "env_status": env_status,
        "installed": rec is not None,
        "enabled": bool(rec.get("enabled", True)) if rec else False,
        "auto_attach": bool(rec.get("auto_attach", True)) if rec else False,
        "installed_version": rec.get("version") if rec else None,
        "installed_sha256": rec.get("sha256") if rec else None,
        "update_available": update_available,
        "update_hold_reason": hold,
        "builtin_plugin": builtin_plugin,
    }


def _resolve_catalog_ids(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep existing IDs unless distinct assets share one across kinds or sources."""
    identities: dict[str, set[str]] = {}
    for item in items:
        key = f"{item['catalog_id']}/{item['kind']}/{item['slug']}"
        identities.setdefault(item["id"], set()).add(key)
    resolved = []
    for item in items:
        if len(identities[item["id"]]) > 1 and item["catalog_id"] != BUILTIN_CATALOG_ID:
            # The HTTP cache holds the original entries and may outlive this combination of sources.
            item = {**item, "id": f"{item['catalog_id']}/{item['kind']}/{item['slug']}"}
        resolved.append(item)
    return resolved


def _collect_all_raw(ledger: Any, plugins: Any, *, force_refresh: bool, settings: Any = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    items = [_normalize_entry(dict(raw), BUILTIN_CATALOG_ID, BUILTIN_CATALOG_NAME) for raw in BUILTIN_MARKETPLACE_ITEMS]
    collected = [i for i in items if i is not None]
    for entry in (builtin_plugin_skills(plugins) if plugins else []):
        norm = _normalize_entry({**entry, "publisher": "pivot-builtin", "verified": True, "category": "builtin", "permissions": ["只读"]}, BUILTIN_CATALOG_ID, BUILTIN_CATALOG_NAME)
        if norm:
            collected.append(norm)
    sources_view = []
    if collected:
        sources_view.append({"id": BUILTIN_CATALOG_ID, "name": BUILTIN_CATALOG_NAME, "kind": "builtin",
                             "location": "内置精选目录", "enabled": True, "count": len(collected), "error": None})
    for src in list_sources(ledger):
        if not src.get("enabled", True):
            continue
        found, err = _scan_local_source(src, settings) if src.get("kind") == "local_dir" else _fetch_http_source(src, force_refresh=force_refresh, settings=settings)
        collected.extend(found)
        sources_view.append({**src, "count": len(found), "error": err})
    return _resolve_catalog_ids(collected), sources_view


def build_marketplace_snapshot(ledger: Any, plugins: Any, settings: Any, *, force_refresh: bool = False) -> dict[str, Any]:
    with ledger.readonly() as db:
        installed_map = {r.key: dict(r.value or {}) for r in db.scalars(select(S.Setting).where(S.Setting.namespace == CAPABILITY_NS)).all()}
        plugin_map = {f"plugin:{r.key}": dict(r.value or {}) for r in db.scalars(select(S.Setting).where(S.Setting.namespace == MARKETPLACE_PLUGIN_NS)).all()}
    installed_map.update(plugin_map)
    collected, sources_view = _collect_all_raw(ledger, plugins, force_refresh=force_refresh, settings=settings)
    seen_ids: set[str] = set()
    enriched: list[dict[str, Any]] = []
    matched_keys: set[str] = set()
    for raw in collected:
        if raw["id"] in seen_ids:
            continue
        seen_ids.add(raw["id"])
        item = _enrich_item(raw, installed_map, plugins)
        if item["installed"]:
            matched_keys.add(capability_key(item["kind"], item["slug"]))
        enriched.append(item)
    custom_installed = [
        {"kind": rec.get("kind"), "slug": rec.get("slug"), "name": rec.get("name"), "summary": rec.get("summary") or "",
         "access_tier": rec.get("access_tier") or "readonly", "enabled": bool(rec.get("enabled", True)),
         "auto_attach": bool(rec.get("auto_attach", True)), "source": rec.get("source") or "user", "sha256": rec.get("sha256") or ""}
        for key, rec in sorted(installed_map.items()) if key not in matched_keys and rec.get("kind") in {"skill", "mcp", "tool", "plugin"}
    ]
    return {
        "schema_version": 1,
        "update_policy": get_update_policy(ledger),
        "categories": list(MARKETPLACE_CATEGORIES),
        "sources": [{**src, "can_publish": can_publish(settings, src)} for src in sources_view],
        "local_skills": discover_local_skills(Path("/srv/workspace").resolve() if Path("/srv/workspace").is_dir() else Path(settings.root_dir).resolve()),
        "items": enriched,
        "installed_count": len(installed_map),
        "custom_installed": custom_installed,
    }


def _definition_from_url(url: str, settings: Any = None) -> dict[str, Any]:
    safe_url = url.strip()
    try:
        resp = http_request_public("GET", safe_url, settings)
    except (httpx.HTTPError, httpx.InvalidURL):
        raise LedgerError("fetch_failed", "无法连接远程目录。", status=502) from None
    if not resp.is_success or len(resp.content) > _MAX_REMOTE_BYTES:
        raise LedgerError("fetch_failed", f"拉取失败（HTTP {resp.status_code}）。", status=502)
    text = resp.text
    if text.lstrip().startswith("{"):
        try:
            data = json.loads(text)
        except (ValueError, RecursionError):
            raise LedgerError("invalid_capability", "无法解析远程 JSON。", status=422) from None
        if isinstance(data.get("mcpServers"), dict) and len(data["mcpServers"]) == 1:
            slug, spec = next(iter(data["mcpServers"].items()))
            return {"kind": "mcp", "slug": _normalize_slug(slug), "name": slug, "summary": f"从 {safe_url} 导入", "access_tier": "worktree", "mcp": {_normalize_slug(slug): spec}, "source_url": safe_url}
        if data.get("kind") == "mcp" and isinstance(data.get("mcp"), dict):
            data = {k: v for k, v in data.items() if k in {
                "kind", "slug", "name", "summary", "version", "access_tier", "category", "mcp", "source_url",
            }}
        elif data.get("kind") == "skill" and isinstance(data.get("content"), str):
            data = {k: v for k, v in data.items() if k in {
                "kind", "slug", "name", "summary", "version", "access_tier", "category", "content", "source_url",
            }}
        elif data.get("kind") == "plugin" and data.get("plugin_yaml") is not None:
            data = {k: v for k, v in data.items() if k in {
                "kind", "slug", "name", "summary", "version", "access_tier", "category", "plugin_yaml", "files", "source_url",
            }}
        if data.get("kind") in {"skill", "mcp", "tool", "plugin"}:
            return {**data, "slug": _normalize_slug(str(data.get("slug") or data.get("name") or "")), "source_url": data.get("source_url") or safe_url}
        if data.get("apiVersion") != "pivot.plugin/v1":
            raise LedgerError("invalid_capability", "JSON 不是合法的 mcpServers 或能力定义。", status=422)
    try:
        plugin_yaml = yaml.safe_load(text)
    except yaml.YAMLError:
        plugin_yaml = None
    if isinstance(plugin_yaml, dict) and plugin_yaml.get("apiVersion") == "pivot.plugin/v1":
        slug = _normalize_slug(str(plugin_yaml.get("name") or Path(urlsplit(safe_url).path).stem))
        return {"kind": "plugin", "slug": slug, "name": plugin_yaml.get("name") or slug,
                "summary": plugin_yaml.get("summary") or "", "version": plugin_yaml.get("version") or "1.0.0",
                "access_tier": plugin_yaml.get("access") or "readonly", "plugin_yaml": plugin_yaml,
                "files": {}, "source_url": safe_url}
    stripped = text.lstrip()
    if not (stripped.startswith("---") or stripped.startswith("#")):
        raise LedgerError("invalid_capability", "远程文本不是合法的 SKILL.md、plugin.yaml 或 MCP JSON。", status=422)
    fm_name, fm_desc = parse_frontmatter(text)
    fallback_slug = Path(urlsplit(safe_url).path).stem or "remote-skill"
    if fallback_slug.lower() == "skill":
        fallback_slug = Path(urlsplit(safe_url).path).parent.name or "remote-skill"
    slug = _normalize_slug(fm_name or fallback_slug)
    return {"kind": "skill", "slug": slug, "name": (fm_name or slug)[:60], "summary": fm_desc[:200], "access_tier": "readonly", "content": text, "source_url": safe_url}


def install_marketplace_item(
    ledger: Any, plugins: Any, settings: Any, *,
    item_id: str | None = None, url: str | None = None, definition: dict[str, Any] | None = None,
    expected_kind: str | None = None, auto_enable: bool = True, bus: Any = None,
) -> dict[str, Any]:
    meta: dict[str, Any] = {}
    if item_id:
        collected, _ = _collect_all_raw(ledger, plugins, force_refresh=False, settings=settings)
        found = next((x for x in collected if x["id"] == item_id), None)
        if found is None:
            raise LedgerError("not_found", f"未在商城目录中找到：{item_id}", status=404)
        body = {"kind": found["kind"], "slug": found["slug"], "name": found["name"], "summary": found["summary"],
                "category": found["category"], "access_tier": found["access_tier"], "enabled": auto_enable, "auto_attach": True}
        if found["kind"] == "skill":
            body["content"] = found["content"]
        elif found["kind"] == "mcp":
            body["mcp"] = found["mcp"]
        elif found["kind"] == "plugin":
            body["plugin_yaml"], body["files"] = found["plugin_yaml"], found.get("files") or {}
        else:
            body["command"], body["args"] = found["command"], found["args"]
        meta = {"marketplace_id": found["id"], "marketplace_key": _item_key(found), "catalog_id": found["catalog_id"],
                "version": found["version"], "source_url": found.get("source_url") or ""}
    elif url:
        raw_def = _definition_from_url(url, settings)
        meta = {"source_url": raw_def.pop("source_url", url), "version": str(raw_def.pop("version", "1.0.0"))}
        body = {**raw_def, "enabled": auto_enable, "auto_attach": True}
    elif isinstance(definition, dict):
        meta = {"source_url": str(definition.get("source_url") or ""), "version": str(definition.get("version") or "1.0.0")}
        body = {k: v for k, v in definition.items() if k not in {"source_url", "version"}} | {"enabled": auto_enable, "auto_attach": True}
    else:
        raise LedgerError("invalid_request", "必须提供 item_id、url 或 definition。", status=422)
    kind, slug = str(body.get("kind") or ""), str(body.get("slug") or "")
    if expected_kind and kind != expected_kind:
        raise LedgerError("kind_mismatch", f"目标内容类型为 {kind}，与当前标签页（{expected_kind}）不一致。", status=422)
    if kind == "plugin":
        plugin_yaml = body.get("plugin_yaml")
        return {"capability": install_marketplace_plugin(
            ledger, plugins, settings, slug=slug, plugin_yaml=plugin_yaml,
            files=body.get("files") if isinstance(body.get("files"), dict) else {},
            meta={**meta, "marketplace_id": meta.get("marketplace_id") or ""}, bus=bus),
            "item_id": meta.get("marketplace_id")}
    existing = ledger.get_setting(CAPABILITY_NS, capability_key(kind, slug))
    parsed = validate_cap(body, kind=kind, slug=slug)
    stored = install_cap(ledger, CapabilityStore(ledger, settings), kind, slug, parsed.model_dump(mode="json"))
    keep_enabled = bool(existing.get("enabled", True)) if isinstance(existing, dict) else auto_enable
    keep_attach = bool(existing.get("auto_attach", True)) if isinstance(existing, dict) else True
    enriched = {**stored, **meta, "enabled": keep_enabled, "auto_attach": keep_attach}
    ledger.upsert_setting(CAPABILITY_NS, capability_key(kind, slug), enriched)
    invalidate_mcp_cache(slug if kind == "mcp" else None)
    if bus is not None:
        bus.publish("runtime", {"capabilities_refresh": True}, session_id="user:primary", channel="web")
    return {"capability": enriched, "item_id": meta.get("marketplace_id")}

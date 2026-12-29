"""Package installed assets and publish them to a subscribed Registry v1 source."""
from __future__ import annotations

import fcntl
import json
import logging
import os
import stat
import tempfile
import threading
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from io import TextIOWrapper
from pathlib import Path
from typing import Any, BinaryIO
from urllib.parse import urlsplit

import httpx

from pivot_app.capabilities import CapabilityStore
from pivot_app.marketplace_assets import (
    MARKETPLACE_SOURCE_NS, _is_public_https_url, _safe_local_dir, normalize_asset,
    parse_frontmatter, plugin_definition, remove_asset, validate_identity, write_asset,
)
from pivot_app.marketplace_plugins import writable_state_root
from pivot_ledger import LedgerError
from pivot_ledger.equipment import CAPABILITY_NS, capability_key

_TOKEN_LOCK = threading.Lock()
_LOG = logging.getLogger(__name__)
_MAX_BYTES = 1024 * 1024


def http_request_public(
    method: str, url: str, settings: Any = None, *, json_body: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None, timeout: float = 10.0, http_transport: httpx.BaseTransport | None = None,
) -> httpx.Response:
    url = _is_public_https_url(url)
    try:
        return _request_with_ingress(method, url, settings, json_body, headers, timeout, http_transport)
    except (httpx.HTTPError, httpx.InvalidURL, UnicodeError):
        if not headers or not any(k.lower() == "authorization" for k in headers):
            raise
    raise LedgerError("hub_unavailable", "无法连接商城目录源。", status=502)


def _request_with_ingress(method, url, settings, body, headers, timeout, http_transport) -> httpx.Response:
    parsed = urlsplit(url)
    with httpx.Client(timeout=timeout, follow_redirects=False, transport=http_transport) as client:
        try:
            return client.request(method, url, json=body, headers=headers)
        except httpx.ConnectError:
            origin = urlsplit(str(getattr(settings, "public_origin", "") or getattr(settings, "cloud_origin", "") or ""))
            if not parsed.hostname or not origin.hostname or origin.hostname.lower() != parsed.hostname.lower():
                raise
            path = (parsed.path or "/") + (f"?{parsed.query}" if parsed.query else "")
            ingress_headers = httpx.Headers(headers)
            ingress_headers.update({"Host": parsed.hostname, "X-Forwarded-Proto": "https"})
            with httpx.Client(timeout=timeout, follow_redirects=False, transport=http_transport, trust_env=False) as ingress:
                return ingress.request(method, f"http://127.0.0.1:80{path}", headers=ingress_headers, json=body)


def marketplace_tokens_path(settings: Any) -> Path:
    state = writable_state_root(settings)
    if state == Path(settings.root_dir).resolve():
        attachments = getattr(settings, "attachments_dir", None)
        state = Path(attachments).resolve().parent if attachments else state / ".artifacts"
    return state / "marketplace-tokens.json"


def _read_tokens(path: Path) -> dict[str, str]:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return {}
    with os.fdopen(fd, encoding="utf-8") as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600 or info.st_uid != os.getuid():
            raise LedgerError("invalid_token_store", "发布凭据文件必须为当前用户所有且权限为 0600。", status=500)
        try:
            records = json.load(stream)
        except (ValueError, RecursionError):
            raise LedgerError("invalid_token_store", "发布凭据文件格式无效。", status=500) from None
    if not isinstance(records, dict) or not all(isinstance(v, str) for v in records.values()):
        raise LedgerError("invalid_token_store", "发布凭据文件格式无效。", status=500)
    return records


def _write_tokens(path: Path, records: dict[str, str]) -> None:
    fd, temp = tempfile.mkstemp(prefix=".marketplace-tokens-", suffix=".json", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            os.fchmod(fd, 0o600)
            json.dump(records, stream, sort_keys=True)
            stream.flush()
            os.fsync(fd)
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)


@contextmanager
def _token_store_access() -> Iterator[None]:
    with _TOKEN_LOCK:
        try:
            yield
        except OSError:
            raise LedgerError("token_store_unavailable", "无法访问本机发布凭据文件。", status=500) from None


def set_source_token(settings: Any, source_id: str, token: str) -> bool:
    token = token.strip()
    if any(not 33 <= ord(c) <= 126 for c in token):
        raise LedgerError("invalid_publish_token", "发布凭据包含无效字符。", status=422)
    with _token_store_access():
        path = marketplace_tokens_path(settings)
        if not token and not path.parent.exists():
            return False
        path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        directory = os.open(path.parent, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
        try:
            fcntl.flock(directory, fcntl.LOCK_EX)
            records = _read_tokens(path)
            if token:
                records[source_id] = token
            elif records.pop(source_id, None) is None:
                return False
            _write_tokens(path, records)
        finally:
            os.close(directory)
    return bool(token)


def get_source_token(settings: Any, source_id: str) -> str | None:
    with _token_store_access():
        return _read_tokens(marketplace_tokens_path(settings)).get(source_id) or None


def has_source_token(settings: Any, source_id: str) -> bool:
    return bool(get_source_token(settings, source_id))


def delete_source_token(settings: Any, source_id: str) -> None:
    set_source_token(settings, source_id, "")


def hub_base_url(location: str) -> str:
    parts = urlsplit(location.strip())
    path = parts.path.rstrip("/")
    for suffix in ("/v1/index.json", "/index.json"):
        if path.endswith(suffix):
            path = path[:-len(suffix)]
            break
    return parts._replace(path=path.rstrip("/"), query="", fragment="").geturl()


def local_skill_paths(workspace: Path) -> Iterator[tuple[str, Path]]:
    seen: set[str] = set()
    for source, root in (("workspace", workspace), ("user_home", Path.home())):
        base = root / ".agents" / "skills"
        if base.parent.is_symlink() or base.is_symlink() or not base.is_dir():
            continue
        for md in sorted(base.glob("*/SKILL.md")):
            slug = md.parent.name
            if slug.startswith(".") or slug in seen or md.parent.is_symlink() or md.is_symlink() or not md.is_file():
                continue
            seen.add(slug)
            yield source, md


@contextmanager
def _open_skill(md: Path) -> Iterator[BinaryIO]:
    with ExitStack() as stack:
        directory = None
        for part in (md.parents[3], ".agents", "skills", md.parent.name):
            directory = os.open(part, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW, dir_fd=directory)
            stack.callback(os.close, directory)
        fd = os.open(md.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        stream = stack.enter_context(os.fdopen(fd, "rb"))
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError("Expected a regular skill file")
        yield stream


def discover_local_skills(workspace: Path) -> list[dict[str, Any]]:
    items = []
    for source, md in local_skill_paths(workspace):
        try:
            with _open_skill(md) as stream, TextIOWrapper(stream, encoding="utf-8", newline="") as reader:
                preview = reader.read(2400)
                size = len(preview) + sum(len(chunk) for chunk in iter(lambda: reader.read(65536), ""))
        except (OSError, UnicodeError):
            _LOG.debug("Skipping unreadable %s skill %s", source, md.parent.name)
            continue
        name, summary = parse_frontmatter(preview)
        items.append({"slug": md.parent.name, "name": name or md.parent.name, "summary": summary,
                      "source": source, "preview": preview, "content_length": size})
    return items


def _local_skill_definition(workspace: Path, slug: str, origin: str = "") -> dict[str, Any]:
    for source, md in local_skill_paths(workspace):
        if md.parent.name != slug or (origin and source != origin):
            continue
        try:
            with _open_skill(md) as stream:
                raw = stream.read(_MAX_BYTES + 1)
            if len(raw) > _MAX_BYTES:
                raise LedgerError("invalid_asset", "SKILL.md 超过 1 MiB。", status=422)
            return {"content": raw.decode("utf-8")}
        except (UnicodeError, OSError):
            raise LedgerError("invalid_asset", "无法读取 SKILL.md，请确认文件为 UTF-8 文本。", status=422) from None
    raise LedgerError("not_found", "未找到待发布的 Skill。", status=404)


def _installed_asset(ledger: Any, plugins: Any, settings: Any, kind: str, slug: str, origin: str = "") -> dict[str, Any]:
    if kind == "plugin":
        loaded = plugins.get(slug) if plugins is not None else None
        if loaded is None:
            raise LedgerError("not_found", "未找到待发布的插件。", status=404)
        return plugin_definition(loaded)
    if kind == "skill" and origin in {"workspace", "user_home"}:
        workspace = Path("/srv/workspace").resolve() if Path("/srv/workspace").is_dir() else Path(settings.root_dir).resolve()
        return _local_skill_definition(workspace, slug, origin=origin)
    record = ledger.get_setting(CAPABILITY_NS, capability_key(kind, slug))
    if record is None:
        if kind == "skill" and origin != "installed":
            workspace = Path("/srv/workspace").resolve() if Path("/srv/workspace").is_dir() else Path(settings.root_dir).resolve()
            return _local_skill_definition(workspace, slug)
        raise LedgerError("not_found", f"未找到待发布的 {'MCP' if kind == 'mcp' else 'Skill'}。", status=404)
    if kind == "skill":
        content = CapabilityStore(ledger, settings).read(record.get("sha256") or "").decode("utf-8")
        return {**record, "content": content}
    return record


def package_asset_for_publish(
    ledger, plugins, settings, *, kind, slug, name="", version="", summary="", category="", publisher="",
    origin: str = "", definition=None,
) -> dict[str, Any]:
    validate_identity(kind, slug)
    if definition is None:
        definition = _installed_asset(ledger, plugins, settings, kind, slug, origin=origin)
    if not isinstance(definition, dict):
        raise LedgerError("invalid_asset", "能力定义必须为对象。", status=422)
    overrides = {"name": name, "version": version, "summary": summary, "category": category, "publisher": publisher}
    return normalize_asset(kind, slug, {**definition, **{k: v for k, v in overrides.items() if v}})


def _source(ledger: Any, settings: Any, source_id: str) -> tuple[Path | None, str, str]:
    source = ledger.get_setting(MARKETPLACE_SOURCE_NS, source_id)
    if source is None:
        raise LedgerError("not_found", "商城目录源不存在。", status=404)
    if source.get("kind") == "local_dir":
        return _safe_local_dir(settings, source["location"]), "", ""
    if source.get("kind") != "http":
        raise LedgerError("invalid_source", "不支持此目录源类型。", status=422)
    base = hub_base_url(_is_public_https_url(source["location"]))
    token = get_source_token(settings, source_id)
    if not token:
        raise LedgerError("publish_token_required", "请先为目录源配置发布凭据。", status=403)
    return None, base, token


def _remote_write(settings, base, token, method, path, body, http_transport):
    response = http_request_public(method, base + path, settings, json_body=body,
                                   headers={"Authorization": f"Bearer {token}"}, http_transport=http_transport)
    if not response.is_success:
        status = response.status_code
        raise LedgerError("hub_write_failed", f"目录源写入失败（HTTP {status}）。", status=status if 400 <= status < 600 else 502)
    try:
        result = response.json()
    except (ValueError, RecursionError):
        result = None
    field, expected = ("item", dict) if method == "POST" else ("deleted", bool)
    if not isinstance(result, dict) or result.get("ok") is not True or not isinstance(result.get(field), expected):
        raise LedgerError("invalid_hub_response", "目录源返回了无效的写入结果。", status=502)
    if isinstance(result[field], dict) and _contains_token(result[field], token):
        raise LedgerError("invalid_hub_response", "目录源写入结果包含凭据，已拒绝返回。", status=502)
    return result[field]


def _contains_token(item: dict[str, Any], token: str) -> bool:
    pending = [item]
    while pending:
        value = pending.pop()
        if isinstance(value, dict):
            pending.extend(value.keys())
            pending.extend(value.values())
        elif isinstance(value, list):
            pending.extend(value)
        elif token in (value if isinstance(value, str) else json.dumps(value)):
            return True
    return False


def _refresh(source_id, kind, bus, invalidate_cache) -> None:
    if invalidate_cache is not None:
        invalidate_cache(source_id)
    if bus is not None:
        bus.publish("runtime", {"capabilities_refresh": True, "plugins_refresh": kind == "plugin"})


def publish_to_source(
    ledger, plugins, settings, *, source_id, kind, slug, name="", version="", summary="", category="", publisher="",
    origin: str = "", definition=None, bus=None, invalidate_cache=None, http_transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    validate_identity(kind, slug)
    local, base, token = _source(ledger, settings, source_id)
    payload = package_asset_for_publish(ledger, plugins, settings, kind=kind, slug=slug, name=name, version=version,
                                        summary=summary, category=category, publisher=publisher, origin=origin, definition=definition)
    if local is not None:
        item = write_asset(local, payload)
    else:
        item = _remote_write(settings, base, token, "POST", "/v1/publish", payload, http_transport)
    _refresh(source_id, kind, bus, invalidate_cache)
    return {"ok": True, "source_id": source_id, "item": item}


def unpublish_from_source(
    ledger, settings, *, source_id, kind, slug, bus=None, invalidate_cache=None, http_transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    validate_identity(kind, slug)
    local, base, token = _source(ledger, settings, source_id)
    if local is not None:
        deleted = remove_asset(local, kind, slug)
    else:
        path = f"/v1/items/{kind}/{slug}"
        deleted = _remote_write(settings, base, token, "DELETE", path, None, http_transport)
    _refresh(source_id, kind, bus, invalidate_cache)
    return {"ok": True, "source_id": source_id, "kind": kind, "slug": slug, "deleted": deleted}

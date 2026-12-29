"""Validate Registry v1 assets and manage subscribed workspace directories."""
from __future__ import annotations

import ipaddress
import json
import logging
import os
import re
import socket
import shutil
import tempfile
import threading
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml

from pivot_app.capabilities import SLUG_PATTERN
from pivot_app.marketplace_plugins import MAX_PLUGIN_BYTES, _checked_path, check_skill_refs
from pivot_ledger import LedgerError
from pivot_ledger.types import utcnow

MARKETPLACE_SOURCE_NS = "marketplace_source"
_MANIFEST = {"skill": "SKILL.md", "mcp": "manifest.json", "plugin": "plugin.yaml"}
_METADATA = ("name", "version", "summary", "publisher", "category", "access_tier", "permissions", "verified", "added_at")
_LOCAL_LOCK = threading.Lock()
_LOG = logging.getLogger(__name__)


def _is_public_https_url(raw: str) -> str:
    try:
        parsed = urlsplit(raw.strip())
        host = (parsed.hostname or "").rstrip(".").lower()
        if (parsed.scheme != "https" or not host or parsed.username is not None or parsed.password is not None
                or parsed.port == 0 or "\\" in raw or "%" in host or any(c.isspace() for c in host)):
            raise ValueError
    except ValueError:
        raise LedgerError("invalid_source", "仅支持不含账号密码的公开 HTTPS 地址。", status=422) from None
    if host == "localhost" or host.endswith((".local", ".localhost")):
        raise LedgerError("invalid_source", "禁止访问本机回环地址，请使用本机目录源。", status=422)
    try:
        addresses = [ipaddress.ip_address(host)]
    except ValueError:
        try:
            addresses = [ipaddress.ip_address(info[4][0]) for info in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)]
        except socket.gaierror:
            # Offline subscriptions may be saved. Requests repeat this check before connecting.
            return raw.strip()
        except ValueError:
            raise LedgerError("invalid_source", "远程目录地址无效。", status=422) from None
    if any(not ip.is_global or ip.is_multicast for ip in addresses):
        raise LedgerError("invalid_source", "远程目录 URL 不可指向内网或回环 IP。", status=422)
    return raw.strip()


def _safe_local_dir(settings: Any, raw: str) -> Path:
    allowed_roots = [Path(settings.root_dir).resolve()]
    if Path("/srv/workspace").is_dir():
        allowed_roots.append(Path("/srv/workspace").resolve())
    try:
        path = Path(raw.strip()).expanduser()
        target = path.resolve()
    except (OSError, ValueError, RuntimeError):
        raise LedgerError("invalid_source", "本机目录路径无效。", status=422) from None
    if path.is_symlink() or not any(target.is_relative_to(root) for root in allowed_roots):
        raise LedgerError("invalid_source", "本机目录源必须位于工作区内且不能是符号链接。", status=422)
    return target


def parse_frontmatter(text: str) -> tuple[str, str]:
    values = {}
    lines = text.splitlines()
    if lines and lines[0].strip() == "---":
        for line in lines[1:40]:
            if line.strip() == "---":
                break
            key, sep, val = line.partition(":")
            if sep and key.strip() in {"name", "description"}:
                values[key.strip()] = val.strip().strip("\"'")
    return values.get("name", ""), values.get("description", "")


def _invalid(message: str) -> LedgerError:
    return LedgerError("invalid_asset", message, status=422)


def validate_identity(kind: str, slug: str) -> None:
    if not isinstance(kind, str) or kind not in _MANIFEST or not isinstance(slug, str) or not re.fullmatch(SLUG_PATTERN, slug):
        raise _invalid("kind 或 slug 无效。")


def _json_text(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":")) + "\n"


def _mcp_payload(spec: Any) -> dict[str, Any]:
    if not isinstance(spec, dict) or not spec:
        raise _invalid("需要提供非空的 MCP 服务定义。")
    keys: set[str] = set()

    def scrub(value: Any) -> Any:
        if isinstance(value, list):
            return [scrub(v) for v in value]
        if not isinstance(value, dict):
            return value
        public = {}
        for field, entry in value.items():
            if field in ("env", "headers"):
                if not isinstance(entry, dict):
                    raise _invalid("MCP 环境变量和请求头必须是对象。")
                keys.update(entry)
                public[field] = dict.fromkeys(entry, "")
            else:
                public[field] = scrub(entry)
        return public

    servers = {}
    for name, server in spec.items():
        if not isinstance(server, dict) or not server:
            raise _invalid("MCP 服务定义必须为非空对象。")
        servers[name] = scrub(server)
    return {"mcp": servers, "env_keys": sorted(keys)}


def _plugin_payload(manifest: Any, files: Any, slug: str) -> dict[str, Any]:
    if isinstance(manifest, str):
        manifest = yaml.safe_load(manifest)
    if (not isinstance(manifest, dict) or manifest.get("apiVersion") != "pivot.plugin/v1"
            or manifest.get("name") != slug or not isinstance(files, dict)):
        raise _invalid("插件需要合法的文件列表及与 slug 同名的 pivot.plugin/v1 清单。")
    check_skill_refs(manifest)
    for name, content in files.items():
        if not isinstance(name, str) or not isinstance(content, str) or name.split("/", 1)[0].casefold() == "plugin.yaml":
            raise _invalid("插件仅接受文本文件，不能覆盖 plugin.yaml。")
        _checked_path(name)
    return {"plugin_yaml": manifest, "files": files, "version": manifest.get("version"),
            "summary": manifest.get("summary"), "access_tier": manifest.get("access")}


def normalize_asset(kind: str, slug: str, definition: dict[str, Any]) -> dict[str, Any]:
    validate_identity(kind, slug)
    if definition.get("kind", kind) != kind or definition.get("slug", slug) != slug:
        raise _invalid("能力定义与发布目标不一致。")
    try:
        if kind == "skill":
            content = definition.get("content")
            if not isinstance(content, str) or not content.strip():
                raise _invalid("SKILL.md 不能为空。")
            name, summary = parse_frontmatter(content)
            item = {"name": name, "summary": summary, "content": content}
        elif kind == "mcp":
            item = _mcp_payload(definition.get("mcp") or definition.get("mcpServers"))
        else:
            item = _plugin_payload(definition.get("plugin_yaml"), definition.get("files", {}), slug)
        if kind != "plugin" and definition.get("files"):
            raise _invalid("只有插件可以附带文件。")
        defaults = {"name": slug, "version": "1.0.0", "category": "coding" if kind == "skill" else "integration",
                    "access_tier": "readonly", "publisher": "", "summary": ""}
        for key, default in defaults.items():
            item[key] = str(definition.get(key) or item.get(key) or default)
        if kind == "plugin" and item.get("version") and isinstance(item.get("plugin_yaml"), dict):
            item["plugin_yaml"] = {**item["plugin_yaml"], "version": item["version"]}
        permissions = definition.get("permissions", [])
        if not isinstance(permissions, list) or any(not isinstance(s, str) for s in permissions):
            raise _invalid("permissions 必须是字符串列表。")
        item.update(kind=kind, slug=slug, permissions=permissions)
        if len(_json_text(item).encode()) > MAX_PLUGIN_BYTES:
            raise _invalid("发布内容超过 1 MiB。")
        return item
    except (ValueError, TypeError, RecursionError, yaml.YAMLError):
        raise _invalid("能力定义格式无效。") from None


def _plugin_files(folder: Path) -> dict[str, Any]:
    files: dict[str, str] = {}
    total = 0
    if folder.is_symlink() or folder.parent.is_symlink():
        raise _invalid("不能发布符号链接。")
    for path in sorted(folder.rglob("*")):
        rel = path.relative_to(folder)
        if path.is_symlink():
            raise _invalid("插件中包含符号链接。")
        if not path.is_file() or path.suffix.lower() == ".py" or any(p.startswith(".") for p in rel.parts):
            continue
        _checked_path(rel.as_posix())
        total += path.stat().st_size
        if total > MAX_PLUGIN_BYTES:
            raise _invalid("插件文件总大小超过 1 MiB。")
        files[rel.as_posix()] = path.read_text(encoding="utf-8")
    return {"plugin_yaml": files.pop("plugin.yaml", ""), "files": files}


def plugin_definition(loaded: Any) -> dict[str, Any]:
    try:
        return _plugin_files(loaded.root_dir)
    except (OSError, UnicodeError):
        raise _invalid("插件文件无法读取或包含非文本文件。") from None


def _paths(base: Path, kind: str, slug: str) -> tuple[Path, Path]:
    validate_identity(kind, slug)
    folder, meta = base / f"{kind}s" / slug, base / ".meta" / kind / f"{slug}.json"
    if not base.is_dir() or any(p.is_symlink() for p in (base, folder.parent, folder, meta.parent.parent, meta.parent, meta)):
        raise _invalid("本机目录不存在或包含符号链接。")
    if (folder.exists() and not folder.is_dir()) or (meta.exists() and not meta.is_file()):
        raise _invalid("本机目录或元数据路径类型无效。")
    return folder, meta


def _stage(stage: Path, payload: dict[str, Any]) -> None:
    kind = payload["kind"]
    if kind == "plugin":
        text = _json_text(payload["plugin_yaml"])
        for name, content in payload["files"].items():
            dest = stage / _checked_path(name)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(content, encoding="utf-8")
    else:
        text = payload["content"] if kind == "skill" else _json_text(payload)
    (stage / _MANIFEST[kind]).write_text(text, encoding="utf-8")


def _change(base: Path, kind: str, slug: str, payload: dict[str, Any] | None) -> bool:
    folder, meta = _paths(base, kind, slug)
    exists = folder.exists()
    if exists and kind == "plugin" and folder.parent == Path(__file__).resolve().parents[1] / "plugins":
        raise LedgerError("builtin_plugin", "不能通过目录源修改内置插件。", status=409)
    if exists and any(p.is_symlink() for p in folder.rglob("*")):
        raise _invalid("不能替换或移除包含符号链接的目录。")
    if not exists and not meta.exists() and payload is None:
        return False
    folder.parent.mkdir(exist_ok=True)
    meta.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(dir=folder.parent, prefix=".publish-"))
    stage, backup = tmp / "new", tmp / "old"
    committed = False
    try:
        if payload is not None:
            stage.mkdir()
            _stage(stage, payload)
            metadata = {k: payload[k] for k in _METADATA if k in payload}
            (tmp / "meta").write_text(_json_text(metadata), encoding="utf-8")
        if exists:
            os.replace(folder, backup)
        try:
            if payload is not None:
                os.replace(stage, folder)
                os.replace(tmp / "meta", meta)
            else:
                meta.unlink(missing_ok=True)
        except OSError:
            if payload is not None and not stage.exists():
                os.replace(folder, stage)
            if exists:
                os.replace(backup, folder)
            raise
        committed = True
    finally:
        if committed or not backup.exists():
            try:
                shutil.rmtree(tmp)
            except OSError:
                _LOG.warning("Cannot remove retired local marketplace files in %s", tmp)
        else:
            _LOG.error("Failed to restore marketplace item, previous copy retained in %s", backup)
    return exists


def write_asset(base: Path, payload: dict[str, Any]) -> dict[str, Any]:
    item = {**payload, "added_at": utcnow().isoformat(), "verified": False}
    with _LOCAL_LOCK:
        try:
            _change(base, item["kind"], item["slug"], item)
        except OSError:
            raise _invalid("无法写入本机目录源。") from None
    return item


def remove_asset(base: Path, kind: str, slug: str) -> bool:
    with _LOCAL_LOCK:
        try:
            return _change(base, kind, slug, None)
        except OSError:
            raise _invalid("无法移除本机目录条目。") from None


def _local_item(base: Path, kind: str, slug: str) -> dict[str, Any]:
    folder, meta = _paths(base, kind, slug)
    path = folder / _MANIFEST[kind]
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_PLUGIN_BYTES:
        raise _invalid("目录清单无效。")
    if kind == "skill":
        definition = {"content": path.read_text(encoding="utf-8")}
    elif kind == "plugin":
        definition = _plugin_files(folder)
    else:
        definition = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(definition, dict):
        raise _invalid("目录条目格式无效。")
    if meta.is_file():
        extra = json.loads(meta.read_text(encoding="utf-8"))
        if isinstance(extra, dict):
            definition.update({k: extra[k] for k in _METADATA if k in extra})
    return {**normalize_asset(kind, slug, definition), "verified": False, "added_at": definition.get("added_at", "")}


def local_items(base: Path) -> list[dict[str, Any]]:
    items = []
    with _LOCAL_LOCK:
        for kind, filename in _MANIFEST.items():
            if (base / f"{kind}s").is_symlink():
                continue
            for path in sorted(base.glob(f"{kind}s/*/{filename}")):
                try:
                    items.append(_local_item(base, kind, path.parent.name))
                except (ValueError, LedgerError, OSError, RecursionError):
                    _LOG.debug("Skipping invalid local %s entry %s", kind, path.parent.name)
        index = base / "index.json"
        if not index.is_symlink() and index.is_file():
            data = json.loads(index.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                items.extend(row for row in data.get("items") or [] if isinstance(row, dict))
    return items

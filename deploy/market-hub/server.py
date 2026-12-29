#!/usr/bin/env python3
"""Standalone, zero-dependency Registry v1 Marketplace Hub server (stdlib + PyYAML)."""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

try:
    import yaml  # type: ignore
except ImportError:
    yaml = None  # Pure-stdlib fallback handles plugin.yaml cleanly with zero pip deps.

SLUG_RE = re.compile(r"^[a-z][a-z0-9-]{1,39}$")
KINDS = {"skill", "mcp", "plugin"}
MAX_RAW_BYTES = 1024 * 1024
_LOCK = threading.Lock()
_CACHE: tuple[tuple[Any, ...], dict[str, Any], bytes, str] | None = None


def _digest(payload: Any) -> str:
    raw = payload if isinstance(payload, bytes) else json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _parse_frontmatter(text: str) -> tuple[str, str]:
    if not text.startswith("---"):
        return "", ""
    values: dict[str, str] = {}
    for line in text.splitlines()[1:40]:
        if line.strip() == "---":
            break
        key, sep, val = line.partition(":")
        if sep and key.strip() in {"name", "description"}:
            values[key.strip()] = val.strip().strip("\"'")
    return values.get("name", ""), values.get("description", "")


def _safe_relpath(raw: str) -> Path | None:
    path = Path(unquote(raw))
    if path.is_absolute() or ".." in path.parts or not path.parts:
        return None
    if any(part in {"", "."} or part.startswith(".") for part in path.parts):
        return None
    if path.suffix.lower() == ".py":
        return None
    return path


def _normalize_item(raw: dict[str, Any], publisher: str) -> dict[str, Any] | None:
    kind = str(raw.get("kind") or "")
    slug = str(raw.get("slug") or raw.get("name") or "")
    if kind not in KINDS or not SLUG_RE.fullmatch(slug):
        return None
    item: dict[str, Any] = {
        "id": str(raw.get("id") or f"{publisher}/{slug}"),
        "kind": kind,
        "slug": slug,
        "name": str(raw.get("name") or slug)[:60],
        "version": str(raw.get("version") or "1.0.0")[:32],
        "publisher": str(raw.get("publisher") or publisher)[:40],
        "verified": bool(raw.get("verified", True)),
        "category": str(raw.get("category") or "integration")[:32],
        "featured": bool(raw.get("featured", False)),
        "summary": str(raw.get("summary") or "")[:200],
        "access_tier": str(raw.get("access_tier") or "readonly"),
        "permissions": list(raw.get("permissions") or []),
        "env_keys": list(raw.get("env_keys") or []),
        "source_url": str(raw.get("source_url") or ""),
        "added_at": str(raw.get("added_at") or ""),
    }
    if kind == "skill":
        content = str(raw.get("content") or "")
        if not content.strip():
            return None
        item["content"] = content
        payload: Any = content
    elif kind == "mcp":
        spec = raw.get("mcp") if isinstance(raw.get("mcp"), dict) else raw.get("mcpServers")
        if not isinstance(spec, dict) or not spec:
            return None
        item["mcp"] = spec
        payload = spec
    else:
        manifest = raw.get("plugin_yaml")
        if not isinstance(manifest, dict) or manifest.get("apiVersion") != "pivot.plugin/v1":
            return None
        files = raw.get("files") if isinstance(raw.get("files"), dict) else {}
        if any(_safe_relpath(str(k)) is None for k in files):
            return None
        item["plugin_yaml"] = manifest
        item["files"] = {str(k): str(v) for k, v in files.items()}
        payload = {"plugin_yaml": manifest, "files": item["files"]}
    try:
        sha = str(raw.get("sha256") or _digest(payload))
    except TypeError:
        return None
    if not re.fullmatch(r"[a-f0-9]{64}", sha):
        return None
    item["sha256"] = sha
    return item


def _scalar(raw: str) -> Any:
    val = raw.strip()
    if len(val) >= 2 and val[0] == val[-1] and val[0] in {"'", '"'}:
        return val[1:-1]
    low = val.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if low in {"null", "~"}:
        return None
    if re.fullmatch(r"-?\d+", val):
        return int(val)
    if re.fullmatch(r"-?\d+\.\d+", val):
        return float(val)
    return val


def _strip_comment(line: str) -> str:
    quote: str | None = None
    for i, ch in enumerate(line):
        if ch in {"'", '"'}:
            quote = None if quote == ch else (ch if quote is None else quote)
        elif ch == "#" and quote is None and (i == 0 or line[i - 1].isspace()):
            return line[:i]
    return line


def _parse_yaml_block(lines: list[tuple[int, str]], idx: int, indent: int) -> tuple[Any, int]:
    if idx >= len(lines):
        return {}, idx
    is_list = lines[idx][1].startswith("- ") or lines[idx][1] == "-"
    if is_list:
        arr: list[Any] = []
        while idx < len(lines) and lines[idx][0] == indent and (lines[idx][1].startswith("- ") or lines[idx][1] == "-"):
            rest = lines[idx][1][1:].strip()
            idx += 1
            if not rest:
                child, idx = _parse_yaml_block(lines, idx, lines[idx][0]) if idx < len(lines) and lines[idx][0] > indent else (None, idx)
                arr.append(child)
            elif ":" in rest and not (rest[0] in {"'", '"'} and rest.endswith(rest[0])):
                k, _, v = rest.partition(":")
                key = str(_scalar(k))
                item: dict[str, Any] = {}
                if v.strip():
                    item[key] = _scalar(v)
                elif idx < len(lines) and lines[idx][0] > indent:
                    item[key], idx = _parse_yaml_block(lines, idx, lines[idx][0])
                else:
                    item[key] = None
                while idx < len(lines) and lines[idx][0] > indent:
                    ci, ctxt = lines[idx]
                    if ctxt.startswith("- "):
                        break
                    ck, sep, cv = ctxt.partition(":")
                    if not sep:
                        break
                    idx += 1
                    ckey = str(_scalar(ck))
                    if cv.strip():
                        item[ckey] = _scalar(cv)
                    elif idx < len(lines) and lines[idx][0] > ci:
                        item[ckey], idx = _parse_yaml_block(lines, idx, lines[idx][0])
                    else:
                        item[ckey] = None
                arr.append(item)
            else:
                arr.append(_scalar(rest))
        return arr, idx
    mapping: dict[str, Any] = {}
    while idx < len(lines) and lines[idx][0] == indent:
        txt = lines[idx][1]
        if txt.startswith("- "):
            break
        k, sep, v = txt.partition(":")
        if not sep:
            idx += 1
            continue
        idx += 1
        key = str(_scalar(k))
        if v.strip():
            mapping[key] = _scalar(v)
        elif idx < len(lines) and lines[idx][0] > indent:
            mapping[key], idx = _parse_yaml_block(lines, idx, lines[idx][0])
        else:
            mapping[key] = None
    return mapping, idx


def _parse_yaml_subset(text: str) -> dict[str, Any]:
    stripped = text.strip()
    if stripped.startswith("{"):
        data = json.loads(stripped)
        return data if isinstance(data, dict) else {}
    lines: list[tuple[int, str]] = []
    for raw in text.splitlines():
        clean = _strip_comment(raw).rstrip()
        if not clean.strip() or clean.strip() in {"---", "..."}:
            continue
        lines.append((len(clean) - len(clean.lstrip(" ")), clean.lstrip(" ")))
    parsed, _ = _parse_yaml_block(lines, 0, lines[0][0]) if lines else ({}, 0)
    return parsed if isinstance(parsed, dict) else {}


def _load_yaml(text: str) -> Any:
    if yaml is not None:
        try:
            return yaml.safe_load(text)
        except yaml.YAMLError as exc:
            raise ValueError(str(exc)) from None
    return _parse_yaml_subset(text)


def _scan_catalog(data_dir: Path, hub_name: str, public_base: str) -> dict[str, Any]:
    publisher = "pivot-hub"
    base = public_base.rstrip("/")
    items: list[dict[str, Any]] = []
    if data_dir.is_dir():
        for skill_md in sorted(data_dir.glob("skills/*/SKILL.md")):
            text = skill_md.read_text(encoding="utf-8")
            fm_name, fm_desc = _parse_frontmatter(text)
            slug = skill_md.parent.name
            src_url = f"{base}/v1/raw/skill/{slug}/SKILL.md" if base else ""
            raw = {"kind": "skill", "slug": slug, "name": fm_name or slug, "summary": fm_desc,
                   "category": "ops" if "docker" in slug else "coding", "featured": True,
                   "permissions": ["只读"], "content": text, "source_url": src_url}
            if norm := _normalize_item(raw, publisher):
                items.append(norm)
        for mcp_json in sorted(data_dir.glob("mcps/*/manifest.json")):
            try:
                raw = json.loads(mcp_json.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, ValueError):
                continue
            if not isinstance(raw, dict):
                continue
            slug = str(raw.get("slug") or mcp_json.parent.name)
            src_url = raw.get("source_url") or (f"{base}/v1/raw/mcp/{slug}/manifest.json" if base else "")
            if norm := _normalize_item({**raw, "kind": "mcp", "slug": slug, "source_url": src_url}, publisher):
                items.append(norm)
        for plugin_yaml_path in sorted(data_dir.glob("plugins/*/plugin.yaml")):
            folder = plugin_yaml_path.parent
            if any(p.suffix.lower() == ".py" for p in folder.rglob("*") if p.is_file()):
                continue
            try:
                manifest = _load_yaml(plugin_yaml_path.read_text(encoding="utf-8"))
                files = {p.relative_to(folder).as_posix(): p.read_text(encoding="utf-8")
                         for p in sorted(folder.rglob("*")) if p.is_file() and p.name != "plugin.yaml"}
            except (OSError, UnicodeError, ValueError) as exc:
                print(f"[market-hub] skip plugin {folder.name}: {exc}", flush=True)
                continue
            if not isinstance(manifest, dict):
                continue
            slug = folder.name
            src_url = f"{base}/v1/raw/plugin/{slug}/plugin.yaml" if base else ""
            raw = {"kind": "plugin", "slug": slug, "name": str(manifest.get("name") or slug),
                   "version": str(manifest.get("version") or "1.0.0"),
                   "summary": str(manifest.get("summary") or ""), "access_tier": str(manifest.get("access") or "readonly"),
                   "category": "ops" if "perf" in slug else "coding", "featured": True,
                   "permissions": ["工作流插件", "只读"], "plugin_yaml": manifest, "files": files, "source_url": src_url}
            if norm := _normalize_item(raw, publisher):
                items.append(norm)
        extra = data_dir / "extra-index.json"
        if extra.is_file():
            try:
                payload = json.loads(extra.read_text(encoding="utf-8"))
                rows = payload.get("items") if isinstance(payload, dict) else payload
                for raw in rows or []:
                    if isinstance(raw, dict) and (norm := _normalize_item(raw, "community")):
                        items.append(norm)
            except (OSError, UnicodeError, ValueError):
                pass
    dedup = {item["id"]: item for item in items}
    return {
        "registry_version": "registry/v1",
        "schema_version": 1,
        "hub_name": hub_name,
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "items": [dedup[key] for key in sorted(dedup)],
    }


def _fingerprint(data_dir: Path) -> tuple[Any, ...]:
    if not data_dir.is_dir():
        return ()
    entries = []
    for path in sorted(data_dir.rglob("*")):
        if path.is_file():
            st = path.stat()
            entries.append((path.relative_to(data_dir).as_posix(), st.st_mtime_ns, st.st_size))
    return tuple(entries)


def get_catalog(data_dir: Path, hub_name: str, public_base: str) -> tuple[dict[str, Any], bytes, str]:
    global _CACHE
    fp = _fingerprint(data_dir)
    with _LOCK:
        if _CACHE is not None and _CACHE[0] == fp:
            return _CACHE[1], _CACHE[2], _CACHE[3]
        index = _scan_catalog(data_dir, hub_name, public_base)
        body = json.dumps(index, ensure_ascii=False, indent=2).encode("utf-8")
        etag = f'"{hashlib.sha256(body).hexdigest()[:24]}"'
        _CACHE = (fp, index, body, etag)
        return index, body, etag


def make_handler(data_dir: Path, hub_name: str, public_base: str):
    class HubHandler(BaseHTTPRequestHandler):
        def _send_bytes(self, code: int, body: bytes, content_type: str, etag: str | None = None) -> None:
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "public, max-age=30")
            if etag:
                self.send_header("ETag", etag)
            self.end_headers()
            if body:
                self.wfile.write(body)

        def _send_json(self, code: int, payload: Any, etag: str | None = None) -> None:
            body = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
            self._send_bytes(code, body, "application/json; charset=utf-8", etag=etag)

        def do_OPTIONS(self) -> None:  # noqa: N802
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
            self.end_headers()

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlsplit(self.path)
            path = parsed.path
            index, body, etag = get_catalog(data_dir, hub_name, public_base)
            if path in {"/", "/v1/health"}:
                return self._send_json(200, {
                    "ok": True, "service": "pivot-market-hub",
                    "registry_version": "registry/v1", "schema_version": 1,
                    "hub_name": hub_name, "items": len(index["items"]), "etag": etag,
                })
            if path == "/v1/index.json":
                if self.headers.get("If-None-Match") == etag:
                    return self._send_bytes(304, b"", "application/json; charset=utf-8", etag=etag)
                return self._send_bytes(200, body, "application/json; charset=utf-8", etag=etag)
            if path == "/v1/search":
                qs = parse_qs(parsed.query)
                q = (qs.get("q", [""])[0] or "").strip().lower()
                kind = (qs.get("kind", [""])[0] or "").strip().lower()
                cat = (qs.get("category", [""])[0] or "").strip().lower()
                found = [
                    it for it in index["items"]
                    if (not kind or kind == "all" or it["kind"] == kind)
                    and (not cat or cat == "all" or it["category"].lower() == cat)
                    and (not q or q in f"{it['name']} {it['slug']} {it['summary']} {it['publisher']}".lower())
                ]
                return self._send_json(200, {"registry_version": "registry/v1", "items": found})
            if path.startswith("/v1/items/"):
                slug = unquote(path.removeprefix("/v1/items/")).strip("/")
                hit = next((it for it in index["items"] if it["slug"] == slug), None)
                return self._send_json(200, hit) if hit else self._send_json(404, {"error": "not_found"})
            if path.startswith("/v1/raw/"):
                parts = path.removeprefix("/v1/raw/").split("/", 2)
                if len(parts) != 3 or parts[0] not in KINDS or not SLUG_RE.fullmatch(parts[1]):
                    return self._send_json(400, {"error": "invalid_path"})
                rel = _safe_relpath(parts[2])
                if rel is None:
                    return self._send_json(400, {"error": "forbidden_path"})
                base_dir = (data_dir / f"{parts[0]}s" / parts[1]).resolve()
                target = (base_dir / rel).resolve()
                try:
                    target.relative_to(base_dir)
                except ValueError:
                    return self._send_json(403, {"error": "forbidden_path"})
                if not target.is_file() or target.stat().st_size > MAX_RAW_BYTES:
                    return self._send_json(404, {"error": "not_found"})
                ctype = "application/json; charset=utf-8" if target.suffix == ".json" else "text/plain; charset=utf-8"
                return self._send_bytes(200, target.read_bytes(), ctype)
            self._send_json(404, {"error": "not_found"})

        def log_message(self, fmt: str, *args: Any) -> None:
            print(f"[market-hub] {self.address_string()} - {fmt % args}", flush=True)

    return HubHandler


def main() -> int:
    bind = os.getenv("HUB_BIND", "127.0.0.1")
    port = int(os.getenv("HUB_PORT", "18790"))
    data_dir = Path(os.getenv("HUB_DATA_DIR", "/srv/pivot-market-hub/catalog"))
    hub_name = os.getenv("HUB_NAME", "Pivot 独立商城 Hub")
    public_base = os.getenv("HUB_PUBLIC_BASE", "")
    server = ThreadingHTTPServer((bind, port), make_handler(data_dir, hub_name, public_base))
    print(f"[market-hub] serving {data_dir} on http://{bind}:{port}", flush=True)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

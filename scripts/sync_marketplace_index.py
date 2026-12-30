#!/usr/bin/env python3
"""Build a deterministic, zero-server Registry v1 index from an open directory."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import urllib.request
from pathlib import Path
from typing import Any

import yaml

SLUG_RE = re.compile(r"^[a-z][a-z0-9-]{1,39}$")
KINDS = {"skill", "mcp", "plugin"}


def digest(value: Any) -> str:
    raw = value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def frontmatter(text: str) -> tuple[str, str]:
    lines = text.splitlines()[1:40] if text.startswith("---") else []
    values: dict[str, str] = {}
    for line in lines:
        if line.strip() == "---":
            break
        key, sep, value = line.partition(":")
        if sep and key.strip() in {"name", "description"}:
            values[key.strip()] = value.strip().strip("\"'")
    return values.get("name", ""), values.get("description", "")


def safe_files(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return {}
    for name in raw:
        path = Path(str(name))
        if path.is_absolute() or ".." in path.parts or path.suffix.lower() == ".py":
            return None
    return {str(name): value for name, value in raw.items()}


def item_base(raw: dict[str, Any], source: str) -> dict[str, Any] | None:
    kind, slug = str(raw.get("kind") or ""), str(raw.get("slug") or raw.get("name") or "")
    if kind not in KINDS or not SLUG_RE.fullmatch(slug):
        return None
    item = {"id": str(raw.get("id") or f"{source}/{slug}"), "kind": kind, "slug": slug,
            "name": str(raw.get("name") or slug)[:60], "version": str(raw.get("version") or "1.0.0")[:32],
            "publisher": str(raw.get("publisher") or source)[:40], "verified": bool(raw.get("verified", False)),
            "category": str(raw.get("category") or "integration")[:32], "featured": bool(raw.get("featured", False)),
            "summary": str(raw.get("summary") or "")[:200], "access_tier": str(raw.get("access_tier") or "readonly"),
            "permissions": list(raw.get("permissions") or []), "source_url": str(raw.get("source_url") or ""),
            "added_at": str(raw.get("added_at") or "")}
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
        item["plugin_yaml"] = manifest
        files = safe_files(raw.get("files"))
        if files is None:
            return None
        item["files"] = files
        payload = {"plugin_yaml": manifest, "files": item["files"]}
    item["sha256"] = str(raw.get("sha256") or digest(payload))
    return item if re.fullmatch(r"[a-f0-9]{64}", item["sha256"]) else None


def scan_directory(root: Path) -> list[dict[str, Any]]:
    source = root.name or "local"
    items: list[dict[str, Any]] = []
    for path in sorted(root.glob("skills/*/SKILL.md")):
        text = path.read_text(encoding="utf-8")
        name, summary = frontmatter(text)
        raw = {"kind": "skill", "slug": path.parent.name, "name": name or path.parent.name, "summary": summary, "content": text}
        if item := item_base(raw, source):
            items.append(item)
    for path in sorted(root.glob("mcps/*/manifest.json")):
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, ValueError):
            continue
        if isinstance(raw, dict) and (item := item_base({**raw, "kind": "mcp", "slug": raw.get("slug") or path.parent.name}, source)):
            items.append(item)
    for path in sorted(root.glob("plugins/*/plugin.yaml")):
        try:
            manifest = yaml.safe_load(path.read_text(encoding="utf-8"))
            files = {p.relative_to(path.parent).as_posix(): p.read_text(encoding="utf-8") for p in path.parent.rglob("*") if p.is_file() and p.name != "plugin.yaml" and p.suffix != ".py"}
        except (OSError, UnicodeError, yaml.YAMLError):
            continue
        raw = {"kind": "plugin", "slug": path.parent.name, "name": path.parent.name, "summary": (manifest or {}).get("summary", "") if isinstance(manifest, dict) else "", "plugin_yaml": manifest, "files": files}
        if item := item_base(raw, source):
            items.append(item)
    return items


def read_source(source: str) -> list[dict[str, Any]]:
    path = Path(source)
    if path.is_file():
        data = json.loads(path.read_text(encoding="utf-8"))
    else:
        with urllib.request.urlopen(source, timeout=10) as response:
            data = json.loads(response.read(2 * 1024 * 1024).decode("utf-8"))
    rows = data.get("items") if isinstance(data, dict) else data
    return [item for raw in rows or [] if isinstance(raw, dict) and (item := item_base(raw, "merged"))]


def build_index(root: Path, include_builtin: bool, sources: list[str]) -> dict[str, Any]:
    items = scan_directory(root)
    if include_builtin:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from pivot_app.marketplace_builtin import BUILTIN_MARKETPLACE_ITEMS
        items.extend(item for raw in BUILTIN_MARKETPLACE_ITEMS if (item := item_base(raw, "pivot-official")))
    for source in sources:
        items.extend(read_source(source))
    unique = {item["id"]: item for item in items}
    return {"registry_version": "registry/v1", "schema_version": 1, "items": [unique[key] for key in sorted(unique)]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--include-builtin", action="store_true")
    parser.add_argument("--merge-source", action="append", default=[])
    args = parser.parse_args(argv)
    output = args.output or args.root / "index.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(build_index(args.root, args.include_builtin, args.merge_source), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

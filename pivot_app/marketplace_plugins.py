"""Safe declaration-only marketplace plugin installation helpers."""
from __future__ import annotations

import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any

import yaml

from pivot_app.plugin.loader import PluginRegistry, validate_plugin_dir
from pivot_ledger import LedgerError

MARKETPLACE_PLUGIN_NS = "marketplace_plugin"
MAX_PLUGIN_BYTES = 1024 * 1024
_SLUG_RE = re.compile(r"^[a-z][a-z0-9-]{1,39}$")


def writable_state_root(settings: Any) -> Path:
    root = Path(settings.root_dir).resolve()
    attachments_dir = getattr(settings, "attachments_dir", None)
    if attachments_dir:
        parent = Path(attachments_dir).resolve().parent
        if not parent.is_relative_to(root):
            return parent
    return root


def user_plugins_root(settings: Any) -> Path:
    """Return the only writable directory used for marketplace plugins."""
    state = writable_state_root(settings)
    builtin_root = (Path(__file__).resolve().parents[1] / "plugins").resolve()
    candidate = (state / "plugins").resolve()
    if candidate == builtin_root:
        return state / ".artifacts" / "plugins"
    return state / "plugins"


def _checked_path(raw: str) -> Path:
    path = Path(str(raw))
    if path.is_absolute() or "\\" in raw or "\x00" in raw or re.match(r"^[A-Za-z]:", raw):
        raise LedgerError("invalid_plugin", "插件文件路径必须是相对路径且不能穿越目录。", status=422)
    if any(not part or part.startswith(".") for part in raw.split("/")):
        raise LedgerError("invalid_plugin", "插件文件路径包含不允许的隐藏或空路径段。", status=422)
    if any(part.casefold() == "marketplace-tokens.json" for part in path.parts):
        raise LedgerError("invalid_plugin", "插件不能包含本机凭据文件。", status=422)
    if any(part.lower().endswith(".py") for part in path.parts):
        raise LedgerError("invalid_plugin", "声明式插件禁止包含 Python 文件。", status=422)
    return path


def check_skill_refs(manifest: dict[str, Any]) -> None:
    refs = manifest.get("skills", [])
    if not isinstance(refs, list) or any(not isinstance(k, str) or len(_checked_path(k).parts) != 1 for k in refs):
        raise LedgerError("invalid_plugin", "插件引用的技能目录名称无效。", status=422)


def _yaml_bytes(value: Any) -> bytes:
    if isinstance(value, str):
        return value.encode("utf-8")
    if not isinstance(value, dict):
        raise LedgerError("invalid_plugin", "plugin_yaml 必须是 YAML 文本或对象。", status=422)
    return yaml.safe_dump(value, allow_unicode=True, sort_keys=True).encode("utf-8")


def _stage(root: Path, slug: str, plugin_yaml: Any, files: dict[str, Any]) -> Path:
    if not _SLUG_RE.fullmatch(slug):
        raise LedgerError("invalid_plugin", "插件 slug 无效。", status=422)
    if root.is_symlink():
        raise LedgerError("invalid_plugin", "插件根目录不能是符号链接。", status=422)
    root.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=f".{slug}-", dir=str(root)))
    total = 0
    try:
        if any(name.casefold() == "plugin.yaml" for name in files):
            raise LedgerError("invalid_plugin", "files 不能覆盖 plugin.yaml。", status=422)
        entries = {"plugin.yaml": _yaml_bytes(plugin_yaml), **files}
        for raw_path, raw_data in entries.items():
            rel = _checked_path(raw_path)
            data = raw_data if isinstance(raw_data, bytes) else str(raw_data).encode("utf-8")
            total += len(data)
            if total > MAX_PLUGIN_BYTES:
                raise LedgerError("invalid_plugin", "插件文件总大小超过 1 MiB。", status=422)
            target = stage / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        raw_manifest = yaml.safe_load((stage / "plugin.yaml").read_text(encoding="utf-8"))
        if isinstance(raw_manifest, dict):
            check_skill_refs(raw_manifest)
        manifest, errors, _ = validate_plugin_dir(stage)
        if errors or manifest is None or manifest.name != slug:
            detail = "; ".join(errors) or "plugin.yaml 的 name 必须等于 slug"
            raise LedgerError("invalid_plugin", f"插件静态校验失败：{detail}", status=422)
        return stage
    except LedgerError:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        shutil.rmtree(stage, ignore_errors=True)
        raise LedgerError("invalid_plugin", f"插件文件写入失败：{exc}", status=422) from exc


def _replace_plugin(root: Path, slug: str, stage: Path) -> Path | None:
    target = root / slug
    if target.is_symlink() or (target.exists() and not target.is_dir()):
        raise LedgerError("invalid_plugin", "目标插件目录类型无效。", status=422)
    backup = root / f".{slug}.previous"
    if backup.exists():
        shutil.rmtree(backup)
    if target.exists():
        os.replace(target, backup)
    try:
        os.replace(stage, target)
    except OSError:
        if backup.exists() and not target.exists():
            os.replace(backup, target)
        raise
    return backup if backup.exists() else None


def _publish(bus: Any, *, plugins_refresh: bool = True) -> None:
    if bus is not None:
        bus.publish("runtime", {"capabilities_refresh": True, "plugins_refresh": plugins_refresh},
                    session_id="user:primary", channel="web")


def install_marketplace_plugin(
    ledger: Any, plugins: PluginRegistry, settings: Any, *, slug: str, plugin_yaml: Any,
    files: dict[str, Any] | None = None, meta: dict[str, Any] | None = None, bus: Any = None,
) -> dict[str, Any]:
    """Validate, atomically install, reload, and record one declaration-only plugin."""
    root = user_plugins_root(settings)
    if plugins.is_builtin(slug):
        raise LedgerError("builtin_plugin", "内置插件不可由商城覆盖。", status=409)
    stage = _stage(root, slug, plugin_yaml, files or {})
    backup: Path | None = None
    installed = committed = False
    try:
        backup = _replace_plugin(root, slug, stage)
        installed = True
        plugins.ensure_search_dir(root)
        plugins.reload()
        loaded = plugins.get(slug)
        if loaded is None:
            raise LedgerError("invalid_plugin", "插件安装后未能加载。", status=422)
        values = meta or {}
        record = {"kind": "plugin", "slug": slug, "name": loaded.manifest.name,
                  "summary": loaded.manifest.summary, "version": loaded.manifest.version,
                  "access_tier": loaded.manifest.access, "enabled": True, "auto_attach": True,
                  "source": "user", "marketplace_id": str(values.get("marketplace_id") or ""),
                  "source_url": str(values.get("source_url") or ""), "sha256": loaded.sha256}
        ledger.upsert_setting(MARKETPLACE_PLUGIN_NS, slug, record)
        _publish(bus)
        committed = True
        return record
    finally:
        if stage.exists():
            shutil.rmtree(stage)
        target = root / slug
        if committed and backup is not None and backup.exists():
            shutil.rmtree(backup)
        elif installed and not committed:
            if target.exists():
                shutil.rmtree(target)
            if backup is not None and backup.exists():
                os.replace(backup, target)
            plugins.reload()


def uninstall_marketplace_plugin(ledger: Any, plugins: PluginRegistry, settings: Any, *, slug: str, bus: Any = None) -> dict[str, Any]:
    """Remove one user plugin while preserving every plugin from the builtin root."""
    if not _SLUG_RE.fullmatch(slug):
        raise LedgerError("invalid_plugin", "插件 slug 无效。", status=422)
    if plugins.is_builtin(slug):
        raise LedgerError("builtin_plugin", "内置插件不可卸载。", status=409)
    target = user_plugins_root(settings) / slug
    if target.parent.is_symlink() or target.is_symlink() or (target.exists() and not target.is_dir()):
        raise LedgerError("invalid_plugin", "插件目录类型无效。", status=422)
    removed = target.is_dir()
    if removed:
        shutil.rmtree(target)
    metadata_removed = ledger.delete_setting(MARKETPLACE_PLUGIN_NS, slug)
    plugins.ensure_search_dir(user_plugins_root(settings))
    plugins.reload()
    _publish(bus)
    return {"slug": slug, "deleted": removed or metadata_removed}

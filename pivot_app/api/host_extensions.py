"""Microkernel host introspection, live hot-toggle, live hot-reload, and typed extension config routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from pivot_app.extensions import load_extension_by_id, validate_extension_config
from pivot_app.settings import AppSettings
from pivot_ledger import Ledger


def _cloud_restricted(settings: Any) -> bool:
    return bool(getattr(settings, "cloud_restricted", getattr(settings, "cloud_origin", "")))


def _ext_dirs(settings: AppSettings) -> tuple[Any, ...]:
    return (settings.root_dir / "extensions", *getattr(settings, "extension_dirs", ()))


def _saved_config(ledger: Ledger, ext_id: str) -> dict[str, Any]:
    return {k: v["value"] for k, v in ledger.list_settings(f"ext_cfg:{ext_id}").items() if "value" in v}


def _persisted_enabled(ledger: Ledger, ext_id: str, default: bool) -> bool:
    row = ledger.get_setting("extension", ext_id)
    return row["enabled"] if isinstance(row, dict) and isinstance(row.get("enabled"), bool) else default


def _require_writable_host(host: Any | None, settings: AppSettings) -> None:
    if host is None:
        raise HTTPException(404, "微内核宿主不可用。")
    if _cloud_restricted(settings):
        raise HTTPException(403, "受限云端暂不支持修改扩展。")


async def _toggle_extension(host: Any, ledger: Ledger, settings: AppSettings, ext_id: str, body: dict[str, bool]) -> dict[str, Any]:
    _require_writable_host(host, settings)
    if "enabled" not in body or type(body["enabled"]) is not bool:
        raise HTTPException(422, "需要布尔值字段 enabled。")
    enabled = body["enabled"]
    try:
        manifest, plugin = load_extension_by_id(_ext_dirs(settings), ext_id)
    except KeyError:
        raise HTTPException(404, f"未找到扩展：{ext_id}") from None
    except Exception as exc:
        raise HTTPException(422, f"扩展加载失败：{exc}") from None
    ledger.upsert_setting("extension", ext_id, {"enabled": enabled})
    if not enabled:
        await host.unmount(ext_id)
    elif plugin is not None and ext_id not in host.mounted_plugins:
        host.clear_diagnostic(ext_id)
        host.mount_safe((plugin,), source="extensions")
    host.record_manifest({**manifest.to_dict(config_overrides=_saved_config(ledger, ext_id)), "enabled": enabled})
    return {"id": ext_id, "enabled": enabled, "mounted": ext_id in host.mounted_plugins}


async def _reload_extension(host: Any, ledger: Ledger, settings: AppSettings, ext_id: str) -> dict[str, Any]:
    _require_writable_host(host, settings)
    await host.unmount(ext_id)
    host.clear_diagnostic(ext_id)
    try:
        manifest, plugin = load_extension_by_id(_ext_dirs(settings), ext_id)
    except KeyError:
        raise HTTPException(404, f"未找到扩展：{ext_id}") from None
    except Exception as exc:
        host.record_diagnostic(ext_id, status="error", error=str(exc)[:240], source="reload")
        raise HTTPException(422, f"热重载失败：{exc}") from None
    enabled = _persisted_enabled(ledger, ext_id, manifest.enabled)
    if enabled and plugin is not None:
        host.mount_safe((plugin,), source="extensions")
    host.record_manifest({**manifest.to_dict(config_overrides=_saved_config(ledger, ext_id)), "enabled": enabled})
    return {"id": ext_id, "reloaded": True, "enabled": enabled, "mounted": ext_id in host.mounted_plugins}


def _update_extension_config(host: Any, ledger: Ledger, settings: AppSettings, ext_id: str, body: dict[str, Any]) -> dict[str, Any]:
    _require_writable_host(host, settings)
    try:
        manifest, _ = load_extension_by_id(_ext_dirs(settings), ext_id)
        cleaned = validate_extension_config(manifest.config_schema, body)
    except KeyError:
        raise HTTPException(404, f"未找到扩展：{ext_id}") from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    for key, value in cleaned.items():
        ledger.upsert_setting(f"ext_cfg:{ext_id}", key, {"value": value})
    merged = manifest.resolve_config(_saved_config(ledger, ext_id))
    enabled = _persisted_enabled(ledger, ext_id, manifest.enabled)
    host.record_manifest({**manifest.to_dict(config_overrides=merged), "enabled": enabled})
    return {"id": ext_id, "config": merged}


def register_host_routes(router: APIRouter, ledger: Ledger, settings: AppSettings, host: Any | None) -> None:
    @router.get("/host/plugins")
    def host_plugins() -> dict[str, Any]:
        if host is None:
            return {"plugins": [], "extensions": [], "diagnostics": [], "services": [], "events": [], "waterfalls": []}
        return host.introspect()

    @router.post("/host/extensions/{ext_id}/toggle")
    async def toggle_host_extension(ext_id: str, body: dict[str, bool]) -> dict[str, Any]:
        return await _toggle_extension(host, ledger, settings, ext_id, body)

    @router.post("/host/extensions/{ext_id}/reload")
    async def reload_host_extension(ext_id: str) -> dict[str, Any]:
        return await _reload_extension(host, ledger, settings, ext_id)

    @router.put("/host/extensions/{ext_id}/config")
    def update_host_extension_config(ext_id: str, body: dict[str, Any]) -> dict[str, Any]:
        return _update_extension_config(host, ledger, settings, ext_id, body)

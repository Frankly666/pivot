"""Zero-config drop-in extension discovery for `extensions/<slug>/plugin.toml`.

Drop a folder under `<root_dir>/extensions/<slug>/` with a `plugin.toml` manifest
to mount backend routes, waterfalls, events, and runtime loops with zero kernel edits.
External extensions are fault-isolated so a broken extension records a diagnostic
entry instead of crashing the core control plane.
"""

from __future__ import annotations

import importlib.util
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pivot_app.host import FeaturePlugin

_SLUG_RE = re.compile(r"[a-z][a-z0-9_-]{1,48}")
_MOD_RE = re.compile(r"[a-zA-Z_][a-zA-Z0-9_.]*")
_ATTR_RE = re.compile(r"[a-zA-Z_][a-zA-Z0-9_]*")


@dataclass(frozen=True)
class ExtensionManifest:
    id: str
    name: str
    version: str
    description: str
    enabled: bool
    backend: str
    frontend: str
    root: Path

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "version": self.version,
            "description": self.description,
            "enabled": self.enabled,
            "backend": self.backend,
            "frontend": self.frontend,
            "has_backend": bool(self.backend),
            "has_frontend": bool(self.frontend and (self.root / self.frontend).is_file()),
        }


@dataclass(frozen=True)
class ExtensionDiscoveryResult:
    plugins: tuple[FeaturePlugin, ...]
    manifests: tuple[ExtensionManifest, ...]
    diagnostics: tuple[dict[str, Any], ...]


def parse_manifest(toml_path: Path) -> ExtensionManifest:
    raw = tomllib.loads(toml_path.read_text(encoding="utf-8"))
    section = raw.get("plugin")
    if not isinstance(section, dict):
        raise ValueError("plugin.toml must define a [plugin] table")
    ext_id = str(section.get("id") or toml_path.parent.name).strip()
    if not _SLUG_RE.fullmatch(ext_id):
        raise ValueError(f"invalid extension id: {ext_id!r}")
    name = str(section.get("name") or ext_id).strip()[:80]
    version = str(section.get("version") or "0.1.0").strip()[:32]
    description = str(section.get("description") or "").strip()[:240]
    enabled = bool(section.get("enabled", True))
    backend = str(section.get("backend") or "").strip()
    frontend = str(section.get("frontend") or "").strip()
    return ExtensionManifest(
        id=ext_id, name=name, version=version, description=description,
        enabled=enabled, backend=backend, frontend=frontend, root=toml_path.parent.resolve(),
    )


def _load_backend_plugin(manifest: ExtensionManifest) -> FeaturePlugin:
    mod_name, sep, attr = manifest.backend.partition(":")
    if not sep or not _MOD_RE.fullmatch(mod_name) or not _ATTR_RE.fullmatch(attr):
        raise ValueError(f"invalid backend spec '{manifest.backend}': expected 'module:ClassName'")
    rel_file = Path(*mod_name.split(".")).with_suffix(".py")
    target = (manifest.root / rel_file).resolve()
    if not target.is_relative_to(manifest.root) or not target.is_file():
        raise FileNotFoundError(f"backend module file not found inside extension dir: {rel_file}")
    safe_slug = manifest.id.replace("-", "_")
    full_mod = f"pivot_ext_{safe_slug}_{mod_name.replace('.', '_')}"
    spec = importlib.util.spec_from_file_location(full_mod, target)
    if spec is None or spec.loader is None:
        raise ImportError(f"unable to load extension module: {target}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    obj = getattr(module, attr)
    candidate = obj() if isinstance(obj, type) or (callable(obj) and not isinstance(obj, FeaturePlugin)) else obj
    if not isinstance(candidate, FeaturePlugin):
        raise TypeError(f"extension '{manifest.id}' backend '{manifest.backend}' must implement FeaturePlugin")
    return candidate


def discover_extension_dirs(
    dirs: tuple[Path, ...],
    *,
    overrides: dict[str, bool] | None = None,
) -> ExtensionDiscoveryResult:
    """Scan extension directories for `*/plugin.toml` and load enabled backend plugins."""
    plugins: list[FeaturePlugin] = []
    manifests: list[ExtensionManifest] = []
    diagnostics: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    state_map = overrides or {}

    for base in dirs:
        if not base.is_dir():
            continue
        for toml_path in sorted(base.glob("*/plugin.toml")):
            folder_name = toml_path.parent.name
            try:
                manifest = parse_manifest(toml_path)
                if manifest.id in seen_ids:
                    raise ValueError(f"duplicate extension id: {manifest.id}")
                seen_ids.add(manifest.id)
                effective_enabled = state_map.get(manifest.id, manifest.enabled)
                if effective_enabled != manifest.enabled:
                    manifest = ExtensionManifest(
                        id=manifest.id, name=manifest.name, version=manifest.version,
                        description=manifest.description, enabled=effective_enabled,
                        backend=manifest.backend, frontend=manifest.frontend, root=manifest.root,
                    )
                manifests.append(manifest)
                if not manifest.enabled or not manifest.backend:
                    continue
                plugins.append(_load_backend_plugin(manifest))
            except Exception as exc:
                diagnostics.append({
                    "name": folder_name,
                    "status": "error",
                    "error": str(exc)[:240],
                    "source": str(toml_path.parent),
                })
    return ExtensionDiscoveryResult(
        plugins=tuple(plugins),
        manifests=tuple(manifests),
        diagnostics=tuple(diagnostics),
    )


def load_extension_by_id(dirs: tuple[Path, ...], ext_id: str) -> tuple[ExtensionManifest, FeaturePlugin | None]:
    """Find a specific drop-in extension by id and load its backend plugin if declared."""
    for base in dirs:
        if not base.is_dir():
            continue
        for toml_path in sorted(base.glob("*/plugin.toml")):
            manifest = parse_manifest(toml_path)
            if manifest.id == ext_id:
                plugin = _load_backend_plugin(manifest) if manifest.backend else None
                return manifest, plugin
    raise KeyError(f"extension not found: {ext_id}")

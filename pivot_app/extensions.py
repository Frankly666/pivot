from __future__ import annotations
import importlib.machinery, importlib.util, re, tomllib
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any
from pivot_app.host import FeaturePlugin
_SLUG_RE = re.compile(r"[a-z][a-z0-9_-]{1,48}")
_MOD_RE = re.compile(r"[a-zA-Z_][a-zA-Z0-9_.]*")
_ATTR_RE = re.compile(r"[a-zA-Z_][a-zA-Z0-9_]*")
_CFG_KEY_RE = re.compile(r"[a-z][a-z0-9_]{0,39}")
_CFG_TYPES = frozenset({"string", "int", "float", "bool"})

@dataclass(frozen=True)
class ExtensionConfigField:
    key: str
    type: str
    label: str
    default: Any
    description: str = ""
    def to_dict(self) -> dict[str, Any]:
        return {k: getattr(self, k)
                for k in ("key", "type", "label", "default", "description")}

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
    config_schema: tuple[ExtensionConfigField, ...] = ()
    def resolve_config(self, overrides: dict[str, Any] | None = None) -> dict[str, Any]:
        raw = overrides or {}
        return {f.key: (v if _matches_type(f.type, v) else f.default)
                for f in self.config_schema for v in (raw.get(f.key, f.default),)}
    def to_dict(self, *, config_overrides: dict[str, Any] | None = None) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "version": self.version,
                "description": self.description, "enabled": self.enabled,
                "backend": self.backend, "frontend": self.frontend,
                "has_backend": bool(self.backend),
                "has_frontend": bool(self.frontend and (self.root / self.frontend).is_file()),
                "config_schema": [f.to_dict() for f in self.config_schema],
                "config": self.resolve_config(config_overrides)}

@dataclass(frozen=True)
class ExtensionDiscoveryResult:
    plugins: tuple[FeaturePlugin, ...]
    manifests: tuple[ExtensionManifest, ...]
    diagnostics: tuple[dict[str, Any], ...]

def _matches_type(kind: str, value: Any) -> bool:
    checks = {"bool": lambda v: type(v) is bool, "int": lambda v: type(v) is int,
              "float": lambda v: type(v) in (int, float) and type(v) is not bool,
              "string": lambda v: isinstance(v, str) and len(v) <= 500}
    return checks.get(kind, lambda _: False)(value)

def validate_extension_config(schema: tuple[ExtensionConfigField, ...], values: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(values, dict):
        raise ValueError("扩展配置必须是 JSON 对象。")
    fields = {f.key: f for f in schema}
    unknown = sorted(set(values) - set(fields))
    if unknown:
        raise ValueError(f"包含未声明的配置项：{', '.join(unknown)}")
    for key, val in values.items():
        if not _matches_type(fields[key].type, val):
            raise ValueError(f"配置项 {key} 类型错误，期望 {fields[key].type}。")
    return {key: (float(val) if fields[key].type == "float" else val)
            for key, val in values.items()}

def _parse_config_schema(raw: dict[str, Any]) -> tuple[ExtensionConfigField, ...]:
    section = raw.get("config")
    if section is None:
        return ()
    if not isinstance(section, dict):
        raise ValueError("plugin.toml [config] must be a table")
    fields, defaults = [], {"bool": False, "int": 0, "float": 0.0, "string": ""}
    for key, spec in sorted(section.items()):
        if not _CFG_KEY_RE.fullmatch(str(key)) or not isinstance(spec, dict):
            raise ValueError(f"invalid [config.{key}] entry")
        kind = str(spec.get("type") or "string").strip()
        if kind not in _CFG_TYPES:
            raise ValueError(f"unsupported config type '{kind}' for '{key}'")
        default = spec.get("default", defaults[kind])
        if not _matches_type(kind, default):
            raise ValueError(f"invalid default for config '{key}' (expected {kind})")
        fields.append(ExtensionConfigField(
            str(key), kind, str(spec.get("label") or key).strip()[:60],
            float(default) if kind == "float" else default,
            str(spec.get("description") or "").strip()[:180]))
    return tuple(fields)

def parse_manifest(toml_path: Path) -> ExtensionManifest:
    section = tomllib.loads(toml_path.read_text(encoding="utf-8"))
    plugin = section.get("plugin")
    if not isinstance(plugin, dict):
        raise ValueError("plugin.toml must define a [plugin] table")
    ext_id = str(plugin.get("id") or toml_path.parent.name).strip()
    if not _SLUG_RE.fullmatch(ext_id):
        raise ValueError(f"invalid extension id: {ext_id!r}")
    values = {"name": str(plugin.get("name") or ext_id).strip()[:80],
              "version": str(plugin.get("version") or "0.1.0").strip()[:32],
              "description": str(plugin.get("description") or "").strip()[:240],
              "enabled": bool(plugin.get("enabled", True)),
              "backend": str(plugin.get("backend") or "").strip(),
              "frontend": str(plugin.get("frontend") or "").strip()}
    return ExtensionManifest(ext_id, root=toml_path.parent.resolve(), config_schema=_parse_config_schema(section), **values)

class _FreshSourceLoader(importlib.machinery.SourceFileLoader):
    def get_code(self, fullname: str) -> Any:
        return self.source_to_code(self.get_data(self.path), self.path)

def _load_backend_plugin(manifest: ExtensionManifest) -> FeaturePlugin:
    mod_name, sep, attr = manifest.backend.partition(":")
    if not sep or not _MOD_RE.fullmatch(mod_name) or not _ATTR_RE.fullmatch(attr):
        raise ValueError(f"invalid backend spec '{manifest.backend}': expected 'module:ClassName'")
    rel_file = Path(*mod_name.split(".")).with_suffix(".py")
    target = (manifest.root / rel_file).resolve()
    if not target.is_relative_to(manifest.root) or not target.is_file():
        raise FileNotFoundError(f"backend module file not found inside extension dir: {rel_file}")
    full_mod = f"pivot_ext_{manifest.id.replace('-', '_')}_{mod_name.replace('.', '_')}"
    loader = _FreshSourceLoader(full_mod, str(target))
    spec = importlib.util.spec_from_loader(full_mod, loader)
    if spec is None or spec.loader is None:
        raise ImportError(f"unable to load extension module: {target}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    obj = getattr(module, attr)
    candidate = obj() if isinstance(obj, type) or (callable(obj) and not isinstance(obj, FeaturePlugin)) else obj
    if not isinstance(candidate, FeaturePlugin):
        raise TypeError(f"extension '{manifest.id}' backend '{manifest.backend}' must implement FeaturePlugin")
    return candidate

def discover_extension_dirs(dirs: tuple[Path, ...], *, overrides: dict[str, bool] | None = None) -> ExtensionDiscoveryResult:
    plugins, manifests, diagnostics, seen = [], [], [], set()
    for base in dirs:
        if not base.is_dir():
            continue
        for toml_path in sorted(base.glob("*/plugin.toml")):
            try:
                manifest = parse_manifest(toml_path)
                if manifest.id in seen:
                    raise ValueError(f"duplicate extension id: {manifest.id}")
                seen.add(manifest.id)
                if overrides and manifest.id in overrides:
                    manifest = replace(manifest, enabled=overrides[manifest.id])
                manifests.append(manifest)
                if manifest.enabled and manifest.backend:
                    plugins.append(_load_backend_plugin(manifest))
            except Exception as exc:
                diagnostics.append({"name": toml_path.parent.name, "status": "error", "error": str(exc)[:240], "source": str(toml_path.parent)})
    return ExtensionDiscoveryResult(tuple(plugins), tuple(manifests), tuple(diagnostics))

def load_extension_by_id(dirs: tuple[Path, ...], ext_id: str) -> tuple[ExtensionManifest, FeaturePlugin | None]:
    for base in dirs:
        if not base.is_dir():
            continue
        for toml_path in sorted(base.glob("*/plugin.toml")):
            manifest = parse_manifest(toml_path)
            if manifest.id == ext_id:
                return manifest, _load_backend_plugin(manifest) if manifest.backend else None
    raise KeyError(f"extension not found: {ext_id}")

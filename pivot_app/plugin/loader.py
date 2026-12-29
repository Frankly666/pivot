"""Plugin manifest loader, validator, and archive builder (03 §4)."""
from __future__ import annotations
import hashlib
import io
import json
import re
import tarfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any
import yaml
from pydantic import ConfigDict, Field, ValidationError, create_model
from pivot_ledger.placement import PLATFORM_REQUIREMENTS, PORTABLE_OS, platform_matches
from pivot_ledger.types import TaskState
from pivot_release_update.discovery import PluginContract
_NAME_RE = re.compile(r"^[a-z][a-z0-9-]{1,39}$")
def _model(name: str, fields: dict[str, tuple[Any, Any]], *, forbid: bool = True):
    return create_model(name, __config__=ConfigDict(extra="forbid") if forbid else None, **fields)
PluginRunnerSpec = _model("PluginRunnerSpec", {"executor": (str, "claude-code"), "model": (str, "sonnet"),
    "timeout_s": (int, Field(default=1800, ge=10, le=7200))})
PluginUiSpec = _model("PluginUiSpec", {"renderer": (str, "generic")})
PluginFollowupSpec = _model("PluginFollowupSpec", {
    "id": (str | None, Field(default=None, pattern=_NAME_RE.pattern, exclude_if=lambda value: value is None)),
    "label": (str, ...), "plugin": (str, ...), "goal": (str, ""),
    "on": (list[TaskState], Field(default_factory=lambda: ["done"], min_length=1))})
PluginFollowupSpec.__doc__ = "A followup is offered on the card when the task enters one of `on`; `goal` may use {goal} and {result}."
CoordinationSpec = _model("CoordinationSpec", {
    "prompt": (str, Field(default="", max_length=480)), "recommend": (list[str], Field(default_factory=list, max_length=8))})
PluginManifest = _model("PluginManifest", {
    "coordination": (CoordinationSpec, Field(default_factory=CoordinationSpec)), "apiVersion": (str, "pivot.plugin/v1"),
    "name": (str, ...), "version": (str, "1.0.0"), "summary": (str, Field(max_length=40)),
    "when_to_use": (str, Field(max_length=60)), "inputs": (dict[str, Any], Field(default_factory=dict)),
    "outputs": (list[str], Field(default_factory=list)), "requires": (list[str], Field(default_factory=list)),
    "access": (str, "readonly"), "runner": (PluginRunnerSpec, Field(default_factory=PluginRunnerSpec)),
    "skills": (list[str], Field(default_factory=list)), "followups": (list[PluginFollowupSpec], Field(default_factory=list)),
    "ui": (PluginUiSpec, Field(default_factory=PluginUiSpec))})
@dataclass(frozen=True)
class LoadedPlugin:
    manifest: PluginManifest
    root_dir: Path
    sha256: str
    archive_bytes: bytes
    def catalog_line(self) -> str:
        inputs_s = ", ".join(self.manifest.inputs.keys()) or "goal"
        return f"- {self.manifest.name} ({self.manifest.access}): {self.manifest.summary}；适用:{self.manifest.when_to_use}；输入:[{inputs_s}]"
def _pack_plugin_dir(plugin_dir: Path) -> tuple[bytes, str]:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for f in sorted(plugin_dir.rglob("*")):
            if not f.is_file() or "__pycache__" in f.parts or f.suffix == ".py":
                continue
            rel = f.relative_to(plugin_dir).as_posix()
            data = f.read_bytes()
            ti = tarfile.TarInfo(name=rel)
            ti.size, ti.mtime = len(data), 0
            ti.mode = 0o755 if f.name == "run.sh" else 0o644
            tf.addfile(ti, io.BytesIO(data))
    raw = buf.getvalue()
    raw = raw[:4] + bytes(4) + raw[8:]  # deterministic gzip timestamp
    return raw, hashlib.sha256(raw).hexdigest()
def validate_plugin_dir(
    plugin_dir: Path,
    *,
    known_executors: set[str] | None = None,
    known_renderers: set[str] | None = None,
    worker_labels: list[dict[str, Any]] | None = None,
) -> tuple[PluginManifest | None, list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    yaml_path = plugin_dir / "plugin.yaml"
    if not yaml_path.is_file():
        return None, [f"missing plugin.yaml in {plugin_dir}"], warnings
    errors.extend(f"python code forbidden in plugin dir: {p.relative_to(plugin_dir)}" for p in plugin_dir.rglob("*.py"))
    try:
        raw = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return None, ["plugin.yaml must be a mapping"], warnings
        manifest = PluginManifest.model_validate(raw)
    except (yaml.YAMLError, ValidationError) as exc:
        return None, [str(exc)], warnings
    add = errors.append
    add("unsupported apiVersion") if raw.get("apiVersion", "pivot.plugin/v1") != "pivot.plugin/v1" else None
    ids = [entry.id for entry in manifest.followups if entry.id]
    add("duplicate followup id") if len(set(ids)) != len(ids) else None
    errors.extend("invalid capability key" for ref in manifest.coordination.recommend
                  if not re.fullmatch(r"(skill|mcp|tool):[a-z0-9_-]{1,64}", ref))
    add("symlink forbidden in plugin") if any(p.is_symlink() for p in plugin_dir.rglob("*")) else None
    add(f"invalid plugin name: {manifest.name}") if not _NAME_RE.match(manifest.name) else None
    add(f"invalid access tier: {manifest.access}") if manifest.access not in {"readonly", "worktree", "external"} else None
    execs = known_executors or {"claude-code", "shell-script", "fake"}
    if not manifest.runner.executor or not _NAME_RE.match(manifest.runner.executor):
        add(f"invalid executor name: {manifest.runner.executor}")
    elif known_executors is not None and manifest.runner.executor not in execs:
        add(f"unknown executor: {manifest.runner.executor}")
    add("skills only supported when runner.executor == claude-code") if manifest.skills and manifest.runner.executor != "claude-code" else None
    errors.extend(f"missing skill file: skills/{s}/SKILL.md" for s in manifest.skills
                  if not (plugin_dir / "skills" / s / "SKILL.md").is_file())
    if manifest.runner.executor == "shell-script" and not (plugin_dir / "run.sh").is_file():
        add("executor=shell-script requires run.sh")
    if known_renderers and manifest.ui.renderer not in known_renderers:
        warnings.append(f"renderer '{manifest.ui.renderer}' not registered; frontend falls back to generic card")
    if manifest.access == "external" and not manifest.outputs:
        warnings.append("access=external plugin has empty outputs")
    if worker_labels is not None and manifest.requires and not any(_labels_ok(manifest.requires, lbl) for lbl in worker_labels):
        warnings.append(f"no online worker currently satisfies requires={manifest.requires}")
    return manifest, errors, warnings
def _labels_ok(requires: list[str], labels: dict[str, Any]) -> bool:
    for requirement in requires:
        if requirement in PLATFORM_REQUIREMENTS:
            valid = platform_matches(requirement, labels)
        elif "=" in requirement:
            key, value = requirement.split("=", 1)
            valid = str(labels.get(key, "")) == value
        else:
            valid = bool(labels.get(requirement))
        if not valid:
            return False
    return True
def _platform_view(sub: Path, manifest: PluginManifest, builtin_root: Path) -> PluginManifest:
    """Apply a release-owned scheduling policy, never mutate the frozen plugin archive."""
    if any((sub.parent != builtin_root, builtin_root.is_symlink(), sub.is_symlink(), manifest.name != sub.name,
            manifest.requires != ["os=linux"], manifest.access != "readonly",
            manifest.runner.executor != "claude-code", manifest.outputs != ["report"])):
        return manifest
    policy = builtin_root / "portable-readonly.json"
    if not policy.is_file() or policy.is_symlink():
        return manifest
    try:
        approved = json.loads(policy.read_text(encoding="utf-8"))
        digest = hashlib.sha256((sub / "plugin.yaml").read_bytes()).hexdigest()
    except (OSError, ValueError, RecursionError):
        return manifest
    if approved != {"plugin": manifest.name, "manifest_sha256": digest}:
        return manifest
    return manifest.model_copy(update={"requires": [PORTABLE_OS]})
class PluginRegistry:
    """In-memory snapshot of validated declarative plugins + frozen sha256 archive cache."""
    def __init__(self, search_dirs: list[Path], *, builtin_root: Path | None = None) -> None:
        self._builtin_root = builtin_root or Path(__file__).resolve().parents[2] / "plugins"
        self._search_dirs = list(search_dirs)
        self._by_name: dict[str, LoadedPlugin] = {}
        self._by_sha: dict[tuple[str, str], bytes] = {}
        self.reload()
    def reload(self) -> dict[str, Any]:
        loaded: dict[str, LoadedPlugin] = {}
        archives = dict(self._by_sha)
        subs = (sub for base in self._search_dirs if base.is_dir() for sub in sorted(base.iterdir())
                if sub.is_dir() and not sub.name.startswith("."))
        for sub in subs:
            manifest, errs, _ = validate_plugin_dir(sub)
            if manifest is None or errs:
                continue
            raw_tar, digest = _pack_plugin_dir(sub)
            manifest = _platform_view(sub, manifest, self._builtin_root)
            loaded[manifest.name] = LoadedPlugin(manifest, sub, digest, raw_tar)
            archives[(manifest.name, digest)] = raw_tar
        self._by_name = loaded
        self._by_sha = archives
        return {"count": len(loaded), "plugins": sorted(loaded.keys())}
    def ensure_search_dir(self, directory: Path) -> None:
        """Add a plugin search directory once, ready for a later reload."""
        target = directory.resolve()
        if all(path.resolve() != target for path in self._search_dirs):
            self._search_dirs.append(directory)
    def is_builtin(self, name: str) -> bool:
        """Return whether the active plugin is loaded from the frozen builtin root."""
        loaded = self._by_name.get(name)
        if loaded is None:
            return False
        try:
            loaded.root_dir.resolve().relative_to(self._builtin_root.resolve())
        except ValueError:
            return False
        return loaded.root_dir.resolve().parent == self._builtin_root.resolve()
    def exists(self, name: str) -> bool:
        return name in self._by_name
    def names(self) -> set[str]:
        return set(self._by_name)
    def get(self, name: str) -> LoadedPlugin | None:
        return self._by_name.get(name)
    def get_archive(self, name: str, sha256_val: str) -> bytes | None:
        return self._by_sha.get((name, sha256_val))
    def catalog_lines(self) -> list[str]:
        return [self._by_name[k].catalog_line() for k in sorted(self._by_name)]
    def release_compatibility_inventory(self) -> tuple[PluginContract, ...]:
        """Active external plugins only, from a single validated in-memory registry version."""
        active = self._by_name
        return tuple(PluginContract(
            name, lp.manifest.version, lp.sha256, lp.manifest.apiVersion, lp.manifest.runner.executor,
            lp.manifest.ui.renderer, tuple(sorted(ref.plugin for ref in lp.manifest.followups)))
            for name, lp in sorted(active.items()) if lp.root_dir.parent != self._builtin_root)
    def list_views(self) -> list[dict[str, Any]]:
        return [
            {
                **lp.manifest.model_dump(mode="json"),
                "executor": lp.manifest.runner.executor,
                "renderer": lp.manifest.ui.renderer,
                "sha256": lp.sha256,
            }
            for lp in (self._by_name[k] for k in sorted(self._by_name))
        ]
def validate_cli_main(argv: list[str] | None = None) -> int:
    import sys
    args = argv if argv is not None else sys.argv[1:]
    if len(args) < 2 or args[0] != "validate":
        print("usage: pivot-plugin validate <plugin_dir>")
        return 2
    manifest, errs, warns = validate_plugin_dir(Path(args[1]))
    print(json.dumps({"ok": not errs, "name": manifest.name if manifest else None,
                      "errors": errs, "warnings": warns}, ensure_ascii=False, indent=2))
    return 0 if not errs else 1

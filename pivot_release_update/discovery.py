"""Read-only status for a release preview. No network or install work occurs on a Web read."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import json
from typing import Literal, Protocol

from .artifact import MAX_COMPATIBILITY
from .manifest import (
    Release, UpdateError, authenticate, canonical_json, native_source, strict_object, token, version_order,
)

COMPAT_PATH = "pivot_app/release_compat.json"
CHECK_TTL = timedelta(minutes=10)
Status = Literal["unconfigured", "unchecked", "current", "available", "blocked"]


@dataclass(frozen=True)
class PluginContract:
    name: str
    version: str
    digest: str
    api: str
    runner: str
    renderer: str
    followups: tuple[str, ...]


@dataclass(frozen=True)
class Finding:
    code: str
    plugin: str | None = None


@dataclass(frozen=True)
class ReleasePreview:
    current: Release | None
    state: Status
    target: Release | None = None
    checked_at: datetime | None = None
    valid_until: datetime | None = None
    findings: tuple[Finding, ...] = ()

    def dto(self) -> dict[str, object]:
        def identity(release: Release | None) -> dict[str, str] | None:
            return {"version": release.version, "build_id": release.build_id} if release else None

        return {
            "current": identity(self.current),
            "state": self.state,
            "target": identity(self.target),
            "checked_at": self.checked_at.isoformat() if self.checked_at else None,
            "valid_until": self.valid_until.isoformat() if self.valid_until else None,
            "findings": [{"code": finding.code, "plugin": finding.plugin} for finding in self.findings],
        }


class DiscoverySource(Protocol):
    def read_manifest(self) -> tuple[bytes, bytes]: ...
    def read_compatibility(self, signed_digest: str) -> bytes: ...


@dataclass(frozen=True)
class Compatibility:
    apis: frozenset[str]
    runners: frozenset[str]
    renderers: frozenset[str]
    builtins: frozenset[str]


def _capabilities(value: object, *, is_api: bool = False) -> frozenset[str]:
    if not isinstance(value, list) or len(value) > 300:
        raise UpdateError("invalid compatibility list")
    if is_api:
        values = []
        for member in value:
            if not isinstance(member, str) or not member.startswith("pivot.plugin/"):
                raise UpdateError("invalid plugin API capability")
            values.append("pivot.plugin/" + token(member.split("/", 1)[1]))
    else:
        values = [token(member) for member in value]
    if len(set(values)) != len(values):
        raise UpdateError("duplicate compatibility capability")
    return frozenset(values)


def read_compatibility(raw: bytes, checksum: str, build_id: str) -> Compatibility:
    if not 0 < len(raw) <= MAX_COMPATIBILITY or hashlib.sha256(raw).hexdigest() != checksum:
        raise UpdateError("compatibility metadata integrity not proven")
    try:
        doc = json.loads(raw, object_pairs_hook=strict_object)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise UpdateError("invalid compatibility metadata") from exc
    fields = {"v", "build_id", "apis", "runners", "renderers", "builtins"}
    if (
        not isinstance(doc, dict) or doc.keys() != fields or type(doc["v"]) is not int
        or doc["v"] != 1 or doc["build_id"] != build_id or canonical_json(doc) != raw
    ):
        raise UpdateError("unexpected compatibility metadata")
    return Compatibility(
        _capabilities(doc["apis"], is_api=True), _capabilities(doc["runners"]),
        _capabilities(doc["renderers"]), _capabilities(doc["builtins"]),
    )


def inspect_plugins(active: tuple[PluginContract, ...] | None, candidate: Compatibility) -> tuple[Finding, ...]:
    if active is None or len({p.name for p in active}) != len(active):
        return (Finding("plugin_inventory_unknown"),)
    findings = []
    installed_names = candidate.builtins | {plugin.name for plugin in active}
    for plugin in active:
        if plugin.name in candidate.builtins:
            findings.append(Finding("plugin_builtin_collision", plugin.name))
        if plugin.api not in candidate.apis:
            findings.append(Finding("plugin_api_unsupported", plugin.name))
        if plugin.runner not in candidate.runners:
            findings.append(Finding("plugin_runner_unsupported", plugin.name))
        if plugin.renderer not in candidate.renderers:
            findings.append(Finding("plugin_renderer_unsupported", plugin.name))
        if set(plugin.followups) - installed_names:
            findings.append(Finding("plugin_followup_missing", plugin.name))
    return tuple(findings)


class ReleaseDiscovery:
    """Supplied explicitly by a trusted supervisor. This library starts no timers."""

    def __init__(
        self, *, current: Release | None, source: DiscoverySource | None, public_key: bytes | None,
        platform: tuple[str, str], high_water: int, ready: Callable[[], bool] | None,
        now: Callable[[], datetime],
    ) -> None:
        self._current, self._source, self._key, self._ready = current, source, public_key, ready
        self._platform, self._high_water, self._now = platform, high_water, now
        self._snapshot: tuple[ReleasePreview, tuple[PluginContract, ...] | None] | None = None

    def check(self, active: tuple[PluginContract, ...] | None, *,
              signed: tuple[bytes, bytes] | None = None) -> ReleasePreview:
        """Only a trusted supervisor calls this, not a Web handler or a user-supplied URL."""
        self._snapshot = None
        current, source, key = self._current, self._source, self._key
        native = native_source(source, key)
        if current is None or source is None or (not native and (not key or len(key) != 32)) or self._ready is None:
            return ReleasePreview(current, "unconfigured")
        try:
            ready = self._ready() is True
        except (OSError, UpdateError):
            ready = False
        if not ready:
            return ReleasePreview(current, "unconfigured")
        clock = self._now()
        if clock.tzinfo is None:
            return ReleasePreview(current, "unchecked")
        now = clock.astimezone(timezone.utc)
        try:
            evidence = signed if signed is not None else source.read_manifest()
            manifest = (source.authenticate(*evidence, now=now) if native
                        else authenticate(*evidence, key, now=now))
        except (OSError, UpdateError):
            return ReleasePreview(current, "unchecked")
        target = manifest.release
        common = {"checked_at": now, "valid_until": min(manifest.expires_at, now + CHECK_TTL)}
        findings: tuple[Finding, ...] = ()
        if (target == current and (manifest.os, manifest.arch) == self._platform
                and manifest.updater_protocol == 1):
            view = ReleasePreview(current, "current", **common)
        else:
            if (
                target.sequence <= max(self._high_water, current.sequence)
                or version_order(target.version) <= version_order(current.version)
                or target.build_id == current.build_id
            ):
                findings += (Finding("release_identity_conflict"),)
            if (manifest.os, manifest.arch) != self._platform or manifest.updater_protocol != 1:
                findings += (Finding("platform_incompatible"),)
            if target.schema != current.schema or target.worker_protocol != current.worker_protocol:
                findings += (Finding("migration_required"),)
            if not findings:
                digest = dict(manifest.files).get(COMPAT_PATH)
                if digest is None:
                    findings = (Finding("compatibility_unknown"),)
                else:
                    try:
                        contract = read_compatibility(source.read_compatibility(digest), digest, target.build_id)
                        findings = inspect_plugins(active, contract)
                    except (OSError, UpdateError):
                        findings = (Finding("compatibility_unknown"),)
            view = ReleasePreview(current, "blocked" if findings else "available", target,
                                  findings=findings, **common)
        self._snapshot = view, active
        return view

    def read(self, active: tuple[PluginContract, ...] | None) -> ReleasePreview:
        """Pure projection: does not call ready(), configure a server, or refresh any metadata."""
        if self._snapshot is None:
            configured = bool(self._current and self._source and self._ready
                              and (self._key or native_source(self._source, self._key)))
            return ReleasePreview(self._current, "unchecked" if configured else "unconfigured")
        view, plugins = self._snapshot
        now = self._now()
        if view.valid_until is None or now.tzinfo is None or now >= view.valid_until or active != plugins:
            return ReleasePreview(self._current, "unchecked")
        return view

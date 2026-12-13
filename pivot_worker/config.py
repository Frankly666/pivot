"""Worker configuration and TOML/env loader (stdlib only, 05 G3)."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


def advertised_capabilities() -> dict[str, bool]:
    keys = os.environ.get('PIVOT_CAPABILITY_KEYS', '').split(',')
    return {key: bool(os.environ.get(key)) for key in keys
            if key.isidentifier() and not key.startswith(('PIVOT_', 'ANTHROPIC_'))}


@dataclass(frozen=True)
class WorkerConfig:
    server_url: str
    worker_id: str
    secret: str
    name: str
    labels: dict[str, Any] = field(default_factory=dict)
    capacity: int = 2
    state_dir: Path = field(default_factory=lambda: Path(".pivot-worker").resolve())
    template_dir: Path | None = None
    enabled_executors: tuple[str, ...] = ("claude-code",)
    # Off by default so existing probes can drive non-readonly jobs through the host; this card's Worker turns it on.
    readonly_only: bool = False
    heartbeat_interval_s: float = 30.0
    silence_timeout_s: float = 120.0
    # TOML only: the shape gate caps PIVOT_* environment variables at 25 and scripts/* is off-limits.
    model_map: dict[str, str] = field(default_factory=dict)
    readonly_model: str = ""
    fallback_model: str = ""

    @classmethod
    def from_env_and_toml(cls, toml_path: Path | None = None) -> "WorkerConfig":
        data: dict[str, Any] = {}
        if toml_path and toml_path.is_file():
            data = tomllib.loads(toml_path.read_text(encoding="utf-8"))
        return cls(
            server_url=str(data.get("server_url") or os.getenv("PIVOT_WORKER_SERVER") or "http://127.0.0.1:8441").rstrip("/"),
            worker_id=str(data.get("worker_id") or os.getenv("PIVOT_WORKER_ID") or ""),
            secret=str(data.get("secret") or os.getenv("PIVOT_WORKER_SECRET") or ""),
            name=str(data.get("name") or os.getenv("PIVOT_WORKER_NAME") or "worker-local"),
            labels=dict(data.get("labels") or {"os": "linux", "git": "1"}),
            capacity=int(data.get("capacity") or 2),
            state_dir=Path(str(data.get("state_dir") or ".pivot-worker")).resolve(),
            template_dir=Path(data["template_dir"]).resolve() if data.get("template_dir") else None,
            enabled_executors=tuple(data.get("executors") or ("claude-code",)),
            readonly_only=bool(data.get("readonly_only", False)),
            heartbeat_interval_s=float(data.get("heartbeat_interval_s", 30.0)),
            silence_timeout_s=float(data.get("silence_timeout_s", 120.0)),
            model_map={str(k): str(v) for k, v in (data.get("model_map") or {}).items()},
            readonly_model=str(data.get("readonly_model") or ""),
            fallback_model=str(data.get("fallback_model") or ""),
        )


def gateway_defaults():
    return (str(os.environ.get("PIVOT_MAGPIE_URL") or "").strip(),
            str(os.environ.get("PIVOT_MAGPIE_TOKEN") or "").strip())

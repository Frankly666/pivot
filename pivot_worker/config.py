"""Worker configuration and TOML/env loader (stdlib only, 05 G3)."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Mapping

# The model line is the machine's own local gateway (ADR-0005 §1): the profile never carries it.
DEFAULT_GATEWAY_URL = "http://127.0.0.1:3425"
# A gateway without authentication still needs a non-empty bearer value; this one is not a secret.
GATEWAY_TOKEN_PLACEHOLDER = "pivot-local-loopback"
# What `claude --effort` accepts. Anything else is not passed on, so a bad profile value never fails the CLI.
EFFORT_LEVELS = frozenset({"low", "medium", "high", "xhigh", "max"})


def accepted_effort(value: Any) -> str:
    """The effort to hand the CLI: only the five documented levels, everything else becomes "no effort"."""
    text = value.strip() if isinstance(value, str) else ""
    return text if text in EFFORT_LEVELS else ""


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
    gateway_url: str = DEFAULT_GATEWAY_URL
    gateway_token_file: str = ""
    # Empty means "no local restriction": the control plane decides. `setup` writes ["readonly"] (ADR §7.1).
    allowed_access: tuple[str, ...] = ()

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
            gateway_url=str(data.get("gateway_url") or DEFAULT_GATEWAY_URL).rstrip("/"),
            gateway_token_file=str(data.get("gateway_token_file") or ""),
            allowed_access=tuple(str(a) for a in (data.get("allowed_access") or ())),
        )

    def gateway_token(self) -> str:
        """The machine's gateway token, read from its 0600 file; a missing file is simply no token."""
        if not self.gateway_token_file:
            return ""
        try:
            return Path(self.gateway_token_file).read_text(encoding="utf-8").strip()
        except OSError:
            return ""

    def with_enrollment(self) -> "WorkerConfig":
        """Fill in the credential written by `enroll` / `setup`, so the secret never lives in a TOML or an argument."""
        if self.worker_id and self.secret:
            return self
        path = self.state_dir / "enrollment.json"
        if not path.is_file():
            return self
        import json

        data = json.loads(path.read_text(encoding="utf-8"))
        return replace(self, worker_id=str(data.get("worker_id") or ""), secret=str(data.get("secret") or ""), server_url=str(data.get("server_url") or self.server_url))


@dataclass(frozen=True)
class ExecutorProfile:
    """One tool class's profile as the control plane resolved it for this Job (ADR-0005 §1)."""

    tool_class: str = ""
    model: str = ""
    fallback_model: str = ""
    allowed_access: tuple[str, ...] = ()
    max_concurrent: int = 1  # enforced by the control plane; the Worker stays serial
    timeout_s: float = 0.0
    effort: str = ""
    # The effort the profile asked for when it is not one of EFFORT_LEVELS: reported, never passed on.
    effort_rejected: str = ""
    heartbeat_interval_s: float = 0.0
    enabled: bool = True


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _positive(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        return 0.0
    return float(value)


def parse_profile(tool_class: str, raw: Any) -> ExecutorProfile | None:
    """An old control plane sends no `profile`; anything that is not an object is treated the same way."""
    if not isinstance(raw, dict):
        return None
    access = raw.get("allowed_access")
    return ExecutorProfile(
        tool_class=tool_class,
        model=_text(raw.get("model")),
        fallback_model=_text(raw.get("fallback_model")),
        allowed_access=tuple(_text(a) for a in access if _text(a)) if isinstance(access, list) else (),
        max_concurrent=int(_positive(raw.get("max_concurrent")) or 1),
        timeout_s=_positive(raw.get("timeout_s")),
        effort=_text(raw.get("effort")),
        heartbeat_interval_s=_positive(raw.get("heartbeat_interval_s")),
        enabled=raw.get("enabled", True) is not False,
    )


def resolve_job_profile(cfg: WorkerConfig, job: Mapping[str, Any]) -> ExecutorProfile:
    """Profile from the claim wins, the machine TOML is the fallback, the envelope is the last resort (ADR §1.2).

    `model` stays empty when no profile names one: the adapter then resolves the envelope's own model.
    """
    tool_class = str(job.get("executor") or "")
    prof = parse_profile(tool_class, job.get("profile")) or ExecutorProfile(tool_class=tool_class)
    limits = [x for x in (_positive(job.get("timeout_s")), prof.timeout_s) if x > 0]
    asked = prof.effort or _text(job.get("effort"))
    effort = accepted_effort(asked)
    return replace(
        prof,
        fallback_model=prof.fallback_model or cfg.fallback_model,
        allowed_access=prof.allowed_access or tuple(cfg.allowed_access),
        timeout_s=min(limits) if limits else 0.0,
        effort=effort,
        effort_rejected=asked if asked and not effort else "",
    )

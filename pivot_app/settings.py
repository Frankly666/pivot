"""Centralized settings and fixed protocol constants for pivot_app (03 §2.1, 05 G3)."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Mapping

from pivot_ledger.repo_pin import valid_pin
from pivot_worker.git_contract import valid_paths

JOB_MAX_RETRIES = 3
LEASE_TTL_SECONDS = 120
HEARTBEAT_INTERVAL_SECONDS = 30
APPROVAL_TTL_MINUTES = 15
CLARIFY_TTL_HOURS = 24
WORKER_CLAIM_WAIT_SECONDS = 25
WORKER_TIMESTAMP_SKEW_SECONDS = 120
NONCE_RETENTION_SECONDS = 600


@dataclass(frozen=True)
class SuperAgentPort:
    """One named installation; replacing credentials does not rename its requests."""
    caller: str
    query_token: str = field(repr=False)
    dispatch_token: str = field(repr=False)
    port: int = 18761

    def __post_init__(self):
        if (not re.fullmatch(r"[a-zA-Z0-9_-]{1,48}", self.caller)
                or type(self.port) is not int or not 1024 <= self.port <= 65535 or self.port == 8441
                or self.query_token == self.dispatch_token
                or not all(re.fullmatch(r"[a-zA-Z0-9_-]{32,128}", value)
                           for value in (self.query_token, self.dispatch_token))):
            raise ValueError("invalid Super Agent listener settings")

    @classmethod
    def from_env(cls):
        if os.getenv("PIVOT_SUPER_AGENT_ENABLED") != "1":
            return None
        raw = os.getenv("PIVOT_SUPER_AGENT_PORT", "18761")
        if not re.fullmatch(r"[1-9][0-9]{3,4}", raw):
            raise ValueError("invalid Super Agent port")
        return cls(os.getenv("PIVOT_SUPER_AGENT_CALLER", ""),
                   os.getenv("PIVOT_SUPER_AGENT_QUERY_TOKEN", ""),
                   os.getenv("PIVOT_SUPER_AGENT_DISPATCH_TOKEN", ""), int(raw))


@dataclass(frozen=True)
class CodingProject:
    base_sha: str
    worker_ids: tuple[str, ...]
    git_snapshot_paths: tuple[str, ...] = ()

    def __post_init__(self):
        if not valid_paths(self.git_snapshot_paths):
            raise ValueError("Git evidence requires explicit approved file paths")
        object.__setattr__(self, "git_snapshot_paths", tuple(self.git_snapshot_paths))


@dataclass(frozen=True)
class AppSettings:
    root_dir: Path
    database_url: str
    admin_token: str
    model_gateway_url: str
    model_api_key: str
    router_model: str
    use_fake_router: bool
    terminal_enabled: bool = False
    terminal_cookie: str = ""
    model_console_url: str = ""
    model_console_mode: str = ""
    model_console_backend: str = "http://127.0.0.1:3430"
    model_console_key_file: str = ""
    public_origin: str = ""
    model_console_ca: str = ""
    model_catalog_timeout: float = 3.0
    model_catalog_limit: int = 200
    plugin_paths: tuple[Path, ...] = ()
    feature_plugins: tuple[str, ...] = ()
    extension_dirs: tuple[Path, ...] = ()
    artifacts_dir: Path | None = None
    attachments_dir: Path | None = None
    attachment_ttl_s: int = 3600
    host: str = "127.0.0.1"
    port: int = 8441
    feedback_repository: str = ""
    feedback_publish: bool = False
    super_agent: SuperAgentPort | None = None
    # A deliberately private instance; an empty map disables new coding work but keeps the owner guard.
    coding_projects: Mapping[str, CodingProject] | None = None

    # Only the explicit cloud launcher supplies this. It is not a switch to trust proxy headers.
    cloud_origin: str = ""
    intranet_ingress_uid: int | None = None
    # Explicit opt-in for private owner CVM deployments that expose the full workbench.
    owner_workbench: bool = False

    @property
    def cloud_restricted(self) -> bool:
        return bool(self.cloud_origin) and not self.owner_workbench

    def __post_init__(self):
        projects = self.coding_projects
        ingress = self.intranet_ingress_uid
        if ingress is not None:
            if (not self.cloud_origin or type(ingress) is not int
                    or not 0 < ingress < 2**31 or ingress == os.geteuid()):
                raise ValueError("intranet HTTP needs a distinct, approved local ingress UID")
        if self.cloud_origin:
            from pivot_cloud.auth import authority
            authority(self.cloud_origin, scheme="http" if ingress is not None else "https")
            if self.owner_workbench:
                if projects is None or self.host != "127.0.0.1" or self.public_origin:
                    raise ValueError("CVM owner workbench requires loopback host and owner-scoped coding_projects")
            elif (projects != {} or self.host != "127.0.0.1" or self.public_origin
                    or self.terminal_enabled or self.super_agent or self.model_console_mode or self.model_console_url):
                raise ValueError("cloud requires private control-plane settings and an empty owner-only project map")
        if projects is not None:
            if (self.public_origin or self.host not in {"127.0.0.1", "localhost"}
                    or len(self.terminal_cookie) < 32 or len(projects) > 16):
                raise ValueError("coding projects require a private owner-only loopback instance")
            for key, cfg in projects.items():
                if (not isinstance(cfg, CodingProject) or not valid_pin({"key": key, "base_sha": cfg.base_sha})
                        or not cfg.worker_ids or not all(re.fullmatch(r"[A-Za-z0-9_-]{1,64}", wid) for wid in cfg.worker_ids)):
                    raise ValueError("invalid coding project")
            object.__setattr__(self, "coding_projects", MappingProxyType(dict(projects)))
        local = self.super_agent
        if local and (local.port == self.port or {local.query_token, local.dispatch_token}
                      .intersection((self.admin_token, self.terminal_cookie, self.model_api_key))):
            raise ValueError("Super Agent needs its own port and credentials")

    @classmethod
    def from_env(cls, *, root_dir: Path | None = None, database_url: str | None = None) -> "AppSettings":
        root = (root_dir or Path(os.getenv("PIVOT_ROOT_DIR") or Path(__file__).resolve().parents[1])).resolve()
        db_url = database_url or os.getenv("PIVOT_DATABASE_URL") or "postgresql+psycopg://postgres@127.0.0.1:5432/pivot2_dev"
        extra_paths = tuple(
            Path(p.strip()).expanduser()
            for p in (os.getenv("PIVOT_PLUGIN_PATHS") or "").split(":")
            if p.strip()
        )
        artifacts = Path(os.getenv("PIVOT_ARTIFACTS_DIR") or (root / ".artifacts" / "blobs")).resolve()
        return cls(
            root_dir=root,
            super_agent=SuperAgentPort.from_env(),
            feedback_repository=os.getenv("PIVOT_FEEDBACK_REPOSITORY", ""),
            feedback_publish=os.getenv("PIVOT_FEEDBACK_PUBLISH") == "1",
            database_url=db_url,
            admin_token=os.getenv("PIVOT_ADMIN_TOKEN") or "test-admin-token",
            model_gateway_url=os.getenv("PIVOT_MAGPIE_URL") or "http://127.0.0.1:3425",
            model_api_key=os.getenv("PIVOT_MAGPIE_TOKEN") or "",
            router_model=os.getenv("PIVOT_ROUTER_MODEL") or "",
            use_fake_router=os.getenv("PIVOT_ROUTER_MODE") == "simulated",
            terminal_enabled=os.getenv("PIVOT_TERMINAL_ENABLED")=="1",
            terminal_cookie=os.getenv("PIVOT_TERMINAL_COOKIE", ""),
            model_console_url=os.getenv("PIVOT_MODEL_CONSOLE_URL") or "",
            model_console_mode=os.getenv("PIVOT_MODEL_CONSOLE_MODE") or "",
            model_console_backend=os.getenv("PIVOT_MODEL_CONSOLE_BACKEND") or "http://127.0.0.1:3430",
            model_console_key_file=os.getenv("PIVOT_MODEL_CONSOLE_KEY_FILE") or "",
            public_origin=os.getenv("PIVOT_PUBLIC_ORIGIN") or "",
            model_console_ca=os.getenv("PIVOT_MODEL_CONSOLE_CA") or "",
            model_catalog_timeout=float(os.getenv("PIVOT_MODEL_CATALOG_TIMEOUT") or "3"),
            model_catalog_limit=int(os.getenv("PIVOT_MODEL_CATALOG_LIMIT") or "200"),
            plugin_paths=extra_paths,
            artifacts_dir=artifacts,
            attachments_dir=Path(os.getenv("PIVOT_ATTACHMENTS_DIR") or (root / ".artifacts" / "private-attachments")).resolve(),
            attachment_ttl_s=int(os.getenv("PIVOT_ATTACHMENT_TTL_S") or "3600"),
            host=os.getenv("PIVOT_HOST") or "127.0.0.1",
            port=int(os.getenv("PIVOT_PORT") or "8441"),
        )


def configured_magpie_bin() -> str:
    return os.environ.get("PIVOT_MAGPIE_BIN", "")

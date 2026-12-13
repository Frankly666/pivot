"""Centralized settings and fixed protocol constants for pivot_app (03 §2.1, 05 G3)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

JOB_MAX_RETRIES = 3
LEASE_TTL_SECONDS = 120
HEARTBEAT_INTERVAL_SECONDS = 30
APPROVAL_TTL_MINUTES = 15
CLARIFY_TTL_HOURS = 24
WORKER_CLAIM_WAIT_SECONDS = 25
WORKER_TIMESTAMP_SKEW_SECONDS = 120
NONCE_RETENTION_SECONDS = 600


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
    artifacts_dir: Path | None = None
    attachments_dir: Path | None = None
    attachment_ttl_s: int = 3600
    host: str = "127.0.0.1"
    port: int = 8441
    feedback_repository: str = ""
    feedback_publish: bool = False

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

"""Local dev pgserver + 8441 uvicorn helper for acceptance testing in pivot2_dev."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import pgserver
import psycopg
import uvicorn
from alembic import command
from alembic.config import Config

from pivot_app import AppSettings, create_app

ROOT = Path(__file__).resolve().parents[1]


def ensure_pg_and_migrate(pgdata: Path, db_name: str = "pivot2_dev") -> tuple[Any, str]:  # type: ignore[name-defined]
    pgdata.mkdir(parents=True, exist_ok=True)
    server = pgserver.get_server(pgdata, cleanup_mode=None)
    admin_uri = server.get_uri()
    with psycopg.connect(admin_uri, autocommit=True) as conn:
        exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (db_name,)).fetchone()
        if not exists:
            conn.execute(f'CREATE DATABASE "{db_name}"')
    dsn = server.get_uri(database=db_name).replace("postgresql://", "postgresql+psycopg://", 1)
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", dsn)
    command.upgrade(cfg, "head")
    return server, dsn


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pgdata", type=Path, default=ROOT / ".artifacts" / "pgdata_dev")
    parser.add_argument("--port", type=int, default=8441)
    args = parser.parse_args()

    srv, dsn = ensure_pg_and_migrate(args.pgdata)
    os.environ["PIVOT_DATABASE_URL"] = dsn
    cfg = AppSettings.from_env(root_dir=ROOT, database_url=dsn)
    app = create_app(cfg)
    try:
        uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")
    finally:
        srv.cleanup()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

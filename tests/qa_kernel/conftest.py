"""Real PostgreSQL fixture; no production data, no mocks of the database."""
from __future__ import annotations

import os
from pathlib import Path

import pgserver
import psycopg
import pytest
from alembic import command
from alembic.config import Config

ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"


@pytest.fixture(scope="session")
def qa_pg(tmp_path_factory):
    pgdata = tmp_path_factory.mktemp("qa_pgdata")
    server = pgserver.get_server(pgdata, cleanup_mode="delete")
    yield server
    server.cleanup()


@pytest.fixture()
def qa_database(qa_pg) -> str:
    name = f"qa_t_{os.getpid()}_{id(object()) & 0xFFFFFF:x}"
    admin_uri = qa_pg.get_uri()
    with psycopg.connect(admin_uri, autocommit=True) as conn:
        conn.execute(f'CREATE DATABASE "{name}"')
    try:
        dsn = qa_pg.get_uri(database=name).replace("postgresql://", "postgresql+psycopg://", 1)
        cfg = Config(str(ALEMBIC_INI))
        cfg.set_main_option("sqlalchemy.url", dsn)
        command.upgrade(cfg, "head")
        yield dsn
    finally:
        with psycopg.connect(admin_uri, autocommit=True) as conn:
            conn.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s AND pid <> pg_backend_pid()",
                (name,),
            )
            conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def enroll(ledger, name="qa", labels=None, capacity=4):
    code = ledger.create_join_code(ttl_s=600, uses=10)
    return ledger.enroll(code, name, {"os": "linux", "git": "1",
                                     "executor:claude-code": "fake-1.0", **(labels or {})}, capacity).worker_id

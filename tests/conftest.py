"""Shared PostgreSQL fixtures for pivot2 unit tests."""

from __future__ import annotations

import os
from pathlib import Path

import pgserver
import psycopg
import pytest
from alembic import command
from alembic.config import Config

ALEMBIC_INI = Path(__file__).resolve().parents[1] / "alembic.ini"


@pytest.fixture(scope="session")
def pg_server(tmp_path_factory: pytest.TempPathFactory):
    pgdata = tmp_path_factory.mktemp("pgdata")
    server = pgserver.get_server(pgdata, cleanup_mode="delete")
    yield server
    server.cleanup()


@pytest.fixture()
def database(pg_server) -> str:
    name = f"pivot2_t_{os.getpid()}_{id(object()) & 0xFFFFFF:x}"
    admin_uri = pg_server.get_uri()
    with psycopg.connect(admin_uri, autocommit=True) as conn:
        conn.execute(f'CREATE DATABASE "{name}"')
    try:
        dsn = pg_server.get_uri(database=name).replace("postgresql://", "postgresql+psycopg://", 1)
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

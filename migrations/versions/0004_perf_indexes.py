"""Add hot-path PostgreSQL indexes for expiry, event lookups and idempotency cleanup.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-20
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

INDEXES = (
    ("ix_idempotency_scope_created", "idempotency", ["scope", "created_at"], None),
    ("ix_jobs_leased_until", "jobs", ["state", "lease_until"], "state = 'leased'"),
    ("ix_gates_open_expires", "gates", ["state", "expires_at"], "state = 'open'"),
    ("ix_events_job_id", "events", ["job_id"], None),
    ("ix_events_ingested_at", "events", ["ingested_at"], None),
)


def _has_index(bind: sa.Connection, table: str, index: str) -> bool:
    return any(i["name"] == index for i in sa.inspect(bind).get_indexes(table))


def upgrade() -> None:
    bind = op.get_bind()
    for name, table, columns, predicate in INDEXES:
        if _has_index(bind, table, name):
            continue
        kwargs = {"postgresql_where": sa.text(predicate)} if predicate else {}
        op.create_index(name, table, columns, unique=False, **kwargs)


def downgrade() -> None:
    bind = op.get_bind()
    for name, table, _, _ in reversed(INDEXES):
        if _has_index(bind, table, name):
            op.drop_index(name, table_name=table)

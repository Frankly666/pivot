"""Add jobs.available_at for persisted retry backoff (9 tables unchanged).

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-04

Revision 0001 builds the schema from the live SQLAlchemy metadata, so a fresh
database already carries this column. The upgrade is therefore idempotent: it
only adds what an older database is missing.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def _has_column(bind: sa.Connection, table: str, column: str) -> bool:
    return any(c["name"] == column for c in sa.inspect(bind).get_columns(table))


def _has_index(bind: sa.Connection, table: str, index: str) -> bool:
    return any(i["name"] == index for i in sa.inspect(bind).get_indexes(table))


def upgrade() -> None:
    bind = op.get_bind()
    if not _has_column(bind, "jobs", "available_at"):
        op.add_column("jobs", sa.Column("available_at", sa.DateTime(timezone=True), nullable=True))
        op.execute("UPDATE jobs SET available_at = created_at WHERE available_at IS NULL")
        op.alter_column("jobs", "available_at", nullable=False, server_default=sa.text("now()"))
    if not _has_index(bind, "jobs", "ix_jobs_claimable"):
        op.create_index(
            "ix_jobs_claimable",
            "jobs",
            ["state", "available_at"],
            unique=False,
            postgresql_where=sa.text("state = 'pending'"),
        )


def downgrade() -> None:
    bind = op.get_bind()
    if _has_index(bind, "jobs", "ix_jobs_claimable"):
        op.drop_index("ix_jobs_claimable", table_name="jobs")
    if _has_column(bind, "jobs", "available_at"):
        op.drop_column("jobs", "available_at")

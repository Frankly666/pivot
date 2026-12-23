"""Add partial index for in-flight task messages to eliminate full table scans in claim_job.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-23
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

INDEX_NAME = "ix_messages_task_inflight"
PREDICATE = "task_id IS NOT NULL AND role = 'user' AND status IN ('pending', 'processing')"


def _has_index(bind: sa.Connection, table: str, index: str) -> bool:
    return any(i["name"] == index for i in sa.inspect(bind).get_indexes(table))


def upgrade() -> None:
    bind = op.get_bind()
    if _has_index(bind, "messages", INDEX_NAME):
        return
    op.create_index(
        INDEX_NAME,
        "messages",
        ["task_id"],
        unique=False,
        postgresql_where=sa.text(PREDICATE),
    )


def downgrade() -> None:
    bind = op.get_bind()
    if _has_index(bind, "messages", INDEX_NAME):
        op.drop_index(INDEX_NAME, table_name="messages")

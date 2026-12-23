"""Pivot2 9-table PostgreSQL schema (02 §3.2)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    PrimaryKeyConstraint,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (
        Index("ix_messages_scope", "session_id", "task_id", "status", "created_at", "id"),
        UniqueConstraint("session_id", "client_message_id", name="uq_messages_session_client_id"),
        Index(
            "ix_messages_pending",
            "status",
            "created_at",
            postgresql_where=text("status = 'pending'"),
        ),
        Index(
            "ix_messages_task_inflight",
            "task_id",
            postgresql_where=text("task_id IS NOT NULL AND role = 'user' AND status IN ('pending', 'processing')"),
        ),
    )

    task_id: Mapped[str | None] = mapped_column(String(64))
    consumed_by_turn_id: Mapped[str | None] = mapped_column(String(64))
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    session_id: Mapped[str] = mapped_column(String(128), nullable=False)
    channel: Mapped[str] = mapped_column(String(32), nullable=False)
    client_message_id: Mapped[str] = mapped_column(String(128), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    blocks: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    turn_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Session(Base):
    __tablename__ = "sessions"

    session_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    channel: Mapped[str] = mapped_column(String(32), nullable=False)
    peer_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    focus_task_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Task(Base):
    __tablename__ = "tasks"
    __table_args__ = (
        Index("ix_tasks_wake", "updated_at", postgresql_where=text("wake_version > handled_version")),
        Index(
            "ix_tasks_active",
            "session_id",
            "state",
            "updated_at",
            postgresql_where=text("state NOT IN ('done', 'failed', 'cancelled')"),
        ),
    )

    model_policy: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'"))
    phase: Mapped[str] = mapped_column(String(48), server_default=text("'legacy'"))
    progress_summary: Mapped[str | None] = mapped_column(Text)
    working_state: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'"))
    dispatch_spec: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'"))
    wake_version: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    handled_version: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    wake_round: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    session_id: Mapped[str] = mapped_column(String(128), nullable=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    plugin: Mapped[str] = mapped_column(String(64), nullable=False)
    access: Mapped[str] = mapped_column(String(16), nullable=False)
    repo: Mapped[str | None] = mapped_column(String(128), nullable=True)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    goal: Mapped[str] = mapped_column(Text, nullable=False)
    latest_result: Mapped[str | None] = mapped_column(Text, nullable=True)
    blocker: Mapped[str | None] = mapped_column(Text, nullable=True)
    next_action: Mapped[str | None] = mapped_column(Text, nullable=True)
    artifacts: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    iteration: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    parent_task_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    after_task_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_by_turn: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Event(Base):
    __tablename__ = "events"
    __table_args__ = (
        Index("ix_events_job_id", "job_id"),
        Index("ix_events_ingested_at", "ingested_at"),
    )

    step_id: Mapped[str | None] = mapped_column(String(64))
    branch_id: Mapped[str | None] = mapped_column(String(64))
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    task_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    job_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    kind: Mapped[str] = mapped_column(String(48), nullable=False)
    notify: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    actor: Mapped[str] = mapped_column(String(128), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        Index(
            "uq_jobs_active_slot",
            "task_id", "step_id", "slot_key",
            unique=True,
            postgresql_where=text("state IN ('pending', 'leased')"),
        ),
        Index(
            "ix_jobs_claimable",
            "state",
            "available_at",
            postgresql_where=text("state = 'pending'"),
        ),
        Index(
            "ix_jobs_leased_until",
            "state",
            "lease_until",
            postgresql_where=text("state = 'leased'"),
        ),
    )

    step_id: Mapped[str] = mapped_column(String(64), server_default=text("'initial'"))
    slot_key: Mapped[str] = mapped_column(String(64), server_default=text("'default'"))
    role_label: Mapped[str | None] = mapped_column(String(80))
    parent_job_id: Mapped[str | None] = mapped_column(String(64))
    brief_result: Mapped[str | None] = mapped_column(Text)
    artifact_refs: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default=text("'[]'"))
    workspace_path: Mapped[str | None] = mapped_column(Text)
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    task_id: Mapped[str] = mapped_column(String(64), ForeignKey("tasks.id"), nullable=False)
    iteration: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    envelope: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    requires: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    fencing_token: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    worker_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lease_token_hash: Mapped[str | None] = mapped_column(String(128), nullable=True)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=text("now()"))
    idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False, unique=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Gate(Base):
    __tablename__ = "gates"
    __table_args__ = (
        Index("uq_gates_open_job", "task_id", "job_id", "kind", unique=True,
              postgresql_where=text("state='open' AND job_id IS NOT NULL")),
        Index("uq_gates_open_card", "task_id", "kind", unique=True,
              postgresql_where=text("state='open' AND job_id IS NULL")),
        Index("ix_gates_open_expires", "state", "expires_at",
              postgresql_where=text("state = 'open'")),
    )

    job_id: Mapped[str | None] = mapped_column(String(64))
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    session_id: Mapped[str] = mapped_column(String(128), nullable=False)
    task_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    params_hash: Mapped[str | None] = mapped_column(String(128), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="open")
    resolved_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Worker(Base):
    __tablename__ = "workers"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    labels: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    capacity: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    secret_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    revoked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    paused: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Setting(Base):
    __tablename__ = "settings"
    __table_args__ = (PrimaryKeyConstraint("namespace", "key"),)

    namespace: Mapped[str] = mapped_column(String(64), nullable=False)
    key: Mapped[str] = mapped_column(String(128), nullable=False)
    value: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Idempotency(Base):
    __tablename__ = "idempotency"
    __table_args__ = (
        PrimaryKeyConstraint("scope", "key"),
        Index("ix_idempotency_scope_created", "scope", "created_at"),
    )

    scope: Mapped[str] = mapped_column(String(64), nullable=False)
    key: Mapped[str] = mapped_column(String(192), nullable=False)
    result: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

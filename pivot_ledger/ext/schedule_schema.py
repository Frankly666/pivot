"""Optional extension, independent of core schema revision 0003."""
from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Index, String, UniqueConstraint, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from ..types import LedgerError


class ScheduleBase(DeclarativeBase):
    pass


class Plan(ScheduleBase):
    __tablename__ = "schedules"
    __table_args__ = (Index("ix_schedules_due", "owner", "state", "next_run_at"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner: Mapped[str] = mapped_column(String(64))
    draft: Mapped[dict] = mapped_column(JSON)
    state: Mapped[str] = mapped_column(String(16))
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    version: Mapped[int] = mapped_column(default=1)
    checkpoint: Mapped[dict | None] = mapped_column(JSON)
    read_through: Mapped[int] = mapped_column(default=0)
    last_run: Mapped[dict | None] = mapped_column(JSON)
    fault: Mapped[bool] = mapped_column(default=False)


class Run(ScheduleBase):
    __tablename__ = "schedule_runs"
    __table_args__ = (
        Index("ix_schedule_runs_history", "plan_id", "id"),
        UniqueConstraint("plan_id", "automatic_slot"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    plan_id: Mapped[str] = mapped_column(ForeignKey("schedules.id"))
    automatic_slot: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notified: Mapped[bool]
    detail: Mapped[dict] = mapped_column(JSON)


def installed(db):
    plan, run = db.execute(text(
        "SELECT to_regclass('schedules') IS NOT NULL, to_regclass('schedule_runs') IS NOT NULL"
    )).one()
    if plan != run:
        raise LedgerError("schema", "定时任务存储不完整，请联系管理员检查。", status=503)
    return plan


def ensure_installed(db):
    # First read only after the previous installer has committed or rolled back.
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext('pivot2.schedules.v1'))"))
    if not installed(db):
        ScheduleBase.metadata.create_all(db.connection())

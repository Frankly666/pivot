"""Local calendar rules. Instants and intervals always travel in UTC."""
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from ..redact import redact_text
from ..types import LedgerError


class ScheduleRule(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    type: Literal["once", "interval", "daily", "weekly"]
    at: str | None = Field(default=None, max_length=16)
    minutes: int | None = Field(default=None, ge=15, le=43200)
    weekdays: list[Annotated[int, Field(ge=1, le=7)]] | None = Field(default=None, max_length=7)

    @model_validator(mode="after")
    def coherent(self):
        weekly, interval = self.type == "weekly", self.type == "interval"
        if weekly != bool(self.weekdays) or interval != (self.minutes is not None):
            raise ValueError("时间规则不完整")
        if interval:
            if self.at is not None:
                raise ValueError("间隔计划不可指定本地时刻")
        else:
            fmt = "%Y-%m-%dT%H:%M" if self.type == "once" else "%H:%M"
            dt = datetime.strptime(self.at or "", fmt)
            if dt.strftime(fmt) != self.at or dt.year >= 9999:
                raise ValueError("日期时间格式无效")
        return self


class ScheduleDraft(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=80)
    kind: Literal["reminder", "inspect"]
    body: str = Field(default="", max_length=1200)
    timezone: str = Field(min_length=1, max_length=80)
    schedule: ScheduleRule
    end_at: AwareDatetime | None = None
    task_id: str | None = Field(default=None, min_length=1, max_length=64)
    repo: str | None = Field(default=None, min_length=1, max_length=128)
    watch: Literal["failed", "waiting", "status"] | None = None

    @model_validator(mode="after")
    def validate_fields(self):
        try:
            ZoneInfo(self.timezone)
        except ZoneInfoNotFoundError:
            raise ValueError("无效时区") from None
        for value in (self.title, self.body, self.task_id or "", self.repo or ""):
            if "\x00" in value or redact_text(value) != value:
                raise ValueError("请移除敏感信息")
        if self.schedule.type == "once" and self.end_at:
            raise ValueError("单次提醒无需截止日期")
        if self.kind == "reminder":
            if not self.body or self.task_id or self.repo or self.watch:
                raise ValueError("提醒只接受站内文字")
        elif (self.schedule.type == "once" or self.body or not self.watch or self.task_id and self.repo
              or self.watch == "status" and not self.task_id):
            raise ValueError("巡检范围无效")
        return self


def _instant(wall, zone):
    # fold=0 chooses the earlier occurrence. Round-trip rejects spring gaps.
    utc = wall.replace(tzinfo=zone, fold=0).astimezone(UTC)
    if utc.astimezone(zone).replace(tzinfo=None) == wall:
        return utc


def _nearby(draft, pivot, direction):
    zone = ZoneInfo(draft.timezone)
    rule = draft.schedule
    if rule.type == "once":
        return _instant(datetime.fromisoformat(rule.at), zone)
    day = pivot.astimezone(zone).date()
    hour, minute = map(int, rule.at.split(":"))
    for offset in range(15):  # even a skipped weekly date can miss a whole week
        current = day + timedelta(days=offset * direction)
        if rule.weekdays and current.isoweekday() not in rule.weekdays:
            continue
        utc = _instant(datetime(current.year, current.month, current.day, hour, minute), zone)
        if utc and ((utc > pivot) == (direction > 0)):
            return utc


def upcoming(draft, after):
    rule = draft.schedule
    if rule.type == "interval":
        candidate = after + timedelta(minutes=rule.minutes)
    else:
        candidate = _nearby(draft, after, 1)
    if candidate and candidate > after and (not draft.end_at or candidate <= draft.end_at):
        return candidate


def preview(draft, now):
    upcoming_runs = []
    for _ in range(3):
        now = upcoming(draft, now)
        if not now:
            break
        upcoming_runs.append(now)
    if not upcoming_runs:
        raise LedgerError("no_future_run", "没有可用的未来时刻，请调整时间或截止日期。", status=422)
    return upcoming_runs


def due_slot(draft, first, now):
    """Coalesce downtime in constant space, never iterating over missed intervals."""
    if draft.end_at and now > draft.end_at:
        return first, None, True
    rule = draft.schedule
    if rule.type == "interval":
        step = timedelta(minutes=rule.minutes)
        due = first + ((now - first) // step) * step
    elif rule.type == "once":
        due = first
    else:
        due = _nearby(draft, now, -1) or first
    return due, upcoming(draft, due), now - due > timedelta(hours=24)

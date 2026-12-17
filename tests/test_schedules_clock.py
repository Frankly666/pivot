"""Wall-clock and validation contract for private schedules."""
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from pivot_ledger.schedule_clock import ScheduleDraft, due_slot, preview
from pivot_ledger.types import LedgerError

START = datetime(2026, 12, 15, 0, 0, tzinfo=UTC)


def rule(schedule=None, **extra):
    data = dict(title="提醒", kind="reminder", body="复核", timezone="Asia/Shanghai",
                schedule=schedule or dict(type="interval", minutes=15))
    return ScheduleDraft.model_validate({**data, **extra})


@pytest.mark.parametrize("updates", [
    dict(timezone="Wrong/Zone"), dict(timezone="../UTC"), dict(body=""), dict(title=" "),
    dict(title="secret_key:abcdefghijklmnop"), dict(body="Bearer abcdefghijklmnop"),
    dict(plugin="external"), dict(owner="im:other"), dict(kind="inspect", watch="failed"),
    dict(kind="inspect", body="", watch="status"), dict(task_id="tsk_x"), dict(watch="failed"),
    dict(kind="inspect", body="", watch="waiting", repo="one", task_id="tsk_x"),
    dict(end_at="2026-12-15T12:00"), dict(schedule=dict(type="weekly", at="10:00", weekdays=[])),
    dict(schedule=dict(type="weekly", at="10:00", weekdays=[8])),
    dict(schedule=dict(type="daily", at="25:15")), dict(schedule=dict(type="interval", minutes=14)),
    dict(schedule=dict(type="interval", minutes="60")),
    dict(schedule=dict(type="once", at="2026-02-29T08:00")),
    dict(schedule=dict(type="once", at="2026-12-16T08:00"), end_at="2026-12-16T01:00:00Z"),
])
def test_bad_schedule(updates):
    with pytest.raises(ValidationError):
        rule(**updates)


def test_dst_gaps_and_overlap():
    before = datetime(2026, 3, 7, 12, tzinfo=UTC)
    zone = "America/New_York"
    daily = rule(dict(type="daily", at="02:30"), timezone=zone)
    assert preview(daily, before)[0] == datetime(2026, 3, 9, 6, 30, tzinfo=UTC)
    weekly = rule(dict(type="weekly", at="02:30", weekdays=[7]), timezone=zone)
    assert preview(weekly, before)[0] == datetime(2026, 3, 15, 6, 30, tzinfo=UTC)
    with pytest.raises(LedgerError):
        preview(rule(dict(type="once", at="2026-03-08T02:30"), timezone=zone), before)
    fall = rule(dict(type="daily", at="01:30"), timezone=zone)
    first, second, _ = preview(fall, datetime(2026, 11, 1, tzinfo=UTC))
    assert first == datetime(2026, 11, 1, 5, 30, tzinfo=UTC)
    assert second == first + timedelta(hours=25)
    assert due_slot(fall, first, first + timedelta(hours=1)) == (first, second, False)


def test_week_and_interval_edges():
    weekly = rule(dict(type="weekly", weekdays=[5, 1], at="09:30"))
    assert [t.day for t in preview(weekly, START)] == [18, 21, 25]
    early = rule(end_at="2026-12-15T08:30:00+08:00")
    assert preview(early, START) == [START + timedelta(minutes=m) for m in (15, 30)]
    with pytest.raises(LedgerError):
        preview(early, START + timedelta(minutes=30))
    once = rule(dict(type="once", at="2026-12-15T09:00"))
    assert preview(once, START) == [START + timedelta(hours=1)]
    now = START + timedelta(days=365, minutes=33)
    assert due_slot(rule(), START, now) == (now - timedelta(minutes=3), now + timedelta(minutes=12), False)
    assert due_slot(once, START + timedelta(hours=1), now)[1:] == (None, True)
    assert due_slot(early, START, now)[1:] == (None, True)


def test_inspection_requires_recurring_schedule():
    with pytest.raises(ValidationError):
        rule(dict(type="once", at="2026-12-15T09:00"), kind="inspect", watch="waiting", body="")

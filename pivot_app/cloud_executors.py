"""Cloud executor node health snapshot calculation."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select

from pivot_app.executor_catalog import DEFAULT_EXECUTORS
from pivot_ledger import schema as S
from pivot_ledger.placement import executor_available
from pivot_ledger.types import utcnow

_EXECUTOR_CLASSES = DEFAULT_EXECUTORS.ids()
_EXECUTOR_WINDOW = timedelta(seconds=90)


def _utc_value(value) -> datetime | None:
    if not isinstance(value, datetime):
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _reports_adapter(labels: dict, class_id: str) -> bool:
    return executor_available(labels.get("executor:" + class_id))


def _node_state(worker: S.Worker, labels: dict, now: datetime) -> str:
    if worker.revoked:
        return "revoked"
    if worker.paused:
        return "paused"
    seen = _utc_value(worker.last_seen_at)
    if seen is None:
        return "pending_report"
    if seen > now or now - seen > _EXECUTOR_WINDOW:
        return "stale"
    if labels.get("coordinator_v1") is not True:
        return "pending_report"
    if any(_reports_adapter(labels, class_id) for class_id in _EXECUTOR_CLASSES):
        return "online"
    return "unclassified"


def _latest_valid_report(rows, now: datetime, class_id: str | None = None) -> datetime | None:
    latest = None
    for worker, labels, seen in rows:
        if worker.revoked or seen is None or seen > now:
            continue
        if labels.get("coordinator_v1") is not True:
            continue
        if class_id is not None and not _reports_adapter(labels, class_id):
            continue
        if latest is None or seen > latest:
            latest = seen
    return latest


def _partial_reason(rows, class_id: str) -> str:
    active = [row for row in rows if not row[0].revoked]
    if not active:
        return "revoked"
    if any(state == "paused" and _reports_adapter(labels, class_id)
           for _worker, labels, state, _seen in active):
        return "paused"
    if any(state in ("online", "unclassified") for _worker, _labels, state, _seen in active):
        return "missing_adapter"
    if any(state == "pending_report" for _worker, _labels, state, _seen in active):
        return "pending_report"
    if any(state == "stale" for _worker, _labels, state, _seen in active):
        return "stale"
    if any(state == "paused" for _worker, _labels, state, _seen in active):
        return "paused"
    return "revoked"


def _executor_class_entry(rows: list, current: datetime, class_id: str) -> dict[str, Any]:
    online_nodes = sum(1 for _w, labels, state, _s in rows if state == "online" and _reports_adapter(labels, class_id))
    last_report = _latest_valid_report([(w, labels, seen) for w, labels, _st, seen in rows], current, class_id)
    if not rows:
        state, reason = "unconfigured", "no_registration"
    elif online_nodes:
        state, reason = "online", None
    else:
        state, reason = "partial", _partial_reason(rows, class_id)
    return {
        "id": class_id,
        "state": state,
        "reason": reason,
        "online_nodes": online_nodes,
        "last_report_at": last_report.isoformat() if last_report is not None else None,
    }


def _executor_status_snapshot(ledger, *, now: datetime | None = None) -> dict:
    current = _utc_value(now) or utcnow()
    with ledger.readonly() as db:
        workers = list(db.scalars(select(S.Worker).order_by(S.Worker.created_at, S.Worker.id)))
    rows = []
    counts = {"total": 0, "online": 0, "pending_report": 0, "stale": 0, "paused": 0, "revoked": 0, "unclassified": 0}
    online_expiries = []
    for worker in workers:
        labels = worker.labels if isinstance(worker.labels, dict) else {}
        seen = _utc_value(worker.last_seen_at)
        state = _node_state(worker, labels, current)
        rows.append((worker, labels, state, seen))
        counts["total"] += 1
        counts[state] += 1
        if state == "online" and seen is not None:
            online_expiries.append(seen + _EXECUTOR_WINDOW)
    executors = [_executor_class_entry(rows, current, cid) for cid in _EXECUTOR_CLASSES]
    valid_until = min(current + _EXECUTOR_WINDOW, min(online_expiries)) if online_expiries else current + _EXECUTOR_WINDOW
    latest = _latest_valid_report([(w, labels, seen) for w, labels, _st, seen in rows], current)
    overall = "unconfigured" if not rows else ("online" if any(item["state"] == "online" for item in executors) else "partial")
    return {
        "checked_at": current.isoformat(),
        "valid_until": valid_until.isoformat(),
        "state": overall,
        "last_report_at": latest.isoformat() if latest is not None else None,
        "nodes": counts,
        "executors": executors,
    }

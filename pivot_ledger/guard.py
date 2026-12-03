"""8-step Worker event ingestion guard (02 §3.4, 03 §2.1)."""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from pivot_ledger import schema as S
from pivot_ledger.redact import RedactionError, redact_payload, redact_summary
from pivot_ledger.types import (
    TERMINAL_TASK_STATES,
    EventAck,
    WorkerEventKind,
    WorkerEventV2,
    canonical_json,
    fold_clip,
    sha256_text,
    utcnow,
)

MAX_JOB_ATTEMPTS = 3


def _audit_reject(db: Session, event_id: str, job_id: str | None, task_id: str | None, actor: str, status: str, reason: str) -> EventAck:
    now = utcnow()
    db.execute(
        text(
            "INSERT INTO events (id, task_id, job_id, kind, notify, summary, detail, actor, occurred_at, ingested_at) "
            "VALUES (:id, :tid, :jid, 'event_rejected', false, :sum, CAST(:det AS jsonb), :act, :occ, :ing)"
        ),
        {
            "id": f"evt_rej_{uuid.uuid4().hex[:14]}", "tid": task_id, "jid": job_id,
            "sum": f"拒绝事件 {event_id}: {reason}",
            "det": canonical_json({"rejected_event_id": event_id, "status": status, "reason": reason}),
            "act": actor, "occ": now, "ing": now,
        },
    )
    return EventAck(event_id=event_id, status=status, cancel=status in {"rejected_terminal", "rejected_stale_fencing"})


def _cascade_upstream_failure(db: Session, failed_task_id: str, now: Any) -> None:
    stmt = select(S.Task).where(S.Task.after_task_id == failed_task_id, S.Task.state.notin_(tuple(TERMINAL_TASK_STATES)))
    for dt in db.scalars(stmt).all():
        db.execute(
            text("UPDATE tasks SET state = 'cancelled', blocker = '上游任务失败', next_action = NULL, updated_at = :now WHERE id = :tid"),
            {"now": now, "tid": dt.id},
        )
        for j in db.scalars(select(S.Job).where(S.Job.task_id == dt.id, S.Job.state.in_(("pending", "leased")))).all():
            j.state = "dead"; j.fencing_token += 1; j.updated_at = now
        db.execute(
            text(
                "INSERT INTO events (id, task_id, job_id, kind, notify, summary, detail, actor, occurred_at, ingested_at) "
                "VALUES (:id, :tid, NULL, 'upstream_failed', true, :sum, CAST(:det AS jsonb), 'ledger', :occ, :ing)"
            ),
            {
                "id": f"evt_{uuid.uuid4().hex[:16]}", "tid": dt.id,
                "sum": f"上游任务 {failed_task_id} 未成功，已级联取消",
                "det": canonical_json({"upstream_task_id": failed_task_id}), "occ": now, "ing": now,
            },
        )


def _compute_next(db: Session, task: S.Task, job: S.Job, ev: WorkerEventV2, headline: str | None, clean_sum: str, clean_det: dict[str, Any], artifacts: list[dict[str, Any]], now: Any) -> tuple[str, str | None, str | None, str | None, bool]:
    st, lr, bl, na, notify = task.state, task.latest_result, task.blocker, task.next_action, False
    if ev.kind in {WorkerEventKind.PROGRESS, WorkerEventKind.HEARTBEAT}:
        job.lease_until = now + timedelta(seconds=120); job.updated_at = now
    elif ev.kind == WorkerEventKind.BLOCKED:
        st, bl, na, notify = "waiting", headline, "等待用户回答", True
        db.add(S.Gate(id=f"gat_{uuid.uuid4().hex[:14]}", session_id=task.session_id, task_id=task.id, kind="clarify", payload={"question": ev.question or clean_sum, "job_id": job.id}, expires_at=now + timedelta(hours=24), state="open", created_at=now))
    elif ev.kind == WorkerEventKind.COMPLETED:
        job.state = "done"; job.updated_at = now
        lr, bl, notify = headline, None, True
        if task.access == "readonly":
            st, na = "done", None
        else:
            st, na = "waiting", "待你验收采纳或返工"
            db.add(S.Gate(id=f"gat_{uuid.uuid4().hex[:14]}", session_id=task.session_id, task_id=task.id, kind="review", payload={"headline": headline or "", "detail": clean_det, "artifacts": artifacts}, state="open", created_at=now))
    elif ev.kind == WorkerEventKind.TRANSIENT_ERROR and job.attempts < MAX_JOB_ATTEMPTS:
        job.state = "pending"; job.fencing_token += 1; job.lease_token_hash = None; job.lease_until = None; job.updated_at = now
        st, bl, na = "queued", headline, "等待重试"
    else:
        job.state = "failed"; job.updated_at = now
        st, bl, na, notify = "failed", headline, None, True
        _cascade_upstream_failure(db, task.id, now)
    return st, lr, bl, na, notify


def _apply_transition(db: Session, *, worker_id: str, task: S.Task, job: S.Job, ev: WorkerEventV2, clean_sum: str, clean_det: dict[str, Any], now: Any) -> None:
    headline = fold_clip(clean_det.get("headline") or clean_sum)
    artifacts = [a.model_dump(mode="json") for a in ev.artifacts]
    st, lr, bl, na, notify = _compute_next(db, task, job, ev, headline, clean_sum, clean_det, artifacts, now)
    merged = list(task.artifacts or []) + artifacts
    db.execute(
        text("UPDATE tasks SET state = :st, latest_result = :lr, blocker = :bl, next_action = :na, artifacts = CAST(:art AS jsonb), updated_at = :now WHERE id = :tid"),
        {"st": st, "lr": lr, "bl": bl, "na": na, "art": canonical_json(merged), "now": now, "tid": task.id},
    )
    db.execute(
        text("INSERT INTO events (id, task_id, job_id, kind, notify, summary, detail, actor, occurred_at, ingested_at) VALUES (:id, :tid, :jid, :kind, :notify, :sum, CAST(:det AS jsonb), :act, :occ, :ing)"),
        {"id": ev.event_id, "tid": task.id, "jid": job.id, "kind": ev.kind.value, "notify": notify, "sum": clean_sum, "det": canonical_json(clean_det), "act": worker_id, "occ": ev.occurred_at, "ing": now},
    )


def ingest_event_in_tx(db: Session, worker_id: str, raw_event: WorkerEventV2 | dict[str, Any]) -> EventAck:
    """Guard order: event_id -> schema -> identity -> fencing -> terminal -> paused -> policy -> transition -> single tx write."""
    now = utcnow()
    raw_eid = raw_event.get("event_id", "") if isinstance(raw_event, dict) else raw_event.event_id
    if raw_eid and db.get(S.Event, raw_eid) is not None:
        return EventAck(event_id=raw_eid, status="duplicate")
    try:
        ev = raw_event if isinstance(raw_event, WorkerEventV2) else WorkerEventV2.model_validate(raw_event)
        clean_sum = redact_summary(ev.summary, field="event.summary")
        clean_det = redact_payload(ev.detail.model_dump(mode="json"), field="event.detail")
    except (Exception, RedactionError) as exc:
        return _audit_reject(db, raw_eid or f"evt_bad_{uuid.uuid4().hex[:8]}", None, None, worker_id, "rejected_schema", str(exc))
    if db.get(S.Event, ev.event_id) is not None:
        return EventAck(event_id=ev.event_id, status="duplicate")
    worker = db.get(S.Worker, worker_id)
    job = db.scalars(select(S.Job).where(S.Job.id == ev.job_id).with_for_update()).first()
    if worker is None or worker.revoked or job is None or job.worker_id != worker_id:
        return _audit_reject(db, ev.event_id, ev.job_id, job.task_id if job else None, worker_id, "rejected_identity", "worker_or_job_mismatch")
    if job.lease_token_hash and (not ev.lease_token or sha256_text(ev.lease_token) != job.lease_token_hash):
        return _audit_reject(db, ev.event_id, job.id, job.task_id, worker_id, "rejected_identity", "invalid_lease_token")
    task = db.scalars(select(S.Task).where(S.Task.id == job.task_id).with_for_update()).first()
    if task is None:
        return _audit_reject(db, ev.event_id, job.id, job.task_id, worker_id, "rejected_policy", "task_missing")
    if ev.fencing_token != job.fencing_token:
        return _audit_reject(db, ev.event_id, job.id, task.id, worker_id, "rejected_stale_fencing", f"expected={job.fencing_token},got={ev.fencing_token}")
    if task.state in TERMINAL_TASK_STATES or job.state in {"done", "failed", "dead"}:
        return _audit_reject(db, ev.event_id, job.id, task.id, worker_id, "rejected_terminal", f"task={task.state},job={job.state}")
    rt = db.get(S.Setting, ("runtime", "paused"))
    if (rt and bool((rt.value or {}).get("paused", False))) or worker.paused:
        return _audit_reject(db, ev.event_id, job.id, task.id, worker_id, "rejected_paused", "system_or_worker_paused")
    pol = db.get(S.Setting, ("runtime", "policy"))
    allowed = set((pol.value or {}).get("allowed_access", ["readonly", "worktree", "external"])) if pol else {"readonly", "worktree", "external"}
    if task.access not in allowed:
        return _audit_reject(db, ev.event_id, job.id, task.id, worker_id, "rejected_policy", f"access_denied:{task.access}")
    _apply_transition(db, worker_id=worker_id, task=task, job=job, ev=ev, clean_sum=clean_sum, clean_det=clean_det, now=now)
    return EventAck(event_id=ev.event_id, status="accepted", cancel=False)

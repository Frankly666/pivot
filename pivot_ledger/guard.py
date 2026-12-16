"""8-step Worker event guard, evidence gate, and unified retry transition (02 §3.4, 03 §2.1)."""

from __future__ import annotations

import re
import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from pivot_ledger import schema as S
from pivot_ledger.addenda import pending_revision
from pivot_ledger.delivery import PLACEHOLDERS, accepted_source, report_issue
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
BACKOFF_SECONDS = (30, 120)
APPROVAL_TTL_MINUTES = 15
_NO_ACTION_RE = re.compile(r"(无需|无动作|没有需要|未做任何|不做任何|no\s+action|nothing\s+to\s+do|no\s+changes?)", re.I)
_CHECKED_RE = re.compile(r"(检查|核查|查了|查看|验证|核对|比对|检索|读取|checked|verified|reviewed|inspected|examined)", re.I)
_REASON_RE = re.compile(r"(因为|原因|由于|鉴于|无异常|正常|通过|未见|均已|全部|because|since|all\s+clear|no\s+issue)", re.I)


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


def _notify_once(db: Session, job_id: str, kind: str) -> bool:
    """True when this job has not yet raised a user-facing notice of this kind."""
    return db.execute(text("SELECT 1 FROM events WHERE job_id = :j AND kind = :k AND notify LIMIT 1"), {"j": job_id, "k": kind}).first() is None


def _is_placeholder(value: str) -> bool:
    tokens = re.findall(r"\w+", str(value).lower())
    return not tokens or all(t in PLACEHOLDERS for t in tokens)


def _registration(db: Session, job: S.Job, digest: str, kind: str) -> dict[str, Any] | None:
    return db.scalars(select(S.Event.detail).where(
        S.Event.kind == "artifact_registered", S.Event.job_id == job.id,
        S.Event.detail["sha256"].as_string() == digest, S.Event.detail["kind"].as_string() == kind,
        S.Event.detail["fence"].as_integer() == job.fencing_token,
    )).first()


def register_artifact(db: Session, job: S.Job, sha256_val: str, kind: str, title: str, size: int, *, content: bytes | None = None) -> None:
    """Bind an already uploaded artifact digest to its Job (existing events table, no new table)."""
    if _registration(db, job, sha256_val, kind):
        return
    evidence: dict[str, Any] = {"sha256": sha256_val, "kind": kind, "title": title, "size": size,
                                "fence": job.fencing_token}
    if kind == "report" and content is not None:
        evidence["report_issue"] = report_issue(content, job.envelope.get("upstream") or [])
        if not evidence["report_issue"]:
            # The short headline may stop before the report's checks/reason.
            body = content.decode("utf-8")
            evidence["checked_reason"] = bool(_CHECKED_RE.search(body) and _REASON_RE.search(body))
    now = utcnow()
    db.execute(
        text(
            "INSERT INTO events (id, task_id, job_id, kind, notify, summary, detail, actor, occurred_at, ingested_at) "
            "VALUES (:id, :tid, :jid, 'artifact_registered', false, :sum, CAST(:det AS jsonb), :act, :occ, :ing)"
        ),
        {
            "id": f"evt_art_{uuid.uuid4().hex[:14]}", "tid": job.task_id, "jid": job.id, "sum": f"产物已登记 {title[:120]}",
            "det": canonical_json(evidence),
            "act": job.worker_id or "unknown", "occ": now, "ing": now,
        },
    )


def _receipt_problem(db: Session, job: S.Job, clean_sum: str, clean_det: dict[str, Any], artifacts: list[Any]) -> str | None:
    """Return why a `completed` receipt is not credible, or None when it carries evidence."""
    clean_det.pop("accepted_report", None)  # This field is issued only by the ledger.
    parts = [clean_sum, str(clean_det.get("headline") or "")]
    # Model cost/usage is not a substantive conclusion.
    parts.extend(str(p) for p in clean_det.get("points") or [] if not str(p).startswith(("用量 ", "权限拒绝 ")))
    if all(_is_placeholder(p) for p in parts):
        return "empty_or_placeholder_conclusion"
    joined = " ".join(parts)
    needs_reason = _NO_ACTION_RE.search(joined) and not (_CHECKED_RE.search(joined) and _REASON_RE.search(joined))
    for art in artifacts:
        row = _registration(db, job, art.sha256, art.kind)
        if not row or row["size"] != art.size or art.uri != f"/api/v1/user/artifacts/{art.sha256}":
            return f"artifact_not_uploaded_for_job:{art.sha256[:12]}"
        if art.kind == "report" and "report_issue" in row:
            if row["report_issue"]:
                return str(row["report_issue"])
            if "accepted_report" in clean_det:
                return "ambiguous_report"
            clean_det["accepted_report"] = {k: row[k] for k in ("sha256", "size", "fence")}
            if row.get("checked_reason"):
                needs_reason = False
    if needs_reason:
        return "no_action_without_checks_and_reason"
    task = db.get(S.Task, job.task_id)
    if task.after_task_id:
        source = accepted_source(db, task)
        if not source or job.envelope.get("upstream") != [source]:
            return "stale_source"
    if "accepted_report" not in clean_det and (task.after_task_id or db.scalar(select(S.Task.id).where(
        S.Task.after_task_id == job.task_id, S.Task.state.notin_(tuple(TERMINAL_TASK_STATES))
    ).limit(1))):
        return "required_report_missing"
    return None


def approval_params(task_id: str, iteration: int, plugin: str, repo: str | None, goal: str, access: str) -> dict[str, Any]:
    return {"task_id": task_id, "iteration": iteration, "plugin": plugin, "repo": repo, "goal": goal, "access": access}


def gate_params_hash(kind: str, params: dict[str, Any]) -> str:
    return sha256_text(canonical_json({"kind": kind, **params}))


def reuse_or_open_gate(db: Session, *, session_id: str, task_id: str | None, kind: str, payload: dict[str, Any], now: Any, expires_at: Any = None, params: dict[str, Any] | None = None) -> S.Gate:
    """Same task iteration + gate kind + normalized params reuses the pending card; changed params supersede it."""
    task = db.get(S.Task, task_id) if task_id else None
    if params is None:
        params = {"task_id": task_id, "iteration": task.iteration if task is not None else 0, "payload": payload}
    params_hash = gate_params_hash(kind, params)
    stmt = select(S.Gate).where(S.Gate.task_id == task_id, S.Gate.kind == kind, S.Gate.state == "open").with_for_update()
    stale = [row for row in db.scalars(stmt).all() if row.params_hash != params_hash]
    for row in stale:
        row.state, row.resolved_by, row.resolved_at = "cancelled", "superseded", now
    if stale:
        db.flush()
    for row in db.scalars(stmt).all():
        if row.params_hash == params_hash:
            return row
    gate = S.Gate(id=f"gat_{uuid.uuid4().hex[:14]}", session_id=session_id, task_id=task_id, kind=kind, payload=payload, params_hash=params_hash, expires_at=expires_at, state="open", created_at=now)
    db.add(gate)
    db.flush()
    return gate


def release_or_fail_job(db: Session, task: S.Task, job: S.Job, now: Any, *, headline: str | None, reason: str) -> tuple[str, str | None, str | None, bool]:
    """Single ledger transition for transient receipts and lease recovery.

    Returns (task_state, blocker, next_action, requeued). The old lease is always
    invalidated and fencing advanced; only side-effect-free `readonly` work is requeued.
    """
    job.fencing_token += 1
    job.lease_token_hash, job.lease_until, job.updated_at = None, None, now
    if job.attempts < MAX_JOB_ATTEMPTS and task.access == "readonly":
        delay = BACKOFF_SECONDS[min(max(job.attempts, 1), len(BACKOFF_SECONDS)) - 1]
        job.state, job.available_at = "pending", now + timedelta(seconds=delay)
        return "queued", headline, "等待重试", True
    job.state = "failed"
    blocker = headline or reason
    if task.access != "readonly":
        blocker = f"{blocker}；副作用不明，未自动重跑，请先核对外部状态"
    _cascade_upstream_failure(db, task.id, now)
    return "failed", blocker, None, False


def _compute_next(db: Session, task: S.Task, job: S.Job, ev: WorkerEventV2, headline: str | None, clean_sum: str, clean_det: dict[str, Any], artifacts: list[dict[str, Any]], now: Any) -> tuple[str, str | None, str | None, str | None, bool]:
    st, lr, bl, na, notify = task.state, task.latest_result, task.blocker, task.next_action, False
    if ev.kind in {WorkerEventKind.PROGRESS, WorkerEventKind.HEARTBEAT}:
        job.lease_until = now + timedelta(seconds=120); job.updated_at = now
        if ev.kind == WorkerEventKind.PROGRESS:
            lr = headline
    elif ev.kind == WorkerEventKind.BLOCKED:
        st, bl, na, notify = "waiting", headline, "等待用户回答", True
        reuse_or_open_gate(db, session_id=task.session_id, task_id=task.id, kind="clarify", payload={"question": ev.question or clean_sum, "job_id": job.id}, now=now, expires_at=now + timedelta(hours=24), params={"task_id": task.id, "iteration": task.iteration, "job_id": job.id})
    elif ev.kind == WorkerEventKind.COMPLETED:
        job.state = "done"; job.updated_at = now
        lr, bl, notify = headline, None, True
        revision = task.access == "readonly" and pending_revision(db, job)
        if task.access == "readonly" and not revision:
            st, na = "done", None
        else:
            st = "waiting"
            na = "旧结果不含追加要求，请确认采纳或返工" if revision else "待你验收采纳或返工"
            reuse_or_open_gate(db, session_id=task.session_id, task_id=task.id, kind="review", payload={"headline": headline or "", "detail": clean_det, "artifacts": artifacts}, now=now, params={"task_id": task.id, "iteration": task.iteration, "job_id": job.id})
    elif ev.kind == WorkerEventKind.TRANSIENT_ERROR:
        st, bl, na, requeued = release_or_fail_job(db, task, job, now, headline=headline, reason="transient_error")
        notify = not requeued
    else:
        job.state, job.updated_at = "failed", now
        st, bl, na, notify = "failed", headline, None, True
        _cascade_upstream_failure(db, task.id, now)
    return st, lr, bl, na, notify


def _apply_transition(db: Session, *, worker_id: str, task: S.Task, job: S.Job, ev: WorkerEventV2, clean_sum: str, clean_det: dict[str, Any], now: Any) -> None:
    if ev.session_id:
        job.envelope = {**dict(job.envelope or {}), "session_id": ev.session_id}
    headline = fold_clip(clean_det.get("headline") or clean_sum)
    artifacts = [a.model_dump(mode="json") for a in ev.artifacts]
    st, lr, bl, na, notify = _compute_next(db, task, job, ev, headline, clean_sum, clean_det, artifacts, now)
    if notify and not _notify_once(db, job.id, ev.kind.value):
        notify = False
    merged = list(task.artifacts or []) + (artifacts if ev.kind == WorkerEventKind.COMPLETED else [])
    db.execute(
        text("UPDATE tasks SET state = :st, latest_result = :lr, blocker = :bl, next_action = :na, artifacts = CAST(:art AS jsonb), updated_at = :now WHERE id = :tid"),
        {"st": st, "lr": lr, "bl": bl, "na": na, "art": canonical_json(merged), "now": now, "tid": task.id},
    )
    db.execute(
        text("INSERT INTO events (id, task_id, job_id, kind, notify, summary, detail, actor, occurred_at, ingested_at) VALUES (:id, :tid, :jid, :kind, :notify, :sum, CAST(:det AS jsonb), :act, :occ, :ing)"),
        {"id": ev.event_id, "tid": task.id, "jid": job.id, "kind": ev.kind.value, "notify": notify, "sum": clean_sum, "det": canonical_json(clean_det), "act": worker_id, "occ": ev.occurred_at, "ing": now},
    )


def ingest_event_in_tx(db: Session, worker_id: str, raw_event: WorkerEventV2 | dict[str, Any], *, now: Any = None) -> EventAck:
    """Guard order: event_id -> schema -> identity -> fencing -> terminal -> paused -> policy -> receipt -> transition."""
    now = now or utcnow()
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
    if (job.state != "leased" or not job.lease_token_hash or not job.lease_until
            or job.lease_until <= now or job.iteration != task.iteration or task.state != "working"):
        return _audit_reject(db, ev.event_id, job.id, task.id, worker_id, "rejected_stale_fencing", "inactive_lease")
    rt = db.get(S.Setting, ("runtime", "paused"))
    if (rt and bool((rt.value or {}).get("paused", False))) or worker.paused:
        return _audit_reject(db, ev.event_id, job.id, task.id, worker_id, "rejected_paused", "system_or_worker_paused")
    pol = db.get(S.Setting, ("runtime", "policy"))
    allowed = set((pol.value or {}).get("allowed_access", ["readonly", "worktree", "external"])) if pol else {"readonly", "worktree", "external"}
    if task.access not in allowed:
        return _audit_reject(db, ev.event_id, job.id, task.id, worker_id, "rejected_policy", f"access_denied:{task.access}")
    if ev.kind == WorkerEventKind.COMPLETED:
        problem = _receipt_problem(db, job, clean_sum, clean_det, list(ev.artifacts))
        if problem:
            return _audit_reject(db, ev.event_id, job.id, task.id, worker_id, "rejected_receipt", problem)
    _apply_transition(db, worker_id=worker_id, task=task, job=job, ev=ev, clean_sum=clean_sum, clean_det=clean_det, now=now)
    return EventAck(event_id=ev.event_id, status="accepted", cancel=False)

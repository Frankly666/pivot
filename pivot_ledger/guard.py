"""8-step Worker event guard, evidence gate, and unified retry transition (02 §3.4, 03 §2.1)."""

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
BACKOFF_SECONDS = (30, 120)
APPROVAL_TTL_MINUTES = 15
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
    return EventAck(event_id=event_id, status=status, reason=reason, cancel=status in {"rejected_terminal", "rejected_stale_fencing"})


def _notify_once(db: Session, job_id: str, kind: str) -> bool:
    """True when this job has not yet raised a user-facing notice of this kind."""
    return db.execute(text("SELECT 1 FROM events WHERE job_id = :j AND kind = :k AND notify LIMIT 1"), {"j": job_id, "k": kind}).first() is None


def _artifact_registered(db: Session, job_id: str, sha256_val: str, kind: str) -> bool:
    return db.execute(
        text("SELECT 1 FROM events WHERE kind = 'artifact_registered' AND job_id = :j AND detail->>'sha256' = :s AND detail->>'kind' = :k LIMIT 1"),
        {"j": job_id, "s": sha256_val, "k": kind},
    ).first() is not None


def register_artifact(db: Session, job: S.Job, sha256_val: str, kind: str, title: str, size: int) -> None:
    """Bind an already uploaded artifact digest to its Job (existing events table, no new table)."""
    if _artifact_registered(db, job.id, sha256_val, kind):
        return
    now = utcnow()
    db.execute(
        text(
            "INSERT INTO events (id, task_id, job_id, kind, notify, summary, detail, actor, occurred_at, ingested_at) "
            "VALUES (:id, :tid, :jid, 'artifact_registered', false, :sum, CAST(:det AS jsonb), :act, :occ, :ing)"
        ),
        {
            "id": f"evt_art_{uuid.uuid4().hex[:14]}", "tid": job.task_id, "jid": job.id, "sum": f"产物已登记 {title[:120]}",
            "det": canonical_json({"sha256": sha256_val, "kind": kind, "title": title, "size": size}),
            "act": job.worker_id or "unknown", "occ": now, "ing": now,
        },
    )


def _receipt_problem(db: Session, job: S.Job, clean_sum: str, clean_det: dict[str, Any], artifacts: list[Any], *, hold_review: bool = False, task: S.Task | None = None) -> str | None:
    """Return why a `completed` receipt is not credible, or None when it carries evidence."""
    for art in artifacts:
        if not _artifact_registered(db, job.id, art.sha256, art.kind):
            return f"artifact_not_uploaded_for_job:{art.sha256[:12]}"
    from pivot_ledger.receipts import problem
    error = problem(clean_sum, clean_det)

    if task is not None and not hold_review:
        from pivot_ledger.source_reports import expected
        from pivot_ledger.requirements import read_report
        if proof := expected(db, task, job):
            if len(artifacts) == 1 and read_report(
                db, artifacts[0].model_dump(), source=(proof, clean_sum, clean_det)
            ):
                return None
            return error or 'source_report_mismatch'
    if hold_review:
        from pivot_ledger.release_assessment import receipt_without_observed_gap, reports_observed_gap
        from pivot_ledger.requirements import read_report
        if error == "no_action_without_checks_and_reason" and any(
            reports_observed_gap(read_report(db, a.model_dump(), hold_review=True)) for a in artifacts
        ):
            error = receipt_without_observed_gap(clean_sum, clean_det)
    if error == 'empty_or_placeholder_conclusion' and clean_sum.strip() and artifacts:
        from pivot_ledger.requirements import read_report
        headline = clean_det.get('headline')
        # A scalar report cannot rescue a contradictory visible card result.
        allow_scalar = not hold_review and (not headline or headline == clean_sum[:80])
        if any(read_report(db, a.model_dump(), allow_scalar=allow_scalar, scalar_summary=clean_sum)
               for a in artifacts):
            return None
    return error


def approval_params(task_id: str, iteration: int, plugin: str, repo: str | None, goal: str, access: str, equipment_digest: str | None = None) -> dict[str, Any]:
    """An approval covers exactly these parameters. The equipment digest is present only when the job carries
    capabilities (ADR-0006 §9), so approvals issued before any existed keep their hash."""
    params: dict[str, Any] = {"task_id": task_id, "iteration": iteration, "plugin": plugin, "repo": repo, "goal": goal, "access": access}
    if equipment_digest:
        params["equipment"] = equipment_digest
    return params


def gate_params_hash(kind: str, params: dict[str, Any]) -> str:
    return sha256_text(canonical_json({"kind": kind, **params}))


def reuse_or_open_gate(db: Session, *, session_id: str, task_id: str | None, kind: str, payload: dict[str, Any], now: Any, expires_at: Any = None, params: dict[str, Any] | None = None) -> S.Gate:
    """Same task iteration + gate kind + normalized params reuses the pending card; changed params supersede it."""
    task = db.get(S.Task, task_id) if task_id else None
    if params is None:
        params = {"task_id": task_id, "iteration": task.iteration if task is not None else 0, "payload": payload}
    params_hash = gate_params_hash(kind, params)
    job_id = payload.get("job_id")
    stmt = select(S.Gate).where(S.Gate.session_id == session_id, S.Gate.job_id == job_id, S.Gate.task_id == task_id, S.Gate.kind == kind, S.Gate.state == "open").with_for_update()
    stale = [row for row in db.scalars(stmt).all() if row.params_hash != params_hash]
    for row in stale:
        row.state, row.resolved_by, row.resolved_at = "cancelled", "superseded", now
    if stale:
        db.flush()
    for row in db.scalars(stmt).all():
        if row.params_hash == params_hash:
            return row
    gate = S.Gate(job_id=job_id, id=f"gat_{uuid.uuid4().hex[:14]}", session_id=session_id, task_id=task_id, kind=kind, payload=payload, params_hash=params_hash, expires_at=expires_at, state="open", created_at=now)
    db.add(gate)
    db.flush()
    return gate


RETRY_CONFIRMED = "已核对未执行，允许重试"


def awaiting_verification(db: Session, task_id: str) -> bool:
    """Call with the card locked. The per-job clarification is the durable hold."""
    return db.scalars(select(S.Gate.id).where(
        S.Gate.task_id == task_id, S.Gate.state == "open", S.Gate.kind == "clarify",
        S.Gate.payload["verify_effect"].as_boolean().is_(True),
    ).limit(1)).first() is not None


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
        if task.state=='waiting':
            return 'waiting',task.blocker,task.next_action,True
        return "queued", headline, "等待重试", True
    job.state = "failed"
    blocker = headline or reason
    if task.access != "readonly":
        blocker = f"{blocker}；副作用不明，未自动重跑，请先核对外部状态"
        if task.dispatch_spec:
            # A new wake would otherwise get a fresh dispatch key for the same work.
            from pivot_ledger.wakes import wake
            job.brief_result = blocker[:480]
            question = (f"步骤 {job.step_id} 的执行结果不明。请核对原作业 {job.id}。"
                        f"如确认未执行，请回复“{RETRY_CONFIRMED}”。否则请保留待核对状态或取消本卡。")
            reuse_or_open_gate(db, session_id=task.session_id, task_id=task.id,
                kind="clarify", now=now, payload={"question": question, "job_id": job.id,
                "verify_effect": True, "iteration": job.iteration, "step_id": job.step_id,
                "fence": job.fencing_token, "reason": reason,
                "envelope_hash": (job.envelope or {}).get("envelope_hash")})
            wake(task, blocker)
            task.phase = "clarify"
            return "waiting", blocker, question, False
    from pivot_ledger.wakes import finish_job
    state, pending, action = finish_job(db, task, job, blocker, [])
    return state, pending if state=='waiting' else blocker, action, False


def _compute_next(db: Session, task: S.Task, job: S.Job, ev: WorkerEventV2, headline: str | None, clean_sum: str, clean_det: dict[str, Any], artifacts: list[dict[str, Any]], now: Any) -> tuple[str, str | None, str | None, str | None, bool]:
    from pivot_ledger.wakes import finish_job
    st, lr, bl, na, notify = task.state, task.latest_result, task.blocker, task.next_action, False
    if ev.kind in {WorkerEventKind.PROGRESS, WorkerEventKind.HEARTBEAT}:
        job.lease_until = now + timedelta(seconds=120); job.updated_at = now
        # A metadata-only reasoning receipt carries the provider's thinking in
        # `detail`, not the task wall: don't let an empty headline erase progress.
        if ev.kind == WorkerEventKind.PROGRESS and headline:
            lr = headline
    elif ev.kind == WorkerEventKind.BLOCKED:
        job.state, job.lease_until, job.brief_result = "blocked", None, headline
        st, bl, na, notify = "waiting", headline, "等待用户回答", True
        reuse_or_open_gate(db, session_id=task.session_id, task_id=task.id, kind="clarify", payload={"question": ev.question or clean_sum, "job_id": job.id}, now=now, expires_at=now + timedelta(hours=24), params={"task_id": task.id, "iteration": task.iteration, "job_id": job.id})
    elif ev.kind == WorkerEventKind.COMPLETED:
        job.state = "done"; job.updated_at = now
        lr, bl, notify = headline, None, True
        st, bl, na = finish_job(db, task, job, clean_sum, artifacts)
    elif ev.kind == WorkerEventKind.TRANSIENT_ERROR:
        st, bl, na, requeued = release_or_fail_job(db, task, job, now, headline=headline, reason="transient_error")
        notify = not requeued
    else:
        job.state, job.updated_at = "failed", now
        st, bl, na = finish_job(db, task, job, clean_sum, artifacts)
        notify = True
    return st, lr, bl, na, notify


def _apply_transition(db: Session, *, worker_id: str, task: S.Task, job: S.Job, ev: WorkerEventV2, clean_sum: str, clean_det: dict[str, Any], now: Any) -> None:
    if clean_det.get('workspace_path'):
        job.workspace_path = clean_det['workspace_path']
    if ev.session_id:
        job.envelope = {**dict(job.envelope or {}), "session_id": ev.session_id}
    headline = fold_clip(clean_det.get("headline") or clean_sum)
    artifacts = [a.model_dump(mode="json") for a in ev.artifacts]
    st, lr, bl, na, notify = _compute_next(db, task, job, ev, headline, clean_sum, clean_det, artifacts, now)
    if notify and not _notify_once(db, job.id, ev.kind.value):
        notify = False
    merged = list(task.artifacts or []) + artifacts
    db.execute(
        text("UPDATE tasks SET state = :st, latest_result = :lr, blocker = :bl, next_action = :na, artifacts = CAST(:art AS jsonb), updated_at = :now WHERE id = :tid"),
        {"st": st, "lr": lr, "bl": bl, "na": na, "art": canonical_json(merged), "now": now, "tid": task.id},
    )
    db.execute(
        text("INSERT INTO events (id, task_id, job_id, kind, notify, summary, detail, actor, occurred_at, ingested_at) VALUES (:id, :tid, :jid, :kind, :notify, :sum, CAST(:det AS jsonb), :act, :occ, :ing)"),
        {"id": ev.event_id, "tid": task.id, "jid": job.id, "kind": ev.kind.value, "notify": notify, "sum": clean_sum, "det": canonical_json({**clean_det, "step_id":job.step_id,"branch_id":job.id}), "act": worker_id, "occ": ev.occurred_at, "ing": now},
    )


def lock_job(db: Session, job_id: str):
    """Lock in the same order for receipts and artifact registration."""
    task = db.scalar(select(S.Task).join(S.Job).where(S.Job.id == job_id).with_for_update(of=S.Task))
    job = db.scalars(select(S.Job).where(S.Job.id == job_id).with_for_update()).first()
    return task, job


def current_lease(job: S.Job, now: Any) -> bool:
    return bool(job.state == "leased" and job.lease_token_hash and job.lease_until and job.lease_until > now)


def ingest_event_in_tx(db: Session, worker_id: str, raw_event: WorkerEventV2 | dict[str, Any], *, now: Any = None) -> EventAck:
    """Guard order: event_id -> schema -> identity -> fencing -> terminal -> paused -> policy -> receipt -> transition."""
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
    task, job = lock_job(db, ev.job_id)
    if db.get(S.Event, ev.event_id) is not None:
        return EventAck(event_id=ev.event_id, status="duplicate")
    worker = db.get(S.Worker, worker_id)
    if worker is None or worker.revoked or job is None or job.worker_id != worker_id:
        return _audit_reject(db, ev.event_id, ev.job_id, job.task_id if job else None, worker_id, "rejected_identity", "worker_or_job_mismatch")
    if job.lease_token_hash and (not ev.lease_token or sha256_text(ev.lease_token) != job.lease_token_hash):
        return _audit_reject(db, ev.event_id, job.id, job.task_id, worker_id, "rejected_identity", "invalid_lease_token")
    if task is None:
        return _audit_reject(db, ev.event_id, job.id, job.task_id, worker_id, "rejected_policy", "task_missing")
    if ev.fencing_token != job.fencing_token:
        return _audit_reject(db, ev.event_id, job.id, task.id, worker_id, "rejected_stale_fencing", f"expected={job.fencing_token},got={ev.fencing_token}")
    if task.state in TERMINAL_TASK_STATES or job.state != "leased":
        return _audit_reject(db, ev.event_id, job.id, task.id, worker_id, "rejected_terminal", f"task={task.state},job={job.state}")
    # A row lock can outlast the lease. The sweeper handles requeue, not validity.
    now = now or utcnow()
    if not current_lease(job, now):
        return _audit_reject(db, ev.event_id, job.id, task.id, worker_id, "rejected_stale_fencing", "lease_not_current")
    rt = db.get(S.Setting, ("runtime", "paused"))
    if (rt and bool((rt.value or {}).get("paused", False))) or worker.paused:
        return _audit_reject(db, ev.event_id, job.id, task.id, worker_id, "rejected_paused", "system_or_worker_paused")
    pol = db.get(S.Setting, ("runtime", "policy"))
    allowed = set((pol.value or {}).get("allowed_access", ["readonly", "worktree", "external"])) if pol else {"readonly", "worktree", "external"}
    if task.access not in allowed:
        return _audit_reject(db, ev.event_id, job.id, task.id, worker_id, "rejected_policy", f"access_denied:{task.access}")
    if ev.kind != WorkerEventKind.COMPLETED and any(
            not _artifact_registered(db, job.id, art.sha256, art.kind) for art in ev.artifacts):
        return _audit_reject(db, ev.event_id, job.id, task.id, worker_id,
                             "rejected_receipt", "unregistered_artifact")
    if ev.kind == WorkerEventKind.COMPLETED:
        from pivot_ledger.release_assessment import rollback_review_revision
        revision = rollback_review_revision(task)
        problem = _receipt_problem(db, job, clean_sum, clean_det, list(ev.artifacts), task=task,
                                   hold_review=revision is not None and job.envelope.get("revision") == revision)
        if not problem and not task.dispatch_spec:
            from pivot_ledger.requirements import check_documents, manifest, read_report
            req = manifest('', job.envelope.get('goal', ''))
            if req['documents']:
                bodies = {a.sha256: read_report(db, a.model_dump()) for a in ev.artifacts}
                if check_documents(req, {k:v for k,v in bodies.items() if v}):
                    problem = 'missing_required_report'
        if problem:
            return _audit_reject(db, ev.event_id, job.id, task.id, worker_id, "rejected_receipt", problem)
        if task.access == "worktree":
            from pivot_ledger.git_evidence import accepted_pointer

            if digest := accepted_pointer(db, task, job):
                clean_det.update(git_snapshot_sha256=digest, git_snapshot_fence=job.fencing_token,
                                 git_snapshot_attempt=job.attempts)
    worker.last_seen_at = now
    _apply_transition(db, worker_id=worker_id, task=task, job=job, ev=ev, clean_sum=clean_sum, clean_det=clean_det, now=now)
    return EventAck(event_id=ev.event_id, status="accepted", cancel=False)

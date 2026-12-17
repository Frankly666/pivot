"""Single SQL placement and leasing logic (03 §2, §5)."""

from __future__ import annotations

import secrets
import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import select, text, update
from sqlalchemy.orm import Session, aliased

from pivot_ledger import schema as S
from pivot_ledger.delivery import accepted_source
from pivot_ledger.dependency_control import PAUSED, declined_source
from pivot_ledger.guard import approval_params, gate_params_hash
from pivot_ledger.types import ClaimResult, canonical_json, sha256_text, utcnow


def _labels_match(requires: list[str], worker_labels: dict[str, Any]) -> bool:
    for req in requires:
        if "=" in req:
            k, v = req.split("=", 1)
            if str(worker_labels.get(k, "")) != v:
                return False
        else:
            val = worker_labels.get(req)
            if val is None or val is False or str(val).lower() in {"0", "false"}:
                return False
    return True


def _external_approved(db: Session, task: S.Task, job: S.Job) -> bool:
    """An approval only covers the exact task iteration and parameters it was granted for."""
    if task.access != "external":
        return True
    goal = str((job.envelope or {}).get("goal") or task.goal)
    expected = gate_params_hash("approval", approval_params(task.id, job.iteration, task.plugin, task.repo, goal, task.access))
    row = db.scalars(select(S.Gate).where(S.Gate.task_id == task.id, S.Gate.kind == "approval", S.Gate.state == "resolved").order_by(S.Gate.resolved_at.desc())).first()
    return row is not None and (row.payload or {}).get("decision") == "approve" and row.params_hash == expected


def _lease_matched_job(db: Session, worker: S.Worker, job: S.Job, task: S.Task, upstream: list[dict[str, Any]], now: Any) -> ClaimResult:
    lease_token = f"lse_{secrets.token_urlsafe(18)}"
    job.state = "leased"
    job.worker_id = worker.id
    job.fencing_token += 1
    job.attempts += 1
    job.lease_token_hash = sha256_text(lease_token)
    job.lease_until = now + timedelta(seconds=120)
    job.updated_at = now
    env = dict(job.envelope or {})
    env["fencing_token"] = job.fencing_token
    env["lease_until"] = job.lease_until.isoformat()
    env["upstream"] = upstream
    if upstream:
        db.add(S.Event(id=f"evt_{uuid.uuid4().hex[:16]}", task_id=task.id, job_id=job.id,
                       kind="source_bound", notify=False, summary="已绑定验收通过的上游报告",
                       detail=upstream[0], actor="ledger", occurred_at=now, ingested_at=now))
    env["envelope_hash"] = "sha256:" + sha256_text(canonical_json({k: v for k, v in env.items() if k != "envelope_hash"}))
    job.envelope = env
    db.execute(text("UPDATE tasks SET state = 'working', next_action = NULL, updated_at = :now WHERE id = :tid"), {"now": now, "tid": task.id})
    db.execute(
        text(
            "INSERT INTO events (id, task_id, job_id, kind, notify, summary, detail, actor, occurred_at, ingested_at) "
            "VALUES (:id, :tid, :jid, 'job_leased', false, :sum, CAST(:det AS jsonb), :act, :occ, :ing)"
        ),
        {
            "id": f"evt_{uuid.uuid4().hex[:16]}", "tid": task.id, "jid": job.id,
            "sum": f"Worker {worker.name} 已领取任务",
            "det": canonical_json({"worker_id": worker.id, "fencing_token": job.fencing_token}),
            "act": worker.id, "occ": now, "ing": now,
        },
    )
    return ClaimResult(job_id=job.id, task_id=task.id, lease_token=lease_token, envelope=env)


def claim_job(db: Session, worker_id: str, free_slots: int, *, now: Any = None) -> ClaimResult:
    """Claim one eligible pending job whose backoff has elapsed, via FOR UPDATE SKIP LOCKED."""
    if free_slots <= 0:
        return ClaimResult()
    rt = db.get(S.Setting, ("runtime", "paused"))
    if rt and bool((rt.value or {}).get("paused", False)):
        return ClaimResult()
    worker = db.get(S.Worker, worker_id)
    if worker is None or worker.revoked or worker.paused:
        return ClaimResult()
    now = now or utcnow()
    worker.last_seen_at = now
    # Queued dependencies must not crowd their own producers out of the claim window.
    parent = aliased(S.Task)
    ready = select(parent.id).where(parent.id == S.Task.after_task_id,
                                    parent.session_id == S.Task.session_id, parent.state == "done").exists()
    stmt = (
        select(S.Job)
        .join(S.Task, S.Job.task_id == S.Task.id)
        .where(S.Job.state == "pending", S.Job.available_at <= now,
               S.Job.iteration == S.Task.iteration, S.Task.after_task_id.is_(None) | ready,
               (S.Task.state != "waiting") | S.Task.blocker.is_distinct_from(PAUSED))
        .order_by(S.Task.priority.asc(), (S.Job.worker_id == worker_id).desc(), S.Job.created_at.asc())
        .with_for_update(of=S.Job, skip_locked=True)
        .limit(20)
    )
    labels = dict(worker.labels or {})
    for job in db.scalars(stmt).all():
        task = db.get(S.Task, job.task_id)
        if task is None or task.state not in ("queued", "waiting"):
            continue
        if task.state == "waiting" and task.blocker == PAUSED:
            continue
        if not _labels_match(list(job.requires or []), labels):
            continue
        upstream = []
        if task.after_task_id:
            source = accepted_source(db, task)
            if source is None or (job.envelope.get("upstream") and job.envelope["upstream"] != [source]):
                continue
            if declined_source(db, job, source):
                continue
            upstream = [source]
        if _external_approved(db, task, job):
            return _lease_matched_job(db, worker, job, task, upstream, now)
    return ClaimResult()


def mark_lease_commands(db: Session, task_id: str, job_id: str) -> list[dict[str, Any]]:
    cmds: list[dict[str, Any]] = []
    task = db.get(S.Task, task_id)
    if task and task.state == "cancelled":
        cmds.append({"kind": "cancel", "payload": {"job_id": job_id, "task_id": task_id}})
    rt = db.get(S.Setting, ("runtime", "paused"))
    if rt and bool((rt.value or {}).get("paused", False)):
        cmds.append({"kind": "pause", "payload": {"reason": "runtime_paused"}})
    return cmds


def supersede_job(db: Session, task_id: str, reason: str) -> None:
    now = utcnow()
    db.execute(
        update(S.Job)
        .where(S.Job.task_id == task_id, S.Job.state.in_(("pending", "leased")))
        .values(state="dead", fencing_token=S.Job.fencing_token + 1, updated_at=now)
    )

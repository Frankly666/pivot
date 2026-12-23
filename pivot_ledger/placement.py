"""Single SQL placement and leasing logic (03 §2, §5)."""

from __future__ import annotations

import secrets
import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import and_, bindparam, false, func, or_, select, text, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from pivot_ledger import schema as S
from pivot_ledger.equipment import equipment_digest
from pivot_ledger.guard import approval_params, awaiting_verification, gate_params_hash
from pivot_ledger.repo_pin import task_pin
from pivot_ledger.types import ClaimResult, canonical_json, sha256_text, utcnow


PORTABLE_OS = "os=linux|darwin"
PLATFORM_REQUIREMENTS = (PORTABLE_OS, "os=linux", "os=darwin")


def platform_matches(requirement: str, labels: dict[str, Any]) -> bool:
    # One explicit portable pair; arbitrary plugin labels still use literal equality.
    if requirement == PORTABLE_OS:
        return labels.get("os") in ("linux", "darwin")
    return labels.get("os") == requirement.partition("=")[2]


def executor_available(value: object) -> bool:
    """Accept legacy presence flags and versions, never a failed probe or structured data."""
    if isinstance(value, str):
        return value.strip().casefold() not in {
            "", "0", "false", "off", "none", "null", "unavailable", "unknown", "disabled", "missing",
        }
    return value is True or (type(value) in (int, float) and value > 0)


def _labels_match(requires: list[str], worker_labels: dict[str, Any]) -> bool:
    for req in requires:
        if req in PLATFORM_REQUIREMENTS:
            if not platform_matches(req, worker_labels):
                return False
            continue
        k, exact, v = req.partition("=")
        if k.startswith("executor:") and not executor_available(worker_labels.get(k)):
            return False
        if exact:
            if str(worker_labels.get(k, "")) != v:
                return False
        else:
            val = worker_labels.get(req)
            if val is None or val is False or str(val).lower() in {"0", "false"}:
                return False
    return True


def _upstream_done(db: Session, after_task_id: str | None) -> tuple[bool, list[dict[str, Any]]]:
    if not after_task_id:
        return True, []
    up = db.get(S.Task, after_task_id)
    if up is None or up.state != "done":
        return False, []
    return True, [{"task_id": up.id, "summary": up.latest_result or up.goal, "artifacts": list(up.artifacts or [])}]


def _external_approved(db: Session, task: S.Task, job: S.Job) -> bool:
    """An approval only covers the exact task iteration and parameters it was granted for."""
    if task.access != "external":
        return True
    goal = str((job.envelope or {}).get("goal") or task.goal)
    expected = gate_params_hash("approval", approval_params(task.id, job.iteration, task.plugin, task.repo, goal, task.access, equipment_digest((job.envelope or {}).get("equipment"))))
    row = db.scalars(select(S.Gate).where(S.Gate.task_id == task.id, S.Gate.job_id == (job.id if task.dispatch_spec else None), S.Gate.kind == "approval", S.Gate.state == "resolved").order_by(S.Gate.resolved_at.desc())).first()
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
    env["envelope_hash"] = "sha256:" + sha256_text(canonical_json({k: v for k, v in env.items() if k != "envelope_hash"}))
    job.envelope = env
    db.execute(text("UPDATE tasks SET state = CASE WHEN state='waiting' THEN state ELSE 'working' END, updated_at = :now WHERE id = :tid"), {"now": now, "tid": task.id})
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


def _eligible_requirements(labels):
    """Invert the same label predicate as the post-lock check, including exact labels."""
    names = set(PLATFORM_REQUIREMENTS)
    for key, value in labels.items():
        names.update((key, f"{key}={value}"))
    return sorted(name for name in names if _labels_match([name], labels))


def _candidates(worker_id, now, compatible, labels, pinned_repos=None):
    # Filter before LIMIT so a busy card cannot starve other cards.
    waiting = select(S.Message.id).where(
        S.Message.task_id == S.Task.id, S.Message.role == "user",
        S.Message.status.in_(("pending", "processing"))).exists()
    stmt = (
        select(S.Job)
        .join(S.Task, S.Job.task_id == S.Task.id)
        .where(S.Job.state == "pending", S.Job.available_at <= now, ~waiting,
               S.Task.state.in_(("queued", "waiting", "working")))
        .where(S.Job.requires.contained_by(bindparam("eligible_caps", _eligible_requirements(labels), type_=JSONB)),
               ~S.Task.dispatch_spec.contains({"intent_pending": True}))
        .order_by(S.Task.priority.asc(), (S.Job.worker_id == worker_id).desc().nulls_last(),
                  S.Job.created_at.asc(), S.Job.id.asc())
        .with_for_update(of=[S.Task, S.Job], skip_locked=True)
        .limit(20)
    )
    if labels.get("readonly_only"):
        stmt = stmt.where(S.Task.access == "readonly")
    # Linux-only jobs must not fill a Mac's whole candidate window (or vice versa).
    for req in PLATFORM_REQUIREMENTS:
        if not platform_matches(req, labels):
            stmt = stmt.where(~S.Job.requires.contains([req]))
    review = S.Job.envelope["text_review_v1"].as_boolean()
    stmt = stmt.where(review.is_(True) if labels.get("text_review_v1") is True else review.is_not(True))
    repo = S.Job.envelope["repo"]
    matches = [and_(repo["key"].as_string() == key, repo["base_sha"].as_string() == sha)
               for key, sha in (pinned_repos or {}).items()]
    stmt = stmt.where(or_(S.Task.access != "worktree", or_(false(), *matches)))
    if not compatible:
        stmt = stmt.where(S.Job.envelope["input_only_v1"].as_boolean().is_not(True))
    return stmt


def _repo_allowed(task, job, pinned_repos):
    if task.access != "worktree":
        return True
    pin = task_pin(job, task)
    return bool(pin and (pinned_repos or {}).get(pin["key"]) == pin["base_sha"])


def _load_candidate_tasks(db: Session, candidates: list[S.Job]) -> dict[str, S.Task]:
    task_ids = {job.task_id for job in candidates}
    if len(task_ids) == 1:
        only_id = next(iter(task_ids))
        only_task = db.get(S.Task, only_id)
        return {only_id: only_task} if only_task is not None else {}
    if task_ids:
        return {t.id: t for t in db.scalars(select(S.Task).where(S.Task.id.in_(task_ids)))}
    return {}


def _job_eligible(db: Session, task: S.Task | None, job: S.Job, worker_id: str, labels: dict[str, Any], compatible: bool, pinned_repos: dict[str, str] | None) -> bool:
    if task is None or task.state not in ("queued", "waiting", "working"):
        return False
    if worker_id.startswith("wrk_text_") != (job.envelope.get("text_review_v1") is True):
        return False
    if task.dispatch_spec.get("input_only_v1") or job.envelope.get("input_only_v1"):
        if not compatible or task.dispatch_spec.get("input_only_v1") is not True or job.envelope.get("input_only_v1") is not True:
            return False
    if db.scalar(select(S.Message.id).where(S.Message.task_id == task.id, S.Message.role == "user",
                                            S.Message.status.in_(("pending", "processing"))).limit(1)):
        return False
    if task.dispatch_spec.get("review_pending") or task.dispatch_spec.get("intent_pending"):
        return False
    if (labels.get("readonly_only") and task.access != "readonly") or not _repo_allowed(task, job, pinned_repos):
        return False
    if task.access != "readonly" and task.dispatch_spec and awaiting_verification(db, task.id):
        return False
    return _labels_match(list(job.requires or []), labels)


def claim_job(db: Session, worker_id: str, free_slots: int, *, now: Any = None,
              input_only: bool = False, reported_os: str | None = None,
              pinned_repos: dict[str, str] | None = None) -> ClaimResult:
    """Claim one eligible pending job whose backoff has elapsed, via FOR UPDATE SKIP LOCKED."""
    if free_slots <= 0:
        return ClaimResult()
    rt = db.get(S.Setting, ("runtime", "paused"))
    if rt and bool((rt.value or {}).get("paused", False)):
        return ClaimResult()
    worker = db.get(S.Worker, worker_id)
    if worker is None or worker.revoked or worker.paused:
        return ClaimResult()
    db.execute(text("SELECT pg_advisory_xact_lock(18270521)"))
    checked_at = now or utcnow()
    active = select(func.count()).select_from(S.Job).where(S.Job.state == "leased")
    policy = db.get(S.Setting, ("runtime", "policy"))
    quota = int(policy.value.get("max_concurrent", 8)) if policy else 8
    if db.scalar(active) >= quota or db.scalar(active.where(S.Job.worker_id == worker_id)) >= worker.capacity:
        return ClaimResult()
    labels = dict(worker.labels or {})
    if worker_id.startswith("wrk_text_") != (labels.get("text_review_v1") is True):
        return ClaimResult()
    if reported_os is not None and reported_os != labels.get("os", ""):
        return ClaimResult()
    worker.last_seen_at = checked_at
    compatible = input_only is True and labels.get("input_only_v1") is True
    candidates = db.scalars(_candidates(worker_id, checked_at, compatible, labels, pinned_repos)).all()
    tasks_by_id = _load_candidate_tasks(db, candidates)
    from pivot_ledger.dependencies import input_blocker

    for job in candidates:
        task = tasks_by_id.get(job.task_id)
        if not _job_eligible(db, task, job, worker_id, labels, compatible, pinned_repos):
            continue
        assert task is not None
        up_ok, upstream = _upstream_done(db, task.after_task_id)
        if blocker := input_blocker(db, job):
            from pivot_ledger.guard import reuse_or_open_gate
            task.blocker = task.next_action = blocker
            task.state, job.state = "waiting", "blocked"
            reuse_or_open_gate(db, session_id=task.session_id, task_id=task.id, kind="clarify",
                               payload={"question": task.blocker, "job_id": job.id}, now=checked_at)
            continue
        if up_ok and _external_approved(db, task, job):
            return _lease_matched_job(db, worker, job, task, upstream, now or utcnow())
    return ClaimResult()


def mark_lease_commands(db: Session, task_id: str, job_id: str) -> list[dict[str, Any]]:
    cmds: list[dict[str, Any]] = []
    task = db.get(S.Task, task_id)
    job = db.get(S.Job, job_id)
    if task and (task.state == "cancelled" or (job and job.state == "dead")):
        cmds.append({"kind": "cancel", "payload": {"job_id": job_id, "task_id": task_id}})
    rt = db.get(S.Setting, ("runtime", "paused"))
    if rt and bool((rt.value or {}).get("paused", False)):
        cmds.append({"kind": "pause", "payload": {"reason": "runtime_paused"}})
    return cmds


def supersede_job(db: Session, task_id: str, reason: str) -> None:
    now = utcnow()
    db.execute(
        update(S.Job)
        .where(S.Job.task_id == task_id, S.Job.state.in_(("pending", "leased", "blocked")))
        .values(state="dead", fencing_token=S.Job.fencing_token + 1, updated_at=now)
    )

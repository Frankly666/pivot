from __future__ import annotations
import secrets, uuid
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
_FALSE_VALUES = {"", "0", "false", "off", "none", "null", "unavailable", "unknown", "disabled", "missing"}
def platform_matches(requirement: str, labels: dict[str, Any]) -> bool:
    return labels.get("os") in ("linux", "darwin") if requirement == PORTABLE_OS else labels.get("os") == requirement.partition("=")[2]
def executor_available(value: object) -> bool:
    if isinstance(value, str):
        return value.strip().casefold() not in _FALSE_VALUES
    return value is True or (type(value) in (int, float) and value > 0)
def _labels_match(requires: list[str], labels: dict[str, Any]) -> bool:
    for req in requires:
        if req in PLATFORM_REQUIREMENTS:
            if not platform_matches(req, labels):
                return False
            continue
        key, exact, value = req.partition("=")
        if key.startswith("executor:") and not executor_available(labels.get(key)):
            return False
        if exact and str(labels.get(key, "")) != value:
            return False
        if not exact and (labels.get(req) is None or str(labels.get(req)).lower() in {"0", "false"}):
            return False
    return True
def _upstream_done(db: Session, after_task_id: str | None) -> tuple[bool, list[dict[str, Any]]]:
    if not after_task_id:
        return True, []
    up = db.get(S.Task, after_task_id)
    if up and up.state == "done":
        item = {"task_id": up.id, "summary": up.latest_result or up.goal, "artifacts": list(up.artifacts or [])}
        return True, [item]
    return False, []
def _external_approved(db: Session, task: S.Task, job: S.Job) -> bool:
    if task.access != "external":
        return True
    envelope = job.envelope or {}
    goal = str(envelope.get("goal") or task.goal)
    params = approval_params(task.id, job.iteration, task.plugin, task.repo, goal, task.access, equipment_digest(envelope.get("equipment")))
    expected = gate_params_hash("approval", params)
    query = select(S.Gate).where( S.Gate.task_id == task.id, S.Gate.job_id == (job.id if task.dispatch_spec else None),
        S.Gate.kind == "approval", S.Gate.state == "resolved", ).order_by(S.Gate.resolved_at.desc())
    row = db.scalars(query).first()
    return bool(row and (row.payload or {}).get("decision") == "approve" and row.params_hash == expected)
def _lease_matched_job(db: Session, worker: S.Worker, job: S.Job, task: S.Task, upstream: list[dict[str, Any]], now: Any) -> ClaimResult:
    token = f"lse_{secrets.token_urlsafe(18)}"
    job.state, job.worker_id = "leased", worker.id
    job.fencing_token += 1
    job.attempts += 1
    job.lease_token_hash, job.lease_until, job.updated_at = sha256_text(token), now + timedelta(seconds=120), now
    env = dict(job.envelope or {})
    env.update(fencing_token=job.fencing_token, lease_until=job.lease_until.isoformat(), upstream=upstream)
    env["envelope_hash"] = "sha256:" + sha256_text(canonical_json({k: v for k, v in env.items() if k != "envelope_hash"}))
    job.envelope = env
    db.execute( text("UPDATE tasks SET state = CASE WHEN state='waiting' THEN state ELSE 'working' END, updated_at = :now WHERE id = :tid"),
        {"now": now, "tid": task.id}, )
    detail = {"worker_id": worker.id, "fencing_token": job.fencing_token}
    query = text("INSERT INTO events (id, task_id, job_id, kind, notify, summary, detail, actor, occurred_at, ingested_at) "
                 "VALUES (:id, :tid, :jid, 'job_leased', false, :sum, CAST(:det AS jsonb), :act, :occ, :ing)")
    db.execute(query, {"id": f"evt_{uuid.uuid4().hex[:16]}", "tid": task.id, "jid": job.id, "sum": f"Worker {worker.name} 已领取任务", "det": canonical_json(detail),
                       "act": worker.id, "occ": now, "ing": now})
    return ClaimResult(job_id=job.id, task_id=task.id, lease_token=token, envelope=env)
def _eligible_requirements(labels):
    names = set(PLATFORM_REQUIREMENTS)
    names.update(x for key, value in labels.items() for x in (key, f"{key}={value}"))
    return sorted(name for name in names if _labels_match([name], labels))
def _candidates(worker_id, now, compatible, labels, pinned_repos=None):
    waiting = select(S.Message.id).where(S.Message.task_id == S.Task.id, S.Message.role == "user", S.Message.status.in_(("pending", "processing"))).exists()
    stmt = select(S.Job).join(S.Task, S.Job.task_id == S.Task.id).where( S.Job.state == "pending", S.Job.available_at <= now, ~waiting,
        S.Task.state.in_(("queued", "waiting", "working")), ).where(
        S.Job.requires.contained_by(bindparam("eligible_caps", _eligible_requirements(labels), type_=JSONB)),
        ~S.Task.dispatch_spec.contains({"intent_pending": True}), ).order_by( S.Task.priority.asc(), (S.Job.worker_id == worker_id).desc().nulls_last(),
        S.Job.created_at.asc(), S.Job.id.asc(), ).with_for_update(of=[S.Task, S.Job], skip_locked=True).limit(20)
    if labels.get("readonly_only"):
        stmt = stmt.where(S.Task.access == "readonly")
    for req in PLATFORM_REQUIREMENTS:
        if not platform_matches(req, labels):
            stmt = stmt.where(~S.Job.requires.contains([req]))
    review = S.Job.envelope["text_review_v1"].as_boolean()
    stmt = stmt.where(review.is_(True) if labels.get("text_review_v1") is True else review.is_not(True))
    repo = S.Job.envelope["repo"]
    matches = [and_(repo["key"].as_string() == key, repo["base_sha"].as_string() == sha) for key, sha in (pinned_repos or {}).items()]
    stmt = stmt.where(or_(S.Task.access != "worktree", or_(false(), *matches)))
    return stmt if compatible else stmt.where(S.Job.envelope["input_only_v1"].as_boolean().is_not(True))
def _repo_allowed(task, job, pinned_repos):
    if task.access != "worktree":
        return True
    pin = task_pin(job, task)
    return bool(pin and (pinned_repos or {}).get(pin["key"]) == pin["base_sha"])
def _load_candidate_tasks(db: Session, candidates: list[S.Job]) -> dict[str, S.Task]:
    ids = {job.task_id for job in candidates}
    if not ids:
        return {}
    if len(ids) == 1:
        task_id = next(iter(ids))
        task = db.get(S.Task, task_id)
        return {task_id: task} if task else {}
    return {task.id: task for task in db.scalars(select(S.Task).where(S.Task.id.in_(ids)))}
def _job_eligible(db, task, job, worker_id, labels, compatible, pinned_repos):
    if task is None or task.state not in ("queued", "waiting", "working"):
        return False
    if worker_id.startswith("wrk_text_") != (job.envelope.get("text_review_v1") is True):
        return False
    input_only = task.dispatch_spec.get("input_only_v1") or job.envelope.get("input_only_v1")
    if input_only and (not compatible or task.dispatch_spec.get("input_only_v1") is not True or job.envelope.get("input_only_v1") is not True):
        return False
    waiting = select(S.Message.id).where(S.Message.task_id == task.id, S.Message.role == "user", S.Message.status.in_(("pending", "processing"))).limit(1)
    if db.scalar(waiting) or task.dispatch_spec.get("review_pending") or task.dispatch_spec.get("intent_pending"):
        return False
    if (labels.get("readonly_only") and task.access != "readonly") or not _repo_allowed(task, job, pinned_repos):
        return False
    if task.access != "readonly" and task.dispatch_spec and awaiting_verification(db, task.id):
        return False
    return _labels_match(list(job.requires or []), labels)
def claim_job( db: Session, worker_id: str, free_slots: int, *, now: Any = None, input_only: bool = False, reported_os: str | None = None,
    pinned_repos: dict[str, str] | None = None, ) -> ClaimResult:
    if free_slots <= 0:
        return ClaimResult()
    paused = db.get(S.Setting, ("runtime", "paused"))
    worker = db.get(S.Worker, worker_id)
    if (paused and bool((paused.value or {}).get("paused", False))) or worker is None or worker.revoked or worker.paused:
        return ClaimResult()
    db.execute(text("SELECT pg_advisory_xact_lock(18270521)"))
    checked_at = now or utcnow()
    active = select(func.count()).select_from(S.Job).where(S.Job.state == "leased")
    policy = db.get(S.Setting, ("runtime", "policy"))
    quota = int(policy.value.get("max_concurrent", 8)) if policy else 8
    if db.scalar(active) >= quota or db.scalar(active.where(S.Job.worker_id == worker_id)) >= worker.capacity:
        return ClaimResult()
    labels = dict(worker.labels or {})
    if worker_id.startswith("wrk_text_") != (labels.get("text_review_v1") is True) or (reported_os is not None and reported_os != labels.get("os", "")):
        return ClaimResult()
    worker.last_seen_at = checked_at
    compatible = input_only is True and labels.get("input_only_v1") is True
    candidates = db.scalars(_candidates(worker_id, checked_at, compatible, labels, pinned_repos)).all()
    tasks = _load_candidate_tasks(db, candidates)
    from pivot_ledger.dependencies import input_blocker
    for job in candidates:
        task = tasks.get(job.task_id)
        if not _job_eligible(db, task, job, worker_id, labels, compatible, pinned_repos):
            continue
        assert task is not None
        upstream_ok, upstream = _upstream_done(db, task.after_task_id)
        if blocker := input_blocker(db, job):
            from pivot_ledger.guard import reuse_or_open_gate
            task.blocker = task.next_action = blocker
            task.state, job.state = "waiting", "blocked"
            reuse_or_open_gate( db, session_id=task.session_id, task_id=task.id, kind="clarify",
                payload={"question": task.blocker, "job_id": job.id}, now=checked_at, )
            continue
        if upstream_ok and _external_approved(db, task, job):
            return _lease_matched_job(db, worker, job, task, upstream, checked_at)
    return ClaimResult()
def mark_lease_commands(db: Session, task_id: str, job_id: str) -> list[dict[str, Any]]:
    cmds = []
    task, job = db.get(S.Task, task_id), db.get(S.Job, job_id)
    if task and (task.state == "cancelled" or (job and job.state == "dead")):
        cmds.append({"kind": "cancel", "payload": {"job_id": job_id, "task_id": task_id}})
    paused = db.get(S.Setting, ("runtime", "paused"))
    if paused and bool((paused.value or {}).get("paused", False)):
        cmds.append({"kind": "pause", "payload": {"reason": "runtime_paused"}})
    return cmds
def supersede_job(db: Session, task_id: str, reason: str) -> None:
    query = update(S.Job).where( S.Job.task_id == task_id, S.Job.state.in_(("pending", "leased", "blocked"))
    ).values(state="dead", fencing_token=S.Job.fencing_token + 1, updated_at=utcnow())
    db.execute(query)

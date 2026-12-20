"""Private code evidence: one staged, bounded snapshot per exact Job fence."""
from __future__ import annotations

import hashlib

from pivot_ledger import schema as S
from pivot_ledger.repo_pin import task_pin
from pivot_ledger.types import utcnow

STAGED_KIND = "git_snapshot_staged"


def context(projects, task, job, worker_id):
    if (task is None or job is None or task.session_id != "user:primary" or task.access != "worktree"
            or job.task_id != task.id or job.worker_id != worker_id
            or job.envelope.get("access") != "worktree" or job.envelope.get("executor") != "claude-code"):
        return None
    pin = task_pin(job, task)
    project = (projects or {}).get(pin["key"]) if pin else None
    if (project and project.git_snapshot_paths and project.base_sha == pin["base_sha"]
            and worker_id in project.worker_ids):
        return pin, project.git_snapshot_paths
    return None


def stage_id(job_id, fence):
    return "evt_git_" + hashlib.sha256(f"{job_id}:{fence}".encode()).hexdigest()[:48]


def stage_snapshot(task, job, digest, capture):
    """Build pending evidence metadata inside the same lease/Job lock as registration."""
    now = utcnow()
    return S.Event(id=stage_id(job.id, job.fencing_token), task_id=task.id, job_id=job.id,
                   kind=STAGED_KIND, notify=False, actor=job.worker_id, summary="",
                   occurred_at=now, ingested_at=now,
                   detail={"digest": digest, "fence": job.fencing_token, "attempt": job.attempts,
                           "iteration": job.iteration, "revision": job.envelope["revision"],
                           "repo": dict(job.envelope["repo"]), "paths": sorted(capture.paths)})


def accepted_pointer(db, task, job):
    """Called only after the ordinary completed receipt passes the kernel guard."""
    row = db.get(S.Event, stage_id(job.id, job.fencing_token))
    if (row and job.iteration == task.iteration
            and job.envelope.get("revision") == task.dispatch_spec.get("requirements", {}).get("revision")
            and row.kind == STAGED_KIND and row.job_id == job.id and row.task_id == task.id
            and row.actor == job.worker_id and row.detail.get("fence") == job.fencing_token
            and row.detail.get("attempt") == job.attempts and row.detail.get("iteration") == job.iteration
            and row.detail.get("revision") == job.envelope.get("revision")
            and row.detail.get("repo") == task_pin(job, task)):
        return row.detail["digest"]
    return None

"""Private code evidence: one staged, bounded snapshot per exact Job fence."""
from __future__ import annotations

import hashlib
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from pivot_ledger import schema as S
from pivot_ledger.repo_pin import task_pin
from pivot_ledger.types import utcnow
from pivot_worker.git_contract import MAX_PATHS, MAX_TEXT_BYTES, OID, valid_path, valid_paths

STAGED_KIND = "git_snapshot_staged"
class Change(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    path: str
    before: str | None
    after: str | None

    @model_validator(mode="after")
    def check(self):
        if (not valid_path(self.path) or self.before == self.after
                or any("\0" in x or len(x.encode()) > MAX_TEXT_BYTES
                       for x in (self.before, self.after) if x is not None)):
            raise ValueError("unsupported file")
        return self

    @property
    def status(self):
        return "added" if self.before is None else "deleted" if self.after is None else "modified"

    @property
    def id(self):
        return hashlib.sha256(self.path.encode()).hexdigest()

    def entry(self):
        return {"id": self.id, "path": self.path, "status": self.status}


class GitCapture(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    base_sha: str = Field(pattern=OID)
    head_sha: str = Field(pattern=OID)
    ref_name: str | None = Field(max_length=240, pattern=r"^refs/heads/[^\x00-\x20\x7f]+$")
    scanned_paths: list[str] = Field(max_length=MAX_PATHS)
    omitted_paths: list[str] = Field(max_length=MAX_PATHS)
    files: list[Change] = Field(max_length=MAX_PATHS)

    @model_validator(mode="after")
    def check(self):
        paths = self.scanned_paths + self.omitted_paths
        changed = [x.path for x in self.files]
        if (not paths or not valid_paths(paths) or len(set(changed)) != len(changed)
                or not set(changed).issubset(self.scanned_paths)):
            raise ValueError("invalid capture scope")
        return self

    @property
    def paths(self):
        return frozenset(self.scanned_paths + self.omitted_paths)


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

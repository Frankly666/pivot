"""Only the authenticated owner can read accepted task-scoped Git captures."""
from __future__ import annotations

import asyncio
from datetime import timedelta
import hashlib
from pathlib import Path
import re
import os
import secrets
import stat
from contextlib import contextmanager

from fastapi import Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from sqlalchemy import select

from pivot_app.api.coding_projects import private_web
from pivot_app.api.git_line_counts import MAX_COUNT_INPUT, MAX_COUNT_PAIRS, MAX_LIST_CELLS, count_lines
from pivot_ledger import LedgerError, schema as S
from pivot_ledger.git_evidence import context
from pivot_worker.git_contract import DIGEST, MAX_BODY, MAX_PATHS, MAX_TEXT_BYTES, OID, valid_path, valid_paths
from pivot_ledger.types import utcnow

_PRIVATE = {"Cache-Control": "private, no-store", "Vary": "Cookie", "X-Content-Type-Options": "nosniff"}
_LIFETIME = timedelta(days=7)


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


def _blob(settings, digest) -> Path:
    return (settings.artifacts_dir or settings.root_dir / ".artifacts" / "blobs") / "private-git-evidence" / digest


@contextmanager
def _private_dir(path: Path):
    fd = os.open(path, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
    try:
        info = os.fstat(fd)
        if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise PermissionError("invalid evidence store")
        yield fd
    finally:
        os.close(fd)


def _read_bytes(fd, name):
    item = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    with os.fdopen(item, "rb") as stream:
        info = os.fstat(item)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1):
            raise PermissionError("invalid evidence file")
        return stream.read(MAX_BODY + 1)


def _store(path, body):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with _private_dir(path.parent) as fd:
        temp = ".staged-" + secrets.token_hex(16)
        item = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
        try:
            with os.fdopen(item, "wb") as stream:
                stream.write(body)
            try:
                os.link(temp, path.name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
            except FileExistsError:
                if _read_bytes(fd, path.name) != body:
                    raise LedgerError("git_evidence_conflict", "证据内容与摘要不一致。", status=409) from None
        finally:
            os.unlink(temp, dir_fd=fd)


def _read(settings, digest):
    try:
        path = _blob(settings, digest)
        with _private_dir(path.parent) as fd:
            body = _read_bytes(fd, path.name)
        if len(body) <= MAX_BODY and hashlib.sha256(body).hexdigest() == digest:
            return GitCapture.model_validate_json(body)
    except (OSError, ValidationError):
        pass
    return None


def register_worker_git_evidence(router, ledger, settings, authenticate):
    if not any(p.git_snapshot_paths for p in (settings.coding_projects or {}).values()):
        return

    @router.put("/jobs/{job_id}/git-snapshots/{digest}", status_code=204)
    async def upload(job_id: str, digest: str, request: Request, x_pivot_lease: str = Header(default=""),
                     x_pivot_fence: int = Header()):
        from fastapi import Response

        worker_id, body = await authenticate(request, ledger, max_bytes=MAX_BODY)
        if hashlib.sha256(body).hexdigest() != digest:
            raise HTTPException(422, "证据摘要不匹配。")
        try:
            capture = GitCapture.model_validate_json(body)
        except (ValueError, ValidationError):
            # Pydantic's structured input must not reflect code in error bodies.
            raise HTTPException(422, "证据格式不符合约定。") from None
        try:
            await asyncio.to_thread(ledger.stage_git_snapshot, worker_id, job_id, digest, capture,
                                    settings.coding_projects, x_pivot_lease, x_pivot_fence,
                                    lambda: _store(_blob(settings, digest), body))
        except LedgerError as exc:
            raise HTTPException(exc.status, exc.message) from None
        except OSError:
            raise HTTPException(503, "私有证据存储不可用。") from None
        return Response(status_code=204)


def _available(db, settings, task_id, snapshot_id=None):
    task = db.get(S.Task, task_id)
    project = (settings.coding_projects or {}).get(task.repo) if task else None
    if (task is None or task.session_id != "user:primary" or task.access != "worktree"
            or not project or not project.git_snapshot_paths):
        raise HTTPException(404, "没有可查看的任务证据。", headers=_PRIVATE)
    query = (select(S.Event, S.Job).join(S.Job, S.Event.job_id == S.Job.id)
             .where(S.Event.task_id == task.id, S.Job.task_id == task.id,
                    S.Event.kind == "completed", S.Event.ingested_at >= utcnow() - _LIFETIME,
                    S.Job.state == "done", S.Event.detail["git_snapshot_sha256"].as_string().is_not(None))
             .order_by(S.Event.ingested_at.desc(), S.Event.id.desc()))
    if snapshot_id is not None:
        if not re.fullmatch(r"evt_[A-Za-z0-9_-]{1,60}", snapshot_id):
            raise HTTPException(404, "没有可查看的任务证据。", headers=_PRIVATE)
        query = query.where(S.Event.id == snapshot_id)
    for event, job in db.execute(query.limit(20)).all():
        meta = event.detail
        digest = meta["git_snapshot_sha256"]
        scope = context(settings.coding_projects, task, job, event.actor)
        worker = db.get(S.Worker, job.worker_id) if job.worker_id else None
        if (not scope or worker is None or worker.revoked or not re.fullmatch(DIGEST, str(digest))
                or meta.get("git_snapshot_fence") != job.fencing_token
                or meta.get("git_snapshot_attempt") != job.attempts):
            continue
        cap = _read(settings, digest)
        if not cap or cap.base_sha != scope[0]["base_sha"] or not cap.paths.issubset(scope[1]):
            continue
        yield cap, {"id": event.id, "sha256": digest, "task_id": task.id, "job_id": job.id, "iteration": job.iteration,
                    "revision": job.envelope["revision"], "attempt": job.attempts, "fence": job.fencing_token,
                    "repo_key": task.repo, "base_sha": cap.base_sha, "head_sha": cap.head_sha,
                    "ref_name": cap.ref_name, "scope": "configured_paths",
                    "completed_at": event.ingested_at.isoformat(), "omitted_paths": cap.omitted_paths,
                    "files": [f.entry() for f in cap.files]}


def _listing(db, settings, task_id, with_counts):
    snapshots, pending = [], []
    remaining = MAX_COUNT_INPUT
    for capture, meta in _available(db, settings, task_id):
        snapshots.append(meta)
        if not with_counts:
            continue
        for change, entry in zip(capture.files, meta["files"], strict=True):
            if len(pending) >= MAX_COUNT_PAIRS:
                break
            # A stable upper bound on UTF-8 bytes. Do not retain the capture or
            # spend work encoding/decoding it just to decide whether to keep it.
            size = 4 * (len(change.before or "") + len(change.after or ""))
            if size <= remaining:
                remaining -= size
                pending.append((entry, change.before, change.after))
    return snapshots, pending


def register_owner_git_evidence(router, ledger, settings):
    if not any(p.git_snapshot_paths for p in (settings.coding_projects or {}).values()):
        return

    @router.get("/tasks/{task_id}/git-snapshots")
    def snapshots(task_id: str, request: Request):
        private_web(request, settings)
        with ledger.readonly() as db:
            rows, pending = _listing(db, settings, task_id, request.query_params.getlist("line_counts") == ["1"])
        # Never keep a DB transaction open for optional CPU work.
        budget = MAX_LIST_CELLS
        for entry, before, after in pending:
            counts, used = count_lines(before, after, budget)
            budget -= used
            if counts is not None:
                entry["line_counts"] = counts
        return JSONResponse({"snapshots": rows}, headers=_PRIVATE)

    @router.get("/tasks/{task_id}/git-snapshots/{snapshot_id}/files/{file_id}")
    def file(task_id: str, snapshot_id: str, file_id: str, request: Request):
        private_web(request, settings)
        if re.fullmatch(DIGEST, file_id):
            with ledger.readonly() as db:
                for cap, _ in _available(db, settings, task_id, snapshot_id):
                    for change in cap.files:
                        if file_id == change.id:
                            return JSONResponse({**change.entry(), "before": change.before, "after": change.after},
                                                headers=_PRIVATE)
        raise HTTPException(404, "没有可查看的文件证据。", headers=_PRIVATE)

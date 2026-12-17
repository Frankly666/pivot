"""Bind dependent work to a single accepted report, never to a card's history."""
from __future__ import annotations

import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from pivot_ledger import schema as S
from pivot_ledger.types import LedgerError


def dependency(db: Session, source_id: str, session: str) -> S.Task:
    source = db.get(S.Task, source_id)
    if source is None or source.session_id != session or source.state in {"failed", "cancelled"}:
        raise LedgerError("invalid_dependency", "上游任务不存在、不可见、已取消或已失败，未派单。")
    return source


def accepted_source(db: Session, task: S.Task) -> dict[str, Any] | None:
    return accepted_report(db, task.after_task_id, task.session_id)


def accepted_report(db: Session, task_id: str | None, session_id: str) -> dict[str, Any] | None:
    """Pin a current, formally accepted completion. Never fall back to the goal or old artifacts."""
    up = db.scalars(select(S.Task).where(
        S.Task.id == task_id, S.Task.session_id == session_id, S.Task.state == "done"
    ).with_for_update(read=True)).first()
    if up is None:
        return None
    row = db.execute(select(S.Job, S.Event).join(S.Event, S.Event.job_id == S.Job.id).where(
        S.Job.task_id == up.id, S.Job.iteration == up.iteration, S.Job.state == "done",
        S.Event.task_id == up.id, S.Event.kind == "completed",
    ).order_by(S.Event.ingested_at.desc()).limit(1)).first()
    if not row:
        return None
    job, event = row
    report = event.detail.get("accepted_report")
    if not report or report["fence"] != job.fencing_token:
        return None
    return {"task_id": up.id, "job_id": job.id, "iteration": up.iteration,
            "sha256": report["sha256"], "size": report["size"]}


# Permit Chinese punctuation and soft line wraps, but not references to unrelated jobs.
_CITATION = re.compile(
    r"task_id\s*=\s*(tsk_[a-zA-Z0-9_-]+)\s*[;；,，]\s*"
    r"job_id\s*=\s*(job_[a-zA-Z0-9_-]+)\s*[;；,，]\s*sha256\s*=\s*([0-9a-f]{64})(?!\w)"
)


def report_issue(data: bytes, upstream: list[dict[str, Any]]) -> str | None:
    """Inspect exact uploaded bytes without storing their contents in events."""
    try:
        body = data.decode("utf-8").strip()
    except UnicodeDecodeError:
        return "body_unreadable"
    if upstream:
        ref, = upstream
        expected = (ref["task_id"], ref["job_id"], ref["sha256"])
        if _CITATION.findall(body) != [expected]:
            return "source_unverified"
        body = _CITATION.sub("", body)
    tokens = re.findall(r"\w+", body.casefold())
    if not tokens or all(t in PLACEHOLDERS for t in tokens):
        return "body_incomplete"
    return None


PLACEHOLDERS = frozenset({"ok", "okay", "done", "complete", "completed", "success", "none",
                          "null", "na", "n/a", "nothing", "todo", "tbd", "完成", "已完成", "成功",
                          "无", "没有", "空", "略", "无结果", "结论", "来源", "依据"})

"""Explicit user controls for a not-yet-started, readonly dependency."""
from __future__ import annotations

import re
import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from pivot_ledger import schema as S
from pivot_ledger.delivery import accepted_source
from pivot_ledger.types import TERMINAL_TASK_STATES, utcnow

PAUSED = "用户已暂停下游"

# Match whole commands only. Quoting a command or formatting a report is not consent.
dependency_command = re.compile(
    r"请?先?(?P<action>暂停|恢复)\s*下游(?:任务)?(?:\s*(?P<id>tsk_[a-zA-Z0-9_-]+))?"
    r"(?:[；;，,]\s*(?P<reject>不要|别|禁止|不得)(?:再)?(?:使用|用|采用|引用)(?:这份|当前|该|旧)(?:上游)?报告"
    r"(?:[，,；;]\s*等我?补[^。！？；;，,?\n]{0,80})?)?[。.!！]?"
).fullmatch


def declined_source(db: Session, job: S.Job, source: dict | None) -> bool:
    """A new iteration alone is not new evidence. Check both on resume and at actual claim."""
    cutoff = db.scalar(select(func.max(S.Event.detail["declined_iteration"].as_integer())).where(
        S.Event.task_id == job.task_id, S.Event.job_id == job.id, S.Event.kind == "dependency_paused",
    ))
    if cutoff is None:
        return False
    if not source or source["iteration"] <= cutoff:
        return True
    return db.scalar(select(S.Event.id).join(S.Job, S.Event.job_id == S.Job.id).where(
        S.Event.task_id == source["task_id"], S.Event.kind == "completed", S.Job.iteration <= cutoff,
        S.Event.detail["accepted_report"]["sha256"].as_string() == source["sha256"],
    ).limit(1)) is not None


def apply_dependency_command(db: Session, message: S.Message, command: re.Match) -> tuple[S.Task | None, str]:
    """The user message, hold/release and its acknowledgement commit together."""
    target = next((b["task_id"] for b in message.blocks if b["kind"] == "task_ref"), None)
    resume = command["action"] == "恢复"
    if (target and command["id"] and target != command["id"] or resume and command["reject"]
            or any(b["kind"] == "attachments" for b in message.blocks)):
        return None, "指令冲突，未执行。请在目标下游卡内单独发送暂停或恢复指令。"
    target = target or command["id"]
    candidates = select(S.Task.id).where(
        S.Task.session_id == message.session_id, S.Task.after_task_id.is_not(None),
        S.Task.created_at <= message.created_at, S.Task.state.notin_(tuple(TERMINAL_TASK_STATES)),
    )
    if target:
        candidates = candidates.where(S.Task.id == target)
    ids = db.scalars(candidates.limit(2)).all()
    if len(ids) != 1:
        return None, "无法确定唯一下游，未执行。请在目标下游卡内发送指令。"

    # Serialize against claim. Never report success for an already active lease,
    # a reissued job, or a task under cancellation.
    job = db.scalar(select(S.Job).where(S.Job.task_id == ids[0], S.Job.state == "pending",
                                        S.Job.created_at <= message.created_at).with_for_update())
    task = db.scalar(select(S.Task).where(S.Task.id == ids[0]).with_for_update(skip_locked=True))
    if (not job or not task or task.access != "readonly" or job.attempts or job.iteration != task.iteration
            or job.envelope.get("upstream")):
        return None, "未执行。仅可控制尚未领取的只读下游任务。"

    now = utcnow()
    detail = {"turn_id": message.turn_id, "message_id": message.id}
    paused = task.state == "waiting" and task.blocker == PAUSED
    if resume:
        if not paused:
            return None, "下游未处于用户暂停状态，未执行恢复。"
        if declined_source(db, job, accepted_source(db, task)):
            return None, "未恢复：请先在上游补充证据，待内容不同的新报告验收后再恢复下游。"
        task.state, task.blocker, task.next_action = "queued", None, None
        kind, reply = "dependency_resumed", f"已恢复下游 {task.id} 排队，仅在上游报告验收后领取。"
    else:
        if paused and not command["reject"]:
            return task, f"下游 {task.id} 已暂停。"
        if not paused and task.state != "queued":
            return None, "下游不在排队中，未执行暂停。"
        instruction = "请在本卡发送「恢复下游」"
        if command["reject"]:
            source = db.get(S.Task, task.after_task_id)
            if not source or source.session_id != message.session_id:
                return None, "上游不可见，未执行暂停。"
            detail["declined_iteration"] = source.iteration
            instruction = "不使用本轮上游报告。补证并验收新报告后，" + instruction
        task.state, task.blocker, task.next_action = "waiting", PAUSED, instruction
        kind, reply = "dependency_paused", f"已暂停下游 {task.id}。{instruction}。"

    task.updated_at = now
    if not any(b["kind"] == "task_ref" for b in message.blocks):
        message.blocks = [*message.blocks, {"kind": "task_ref", "task_id": task.id}]
    db.add(S.Event(id=f"evt_{uuid.uuid4().hex[:16]}", task_id=task.id, job_id=job.id, kind=kind,
                   summary=reply, notify=True, actor="user", detail=detail, occurred_at=now, ingested_at=now))
    return task, reply

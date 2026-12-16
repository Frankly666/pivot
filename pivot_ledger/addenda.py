"""Bind explicit user additions to one immutable task/job identity."""
from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from pivot_ledger import schema as S
from pivot_ledger.redact import RedactionError, redact_text
from pivot_ledger.types import LedgerError, canonical_json, sha256_text, utcnow


@dataclass(frozen=True)
class Addendum:
    task_id: str
    job_id: str
    iteration: int


def resolve_addendum(db: Session, session_id: str, label: str, target: str | None) -> Addendum:
    """Never use recency or focus to break ties, even if only one match is active."""
    matches = select(S.Task).where(S.Task.session_id == session_id)
    if label.startswith("tsk_"):
        matches = matches.where(S.Task.id == label)
    elif len(label) >= 2:
        original = select(S.Message.turn_id).where(
            S.Message.session_id == session_id, S.Message.role == "user",
            S.Message.text.contains(label, autoescape=True),
        )
        matches = matches.where(or_(S.Task.goal.contains(label, autoescape=True),
                                    S.Task.created_by_turn.in_(original)))
    elif not target or label:
        raise ValueError("请在要追加的任务卡内发送，或写明唯一的任务编号。")
    if target:
        matches = matches.where(S.Task.id == target)
    tasks = db.scalars(matches.limit(2)).all()
    if len(tasks) != 1:
        raise ValueError("无法确定唯一任务，请在目标卡内追加。")
    task = tasks[0]
    job = db.scalar(select(S.Job).where(S.Job.task_id == task.id, S.Job.iteration == task.iteration,
                                       S.Job.state.in_(("pending", "leased"))))
    if task.access != "readonly" or task.state not in {"queued", "working"} or job is None:
        raise ValueError("仅可追加到排队或执行中的只读任务，请在目标卡查看当前状态。")
    return Addendum(task.id, job.id, job.iteration)


def apply_addendum(db: Session, message: S.Message, ref: Addendum) -> str:
    # Match claim/receipt lock order. A lease won during routing is immutable.
    job = db.get(S.Job, ref.job_id, with_for_update=True)
    task = db.get(S.Task, ref.task_id, with_for_update=True)
    if (not job or not task or task.session_id != message.session_id or task.access != "readonly"
            or job.task_id != task.id or job.iteration != task.iteration or job.iteration != ref.iteration
            or (job.state, task.state) not in {("pending", "queued"), ("leased", "working")}
            or any(b.get("kind") == "attachments" or
                   b.get("kind") == "task_ref" and b.get("task_id") != task.id for b in message.blocks)):
        raise LedgerError("stale_addendum", "追加目标已变化，请重新确认。", status=409)
    policy = db.get(S.Setting, ("runtime", "policy"))
    if policy and "readonly" not in (policy.value or {}).get("allowed_access", ["readonly"]):
        raise LedgerError("policy_denied", "策略禁止追加只读任务。", status=403)
    now = utcnow()
    if job.state == "pending":
        env = dict(job.envelope)
        env.pop("envelope_hash", None)
        env["goal"] = redact_text(env["goal"] + "\n\n用户追加要求：" + message.text, field="job.goal")
        env["envelope_hash"] = "sha256:" + sha256_text(canonical_json(env))
        job.envelope, job.updated_at = env, now
        status, label = "applied", "已追加"
        reply = f"已将追加要求写入原任务 {task.id}，等待领取。"
    else:
        status, label = "pending_revision", "待修订"
        reply = f"原任务 {task.id} 已在执行，追加要求已记为待修订。旧结果返回后需确认，未重复派工。"
        task.next_action = "追加待修订，等待原作业返回"
    if not any(b.get("kind") == "task_ref" for b in message.blocks):
        message.blocks = [*message.blocks, {"kind": "task_ref", "task_id": task.id}]
    task.updated_at = now
    db.add(S.Event(id=f"evt_{uuid.uuid4().hex[:16]}", task_id=task.id, job_id=job.id,
                   kind="task_addendum", notify=False, summary=f"{label}：{message.text[:180]}",
                   detail={"turn_id": message.turn_id, "message_id": message.id, "status": status},
                   actor="user", occurred_at=now, ingested_at=now))
    return reply


def _revision_events(job: S.Job):
    return select(S.Event).where(
        S.Event.task_id == job.task_id, S.Event.job_id == job.id, S.Event.kind == "task_addendum",
        S.Event.actor == "user", S.Event.detail["status"].as_string() == "pending_revision",
    )


def pending_revision(db: Session, job: S.Job) -> bool:
    return db.scalar(_revision_events(job).limit(1)) is not None


def revised_goal(db: Session, task: S.Task, job: S.Job) -> str:
    """Replay the original additions only when the owner explicitly chooses rework."""
    goal = job.envelope["goal"]
    seen = set()
    for event in db.scalars(_revision_events(job).order_by(S.Event.ingested_at, S.Event.id)):
        message = db.get(S.Message, event.detail["message_id"])
        if (message is None or message.session_id != task.session_id or message.role != "user"
                or message.turn_id != event.detail["turn_id"]
                or [b.get("task_id") for b in message.blocks if b.get("kind") == "task_ref"] != [task.id]):
            raise LedgerError("stale_addendum", "追加消息与任务不匹配，未返工。", status=409)
        if message.id not in seen:
            seen.add(message.id)
            try:
                goal = redact_text(goal + "\n\n用户追加要求：" + message.text, field="job.goal")
            except RedactionError as exc:
                raise LedgerError("invalid_addendum", "追加内容过长或受限，未返工。", status=422) from exc
    return goal

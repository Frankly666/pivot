"""Atomic per-message turn effects. No model, filesystem or network calls here."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field, replace
from datetime import timedelta
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from pivot_ledger import schema as S
from pivot_ledger.addenda import Addendum, apply_addendum
from pivot_ledger.delivery import accepted_report
from pivot_ledger.dependency_control import apply_dependency_command, dependency_command
from pivot_ledger.messages import owner_matches
from pivot_ledger.redact import redact_payload, redact_text
from pivot_ledger.tasks import create_task_in_tx
from pivot_ledger.types import LedgerError, TaskSpec, utcnow
from pivot_ledger.views import gate_to_view, msg_to_view, task_to_view


@dataclass(frozen=True)
class TurnEffect:
    kind: Literal["dispatch", "clarify", "remember"]
    task: TaskSpec | None = None
    question: str = ""
    key: str = ""
    value: str | None = None


@dataclass
class TurnCommit:
    turn_id: str
    owner: str
    attempt: int
    reply: str
    effects: list[TurnEffect] = field(default_factory=list)
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    usage: dict[str, Any] = field(default_factory=dict)
    stopped: bool = False
    failed: bool = False
    addendum: Addendum | None = None
    report_ref: dict[str, Any] | None = None


@dataclass
class TurnPublication:
    status: str
    messages: list[dict[str, Any]] = field(default_factory=list)
    tasks: list[dict[str, Any]] = field(default_factory=list)
    gates: list[dict[str, Any]] = field(default_factory=list)
    task_ids: list[str] = field(default_factory=list)
    duplicate: bool = False


def _remember(db: Session, key: str, value: str | None) -> None:
    clean = redact_text(value, field="preference.value", max_chars=500) if value is not None else None
    row = db.get(S.Setting, ("preference", key))
    if clean is None and row:
        db.delete(row)
    elif row:
        row.value, row.updated_at = {"value": clean}, utcnow()
    else:
        db.add(S.Setting(namespace="preference", key=key, value={"value": clean}, updated_at=utcnow()))


def _apply_effect(db: Session, message: S.Message, effect: TurnEffect, idx: int, out: TurnPublication) -> None:
    if effect.kind == "dispatch" and effect.task:
        spec = effect.task
        spec = TaskSpec(**{**spec.__dict__, "session_id": message.session_id, "created_by_turn": message.turn_id})
        view = create_task_in_tx(db, f"{message.turn_id}:d{idx}", spec, spec.title, spec.goal)
        out.tasks.append(task_to_view(db.get(S.Task, view.id)).model_dump(mode="json"))
        out.task_ids.append(view.id)
        for gate in db.scalars(select(S.Gate).where(S.Gate.task_id == view.id, S.Gate.state == "open")).all():
            out.gates.append(gate_to_view(gate).model_dump(mode="json"))
    elif effect.kind == "clarify":
        gate = S.Gate(id=f"gat_{uuid.uuid4().hex[:14]}", session_id=message.session_id, kind="clarify", payload={"question": effect.question}, state="open", created_at=utcnow(), expires_at=utcnow() + timedelta(hours=24))
        db.add(gate)
        db.flush()
        out.gates.append(gate_to_view(gate).model_dump(mode="json"))
    elif effect.kind == "remember":
        _remember(db, effect.key, effect.value)


def _stop_requested(db: Session, turn_id: str) -> bool:
    return db.scalars(select(S.Event).where(S.Event.kind == "turn_stop_requested", S.Event.detail["turn_id"].as_string() == turn_id)).first() is not None


def _stopped(message: S.Message) -> TurnPublication:
    return TurnPublication(status="aborted", messages=[msg_to_view(message).model_dump(mode="json")])


def commit_turn(db: Session, plan: TurnCommit) -> TurnPublication:
    message = db.scalars(select(S.Message).where(S.Message.turn_id == plan.turn_id, S.Message.role == "user").with_for_update()).first()
    if message is None:
        raise LedgerError("turn_not_found", "回合不存在。", status=404)
    if message.status in {"done", "failed", "aborted"}:
        return _stopped(message) if message.status == "aborted" else TurnPublication(status=message.status, duplicate=True)
    if not owner_matches(db, message, plan.owner, plan.attempt):
        raise LedgerError("stale_turn_owner", "回合执行租约已失效，未提交迟到结果。", status=409)
    if plan.stopped or _stop_requested(db, plan.turn_id):
        message.status = "aborted"
        return _stopped(message)
    out = TurnPublication(status="failed" if plan.failed else "done", messages=[])
    if plan.report_ref is not None:
        target = plan.report_ref["task_id"]
        if (plan.effects or plan.addendum or plan.failed
                or any(b.get("kind") == "task_ref" and b.get("task_id") != target for b in message.blocks)
                or accepted_report(db, target, message.session_id) != plan.report_ref):
            raise LedgerError("stale_report", "任务报告已变化，请重新确认。", status=409)
        out.task_ids.append(target)
        if not any(b.get("kind") == "task_ref" for b in message.blocks):
            message.blocks = [*message.blocks, {"kind": "task_ref", "task_id": target}]
    if plan.addendum:
        if plan.failed or plan.effects:
            raise LedgerError("mixed_addendum", "追加与其他操作须分开发送。", status=409)
        reply = apply_addendum(db, message, plan.addendum)
        out.task_ids.append(plan.addendum.task_id)
        out.tasks.append(task_to_view(db.get(S.Task, plan.addendum.task_id)).model_dump(mode="json"))
    elif not plan.failed and (command := dependency_command(message.text)):
        if plan.effects:
            raise LedgerError("mixed_dependency_control", "暂停或恢复不能混合派单。", status=409)
        task, reply = apply_dependency_command(db, message, command)
        if task:
            out.task_ids.append(task.id)
            out.tasks.append(task_to_view(task).model_dump(mode="json"))
        else:
            out.status = "failed"
    else:
        reply = redact_text(plan.reply or "(已处理)", field="turn.text")
    for idx, effect in enumerate(plan.effects):
        # "$1" refers to the first task created in *this* atomic turn, never a prior conversation.
        after = effect.task.after_task if effect.task else None
        if after and after.startswith("$"):
            order = after[1:]
            if not order.isascii() or not order.isdecimal() or len(order) > 6 or not 1 <= int(order) <= len(out.task_ids):
                raise LedgerError("invalid_dependency", "同批来源必须是前面已指定的任务。")
            effect = replace(effect, task=replace(effect.task, after_task=out.task_ids[int(order) - 1]))
        _apply_effect(db, message, effect, idx, out)
    assistant = S.Message(id=f"msg_{uuid.uuid4().hex[:16]}", session_id=message.session_id, channel=message.channel, client_message_id=f"asst_{plan.turn_id}", role="assistant", text=reply, blocks=[{"kind": "task_ref", "task_id": tid} for tid in out.task_ids], status="done", turn_id=plan.turn_id, created_at=utcnow())
    db.add(assistant)
    message.status = out.status
    db.add(S.Event(id=f"evt_trn_{uuid.uuid4().hex[:12]}", kind="turn_recorded", notify=False, summary=reply[:180], detail={"turn_id": plan.turn_id, "tool_calls": redact_payload(plan.tool_calls), "usage": redact_payload(plan.usage)}, actor="router", occurred_at=utcnow(), ingested_at=utcnow()))
    db.add(S.Idempotency(scope="record_turn", key=plan.turn_id, result={"status": out.status, "task_ids": out.task_ids}, created_at=utcnow()))
    db.flush()
    out.messages = [msg_to_view(message).model_dump(mode="json"), msg_to_view(assistant).model_dump(mode="json")]
    return out

"""Atomic per-message turn effects. No model, filesystem or network calls here."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any, Literal

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from pivot_ledger import schema as S
from pivot_ledger.guard import reuse_or_open_gate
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


def _apply_effect(db: Session, message: S.Message, effect: TurnEffect, idx: int, out: TurnPublication, opened: list[str]) -> None:
    if effect.kind == "dispatch" and effect.task:
        spec = effect.task
        spec = TaskSpec(**{**spec.__dict__, "session_id": message.session_id, "created_by_turn": message.turn_id})
        view = create_task_in_tx(db, f"{message.turn_id}:d{idx}", spec, spec.title, spec.goal)
        out.tasks.append(task_to_view(db.get(S.Task, view.id)).model_dump(mode="json"))
        out.task_ids.append(view.id)
        for gate in db.scalars(select(S.Gate).where(S.Gate.task_id == view.id, S.Gate.state == "open")).all():
            out.gates.append(gate_to_view(gate).model_dump(mode="json"))
    elif effect.kind == "clarify":
        # A user message sent from a task drawer carries a task_ref block; bind the
        # brain's clarify gate to that task instead of leaving it session-level.
        # A conversation without task_ref keeps task_id=None. uq_gates_open_clarify
        # allows only one open clarify per task, so reuse/supersede via the guard.
        # turn_id records the asking turn so the projection can tell which gate was
        # asked earlier even though the gate is written at this turn's commit.
        refs = _user_task_ref_ids(message)
        task_id = refs[0] if refs else None
        payload = {"question": effect.question, "turn_id": message.turn_id}
        if task_id is not None:
            payload["task_ref"] = task_id
        now = utcnow()
        if task_id is not None:
            gate = reuse_or_open_gate(db, session_id=message.session_id, task_id=task_id, kind="clarify", payload=payload, now=now, expires_at=now + timedelta(hours=24))
        else:
            gate = S.Gate(id=f"gat_{uuid.uuid4().hex[:14]}", session_id=message.session_id, kind="clarify", payload=payload, state="open", created_at=now, expires_at=now + timedelta(hours=24))
            db.add(gate)
            db.flush()
        opened.append(gate.id)
        out.gates.append(gate_to_view(gate).model_dump(mode="json"))
    elif effect.kind == "remember":
        _remember(db, effect.key, effect.value)


def _close_earlier_session_clarify(db: Session, message: S.Message, opened: list[str], out: TurnPublication) -> None:
    """A new conversational turn (no task_ref) closes the session's earlier open clarify questions.

    This runs at commit, i.e. *after* this turn built its projection, so the turn that
    answers a clarify question still sees the question. Gates this turn just opened and
    gates hanging on a task (task_id) are left alone.

    "Earlier" follows the user-message order of the turn that asked, not the gate's
    created_at: a gate is written when its turn commits, which can be later than a queued
    message (the same trap the projection had). A gate whose asking turn is not earlier is
    left open. Gates older than this rule carry no turn_id; they are recognised by the
    question they asked, as in the projection.
    """
    if _user_task_ref_ids(message):
        return
    earlier_rows = db.scalars(select(S.Message).where(
        S.Message.session_id == message.session_id,
        or_(S.Message.created_at < message.created_at, and_(S.Message.created_at == message.created_at, S.Message.id < message.id)),
    )).all()
    earlier_turns = {row.turn_id for row in earlier_rows if row.role == "user"}
    asked_earlier = {row.text[:300] for row in earlier_rows if row.role == "assistant"}
    for gate in db.scalars(select(S.Gate).where(
        S.Gate.session_id == message.session_id, S.Gate.kind == "clarify", S.Gate.state == "open",
        S.Gate.task_id.is_(None), S.Gate.id.notin_(opened),
    ).order_by(S.Gate.created_at).with_for_update()).all():
        payload = gate.payload or {}
        if payload.get("turn_id"):
            asked_earlier_by_turn = payload["turn_id"] in earlier_turns
        else:
            asked_earlier_by_turn = str(payload.get("question") or "")[:300] in asked_earlier
        if not asked_earlier_by_turn:
            continue
        gate.state, gate.resolved_by, gate.resolved_at = "cancelled", "superseded", utcnow()
        gate.payload = {**dict(gate.payload or {}), "closed_by_turn": message.turn_id}
        out.gates.append(gate_to_view(gate).model_dump(mode="json"))


def _stop_requested(db: Session, turn_id: str) -> bool:
    return db.scalars(select(S.Event).where(S.Event.kind == "turn_stop_requested", S.Event.detail["turn_id"].as_string() == turn_id)).first() is not None


def _stopped(message: S.Message) -> TurnPublication:
    return TurnPublication(status="aborted", messages=[msg_to_view(message).model_dump(mode="json")])


def _user_task_ref_ids(message: S.Message) -> list[str]:
    """Task refs carried by this turn's user message; the frontend binds a message to its first task id."""
    return [block["task_id"] for block in (message.blocks or [])
            if isinstance(block, dict) and block.get("kind") == "task_ref"
            and isinstance(block.get("task_id"), str) and block["task_id"]]


def _assistant_task_ref_blocks(message: S.Message, dispatched: list[str]) -> list[dict[str, str]]:
    ids = _user_task_ref_ids(message)
    for tid in dispatched:
        if tid not in ids:
            ids.append(tid)
    return [{"kind": "task_ref", "task_id": tid} for tid in ids]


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
    reply = redact_text(plan.reply or "(已处理)", field="turn.text")
    out = TurnPublication(status="failed" if plan.failed else "done", messages=[])
    opened: list[str] = []
    for idx, effect in enumerate(plan.effects):
        _apply_effect(db, message, effect, idx, out, opened)
    # A failed turn did not really answer the question: leave it open for the user to retry.
    if not plan.failed:
        _close_earlier_session_clarify(db, message, opened, out)
    assistant = S.Message(id=f"msg_{uuid.uuid4().hex[:16]}", session_id=message.session_id, channel=message.channel, client_message_id=f"asst_{plan.turn_id}", role="assistant", text=reply, blocks=_assistant_task_ref_blocks(message, out.task_ids), status="done", turn_id=plan.turn_id, created_at=utcnow())
    db.add(assistant)
    message.status = "failed" if plan.failed else "done"
    db.add(S.Event(id=f"evt_trn_{uuid.uuid4().hex[:12]}", kind="turn_recorded", notify=False, summary=reply[:180], detail={"turn_id": plan.turn_id, "tool_calls": redact_payload(plan.tool_calls), "usage": redact_payload(plan.usage)}, actor="router", occurred_at=utcnow(), ingested_at=utcnow()))
    db.add(S.Idempotency(scope="record_turn", key=plan.turn_id, result={"status": out.status, "task_ids": out.task_ids}, created_at=utcnow()))
    db.flush()
    out.messages = [msg_to_view(message).model_dump(mode="json"), msg_to_view(assistant).model_dump(mode="json")]
    return out

"""Task & gate write helpers executed inside Ledger transactions."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any, Literal

from sqlalchemy import desc, select, text, update
from sqlalchemy.orm import Session

from pivot_ledger import schema as S
from pivot_ledger.addenda import revised_goal
from pivot_ledger.delivery import dependency
from pivot_ledger.dependency_control import PAUSED
from pivot_ledger.guard import _cascade_upstream_failure, approval_params, reuse_or_open_gate
from pivot_ledger.placement import supersede_job
from pivot_ledger.types import (
    TERMINAL_TASK_STATES,
    GateResolution,
    LedgerError,
    TaskSpec,
    TaskView,
    canonical_json,
    fold_clip,
    sha256_text,
    utcnow,
)
from pivot_ledger.views import gate_to_view, task_to_view

APPROVAL_TTL_MINUTES = 15


def _upsert_or_continue_task(db: Session, spec: TaskSpec, clean_title: str, clean_goal: str, now: datetime) -> tuple[S.Task, int]:
    if spec.continue_task:
        prev = db.get(S.Task, spec.continue_task)
        if prev is None:
            raise LedgerError("not_found", f"任务不存在: {spec.continue_task}", status=404)
        if prev.session_id != spec.session_id or prev.access != spec.access or prev.plugin != spec.plugin or prev.state not in {"done", "waiting", "failed", "cancelled"}:
            raise LedgerError("continuation_denied", "原任务当前不可续作，或权限与插件不一致。", status=409)
        if prev.state == "waiting" and prev.blocker == PAUSED and prev.after_task_id and prev.access == "readonly":
            raise LedgerError("dependency_paused", "下游已暂停，不能通过续作解除暂停。")
        db.execute(update(S.Gate).where(S.Gate.task_id == prev.id, S.Gate.state == "open").values(state="cancelled", resolved_by="continuation", resolved_at=now))
        it = prev.iteration + 1
        supersede_job(db, prev.id, "continued_in_place")
        st = "waiting" if spec.access == "external" else "queued"
        db.execute(
            text("UPDATE tasks SET state = :st, iteration = :it, goal = :gl, latest_result = NULL, blocker = NULL, next_action = NULL, updated_at = :now WHERE id = :tid"),
            {"st": st, "it": it, "gl": fold_clip(clean_title, 80) or clean_goal[:80], "now": now, "tid": prev.id},
        )
        refreshed = db.get(S.Task, prev.id)
        assert refreshed is not None
        return refreshed, it
    tid = f"tsk_{uuid.uuid4().hex[:14]}"
    row = S.Task(
        id=tid, session_id=spec.session_id, state="waiting" if spec.access == "external" else "queued",
        plugin=spec.plugin, access=spec.access, repo=spec.repo, priority=max(0, min(3, spec.priority)),
        goal=fold_clip(clean_title or clean_goal, 80) or clean_goal[:80],
        artifacts=[], iteration=1, parent_task_id=spec.task_ref, after_task_id=spec.after_task,
        created_by_turn=spec.created_by_turn, next_action="待批准" if spec.access == "external" else None,
        created_at=now, updated_at=now,
    )
    db.add(row)
    db.flush()
    return row, 1


def _open_approval(db: Session, task_id: str, iteration: int, session_id: str, title: str, goal: str, plugin: str, repo: str | None, access: str, now: datetime) -> None:
    """One pending approval card per (task, iteration, normalized params); a new iteration needs a new decision."""
    params = approval_params(task_id, iteration, plugin, repo, goal, access)
    reuse_or_open_gate(db, session_id=session_id, task_id=task_id, kind="approval", payload={"title": title, "goal": goal, "plugin": plugin, "access": access}, now=now, expires_at=now + timedelta(minutes=APPROVAL_TTL_MINUTES), params=params)


def create_task_in_tx(db: Session, key: str, spec: TaskSpec, clean_title: str, clean_goal: str) -> TaskView:
    pol = db.get(S.Setting, ("runtime", "policy"))
    allowed = set((pol.value or {}).get("allowed_access", ["readonly", "worktree", "external"])) if pol else {"readonly", "worktree", "external"}
    if spec.access not in allowed:
        raise LedgerError("policy_denied", f"策略不允许权限档 {spec.access}", status=403)
    if spec.continue_task and spec.attachments:
        raise LedgerError("continuation_denied", "续作不能更换原附件，请单独提交新附件任务。", status=409)
    source = None
    if spec.after_task is not None:
        if spec.continue_task or not spec.after_task:
            raise LedgerError("invalid_dependency", "续作不能同时更换上游来源。")
        source = dependency(db, spec.after_task, spec.session_id)
    now = utcnow()
    task_row, iteration = _upsert_or_continue_task(db, spec, clean_title, clean_goal, now)
    if source and source.state == "cancelled" and task_row.access == "readonly":
        # The legacy followup API permits this card. A cancelled source is never evidence.
        task_row.next_action = "上游已取消，请先在上游卡内续作并验收新报告"
    job_id = f"job_{uuid.uuid4().hex[:14]}"
    attachments = list(spec.attachments)
    goal, rework_note = clean_goal, None
    if spec.continue_task:
        # The next run starts in a fresh workspace with no memory of the previous one, so it receives the original
        # goal plus the user's new instruction as the rework note (same shape as a review-gate rework).
        last = db.scalars(select(S.Job).where(S.Job.task_id == task_row.id).order_by(desc(S.Job.created_at))).first()
        previous = last.envelope if last else {}
        attachments = previous.get("attachments") or []
        goal = str(previous.get("goal") or "")
        goal, rework_note = goal or clean_goal, clean_goal
    env: dict[str, Any] = {
        "schema": "pivot.job/v2", "job_id": job_id, "task_id": task_row.id, "iteration": iteration,
        "fencing_token": 1, "plugin": {"name": spec.plugin, "sha256": spec.plugin_sha256, "bundle_uri": spec.plugin_bundle_uri},
        "access": spec.access, "executor": spec.executor, "repo": {"key": spec.repo} if spec.repo else None,
        "goal": goal, "rework_note": rework_note, "upstream": [], "model": spec.model, "effort": spec.effort, "timeout_s": spec.timeout_s,
        "attachments": attachments,
    }
    env["envelope_hash"] = "sha256:" + sha256_text(canonical_json(env))
    db.add(S.Job(id=job_id, task_id=task_row.id, iteration=iteration, state="pending", envelope=env, requires=[*spec.requires, f"executor:{spec.executor}", *(("attachment_input",) if attachments else ())], fencing_token=1, idempotency_key=f"{key}:{iteration}", attempts=0, available_at=now, created_at=now, updated_at=now))
    if spec.access == "external":
        _open_approval(db, task_row.id, iteration, spec.session_id, clean_title, clean_goal, spec.plugin, spec.repo, spec.access, now)
    db.execute(
        text("INSERT INTO events (id, task_id, job_id, kind, notify, summary, detail, actor, occurred_at, ingested_at) VALUES (:id, :tid, :jid, 'task_created', false, :sum, CAST(:det AS jsonb), 'router', :occ, :ing)"),
        {"id": f"evt_{uuid.uuid4().hex[:16]}", "tid": task_row.id, "jid": job_id, "sum": f"创建任务 {clean_title[:120]}", "det": canonical_json({"plugin": spec.plugin, "access": spec.access}), "occ": now, "ing": now},
    )
    sess = db.get(S.Session, spec.session_id)
    if sess is not None:
        sess.focus_task_id = task_row.id
        sess.updated_at = now
    db.flush()
    return task_to_view(task_row)


def _spawn_rework_job(db: Session, task: S.Task, decision: str, clean_note: str | None, now: datetime) -> None:
    last_job = db.scalars(select(S.Job).where(S.Job.task_id == task.id).order_by(desc(S.Job.created_at))).first()
    supersede_job(db, task.id, decision)
    new_iter = task.iteration + (1 if decision == "rework" else 0)
    new_jid = f"job_{uuid.uuid4().hex[:14]}"
    env = dict(last_job.envelope or {}) if last_job else {"schema": "pivot.job/v2", "task_id": task.id, "plugin": {"name": task.plugin}, "goal": task.goal}
    if decision == "rework" and task.access == "readonly" and last_job and last_job.iteration == task.iteration:
        env["goal"] = revised_goal(db, task, last_job)
    env.update({"job_id": new_jid, "iteration": new_iter, "rework_note": clean_note})
    env["envelope_hash"] = "sha256:" + sha256_text(canonical_json({k: v for k, v in env.items() if k != "envelope_hash"}))
    db.add(S.Job(id=new_jid, task_id=task.id, iteration=new_iter, state="pending", envelope=env, requires=list(last_job.requires or []) if last_job else [], fencing_token=(last_job.fencing_token + 1) if last_job else 1, worker_id=last_job.worker_id if last_job else None, idempotency_key=f"rework:{task.id}:{new_iter}:{uuid.uuid4().hex[:8]}", attempts=0, available_at=now, created_at=now, updated_at=now))
    state, next_action = "queued", "按你的回答重跑" if decision == "answer" else "返工重跑中"
    if task.access == "external":
        state, next_action = "waiting", "待批准"
        _open_approval(db, task.id, new_iter, task.session_id, task.goal, str(env.get("goal") or task.goal), task.plugin, task.repo, task.access, now)
    db.execute(
        text("UPDATE tasks SET state = :st, iteration = :it, blocker = NULL, next_action = :na, updated_at = :now WHERE id = :tid"),
        {"st": state, "it": new_iter, "na": next_action, "now": now, "tid": task.id},
    )


def resolve_gate_in_tx(db: Session, gate_id: str, actor: str, decision: Literal["approve", "reject", "answer", "accept", "rework"], clean_note: str | None) -> GateResolution:
    gate = db.scalars(select(S.Gate).where(S.Gate.id == gate_id).with_for_update()).first()
    if gate is None:
        raise LedgerError("not_found", f"门禁不存在: {gate_id}", status=404)
    if gate.state != "open":
        t = db.get(S.Task, gate.task_id) if gate.task_id else None
        return GateResolution(gate=gate_to_view(gate), task=task_to_view(t) if t else None, status="already_resolved")
    allowed_map = {"approval": {"approve", "reject"}, "clarify": {"answer"}, "review": {"accept", "rework"}}
    if decision not in allowed_map.get(gate.kind, set()):
        raise LedgerError("invalid_decision", f"门禁类型 {gate.kind} 不支持 {decision}", status=422)
    now = utcnow()
    gate.state, gate.resolved_by, gate.resolved_at = "resolved", actor, now
    gate.payload = {**dict(gate.payload or {}), "decision": decision, "text": clean_note}
    task = db.scalars(select(S.Task).where(S.Task.id == gate.task_id).with_for_update()).first() if gate.task_id else None
    if task is not None:
        if decision == "approve":
            db.execute(text("UPDATE tasks SET state = 'queued', next_action = NULL, updated_at = :now WHERE id = :tid"), {"now": now, "tid": task.id})
        elif decision == "reject":
            supersede_job(db, task.id, "rejected")
            db.execute(text("UPDATE tasks SET state = 'cancelled', blocker = '用户拒绝', next_action = NULL, updated_at = :now WHERE id = :tid"), {"now": now, "tid": task.id})
            _cascade_upstream_failure(db, task.id, now)
        elif decision == "accept":
            db.execute(text("UPDATE tasks SET state = 'done', next_action = NULL, updated_at = :now WHERE id = :tid"), {"now": now, "tid": task.id})
        else:
            _spawn_rework_job(db, task, decision, clean_note, now)
        db.execute(
            text("INSERT INTO events (id, task_id, job_id, kind, notify, summary, detail, actor, occurred_at, ingested_at) VALUES (:id, :tid, NULL, :kind, true, :sum, CAST(:det AS jsonb), :act, :occ, :ing)"),
            {"id": f"evt_{uuid.uuid4().hex[:16]}", "tid": task.id, "kind": f"gate_{decision}", "sum": f"门禁已处理: {decision}", "det": canonical_json({"gate_id": gate.id, "decision": decision}), "act": actor, "occ": now, "ing": now},
        )
        db.refresh(task)
    return GateResolution(gate=gate_to_view(gate), task=task_to_view(task) if task else None, status="resolved")


def cancel_task_in_tx(db: Session, task_id: str, actor: str) -> TaskView:
    task = db.scalars(select(S.Task).where(S.Task.id == task_id).with_for_update()).first()
    if task is None:
        raise LedgerError("not_found", f"任务不存在: {task_id}", status=404)
    now = utcnow()
    if task.state not in TERMINAL_TASK_STATES:
        supersede_job(db, task.id, "cancelled")
        db.execute(update(S.Gate).where(S.Gate.task_id == task.id, S.Gate.state == "open").values(state="cancelled", resolved_by=actor, resolved_at=now))
        db.execute(text("UPDATE tasks SET state = 'cancelled', next_action = NULL, updated_at = :now WHERE id = :tid"), {"now": now, "tid": task.id})
        db.execute(
            text("INSERT INTO events (id, task_id, job_id, kind, notify, summary, detail, actor, occurred_at, ingested_at) VALUES (:id, :tid, NULL, 'task_cancelled', true, '用户取消任务', '{}'::jsonb, :act, :occ, :ing)"),
            {"id": f"evt_{uuid.uuid4().hex[:16]}", "tid": task.id, "act": actor, "occ": now, "ing": now},
        )
        _cascade_upstream_failure(db, task.id, now)
        db.refresh(task)
    return task_to_view(task)

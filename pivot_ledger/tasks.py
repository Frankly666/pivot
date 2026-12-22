"""Task & gate write helpers executed inside Ledger transactions."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any, Literal, Mapping

from sqlalchemy import desc, select, text, tuple_, update
from sqlalchemy.orm import Session

from pivot_ledger import schema as S
from pivot_ledger.equipment import capability_key, equipment_digest, library_entries, ref_key, resolve_task_equipment
from pivot_ledger.guard import RETRY_CONFIRMED, approval_params, awaiting_verification, reuse_or_open_gate
from pivot_ledger.messages import accept_message as accept_message_in_tx
from pivot_ledger.placement import supersede_job
from pivot_ledger.repo_pin import valid_pin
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
        prev = db.get(S.Task, spec.continue_task, with_for_update=True, populate_existing=True)
        if prev is None:
            raise LedgerError("not_found", f"任务不存在: {spec.continue_task}", status=404)
        if prev.session_id == spec.session_id and prev.dispatch_spec and awaiting_verification(db, prev.id):
            raise LedgerError("verification_pending", "请先核对原作业的执行结果。", status=409)
        if prev.session_id != spec.session_id or prev.access != spec.access or prev.plugin != spec.plugin or prev.state not in {"done", "waiting", "failed", "cancelled"}:
            raise LedgerError("continuation_denied", "原任务当前不可续作，或权限与插件不一致。", status=409)
        db.execute(update(S.Gate).where(S.Gate.task_id == prev.id, S.Gate.state == "open").values(state="cancelled", resolved_by="continuation", resolved_at=now))
        it = prev.iteration + 1
        supersede_job(db, prev.id, "continued_in_place")
        st = "waiting" if spec.access == "external" else "queued"
        db.execute(
            text("UPDATE tasks SET state = :st, iteration = :it, goal = :gl, latest_result = NULL, blocker = NULL, next_action = NULL, updated_at = :now WHERE id = :tid"),
            {"st": st, "it": it, "gl": fold_clip(clean_title, 80) or clean_goal[:80], "now": now, "tid": prev.id},
        )
        db.refresh(prev)
        return prev, it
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


def _job_equipment(db: Session, *, access: str, executor: str, previous: list[dict[str, Any]] | None, task_id: str) -> list[dict[str, Any]]:
    """Every envelope's `equipment` comes from the one assembly point (ADR-0006 §8.2)."""
    return resolve_task_equipment(db, access=access, executor=executor or "claude-code", previous=previous, task_id=task_id)


def _equipment_requires(db: Session, equipment: list[dict[str, Any]]) -> list[str]:
    """A tool may name Worker labels it needs (e.g. `bin:jq`); they join `jobs.requires` so only a Worker that has them claims the job."""
    library = library_entries(db)
    return [str(req) for ref in equipment if ref.get("kind") == "tool" for req in (library.get(capability_key(*ref_key(ref)), {}).get("requires") or [])]


def _open_approval(db: Session, task_id: str, iteration: int, session_id: str, title: str, goal: str, plugin: str, repo: str | None, access: str, now: datetime, equipment: list[dict[str, Any]] | None = None) -> None:
    """One pending approval card per (task, iteration, normalized params); a new iteration needs a new decision."""
    # The decision covers the capabilities the job will run with too (ADR-0006 §9): change them and this approval no longer applies.
    params = approval_params(task_id, iteration, plugin, repo, goal, access, equipment_digest(equipment))
    reuse_or_open_gate(db, session_id=session_id, task_id=task_id, kind="approval", payload={"title": title, "goal": goal, "plugin": plugin, "access": access, "equipment": list(equipment or [])}, now=now, expires_at=now + timedelta(minutes=APPROVAL_TTL_MINUTES), params=params)


def create_task_in_tx(db: Session, key: str, spec: TaskSpec, clean_title: str, clean_goal: str) -> TaskView:
    pol = db.get(S.Setting, ("runtime", "policy"))
    allowed = set((pol.value or {}).get("allowed_access", ["readonly", "worktree", "external"])) if pol else {"readonly", "worktree", "external"}
    if spec.access not in allowed:
        raise LedgerError("policy_denied", f"策略不允许权限档 {spec.access}", status=403)
    if spec.text_review and (
            spec.access != "readonly" or spec.plugin != "research" or spec.executor != "claude-code"
            or spec.repo or spec.attachments or spec.after_task or spec.continue_task or spec.coordinated
            or spec.after_tasks or spec.references or spec.repo_pin or spec.task_ref
            or spec.model not in ("workbuddy/hy4std", "workbuddy/hy4flash")
            or "text_review_v1=True" not in spec.requires):
        raise ValueError("invalid text-only review")
    now = utcnow()
    task_row, iteration = _upsert_or_continue_task(db, spec, clean_title, clean_goal, now)
    if spec.coordinated:
        from pivot_ledger.coordination import initialise
        return initialise(db,task_row,spec,clean_goal)
    job_id = f"job_{uuid.uuid4().hex[:14]}"
    goal, rework_note, previous_env = clean_goal, None, None
    if spec.continue_task:
        # The next run starts in a fresh workspace with no memory of the previous one, so it receives the original
        # goal plus the user's new instruction as the rework note (same shape as a review-gate rework).
        last = db.scalars(select(S.Job).where(S.Job.task_id == task_row.id).order_by(desc(S.Job.created_at))).first()
        previous_env = dict(last.envelope or {}) if last is not None else {}
        goal = str(previous_env.get("goal") or "")
        goal, rework_note = goal or clean_goal, clean_goal
    repo_env = (dict(spec.repo_pin) if spec.repo_pin is not None
                else ({"key": spec.repo} if spec.repo else None))
    env: dict[str, Any] = {
        "schema": "pivot.job/v2", "job_id": job_id, "task_id": task_row.id, "iteration": iteration,
        "fencing_token": 1, "plugin": {"name": spec.plugin, "sha256": spec.plugin_sha256, "bundle_uri": spec.plugin_bundle_uri},
        "access": spec.access, "executor": spec.executor, "repo": repo_env,
        "goal": goal, "rework_note": rework_note, "upstream": [], "model": spec.model, "effort": spec.effort, "timeout_s": spec.timeout_s,
        "attachments": list(spec.attachments),
        # Frozen references: a continuation inherits the previous round's, a new task assembles from the library.
        "equipment": [] if spec.text_review else _job_equipment(db, access=spec.access, executor=spec.executor, previous=previous_env.get("equipment") if spec.continue_task else None, task_id=task_row.id),
    }
    if spec.text_review:
        env["text_review_v1"] = True
    env["envelope_hash"] = "sha256:" + sha256_text(canonical_json(env))
    db.add(S.Job(id=job_id, task_id=task_row.id, iteration=iteration, state="pending", envelope=env, requires=[*spec.requires, f"executor:{spec.executor}", *_equipment_requires(db, env["equipment"]), *(("attachment_input",) if spec.attachments else ())], fencing_token=1, idempotency_key=f"{key}:{iteration}", attempts=0, available_at=now, created_at=now, updated_at=now))
    if spec.access == "external":
        _open_approval(db, task_row.id, iteration, spec.session_id, clean_title, clean_goal, spec.plugin, spec.repo, spec.access, now, env["equipment"])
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
    env.update({"job_id": new_jid, "iteration": new_iter, "rework_note": clean_note})
    # The old envelope is kept; its equipment is re-checked against the library and this task's latest overrides (ADR-0006 §8.2).
    env["equipment"] = _job_equipment(db, access=task.access, executor=str(env.get("executor") or ""), previous=env.get("equipment") or [], task_id=task.id)
    env["envelope_hash"] = "sha256:" + sha256_text(canonical_json({k: v for k, v in env.items() if k != "envelope_hash"}))
    db.add(S.Job(id=new_jid, task_id=task.id, iteration=new_iter, state="pending", envelope=env, requires=sorted({*(list(last_job.requires or []) if last_job else []), *_equipment_requires(db, env["equipment"])}), fencing_token=(last_job.fencing_token + 1) if last_job else 1, worker_id=last_job.worker_id if last_job else None, idempotency_key=f"rework:{task.id}:{new_iter}:{uuid.uuid4().hex[:8]}", attempts=0, available_at=now, created_at=now, updated_at=now))
    state, next_action = "queued", "按你的回答重跑" if decision == "answer" else "返工重跑中"
    if task.access == "external":
        state, next_action = "waiting", "待批准"
        _open_approval(db, task.id, new_iter, task.session_id, task.goal, str(env.get("goal") or task.goal), task.plugin, task.repo, task.access, now, env.get("equipment"))
    db.execute(
        text("UPDATE tasks SET state = :st, iteration = :it, blocker = NULL, next_action = :na, updated_at = :now WHERE id = :tid"),
        {"st": state, "it": new_iter, "na": next_action, "now": now, "tid": task.id},
    )


def _resolve_coordinated_gate(db, task, gate, decision, clean_note):
    from pivot_ledger.wakes import sync_gates, wake
    job = db.get(S.Job, gate.job_id, with_for_update=True) if gate.job_id else None
    if gate.payload.get("verify_effect"):
        if (not job or job.task_id != task.id or job.state != "failed"
                or job.fencing_token != gate.payload.get("fence") or job.iteration != task.iteration
                or (job.envelope or {}).get("envelope_hash") != gate.payload.get("envelope_hash")
                or decision != "answer" or (clean_note or "").strip() != RETRY_CONFIRMED):
            raise LedgerError("verification_pending", "请先核对原作业，确认未执行才能重试。", status=409)
        task.state, task.phase, task.blocker, task.next_action = "queued", "queued", None, None
        wake(task, f"用户已确认作业 {job.id} 未执行，允许重新协调", human=True)
        sync_gates(db, task)
        return
    if job and decision != 'approve':
        job.state, job.fencing_token = 'dead', job.fencing_token + 1
        job.brief_result = f'{decision} {clean_note or ""}'[:400]
    from pivot_ledger.commitments import pending, cancel_confirmed
    if decision == 'answer':
        from pivot_ledger.dependencies import supplement
        if task.dispatch_spec.get('intent_pending'):
            task.dispatch_spec = {**task.dispatch_spec, 'intent_pending':False}
        if task.working_state.get('corrected'):
            task.working_state = {k: v for k, v in task.working_state.items() if k != 'corrected'}
        supplement(db, task, clean_note)
        cancel_confirmed(task, gate, clean_note)
    if decision=='accept' and gate.kind=='review' and not pending(task):
        task.state,task.phase,task.next_action,task.blocker = 'done','done',None,None
    else:
        task.state,task.phase,task.blocker,task.next_action = 'queued','queued',None,None
        if decision == 'rework':
            if task.working_state.get('corrected'):
                task.working_state = {k: v for k, v in task.working_state.items() if k != 'corrected'}
            from pivot_ledger.jobs import rework
            rework(db, task, gate, clean_note)
        elif gate.payload.get('probe') and job and (clean_note=='继续执行' or (clean_note or '').startswith('纠偏：')):
            from pivot_ledger.jobs import resume
            resume(db, task, job, 'resume_'+gate.id, clean_note.removeprefix('纠偏：') if clean_note!='继续执行' else '')
        wake(task,f'门禁 {decision} {clean_note or ""}',human=True)
        if decision == 'rework':
            # The next receipt wakes coordination. Don't dispatch twice.
            task.handled_version = task.wake_version
    sync_gates(db, task)
    db.flush()


def _clarified_repo(db: Session, gate: S.Gate, now: datetime, project_pins: Mapping[str, str] | None) -> dict[str, str] | None:
    """Only the asking turn may carry a selected repo into its explicit answer."""
    asking_turn = (gate.payload or {}).get("turn_id")
    if gate.session_id != "user:primary" or not asking_turn:
        return None
    m = S.Message
    source = db.scalars(select(m).where(m.turn_id == asking_turn, m.session_id == gate.session_id,
        m.role == "user", m.channel == "web", m.task_id.is_(None), m.status == "done")).first()
    pins = [block.get("repo") for block in (source.blocks or []) if block.get("kind") == "repo_pin"] if source else []
    if not pins:
        return None
    if (len(pins) != 1 or not valid_pin(pins[0]) or (project_pins or {}).get(pins[0]["key"]) != pins[0]["base_sha"]
            or not gate.expires_at or gate.expires_at <= now):
        raise LedgerError("project_unavailable", "编程项目或澄清已失效，请重新选择项目后提交。", status=409)
    if db.scalar(select(m.id).where(m.session_id == gate.session_id, m.role == "user", m.task_id.is_(None),
                                    tuple_(m.created_at, m.id) > (source.created_at, source.id)).limit(1)):
        raise LedgerError("stale_project_clarify", "已有更新请求，请重新选择项目后提交。", status=409)
    return pins[0]


def resolve_gate_in_tx(db: Session, gate_id: str, actor: str, decision: Literal["approve", "reject", "answer", "accept", "rework"], clean_note: str | None, *, project_pins: Mapping[str, str] | None = None) -> GateResolution:
    db.scalar(select(S.Task).join(S.Gate, S.Gate.task_id == S.Task.id).where(S.Gate.id == gate_id).with_for_update(of=S.Task))
    gate = db.scalars(select(S.Gate).where(S.Gate.id == gate_id).with_for_update()
                      .execution_options(populate_existing=True)).first()
    if gate is None:
        raise LedgerError("not_found", f"门禁不存在: {gate_id}", status=404)
    if gate.state != "open":
        t = db.get(S.Task, gate.task_id) if gate.task_id else None
        return GateResolution(gate=gate_to_view(gate), task=task_to_view(t) if t else None, status="already_resolved")
    allowed_map = {"approval": {"approve", "reject"}, "clarify": {"answer"}, "review": {"accept", "rework"}}
    if decision not in allowed_map.get(gate.kind, set()):
        raise LedgerError("invalid_decision", f"门禁类型 {gate.kind} 不支持 {decision}", status=422)
    # A session clarify (task_id IS NULL) has no task to resume: the answer becomes the next
    # conversational turn instead of being swallowed. One message per gate: the stable
    # client_message_id makes a repeated resolve a duplicate, never a second message.
    answer_turn: str | None = None
    pin = None
    now = utcnow()
    if gate.task_id and gate.expires_at is not None and gate.expires_at <= now:
        raise LedgerError("gate_expired", "该门禁已过期，请刷新后确认任务状态。", status=409)
    if gate.kind == "clarify" and gate.task_id is None:
        answer = (clean_note or "").strip()
        if not answer:
            raise LedgerError("empty_clarify_answer", "请填写回答后再提交。", status=422)
        pin = _clarified_repo(db, gate, now, project_pins)
    gate.state, gate.resolved_by, gate.resolved_at = "resolved", actor, now
    gate.payload = {**dict(gate.payload or {}), "decision": decision, "text": clean_note}
    if gate.kind == "clarify" and gate.task_id is None:
        sess = db.get(S.Session, gate.session_id)
        answer_turn = accept_message_in_tx(
            db, gate.session_id, f"clarify_answer:{gate.id}", answer,
            channel=sess.channel if sess is not None else "web", peer_id=sess.peer_id if sess is not None else None,
            task_ref=None, attachments=None, project_key=pin["key"] if pin else None, repo_pin=pin,
        ).view.turn_id
    task = db.scalars(select(S.Task).where(S.Task.id == gate.task_id).with_for_update()).first() if gate.task_id else None
    if task is not None:
        if task.dispatch_spec:
            _resolve_coordinated_gate(db, task, gate, decision, clean_note)
        elif decision == "approve":
            db.execute(text("UPDATE tasks SET state = 'queued', next_action = NULL, updated_at = :now WHERE id = :tid"), {"now": now, "tid": task.id})
        elif decision == "reject":
            supersede_job(db, task.id, "rejected")
            db.execute(text("UPDATE tasks SET state = 'cancelled', blocker = '用户拒绝', next_action = NULL, updated_at = :now WHERE id = :tid"), {"now": now, "tid": task.id})
        elif decision == "accept":
            db.execute(text("UPDATE tasks SET state = 'done', next_action = NULL, updated_at = :now WHERE id = :tid"), {"now": now, "tid": task.id})
        else:
            _spawn_rework_job(db, task, decision, clean_note, now)
        db.execute(
            text("INSERT INTO events (id, task_id, job_id, kind, notify, summary, detail, actor, occurred_at, ingested_at) VALUES (:id, :tid, NULL, :kind, true, :sum, CAST(:det AS jsonb), :act, :occ, :ing)"),
            {"id": f"evt_{uuid.uuid4().hex[:16]}", "tid": task.id, "kind": f"gate_{decision}", "sum": f"门禁已处理: {decision}", "det": canonical_json({"gate_id": gate.id, "decision": decision}), "act": actor, "occ": now, "ing": now},
        )
        db.refresh(task)
    return GateResolution(gate=gate_to_view(gate), task=task_to_view(task) if task else None, status="resolved", turn=answer_turn)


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
        task.handled_version = task.wake_version
        db.flush()
        db.refresh(task)
    return task_to_view(task)

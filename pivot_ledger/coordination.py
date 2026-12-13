"""Lifecycle reducer. Caller holds the message fence and locks the card before effects."""
import uuid
from sqlalchemy import select
from pivot_ledger import schema as S
from pivot_ledger.commitments import pending
from pivot_ledger.guard import reuse_or_open_gate
from pivot_ledger.redact import redact_payload, redact_text
from pivot_ledger.types import canonical_json, utcnow
from pivot_ledger.views import gate_to_view, task_to_view


def event(db, task, kind, summary, job=None, **detail):
    now = utcnow()
    db.add(S.Event(id='evt_'+uuid.uuid4().hex[:16], task_id=task.id, kind=kind, summary=summary[:240],
        job_id=job.id if job else None, branch_id=job.id if job else None, step_id=job.step_id if job else None,
        actor='coordinator', detail=detail, occurred_at=now, ingested_at=now))


def initialise(db, task, spec, goal):
    from dataclasses import asdict
    from pivot_ledger.wakes import wake
    from pivot_ledger.dependencies import initialise_sources
    refs = initialise_sources(db, task, spec)
    task.dispatch_spec = {**asdict(spec), 'goal':redact_text(goal), 'references':refs}
    task.phase, task.state, task.next_action = 'planning', 'queued', None
    task.model_policy = {'model':spec.model, 'effort':spec.effort, 'executor':spec.executor}
    task.working_state = {'objective':task.dispatch_spec['goal'][:600], 'plan':[], 'commitments':[]}
    event(db, task, 'task_created', task.goal)
    wake(task, '收到任务', human=True)
    if task.after_task_id:
        task.phase, task.next_action = 'dependency', '等待前序任务的可读产物'
    sess = db.get(S.Session, task.session_id)
    if sess:
        sess.focus_task_id = task.id
    db.flush()
    return task_to_view(task)


def reduce_card(db, task, message, plan, out, batch=()):
    now = utcnow()
    decision = plan.card or {}
    task.handled_version = plan.version
    if message.role == 'user':
        task.wake_round = 0
    active = list(db.scalars(select(S.Job).where(S.Job.task_id == task.id, S.Job.state.in_(('pending','leased')))))
    gates = list(db.scalars(select(S.Gate).where(S.Gate.task_id == task.id, S.Gate.state=='open')))
    successes = _update_memory(db, task, message, plan, batch, active, gates)
    task.updated_at = now
    task.progress_summary = redact_text(plan.reply[:220])
    action = decision.get('action','ask')
    action = _guard_completion(task, plan, action, gates, active, successes)
    if action=='run' and len(active)+len(decision['jobs'])>4:
        raise ValueError('单卡并行上限')
    if action == 'run':
        from pivot_ledger.dependencies import ready
        if not ready(db, task):
            action = 'wait'
            plan.reply = task.progress_summary = task.next_action or '等待前序任务的可读产物'
            task.handled_version = min(task.handled_version, task.wake_version-1)
            out.tasks.append(task_to_view(task).model_dump(mode='json'))
            return
    if not gates and action == 'run':
        from pivot_ledger.jobs import spawn
        for index, item in enumerate(decision['jobs']):
            active.append(spawn(db, task, item, plan.turn_id, index))
        db.flush()
        gates = list(db.scalars(select(S.Gate).where(S.Gate.task_id == task.id, S.Gate.state=='open')))
    if not gates and not active and action in ('done','fail'):
        task.latest_result = plan.reply
        task.state = 'done' if action=='done' else 'failed'
        task.blocker = plan.reply[:200] if action=='fail' else None
        if task.access != 'readonly' and action=='done':
            gates.append(reuse_or_open_gate(db,session_id=task.session_id,task_id=task.id,kind='review',
                                            payload={'headline':plan.reply[:240]},now=now))
    elif not gates and (action=='ask' or not active):
        gates.append(reuse_or_open_gate(db, session_id=task.session_id,task_id=task.id,kind='clarify',
                                        payload={'question':plan.reply[:300],'task_ref':task.id,'outstanding':pending(task)},now=now))
    elif active:
        task.state = 'working'
    if gates:
        task.state = 'waiting'
        task.blocker = gates[0].payload.get('question') or '待你处理'
    elif task.state != 'failed':
        task.blocker = None
    task.next_action = task.blocker
    task.phase = (decision.get('phase') if action == decision.get('action') else None) or task.state
    if gates:
        from pivot_ledger.wakes import sync_gates
        sync_gates(db,task)
    event(db, task, 'coordination', task.progress_summary, action=action, version=plan.version)
    out.tasks.append(task_to_view(task).model_dump(mode='json'))
    out.gates.extend(gate_to_view(g).model_dump(mode='json') for g in gates)


def _guard_completion(task, plan, action, gates, active, successes):
    if action == 'done' and (pending(task) or gates or active or not successes):
        action = 'wait' if gates or active else 'ask'
        plan.reply = task.progress_summary = '仍有作业或确认事项待处理，暂不能完成任务。'
        if not successes:
            plan.reply = task.progress_summary = '本轮尚无成功执行凭据，无法确认交付。请补充结果或重新安排。'
        if pending(task):
            plan.reply = '尚未完成：' + '、'.join(c['text'] for c in pending(task))[:180] + '。请补充要求，或回答「取消未完成承诺」后重新说明目标。'
            task.progress_summary = plan.reply
    return action


def _update_memory(db, task, message, plan, batch, active, gates):
    decision = plan.card or {}
    state = dict(task.working_state)
    from pivot_ledger.delivery import prove, revise
    from pivot_ledger.delivery import held_messages
    held = held_messages(db, task)
    instructions = [*held, *([message, *batch] if message.role == 'user' else [])]
    if instructions:
        if not plan.failed and not decision and active:
            raise ValueError('缺少在途作业复核决策')
        revise(db, task, instructions[0], decision, active, gates, state, instructions[1:])
        task.dispatch_spec = {**task.dispatch_spec,
            'review_pending': [m.id for m in instructions] if plan.failed else []}
    else:
        revise(db, task, message, decision, active, gates, state, batch)
    state['commitments'], successes = prove(db, task, state.get('commitments', []),
                                            decision.get('commitments'))
    for key in ('plan','facts','open_questions'):
        if decision.get(key) is not None:
            state[key] = decision[key]
    if len(canonical_json(state)) > 3000:
        raise ValueError('协调记忆超过上限')
    task.working_state = redact_payload(state)
    return successes

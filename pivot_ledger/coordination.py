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
    from pivot_ledger.requirements import manifest
    task.dispatch_spec = {**asdict(spec), 'goal':redact_text(goal), 'references':refs, 'explicit_refs':refs,
                          'requirements':manifest(spec.request, goal)}
    if spec.repo_pin is None:
        task.dispatch_spec.pop("repo_pin", None)
    task.phase, task.state, task.next_action = 'planning', 'queued', None
    task.model_policy = {'model':spec.model, 'effort':spec.effort, 'executor':spec.executor}
    task.working_state = {'objective':task.dispatch_spec['goal'][:600], 'plan':[], 'commitments':[]}
    event(db, task, 'task_created', task.goal)
    wake(task, '收到任务', human=True)
    if task.after_task_id or spec.after_tasks:
        task.phase, task.next_action = 'dependency', '等待前序任务的可读产物'
    sess = db.get(S.Session, task.session_id)
    if sess:
        sess.focus_task_id = task.id
    db.flush()
    return task_to_view(task)


def reduce_card(db, task, message, plan, out, batch=()):
    now = utcnow()
    decision = plan.card or {}
    requested = decision.get('action')
    if requested == 'lookup':
        if message.role != 'user' or any(decision.get(k) for k in ('jobs','cancel_jobs','withdraw','commitments')):
            raise ValueError('只读查询不能改变任务')
        from pivot_ledger.presentation import fields_only, status_fields
        status = status_fields(task.state, task.phase)
        detail = task.blocker or task.latest_result or task.progress_summary or task.goal
        plan.reply = status if not batch and fields_only(message.text, task.id) else f'{task.id}（{status}）{detail}'
        return
    task.handled_version = plan.version
    if message.role == 'user':
        task.wake_round = 0
    active = list(db.scalars(select(S.Job).where(S.Job.task_id == task.id, S.Job.state.in_(('pending','leased')))))
    gates = list(db.scalars(select(S.Gate).where(S.Gate.task_id == task.id, S.Gate.state=='open')))
    audit = {}
    successes = _update_memory(db, task, message, plan, batch, active, gates, audit)
    task.updated_at = now
    task.progress_summary = redact_text(plan.reply[:220])
    action = decision.get('action','ask')
    actions = ('run', 'wait', 'ask', 'done', 'fail')
    audit.update(requested_action=requested if requested in actions else None,
                 eligible_jobs=len(successes), pending_commitments=len(pending(task)))
    action = _delivery_outcome(db, task, plan, out, action, gates, active, successes, audit)
    if action is None:
        return
    if action == 'run' and not _dispatch(db, task, plan, out, decision, active, gates):
        return
    if not gates and not active and action in ('done','fail'):
        task.latest_result = plan.reply
        task.state = 'done' if action=='done' else 'failed'
        task.blocker = plan.reply[:200] if action=='fail' else None
        if task.access != 'readonly' and action=='done':
            gates.append(reuse_or_open_gate(db,session_id=task.session_id,task_id=task.id,kind='review',
                                            payload={'headline':plan.reply[:240]},now=now))
    elif not gates and (action=='ask' or not active):
        gates.append(reuse_or_open_gate(db, session_id=task.session_id,task_id=task.id,kind='clarify',
                                        payload={'question':plan.reply[:300],'task_ref':task.id,'outstanding':pending(task),'revision':task.dispatch_spec.get('requirements',{}).get('revision',1)},now=now))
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
    event(db, task, 'coordination', task.progress_summary, action=action if action in actions else 'other',
          state=task.state, version=plan.version, **audit)
    out.tasks.append(task_to_view(task).model_dump(mode='json'))
    out.gates.extend(gate_to_view(g).model_dump(mode='json') for g in gates)


def _delivery_outcome(db, task, plan, out, action, gates, active, successes, audit):
    if action != 'done':
        return action
    from pivot_ledger.requirements import coverage
    from pivot_ledger.release_assessment import HOLD_SUMMARY, REVISION_HOLD, UNCLEAR_HOLD, rollback_review_revision
    review_revision = rollback_review_revision(task)
    hold_review = review_revision is not None
    missing = coverage(db, task, successes, hold_review=hold_review)
    audit['coverage_gaps'] = len(missing)  # Absent unless delivery was evaluated.
    action = _guard_completion(task, plan, action, gates, active, successes)
    if (not hold_review and action == 'ask' and successes and
            pending(task) and task.dispatch_spec.get('request') and not gates and not active):
        missing.extend(f"{c.get('step_id') or c['id']} {c['text']}" for c in pending(task))
        if _repair(db, task, plan, out, missing, audit):
            return None
    if action == 'done' and hold_review:
        if missing == [UNCLEAR_HOLD]:
            action = 'ask'
            plan.reply = task.progress_summary = task.latest_result = UNCLEAR_HOLD
        elif missing and review_revision > 1:
            action = 'ask'
            plan.reply = task.progress_summary = task.latest_result = REVISION_HOLD
        elif missing:
            action = 'fail'
            plan.reply = task.progress_summary = '验收报告未通过证据核对：' + '；'.join(missing)[:175]
        else:
            plan.reply = task.progress_summary = HOLD_SUMMARY
    elif action == 'done' and len(successes) == 1 and not missing:
        # Preserve an accepted transcription or negative verdict. The coordinator
        # decides when to finish, but cannot rewrite facts supplied by the owner.
        from pivot_ledger.source_reports import expected
        from pivot_ledger.delivery import reports
        from pivot_ledger.requirements import job_report
        job, = successes.values()
        if proof := expected(db, task, job):
            refs = reports(db, job)
            body = job_report(db, task, job, refs[0], proof=proof) if len(refs) == 1 else ''
            if not body:
                plan.reply = task.progress_summary = '未能核实本次交付的报告原件，请检查产物。'
                return 'ask'
            plan.reply = redact_text(body, field='turn.text')
            task.progress_summary = plan.reply[:220]
    elif action == 'done' and missing:
        if _repair(db, task, plan, out, missing, audit):
            return None
        action = 'ask'
    return action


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


def _update_memory(db, task, message, plan, batch, active, gates, audit):
    decision = plan.card or {}
    state = dict(task.working_state)
    from pivot_ledger.delivery import prove, revise
    from pivot_ledger.delivery import held_messages
    held = held_messages(db, task)
    instructions = [*held, *([message, *batch] if message.role == 'user' else [])]
    if instructions:
        if not plan.failed and not decision and active:
            raise ValueError('缺少在途作业复核决策')
        retired = [c for c in state.get('commitments', []) if c['id'] in decision.get('withdraw', [])]
        if revise(db, task, instructions[0], decision, active, gates, state, instructions[1:]) is False:
            plan.reply = decision['reply']
            task.dispatch_spec = {**task.dispatch_spec, 'review_pending': [], 'intent_pending': True}
            return {}
        if not plan.failed:
            from pivot_ledger.requirements import revise_manifest
            revise_manifest(task, instructions, retired)
        task.dispatch_spec = {**task.dispatch_spec,
            'intent_pending':False, 'review_pending': [m.id for m in instructions] if plan.failed else []}
    else:
        revise(db, task, message, decision, active, gates, state, batch)
    state['commitments'], successes = prove(db, task, state.get('commitments', []),
                                            decision.get('commitments'), audit=audit)
    for key in ('plan','facts','open_questions'):
        if decision.get(key) is not None:
            state[key] = decision[key]
    if len(canonical_json(state)) > 3000:
        raise ValueError('协调记忆超过上限')
    task.working_state = redact_payload(state)
    return successes


def _repair(db, task, plan, out, missing, audit):
    plan.reply = task.progress_summary = '尚未交齐：' + '；'.join(missing)[:190]
    if task.access != 'readonly' or not task.dispatch_spec.get('request') or task.wake_round >= 5:
        return False
    from pivot_ledger.wakes import wake
    wake(task, plan.reply + '。请仅补办缺项。')
    task.state, task.phase = 'working', 'planning'
    task.next_action = task.progress_summary
    event(db, task, 'delivery_incomplete', plan.reply, state=task.state, **audit)
    out.tasks.append(task_to_view(task).model_dump(mode='json'))
    return True


def _dispatch(db, task, plan, out, decision, active, gates):
    from pivot_ledger.dependencies import ready
    from pivot_ledger.jobs import spawn
    if len(active)+len(decision['jobs'])>4:
        raise ValueError('单卡并行上限')
    if not ready(db, task):
        plan.reply = task.progress_summary = task.next_action or '等待前序任务的可读产物'
        task.handled_version = min(task.handled_version, task.wake_version-1)
        out.tasks.append(task_to_view(task).model_dump(mode='json'))
        return False
    if gates:
        plan.reply = task.progress_summary = task.blocker or '尚有待确认事项，未派工。'
        return True
    steps = [j.step_id for j in active] + [j['step_id'] for j in decision['jobs']]
    if len(set(steps)) != len(steps):
        raise ValueError('在途作业步骤重复')
    for index, item in enumerate(decision['jobs']):
        active.append(spawn(db, task, item, plan.turn_id, index))
    db.flush()
    gates.extend(db.scalars(select(S.Gate).where(S.Gate.task_id == task.id, S.Gate.state=='open')))
    return True

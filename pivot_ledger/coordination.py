import uuid
import secrets
from datetime import datetime, timedelta
from sqlalchemy import select, text
from pivot_ledger import schema as S
from pivot_ledger.guard import reuse_or_open_gate
from pivot_ledger.redact import redact_payload, redact_text
from pivot_ledger.types import WorkerCredential, LedgerError, canonical_json, sha256_text, utcnow
from pivot_ledger.views import gate_to_view, task_to_view
def _set(obj, **values):
    for key, value in values.items():
        setattr(obj, key, value)
    return obj
def event(db, task, kind, summary, job=None, **detail):
    now = utcnow()
    db.add(S.Event(id='evt_' + uuid.uuid4().hex[:16], task_id=task.id, kind=kind, summary=summary[:240], job_id=job.id if job else None,
                   branch_id=job.id if job else None, step_id=job.step_id if job else None,
                   actor='coordinator', detail=detail, occurred_at=now, ingested_at=now))
def initialise(db, task, spec, goal):
    from dataclasses import asdict
    from pivot_ledger.wakes import wake
    from pivot_ledger.dependencies import initialise_sources
    from pivot_ledger.requirements import manifest
    refs = initialise_sources(db, task, spec)
    task.dispatch_spec = { **asdict(spec), 'goal': redact_text(goal), 'references': refs, 'explicit_refs': refs, 'requirements': manifest(spec.request, goal), }
    if spec.repo_pin is None:
        task.dispatch_spec.pop('repo_pin', None)
    _set(task, phase='planning', state='queued', next_action=None, model_policy={'model': spec.model, 'effort': spec.effort, 'executor': spec.executor},
         working_state={'objective': task.dispatch_spec['goal'][:600], 'plan': [], 'commitments': []})
    event(db, task, 'task_created', task.goal)
    wake(task, '收到任务', human=True)
    if task.after_task_id or spec.after_tasks:
        _set(task, phase='dependency', next_action='等待前序任务的可读产物')
    sess = db.get(S.Session, task.session_id)
    if sess:
        sess.focus_task_id = task.id
    db.flush()
    return task_to_view(task)
def reduce_card(db, task, message, plan, out, batch=()):
    from pivot_ledger.presentation import fields_only, status_fields
    from pivot_ledger.wakes import sync_gates
    now, decision = (utcnow(), plan.card or {})
    requested = decision.get('action')
    if requested == 'lookup':
        if message.role != 'user' or any((decision.get(k) for k in ('jobs', 'cancel_jobs', 'withdraw', 'commitments'))):
            raise ValueError('只读查询不能改变任务')
        status = status_fields(task.state, task.phase)
        detail = task.blocker or task.latest_result or task.progress_summary or task.goal
        plan.reply = status if not batch and fields_only(message.text, task.id) else f'{task.id}（{status}）{detail}'
        return
    _set(task, handled_version=plan.version, wake_round=0 if message.role == 'user' else task.wake_round)
    active, gates, audit = ( list(db.scalars(select(S.Job).where(S.Job.task_id == task.id, S.Job.state.in_(('pending', 'leased'))))),
        list(db.scalars(select(S.Gate).where(S.Gate.task_id == task.id, S.Gate.state == 'open'))), {}, )
    successes = _update_memory(db, task, message, plan, batch, active, gates, audit)
    _set(task, updated_at=now, progress_summary=redact_text(plan.reply[:220]))
    action, actions = (decision.get('action', 'ask'), ('run', 'wait', 'ask', 'done', 'fail'))
    audit.update(requested_action=requested if requested in actions else None, eligible_jobs=len(successes), pending_commitments=len(pending(task)))
    action = _delivery_outcome(db, task, plan, out, action, gates, active, successes, audit)
    if action is None:
        return
    if action == 'run' and (not _dispatch(db, task, plan, out, decision, active, gates)):
        return
    if not gates and (not active) and (action in ('done', 'fail')):
        _set(task, latest_result=plan.reply, state='done' if action == 'done' else 'failed', blocker=plan.reply[:200] if action == 'fail' else None)
        if task.access != 'readonly' and action == 'done':
            gates.append(reuse_or_open_gate(db, session_id=task.session_id, task_id=task.id, kind='review', payload={'headline': plan.reply[:240]}, now=now))
    elif not gates and (action == 'ask' or not active):
        gates.append(reuse_or_open_gate( db, session_id=task.session_id, task_id=task.id, kind='clarify',
            payload={'question': plan.reply[:300], 'task_ref': task.id, 'outstanding': pending(task),
                     'revision': task.dispatch_spec.get('requirements', {}).get('revision', 1)}, now=now, ))
    elif active:
        task.state = 'working'
    if gates:
        task.state = 'waiting'
        task.blocker = gates[0].payload.get('question') or '待你处理'
    elif task.state != 'failed':
        task.blocker = None
    _set(task, next_action=task.blocker, phase=(decision.get('phase') if action == decision.get('action') else None) or task.state)
    if gates:
        sync_gates(db, task)
    event(db, task, 'coordination', task.progress_summary, action=action if action in actions else 'other', state=task.state, version=plan.version, **audit)
    out.tasks.append(task_to_view(task).model_dump(mode='json'))
    out.gates.extend((gate_to_view(g).model_dump(mode='json') for g in gates))
def _delivery_outcome(db, task, plan, out, action, gates, active, successes, audit):
    from pivot_ledger.policy import active_receipt_policy
    from pivot_ledger.requirements import coverage
    if action != 'done':
        return action
    policy = active_receipt_policy(db)
    review_revision = policy.hold_review_revision(task)
    hold_review = review_revision is not None
    missing = coverage(db, task, successes, hold_review=hold_review)
    audit['coverage_gaps'] = len(missing)
    action = _guard_completion(task, plan, action, gates, active, successes)
    if not hold_review and action == 'ask' and successes and pending(task) and task.dispatch_spec.get('request') and (not gates) and (not active):
        missing.extend((f"{c.get('step_id') or c['id']} {c['text']}" for c in pending(task)))
        if _repair(db, task, plan, out, missing, audit):
            return None
    if action == 'done':
        verdict = policy.evaluate_delivery(db, task, plan, successes, missing, hold_review=hold_review, review_revision=review_revision)
        if verdict is not None:
            next_action, reply = verdict
            plan.reply = reply
            task.progress_summary = reply[:220]
            if hold_review and next_action == 'ask':
                task.latest_result = reply
            return next_action
        if missing:
            if _repair(db, task, plan, out, missing, audit):
                return None
            return 'ask'
    return action
def _guard_completion(task, plan, action, gates, active, successes):
    if action == 'done' and (pending(task) or gates or active or (not successes)):
        action = 'wait' if gates or active else 'ask'
        plan.reply = task.progress_summary = '仍有作业或确认事项待处理，暂不能完成任务。'
        if not successes:
            plan.reply = task.progress_summary = '本轮尚无成功执行凭据，无法确认交付。'
        if pending(task):
            plan.reply = '尚未完成：' + '、'.join((c['text'] for c in pending(task)))[:180] + '。请补充要求，或回答「取消未完成承诺」后重新说明目标。'
            _set(task, progress_summary=plan.reply)
    return action
def _update_memory(db, task, message, plan, batch, active, gates, audit):
    from pivot_ledger.delivery import prove, revise, held_messages
    from pivot_ledger.requirements import revise_manifest
    decision, state = (plan.card or {}, dict(task.working_state))
    held = held_messages(db, task)
    instructions = [*held, *([message, *batch] if message.role == 'user' else [])]
    if instructions:
        if not plan.failed and (not decision) and active:
            raise ValueError('缺少在途作业复核决策')
        retired = [c for c in state.get('commitments', []) if c['id'] in decision.get('withdraw', [])]
        if revise(db, task, instructions[0], decision, active, gates, state, instructions[1:]) is False:
            plan.reply = decision['reply']
            task.dispatch_spec = {**task.dispatch_spec, 'review_pending': [], 'intent_pending': True}
            return {}
        if not plan.failed:
            revise_manifest(task, instructions, retired)
        task.dispatch_spec = {**task.dispatch_spec, 'intent_pending': False, 'review_pending': [m.id for m in instructions] if plan.failed else []}
    else:
        revise(db, task, message, decision, active, gates, state, batch)
    state['commitments'], successes = prove(db, task, state.get('commitments', []), decision.get('commitments'), audit=audit)
    for key in ('plan', 'facts', 'open_questions'):
        if decision.get(key) is not None:
            state[key] = decision[key]
    if len(canonical_json(state)) > 3000:
        raise ValueError('协调记忆超过上限')
    task.working_state = redact_payload(state)
    return successes
def _repair(db, task, plan, out, missing, audit):
    from pivot_ledger.wakes import wake
    plan.reply = task.progress_summary = '尚未交齐：' + '；'.join(missing)[:190]
    if task.access != 'readonly' or not task.dispatch_spec.get('request') or task.wake_round >= 5:
        return False
    wake(task, plan.reply + '。请仅补办缺项。')
    _set(task, state='working', phase='planning', next_action=task.progress_summary)
    event(db, task, 'delivery_incomplete', plan.reply, state=task.state, **audit)
    out.tasks.append(task_to_view(task).model_dump(mode='json'))
    return True
def _dispatch(db, task, plan, out, decision, active, gates):
    from pivot_ledger.dependencies import ready
    from pivot_ledger.jobs import spawn
    if len(active) + len(decision['jobs']) > 4:
        raise ValueError('单卡并行上限')
    if not ready(db, task):
        plan.reply = task.progress_summary = task.next_action or '等待前序任务的可读产物'
        _set(task, handled_version=min(task.handled_version, task.wake_version - 1))
        out.tasks.append(task_to_view(task).model_dump(mode='json'))
        return False
    if gates:
        plan.reply = task.progress_summary = task.blocker or '尚有待确认事项，未派工。'
        return True
    steps = [j.step_id for j in active] + [j['step_id'] for j in decision['jobs']]
    if len(set(steps)) != len(steps):
        raise ValueError('在途作业步骤重复')
    first = task.dispatch_spec.get('explicit_template') and not db.scalar(
        select(S.Job.id).where(S.Job.task_id == task.id).limit(1))
    for index, item in enumerate(decision['jobs']):
        if first and index == 0:
            item = {**item, 'template': task.dispatch_spec['template']}
        active.append(spawn(db, task, item, plan.turn_id, index))
    db.flush()
    gates.extend(db.scalars(select(S.Gate).where(S.Gate.task_id == task.id, S.Gate.state == 'open')))
    return True
# Inlined from pivot_ledger/commitments.py
def merge(previous, updates):
    by_id = {row['id']: row for row in previous}
    seen = set()
    for row in updates or ():
        key = row.get('id')
        if (not isinstance(key, str) or not key.strip() or key in seen or not isinstance(row.get('text'), str) or not row['text'].strip()
                or type(row.get('done')) is not bool):
            raise ValueError('承诺需要唯一编号、内容和明确完成状态')
        seen.add(key)
        old = by_id.get(key)
        if old and old['text'] != row['text']:
            raise ValueError('变更承诺请先由用户确认取消原项')
        by_id[key] = dict(id=key, text=row['text'], done=row['done'])
    return list(by_id.values())
def pending(task):
    return [r for r in task.working_state.get('commitments', []) if r.get('done') is not True]
def cancel_confirmed(task, gate, note):
    requested = gate.payload.get('outstanding', [])
    if requested and note == '取消未完成承诺':
        if requested != pending(task) or gate.payload.get('revision', 1) != task.dispatch_spec.get('requirements', {}).get('revision', 1):
            raise ValueError('交付要求已变化，请重新确认')
        from pivot_ledger.requirements import retire
        req = dict(task.dispatch_spec.get('requirements') or {})
        if req:
            retire(req, requested)
            task.dispatch_spec = {**task.dispatch_spec, 'requirements':req}
        keep = [c for c in task.working_state['commitments'] if c not in requested]
        task.working_state = {**task.working_state, 'commitments':keep}
# Worker lifecycle is expressed as small transaction operators to keep the facade uniform.
def _worker_tx(owner, fn, *, read=False):
    with (owner.readonly() if read else owner._tx()) as db:
        return fn(db)
def _pending_code(meta, now):
    return not meta.get('revoked') and int(meta.get('remaining', 0)) > 0 and now <= datetime.fromisoformat(str(meta.get('expires_at')))
def _create_code(owner, ttl_s=600, uses=1):
    code = f'jc_{secrets.token_urlsafe(12)}'
    now = utcnow()
    _worker_tx(owner, lambda db: db.add(S.Setting( namespace='join_code', key=sha256_text(code),
        value={'remaining': uses, 'expires_at': (now + timedelta(seconds=ttl_s)).isoformat()}, updated_at=now, )))
    return code
def _issue_code(owner, *, code_id, digest, ttl_s, uses, classes, note='', text_only=False):
    now = utcnow()
    def write(db):
        db.execute(text('SELECT pg_advisory_xact_lock(18270529)'))
        active = db.query(S.Setting).filter(S.Setting.namespace == 'join_code').all()
        if sum(_pending_code(dict(r.value or {}), now) for r in active) >= 5:
            raise LedgerError('too_many_join_codes', '在途接入码已达上限', status=409)
        value = { 'remaining': uses, 'expires_at': (now + timedelta(seconds=ttl_s)).isoformat(),
            'code_id': code_id, 'created_at': now.isoformat(), 'classes': list(classes), 'note': note, 'revoked': False, 'text_only': text_only, }
        db.add(S.Setting(namespace='join_code', key=digest, value=value, updated_at=now))
        return {'code_id': code_id, 'expires_at': value['expires_at'], 'created_at': value['created_at']}
    return _worker_tx(owner, write)
def _enroll(owner, join_code, name, labels, capacity, *, require_text=False):
    def write(db):
        row = db.get(S.Setting, ('join_code', sha256_text(join_code)), with_for_update=True)
        if row is None: raise LedgerError('invalid_join_code', '无效配对码', status=401)
        meta = dict(row.value or {})
        if require_text and meta.get('text_only') is not True: raise LedgerError('invalid_join_code', '需要文本助手接入码', status=401)
        if not _pending_code(meta, utcnow()): raise LedgerError('expired_join_code', '配对码已过期或用尽', status=401)
        row.value, row.updated_at = {**meta, 'remaining': int(meta.get('remaining', 0)) - 1}, utcnow()
        worker_labels = {} if meta.get('text_only') is True else dict(labels)
        worker_labels.pop('text_review_v1', None)
        wid, secret, now = ('wrk_text_' if meta.get('text_only') is True else 'wrk_') + uuid.uuid4().hex[:12], secrets.token_urlsafe(24), utcnow()
        db.add(S.Worker( id=wid, name=name[:128], labels=worker_labels, capacity=max(1, capacity), secret_hash=secret, revoked=False, paused=False,
            last_seen_at=now, created_at=now, ))
        return WorkerCredential(worker_id=wid, secret=secret, name=name[:128], labels=worker_labels, capacity=max(1, capacity))
    return _worker_tx(owner, write)
def _worker_meta(owner, digest):
    return _worker_tx(owner, lambda db: (lambda row: dict(row.value or {}) if row else {})(db.get(S.Setting, ('join_code', digest))), read=True)
def _revoke_code(owner, code_id):
    def write(db):
        for row in db.query(S.Setting).filter(S.Setting.namespace == 'join_code').all():
            meta = dict(row.value or {})
            if str(meta.get('code_id')) == code_id and not meta.get('revoked'):
                row.value, row.updated_at = {**meta, 'remaining': 0, 'revoked': True}, utcnow()
                return True
        return False
    return _worker_tx(owner, write)
def _worker_secret(owner, worker_id):
    return _worker_tx(owner, lambda db: (lambda w: None if not w or w.revoked else w.secret_hash)(db.get(S.Worker, worker_id)), read=True)
def _worker_nonce(owner, worker_id, nonce):
    def write(db):
        db.info['skip_worker_wake'] = True
        key = f'{worker_id}:{nonce}'
        if db.get(S.Idempotency, ('worker_nonce', key)): return False
        db.add(S.Idempotency(scope='worker_nonce', key=key, result={'ok': True}, created_at=utcnow()))
        return True
    return _worker_tx(owner, write)
def _presence(owner, worker_id, labels=None):
    def write(db):
        db.info['skip_worker_wake'] = True
        w = db.get(S.Worker, worker_id)
        if w: w.last_seen_at, w.labels = utcnow(), (dict(labels) if labels is not None else w.labels)
    _worker_tx(owner, write)
def _worker_state(owner, worker_id, *, paused=None, revoke=False):
    def write(db):
        w = db.get(S.Worker, worker_id)
        if not w: raise LedgerError('not_found', f'Worker 不存在: {worker_id}', status=404)
        if paused is not None: w.paused = paused
        if revoke: w.revoked = True
        return {'id': w.id, **({'paused': w.paused} if paused is not None else {}), **({'revoked': w.revoked} if paused is not None else {'revoked': True})}
    return _worker_tx(owner, write)
class WorkerDirectory:
    create_join_code = lambda self, *, ttl_s=600, uses=1: _create_code(self, ttl_s, uses)
    issue_join_code = lambda self, **kw: _issue_code(self, **kw)
    join_code_meta = lambda self, digest: _worker_meta(self, digest)
    revoke_join_code = lambda self, code_id: _revoke_code(self, code_id)
    enroll = lambda self, join_code, name, labels, capacity, *, require_text=False: _enroll(self, join_code, name, labels, capacity, require_text=require_text)
    verify_worker_secret = lambda self, worker_id: _worker_secret(self, worker_id)
    check_worker_nonce = lambda self, worker_id, nonce: _worker_nonce(self, worker_id, nonce)
    update_worker_presence = lambda self, worker_id, labels=None: _presence(self, worker_id, labels)
    set_worker_paused = lambda self, worker_id, paused: _worker_state(self, worker_id, paused=paused)
    revoke_worker = lambda self, worker_id: _worker_state(self, worker_id, revoke=True)

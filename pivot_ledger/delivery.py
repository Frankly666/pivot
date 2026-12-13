"""Proof and withdrawal rules under the card lock."""
from sqlalchemy import select
from pivot_ledger import schema as S
from pivot_ledger.types import utcnow


def successful(db, task):
    """Only the latest attempt of each step in this iteration can prove delivery."""
    jobs = db.scalars(select(S.Job).where(S.Job.task_id == task.id,
        S.Job.iteration == task.iteration).order_by(S.Job.created_at, S.Job.id))
    latest = {j.step_id: j for j in jobs}
    req = task.dispatch_spec.get('requirements', {})
    return {j.id: j for j in latest.values() if j.state == 'done' and j.brief_result and
            (j.envelope.get('revision', 1) == req.get('revision', 1) or j.id in req.get('reuse', []))}


def reports(db, job):
    from pivot_ledger.guard import _artifact_registered
    verify = db.info.get('verify_blob')
    return [a for a in job.artifact_refs if verify and
            _artifact_registered(db, job.id, a['sha256'], a['kind']) and verify(a['sha256'])]


def prove(db, task, previous, updates):
    from pivot_ledger.commitments import merge
    promises = merge(previous, updates)
    old = {c['id']: c for c in previous}
    patches = {c['id']: c for c in updates or []}
    jobs = successful(db, task)
    from pivot_ledger.requirements import read_report, scope
    req = task.dispatch_spec.get('requirements', {})
    used = set()
    for row in promises:
        key = row['id']
        patch = patches.get(key, {})
        contract = old.get(key, patch)
        # Legacy promises have no evidence type. Never silently downgrade them.
        kind = contract.get('evidence', 'artifact')
        step = contract.get('step_id')
        if kind not in ('artifact', 'receipt') or (step and not isinstance(step, str)):
            raise ValueError('无效的承诺凭据')
        # Preserve the original compact format of untyped promises. Their
        # default remains an artifact, even if a later patch asks for less.
        if 'evidence' in contract:
            row['evidence'] = kind
        if step:
            row['step_id'] = step
        if not row['done']:
            continue
        requested = contract.get('job_id') if contract.get('job_id') in jobs else patch.get('job_id')
        matches = [j for j in jobs.values() if (not requested or j.id == requested)
                   and (not step or j.step_id == step)]
        refs = []
        if kind == 'artifact':
            subject = scope(row['text'])
            labels = [s for s in req.get('subjects', []) if s in subject]
            candidates = [(j,a) for j in matches for a in reports(db, j)
                          if (req.get('merged') or a['sha256'] not in used)
                          and (body := read_report(db, a)) and all(s in body for s in labels)]
            if candidates and (requested or step or labels or len(matches) == 1):
                job, ref = candidates[0]
                refs = [ref]
                used.add(ref['sha256'])
            else:
                job = None
        else:
            job = matches[0] if len(matches) == 1 else None
        if not job or (kind == 'artifact' and not refs):
            row['done'] = False
            row.pop('job_id', None)
            row.pop('sha256', None)
        else:
            row['job_id'] = job.id
            if refs:
                row['sha256'] = refs[0]['sha256']
    return promises, jobs


def held_messages(db, task):
    ids = task.dispatch_spec.get('review_pending') or []
    if not ids:
        return []
    return list(db.scalars(select(S.Message).where(S.Message.task_id == task.id,
        S.Message.role == 'user', S.Message.id.in_(ids)).order_by(S.Message.created_at, S.Message.id)))


def revise(db, task, message, decision, active, gates, state, batch):
    """Only a user turn can supersede jobs. Keep the original intent in the audit."""
    from pivot_ledger.coordination import event
    cancel = set(decision.get('cancel_jobs', []))
    retire = set(decision.get('withdraw', []))
    keep = set(decision.get('keep_jobs', []))
    if message.role == 'user' and active and decision:
        current = {j.id for j in active}
        if keep & cancel or not current <= keep | cancel or not keep <= current:
            raise ValueError('请明确保留或撤销本卡在途作业')
    if not (cancel or retire):
        return
    quote = (decision.get('instruction') or '').strip()
    if message.role != 'user' or not quote or not any(quote in m.text for m in [message, *batch]):
        raise ValueError('撤销必须关联当前用户指令')
    outstanding = {c['id'] for c in state.get('commitments', []) if not c['done']}
    jobs = {j.id: j for j in db.scalars(select(S.Job).where(S.Job.task_id == task.id,
            S.Job.state.in_(('blocked', 'pending', 'leased'))).with_for_update())}
    if not cancel <= jobs.keys() or not retire <= outstanding:
        raise ValueError('撤销对象不属于本卡或已终结')
    if retire.intersection(c['id'] for c in decision.get('commitments') or []):
        raise ValueError('不能同时撤销和更新承诺')
    from pivot_ledger.withdrawal import authorized
    targets = {k:(j.step_id, j.envelope.get('goal', '')) for k,j in jobs.items()}
    promises = {c['id']:(c.get('step_id'), c['text']) for c in state.get('commitments', []) if not c['done']}
    if not authorized('\n'.join(m.text for m in [message,*batch]), quote, targets, cancel, promises, retire,
                      task.dispatch_spec.get('request') or task.dispatch_spec.get('goal', '')):
        decision.clear()
        decision.update(action='ask', reply='未撤销。请单独确认要撤销的对象和保留范围。')
        event(db, task, 'withdrawal_declined', decision['reply'], turn=message.turn_id)
        return False
    for jid in cancel:
        job = jobs[jid]
        started = job.state != 'pending' or bool(job.attempts)
        job.state, job.lease_until, job.updated_at = 'dead', None, utcnow()
        job.fencing_token += 1
        job.brief_result = '已撤销，已执行的操作无法自动撤回' if started else '领取前已撤销'
        event(db, task, 'job_withdrawn', job.brief_result, job, turn=message.turn_id)
        active[:] = [j for j in active if j.id != jid]
    for gate in list(gates):
        if gate.job_id in cancel:
            gate.state, gate.resolved_by, gate.resolved_at = 'cancelled', 'user', utcnow()
            gates.remove(gate)
    state['commitments'] = [c for c in state.get('commitments', []) if c['id'] not in retire]
    event(db, task, 'objective_revised', quote, turn=message.turn_id, withdrawn=sorted(retire),
          cancelled=sorted(cancel))
    db.flush()

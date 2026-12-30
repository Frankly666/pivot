from sqlalchemy import select
from pivot_ledger import schema as S
from pivot_ledger.types import utcnow

def successful(db, task):
    jobs = db.scalars(select(S.Job).where(S.Job.task_id == task.id, S.Job.iteration == task.iteration).order_by(S.Job.created_at, S.Job.id))
    latest, req = {j.step_id: j for j in jobs}, task.dispatch_spec.get('requirements', {})
    return {j.id: j for j in latest.values()
            if j.state == 'done' and j.brief_result and
            (j.envelope.get('revision', 1) == req.get('revision', 1) or j.id in req.get('reuse', []))}

def artifact_gap(db, job, ref):
    from pivot_ledger.guard import _artifact_registered
    verify = db.info.get('verify_blob')
    if not verify: return 'verifier_unavailable'
    if not _artifact_registered(db, job.id, ref['sha256'], ref['kind']): return 'report_unregistered'
    return None if verify(ref['sha256']) else 'blob_unverified'

def reports(db, job):
    return [ref for ref in job.artifact_refs if artifact_gap(db, job, ref) is None]

def _match_promise_evidence(db, task, row, contract, patch, jobs, req, review_revision, used, audit):
    from pivot_ledger.requirements import job_report, scope
    kind = contract.get('evidence', 'artifact')
    step = contract.get('step_id')
    requested = contract.get('job_id') if contract.get('job_id') in jobs else patch.get('job_id')
    matches = [j for j in jobs.values() if (not requested or j.id == requested) and (not step or j.step_id == step)]
    refs, registered, candidates = [], [], []
    if kind == 'artifact':
        labels = [s for s in req.get('subjects', []) if s in scope(row['text'])]
        registered = [(j, a) for j in matches for a in reports(db, j) if a['kind'] == 'report']
        candidates = [(j, a) for j, a in registered
                      if (req.get('merged') or a['sha256'] not in used)
                      and (body := job_report(db, task, j, a,
                                              hold_review=review_revision is not None and
                                              j.envelope.get('revision') == review_revision))
                      and all(s in body for s in labels)]
        job = candidates[0][0] if candidates and (requested or step or labels or len(matches) == 1) else None
        if job:
            refs = [candidates[0][1]]
            used.add(refs[0]['sha256'])
    else: job = matches[0] if len(matches) == 1 else None
    if not job or kind == 'artifact' and not refs:
        if audit is not None:
            gap = 'no_matching_job' if not matches else 'ambiguous_evidence'
            if matches and kind == 'artifact' and not candidates: gap = 'unmatched_report' if registered else 'no_verified_report'
            audit.setdefault('first_commitment_gap', gap)
        row['done'] = False
        row.pop('job_id', None)
        row.pop('sha256', None)
    else:
        row['job_id'] = job.id
        if refs: row['sha256'] = refs[0]['sha256']

def prove(db, task, previous, updates, *, audit=None):
    from pivot_ledger.coordination import merge
    from pivot_ledger.release_assessment import rollback_review_revision
    promises = merge(previous, updates)
    old, patches, jobs = {c['id']: c for c in previous}, {c['id']: c for c in updates or []}, successful(db, task)
    req, review_revision = task.dispatch_spec.get('requirements', {}), rollback_review_revision(task)
    used = set()
    for row in promises:
        key, patch = row['id'], patches.get(row['id'], {})
        contract, kind, step = old.get(key, patch), old.get(key, patch).get('evidence', 'artifact'), old.get(key, patch).get('step_id')
        if kind not in ('artifact', 'receipt') or step and not isinstance(step, str): raise ValueError('无效的承诺凭据')
        if 'evidence' in contract: row['evidence'] = kind
        if step: row['step_id'] = step
        if not row['done']:
            if audit is not None: audit.setdefault('first_commitment_gap', 'declared_open' if patch else 'update_omitted')
            continue
        _match_promise_evidence(db, task, row, contract, patch, jobs, req, review_revision, used, audit)
    return promises, jobs

def held_messages(db, task):
    ids = task.dispatch_spec.get('review_pending') or []
    if not ids: return []
    query = select(S.Message).where(S.Message.task_id == task.id, S.Message.role == 'user', S.Message.id.in_(ids)).order_by(S.Message.created_at, S.Message.id)
    return list(db.scalars(query))

def revise(db, task, message, decision, active, gates, state, batch):
    from pivot_ledger.coordination import event
    cancel, retire, keep = (set(decision.get(k, [])) for k in ('cancel_jobs', 'withdraw', 'keep_jobs'))
    if message.role == 'user' and active and decision:
        current = {j.id for j in active}
        if keep & cancel or not current <= keep | cancel or not keep <= current: raise ValueError('请明确保留或撤销本卡在途作业')
    if not cancel and not retire: return
    quote = (decision.get('instruction') or '').strip()
    if message.role != 'user' or not quote or not any(quote in m.text for m in [message, *batch]): raise ValueError('撤销必须关联当前用户指令')
    outstanding = {c['id'] for c in state.get('commitments', []) if not c['done']}
    jobs = {j.id: j for j in db.scalars(select(S.Job).where(S.Job.task_id == task.id, S.Job.state.in_(('blocked', 'pending', 'leased'))).with_for_update())}
    if not cancel <= jobs.keys() or not retire <= outstanding: raise ValueError('撤销对象不属于本卡或已终结')
    if retire.intersection(c['id'] for c in decision.get('commitments') or []): raise ValueError('不能同时撤销和更新承诺')
    from pivot_ledger.withdrawal import authorized
    targets = {k: (j.step_id, j.envelope.get('goal', '')) for k, j in jobs.items()}
    promises = {c['id']: (c.get('step_id'), c['text']) for c in state.get('commitments', []) if not c['done']}
    request = task.dispatch_spec.get('request') or task.dispatch_spec.get('goal', '')
    if not authorized('\n'.join(m.text for m in [message, *batch]), quote, targets, cancel,
                     promises, retire, request):
        decision.clear()
        decision.update(action='ask', reply='未撤销。请单独确认要撤销的对象和保留范围。')
        event(db, task, 'withdrawal_declined', decision['reply'], turn=message.turn_id)
        return False
    for jid in cancel:
        job, started = jobs[jid], jobs[jid].state != 'pending' or bool(jobs[jid].attempts)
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
    event(db, task, 'objective_revised', quote, turn=message.turn_id, withdrawn=sorted(retire), cancelled=sorted(cancel))
    db.flush()

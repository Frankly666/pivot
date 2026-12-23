"""Construct child jobs from the card's frozen envelope, never from model-supplied permissions."""
import uuid
from datetime import timedelta
from sqlalchemy import select
from pivot_ledger import schema as S
from pivot_ledger.coordination import event
from pivot_ledger.equipment import resolve_task_equipment, equipment_digest
from pivot_ledger.guard import reuse_or_open_gate, approval_params, awaiting_verification
from pivot_ledger.redact import redact_text
from pivot_ledger.tasks import _equipment_requires
from pivot_ledger.types import canonical_json, sha256_text, utcnow


def spawn(db, task, item, turn_id, slot, *, prior=None, grace=False, rework_note=None):
    spec = task.dispatch_spec
    goal = redact_text(item['goal'])
    executor = spec.get('executor','claude-code')
    input_only = spec.get('input_only_v1') is True
    if input_only and (task.access != 'readonly' or task.plugin != spec.get('plugin') or task.repo or
                       executor != 'claude-code' or spec.get('attachments') or spec.get('references')):
        raise ValueError('invalid input-only task')
    requested = executor if input_only or spec.get('repo_pin') else item.get('executor') or executor
    if requested != executor and requested in available_executors(db,task):
        profile = db.get(S.Setting, ('executor',requested))
        if profile and profile.value.get('enabled') and task.access in profile.value.get('allowed_access',[]) and profile.value.get('model') in ('workbuddy/hy4std','workbuddy/hy4flash'):
            executor = requested
    from pivot_ledger.dependencies import parents
    upstream, handoffs = parents(db, task, item)
    parent_id = upstream[0].id if upstream else None
    for parent in upstream:
        goal += '\n本卡前序回执：'+str(parent.brief_result or '')[:320]
        goal += '\n只读产物：'+canonical_json([a['sha256'] for a in parent.artifact_refs])
    attachments = spec.get('attachments',[])
    equipment = [] if input_only else resolve_task_equipment(db,access=task.access,executor=executor,task_id=task.id,selected=item.get("equipment",[]),
        previous=prior.envelope.get("equipment",[]) if prior else None)
    env = {'revision':spec.get('requirements', {}).get('revision', 1), 'schema':'pivot.job/v2','task_id':task.id,'iteration':task.iteration,
           'plugin':{'name':task.plugin,'sha256':spec.get('plugin_sha256',''),'bundle_uri':spec.get('plugin_bundle_uri','')},
           'access':task.access,'executor':executor,'repo':spec.get('repo_pin') or ({'key':task.repo} if task.repo else None),
           'goal':goal,'rework_note':rework_note,'upstream':[],'model':task.model_policy.get('model','workbuddy/hy4std'),
           'effort':task.model_policy.get('effort'),'timeout_s':spec.get('timeout_s',1800),
           'attachments':attachments,'equipment':equipment}
    refs = list((prior.envelope if prior else spec).get('references', []))
    refs.extend(handoffs)
    if refs:
        env['references'] = refs
    if input_only:
        if any(ref.get('task_id') != task.id for ref in refs):
            raise ValueError('external reference not allowed')
        env['input_only_v1'] = True
    env['hop'] = max((j.envelope.get('hop',0)+1 for j in upstream), default=0)
    if upstream:
        env['parent_job_ids'] = [j.id for j in upstream]
    if prior:
        env['hop'] = prior.envelope.get('hop',0)
        parent_id = prior.parent_job_id
        env['grace'] = grace
    return _enqueue(db, task, env, turn_id, slot, item['step_id'], item['role_label'], parent_id)


def _enqueue(db, task, env, turn_id, slot, step_id, role_label, parent_id):
    """New placement identity and requirements, without rewriting frozen inputs."""
    if task.access != "readonly" and awaiting_verification(db, task.id):
        raise ValueError("请先核对原作业的执行结果")
    now, jid = utcnow(), 'job_'+uuid.uuid4().hex[:14]
    env = {**env, 'job_id': jid, 'fencing_token': 1}
    env.pop('envelope_hash', None)
    env['envelope_hash'] = 'sha256:'+sha256_text(canonical_json(env))
    executor, equipment, goal = env['executor'], env['equipment'], env['goal']
    requires = ['coordinator_v1',*task.dispatch_spec.get('requires',[]),f'executor:{executor}',*_equipment_requires(db,equipment)]
    if any(r.get('kind')=='skill' for r in equipment):
        requires.append('skill_context')
    if env.get('attachments'):
        requires.append('attachment_input')
    job = S.Job(id=jid,task_id=task.id,iteration=task.iteration,state='pending',envelope=env,requires=requires,
        parent_job_id=parent_id,step_id=step_id,slot_key=f'{turn_id}-{slot}',role_label=role_label,
        idempotency_key=f'{turn_id}:{slot}',available_at=now,created_at=now,updated_at=now)
    db.add(job)
    if task.access=='external':
        params = approval_params(task.id,task.iteration,task.plugin,task.repo,goal,task.access,equipment_digest(equipment))
        reuse_or_open_gate(db,session_id=task.session_id,task_id=task.id,kind='approval',now=now,params=params,
            payload={'job_id':jid,'goal':goal,'title':task.goal,'equipment':equipment},expires_at=now+timedelta(minutes=15))
    event(db,task,'job_dispatched',goal,job)
    return job


def available_executors(db, task):
    from pivot_ledger.placement import _labels_match, executor_available
    from sqlalchemy import select
    allow = set()
    candidates = db.scalars(select(S.Worker).where(~S.Worker.paused,~S.Worker.revoked,
                          S.Worker.last_seen_at>=utcnow()-timedelta(seconds=90)))
    for worker in candidates:
        if worker.labels.get('readonly_only') and task.access!='readonly':
            continue
        if not _labels_match(['coordinator_v1',*task.dispatch_spec.get('requires',[])],worker.labels):
            continue
        allow.update(k.split(':', 1)[1] for k, v in worker.labels.items()
                     if k.startswith('executor:') and executor_available(v))
    return allow


def recover_unplaced(db):
    """Only unstarted, read-only work may fall back to its original plugin executor."""
    from pivot_ledger.equipment import library_entries
    query = select(S.Job).join(S.Task).where(S.Job.state=='pending',S.Job.attempts==0,
        S.Task.access=='readonly',S.Task.state.in_(('queued','working')),S.Job.iteration==S.Task.iteration,
        S.Job.created_at<utcnow()-timedelta(seconds=45),
        S.Job.envelope['executor'].as_string()!=S.Task.dispatch_spec['executor'].as_string()
    ).limit(8).with_for_update(skip_locked=True)
    for old in db.scalars(query):
        task = db.get(S.Task,old.task_id)
        # The sweep may share a session with already changed, unflushed rows.
        if (task.dispatch_spec.get('input_only_v1') or old.state != 'pending' or old.attempts or old.iteration != task.iteration or
                task.state not in ('queued', 'working') or task.access != 'readonly' or
                old.envelope.get('access') != 'readonly'):
            continue
        online = available_executors(db,task)
        if old.envelope.get('executor') in online or task.dispatch_spec.get('executor') not in online:
            continue
        library = library_entries(db)
        selected = [k for k in library if k in old.envelope['goal']]
        selected += [r['kind']+':'+r['slug'] for r in old.envelope.get('equipment',[])]
        # This is a placement change, not a new decision. Reconstructing from
        # the card would lose same-card parents and adopt a newer revision.
        executor = task.dispatch_spec['executor']
        equipment = resolve_task_equipment(db, access=task.access, executor=executor,
                                           task_id=task.id, selected=selected)
        env = {**old.envelope, 'executor': executor, 'equipment': equipment}
        old.state,old.fencing_token,old.updated_at = 'dead',old.fencing_token+1,utcnow()
        old.brief_result = '无匹配在线节点，已转交本卡默认执行器'
        event(db,task,'job_reassigned',old.brief_result,old)
        _enqueue(db, task, env, 'fallback_'+old.id, 0, old.step_id, old.role_label, old.parent_job_id)
        task.updated_at = utcnow()


def resume(db, task, job, turn_id, correction):
    goal = job.envelope['goal']
    if correction:
        goal += '\n纠偏要求：' + correction[:200]
    return spawn(db, task, dict(goal=goal, step_id=job.step_id,
        executor=job.envelope.get('executor'), role_label=job.role_label or '继续'),
        turn_id, 0, prior=job, grace=not correction)


def rework(db, task, gate, note):
    """Reopen the reviewed result with a fresh iteration and fresh approvals."""
    prior = db.scalar(select(S.Job).where(S.Job.task_id == task.id,
        S.Job.iteration == task.iteration, S.Job.state == 'done')
        .order_by(S.Job.updated_at.desc(), S.Job.id.desc()).limit(1))
    task.iteration += 1
    task.latest_result = None
    goal = task.dispatch_spec.get('goal') or task.goal
    if note:
        goal += '\n本轮返工要求：' + note
    item = dict(goal=goal, role_label='返工', step_id=prior.step_id if prior else 'rework',
                executor=prior.envelope.get('executor') if prior else None)
    spawn(db, task, item, 'rework_' + gate.id, 0, prior=prior, rework_note=note)
    task.state, task.phase = 'working', 'rework'

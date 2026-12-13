"""Construct child jobs from the card's frozen envelope, never from model-supplied permissions."""
import uuid
from datetime import timedelta
from sqlalchemy import select
from pivot_ledger import schema as S
from pivot_ledger.coordination import event
from pivot_ledger.equipment import resolve_task_equipment, equipment_digest
from pivot_ledger.guard import reuse_or_open_gate, approval_params
from pivot_ledger.redact import redact_text
from pivot_ledger.tasks import _equipment_requires
from pivot_ledger.types import canonical_json, sha256_text, utcnow


def spawn(db, task, item, turn_id, slot, *, prior=None, grace=False, rework_note=None):
    now, jid = utcnow(), 'job_'+uuid.uuid4().hex[:14]
    spec = task.dispatch_spec
    goal = redact_text(item['goal'])
    executor = spec.get('executor','claude-code')
    requested = item.get('executor') or executor
    if requested != executor and requested in available_executors(db,task):
        profile = db.get(S.Setting, ('executor',requested))
        if profile and profile.value.get('enabled') and task.access in profile.value.get('allowed_access',[]) and profile.value.get('model') in ('workbuddy/hy4std','workbuddy/hy4flash'):
            executor = requested
    parent_id = item.get('parent_job_id')
    parent = db.get(S.Job,parent_id) if parent_id else None
    if parent_id and (not parent or parent.task_id!=task.id or parent.state!='done' or parent.envelope.get('hop',0)>=3):
        raise ValueError('无效接力来源')
    if parent:
        goal += '\n本卡前序回执：'+str(parent.brief_result or '')[:320]+'\n只读产物：'+canonical_json([a['sha256'] for a in parent.artifact_refs[:4]])
    attachments = spec.get('attachments',[])
    equipment = resolve_task_equipment(db,access=task.access,executor=executor,task_id=task.id,selected=item.get("equipment",[]),
        previous=prior.envelope.get("equipment",[]) if prior else None)
    env = {'schema':'pivot.job/v2','job_id':jid,'task_id':task.id,'iteration':task.iteration,'fencing_token':1,
           'plugin':{'name':task.plugin,'sha256':spec.get('plugin_sha256',''),'bundle_uri':spec.get('plugin_bundle_uri','')},
           'access':task.access,'executor':executor,'repo':{'key':task.repo} if task.repo else None,
           'goal':goal,'rework_note':rework_note,'upstream':[],'model':task.model_policy.get('model','workbuddy/hy4std'),
           'effort':task.model_policy.get('effort'),'timeout_s':spec.get('timeout_s',1800),
           'attachments':attachments,'equipment':equipment}
    refs = list((prior.envelope if prior else spec).get('references', []))
    if parent:
        from pivot_ledger.delivery import reports
        refs.extend(dict(task_id=task.id, job_id=parent.id, sha256=r['sha256'])
                    for r in reports(db, parent)[:4])
    if refs:
        env['references'] = refs
    env['hop'] = parent.envelope.get('hop',0)+1 if parent else 0
    if prior:
        env['hop'] = prior.envelope.get('hop',0)
        parent_id = prior.parent_job_id
        env['grace'] = grace
    env['envelope_hash'] = 'sha256:'+sha256_text(canonical_json(env))
    requires = ['coordinator_v1',*spec.get('requires',[]),f'executor:{executor}',*_equipment_requires(db,equipment)]
    if any(r.get('kind')=='skill' for r in equipment):
        requires.append('skill_context')
    if attachments:
        requires.append('attachment_input')
    job = S.Job(id=jid,task_id=task.id,iteration=task.iteration,state='pending',envelope=env,requires=requires,
        parent_job_id=parent_id,step_id=item['step_id'],slot_key=f'{turn_id}-{slot}',role_label=item['role_label'],
        idempotency_key=f'{turn_id}:{slot}',available_at=now,created_at=now,updated_at=now)
    db.add(job)
    if task.access=='external':
        params = approval_params(task.id,task.iteration,task.plugin,task.repo,goal,task.access,equipment_digest(equipment))
        reuse_or_open_gate(db,session_id=task.session_id,task_id=task.id,kind='approval',now=now,params=params,
            payload={'job_id':jid,'goal':goal,'title':task.goal,'equipment':equipment},expires_at=now+timedelta(minutes=15))
    event(db,task,'job_dispatched',goal,job)
    return job


def available_executors(db, task):
    from pivot_ledger.placement import _labels_match
    from sqlalchemy import select
    allow = set()
    candidates = db.scalars(select(S.Worker).where(~S.Worker.paused,~S.Worker.revoked,
                          S.Worker.last_seen_at>=utcnow()-timedelta(seconds=90)))
    for worker in candidates:
        if worker.labels.get('readonly_only') and task.access!='readonly':
            continue
        if not _labels_match(['coordinator_v1',*task.dispatch_spec.get('requires',[])],worker.labels):
            continue
        allow.update(k.split(':',1)[1] for k,v in worker.labels.items() if k.startswith('executor:') and v)
    return allow


def recover_unplaced(db):
    """Only unstarted, read-only work may fall back to its original plugin executor."""
    from pivot_ledger.equipment import library_entries
    query = select(S.Job).join(S.Task).where(S.Job.state=='pending',S.Job.attempts==0,
        S.Task.access=='readonly',S.Task.state.in_(('queued','working')),
        S.Job.created_at<utcnow()-timedelta(seconds=45),
        S.Job.envelope['executor'].as_string()!=S.Task.dispatch_spec['executor'].as_string()
    ).limit(8).with_for_update(skip_locked=True)
    for old in db.scalars(query):
        task = db.get(S.Task,old.task_id)
        online = available_executors(db,task)
        if old.envelope.get('executor') in online or task.dispatch_spec.get('executor') not in online:
            continue
        library = library_entries(db)
        selected = [k for k in library if k in old.envelope['goal']]
        selected += [r['kind']+':'+r['slug'] for r in old.envelope.get('equipment',[])]
        old.state,old.fencing_token,old.updated_at = 'dead',old.fencing_token+1,utcnow()
        old.brief_result = '无匹配在线节点，已转交本卡默认执行器'
        event(db,task,'job_reassigned',old.brief_result,old)
        spawn(db,task,dict(goal=old.envelope['goal'],step_id=old.step_id,role_label=old.role_label,
            equipment=selected),'fallback_'+old.id,0)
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

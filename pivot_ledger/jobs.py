import uuid
from datetime import timedelta
from sqlalchemy import select
from pivot_ledger.coordination import event
from pivot_ledger.equipment import resolve_task_equipment, equipment_digest, tier_rank
from pivot_ledger.guard import reuse_or_open_gate, approval_params, awaiting_verification
from pivot_ledger.tasks import _equipment_requires
from pivot_ledger.types import canonical_json, sha256_text, utcnow
from pivot_ledger.redact import redact_text
from pivot_ledger.worker_templates import require_enabled_template, template_instructions_sha256


def _job_template(db, task, item, prior, upstream):
    slug = item.get('template')
    if slug is None and prior:
        slug = (prior.envelope.get('template') or {}).get('slug')
    if slug is None and not prior and not upstream:
        slug = task.dispatch_spec.get('template')
    if slug is None:
        return None
    tpl = require_enabled_template(db, slug)
    if tier_rank(tpl['access_tier']) > tier_rank(task.access):
        raise ValueError(f'模板「{slug}」超出本卡 {task.access} 权限。')
    return tpl


def _execution(db, task, item, tpl, access):
    spec, policy = task.dispatch_spec, task.model_policy or {}
    default = spec.get('executor') or 'claude-code'
    executor, profile = default, {}
    if not spec.get('input_only_v1'):
        requested = item.get('executor') or (default if spec.get('explicit_executor') else None)
        if tpl:
            executor = requested or tpl.get('executor') or default
            row = db.get(S.Setting, ('executor', executor))
            profile = row.value if row else {}
            if not profile.get('enabled', True) or access not in profile.get('allowed_access', [access]):
                raise ValueError(f'执行器 {executor} 已停用或未开启 {access} 权限。')
        elif requested and requested != default and not spec.get('repo_pin') and requested in available_executors(db, task):
            row = db.get(S.Setting, ('executor', requested))
            candidate = row.value if row else {}
            model = candidate.get('model')
            if (candidate.get('enabled') and access in candidate.get('allowed_access', [])
                    and isinstance(model, str) and '/' in model and not model.lower().endswith('/auto')):
                executor, profile = requested, candidate
    tpl = tpl or {}
    explicit = spec.get('model') if spec.get('explicit_model') else None
    model = profile.get('model')
    if model and model.lower().endswith('/auto'):
        model = None
    effort = profile.get('effort')
    return {
        'executor': executor,
        'model': explicit or tpl.get('model') or model or policy.get('model', 'workbuddy/hy4std'),
        'effort': tpl.get('effort') or (effort if effort in ('low', 'medium', 'high') else policy.get('effort')),
        'timeout_s': tpl.get('timeout_s') or profile.get('timeout_s') or spec.get('timeout_s', 1800),
    }


def spawn(db, task, item, turn_id, slot, *, prior=None, grace=False, rework_note=None, relay=None):
    from pivot_ledger.dependencies import parents
    from pivot_ledger.template_runtime import review_fields
    spec, goal = task.dispatch_spec, redact_text(item['goal'])
    upstream, handoffs = parents(db, task, item, automatic=bool(relay))
    tpl = _job_template(db, task, item, prior, upstream)
    access = tpl['access_tier'] if tpl else task.access
    execution = _execution(db, task, item, tpl, access)
    input_only = spec.get('input_only_v1') is True
    if input_only and (tpl or task.access != 'readonly' or task.plugin != spec.get('plugin') or task.repo
                       or execution['executor'] != 'claude-code' or spec.get('attachments') or spec.get('references')):
        raise ValueError('invalid input-only task')
    parent_id = upstream[0].id if upstream else None
    for parent in upstream:
        goal += '\n本卡前序回执：' + str(parent.brief_result or '')[:480]
        goal += '\n只读产物：' + canonical_json([a['sha256'] for a in parent.artifact_refs])
    equipment = [] if input_only else resolve_task_equipment(
        db, access=access, executor=execution['executor'], task_id=task.id, selected=item.get('equipment', []),
        previous=prior.envelope.get('equipment', []) if prior and not item.get('template') else None, template=tpl)
    env = {
        'revision': spec.get('requirements', {}).get('revision', 1), 'schema': 'pivot.job/v2',
        'task_id': task.id, 'iteration': task.iteration, 'access': access, **execution,
        'plugin': {'name': task.plugin, 'sha256': spec.get('plugin_sha256', ''), 'bundle_uri': spec.get('plugin_bundle_uri', '')},
        'repo': spec.get('repo_pin') or ({'key': task.repo} if task.repo else None),
        'goal': goal, 'rework_note': rework_note, 'upstream': [], 'equipment': equipment,
        'attachments': spec.get('attachments', []), 'hop': max((j.envelope.get('hop', 0) + 1 for j in upstream), default=0),
        **review_fields(db, task, tpl, prior, upstream, relay),
    }
    role = item.get('role_label') or '执行'
    if tpl:
        env['template'] = {k: tpl.get(k) for k in ('slug', 'name', 'instructions', 'handoff')}
        env['template']['sha256'] = template_instructions_sha256(tpl['instructions'])
        if role == '执行':
            role = tpl['name']
    continuing = prior and (not tpl or prior.iteration == task.iteration)
    refs = [*(prior.envelope if continuing else spec).get('references', []), *handoffs]
    if refs:
        env['references'] = refs
    if input_only and any(ref.get('task_id') != task.id for ref in refs):
        raise ValueError('external reference not allowed')
    if input_only:
        env['input_only_v1'] = True
    if upstream:
        env['parent_job_ids'] = [j.id for j in upstream]
    if continuing:
        env.update(hop=prior.envelope.get('hop', 0), grace=grace)
        parent_id = prior.parent_job_id
        if prior.envelope.get('parent_job_ids'):
            env['parent_job_ids'] = prior.envelope['parent_job_ids']
    return _enqueue(db, task, env, turn_id, slot, item['step_id'], role, parent_id)


def _enqueue(db, task, env, turn_id, slot, step_id, role_label, parent_id):
    if task.access != 'readonly' and awaiting_verification(db, task.id):
        raise ValueError('请先核对原作业的执行结果')
    now, jid = utcnow(), 'job_' + uuid.uuid4().hex[:14]
    env = {**env, 'job_id': jid, 'fencing_token': 1}
    env.pop('envelope_hash', None)
    env['envelope_hash'] = 'sha256:' + sha256_text(canonical_json(env))
    executor, equipment, goal = env['executor'], env['equipment'], env['goal']
    requires = ['coordinator_v1', *task.dispatch_spec.get('requires', []), f'executor:{executor}', *_equipment_requires(db, equipment), *(('skill_context',) if any(r.get('kind') == 'skill' for r in equipment) else ()), *(('attachment_input',) if env.get('attachments') else ())]
    job = S.Job(id=jid, task_id=task.id, iteration=task.iteration, state='pending', envelope=env, requires=requires, parent_job_id=parent_id, step_id=step_id, slot_key=f'{turn_id}-{slot}', role_label=role_label, idempotency_key=f'{turn_id}:{slot}', available_at=now, created_at=now, updated_at=now)
    db.add(job)
    if task.access == 'external' or env['access'] == 'external':
        reuse_or_open_gate(db, session_id=task.session_id, task_id=task.id, kind='approval', now=now, params=approval_params(task.id, task.iteration, task.plugin, task.repo, goal, task.access, equipment_digest(equipment)), payload={'job_id': jid, 'goal': goal, 'title': task.goal, 'equipment': equipment}, expires_at=now + timedelta(minutes=15))
    event(db, task, 'job_dispatched', goal, job)
    return job
def available_executors(db, task):
    from pivot_ledger.placement import _labels_match, executor_available
    candidates = db.scalars(select(S.Worker).where(~S.Worker.paused, ~S.Worker.revoked, S.Worker.last_seen_at >= utcnow() - timedelta(seconds=90)))
    labels = [w.labels for w in candidates if not (w.labels.get('readonly_only') and task.access != 'readonly') and _labels_match(['coordinator_v1', *task.dispatch_spec.get('requires', [])], w.labels)]
    return {k.split(':', 1)[1] for row in labels for k, v in row.items() if k.startswith('executor:') and executor_available(v)}
def recover_unplaced(db):
    from pivot_ledger.equipment import library_entries
    query = select(S.Job).join(S.Task).where(S.Job.state == 'pending', S.Job.attempts == 0, S.Task.access == 'readonly', S.Task.state.in_(('queued', 'working')), S.Job.iteration == S.Task.iteration, S.Job.created_at < utcnow() - timedelta(seconds=45), S.Job.envelope['executor'].as_string() != S.Task.dispatch_spec['executor'].as_string()).limit(8).with_for_update(skip_locked=True)
    for old in db.scalars(query):
        task = db.get(S.Task, old.task_id)
        if old.envelope.get('template') or task.dispatch_spec.get('explicit_executor'):
            continue
        if task.dispatch_spec.get('input_only_v1') or old.state != 'pending' or old.attempts or old.iteration != task.iteration or task.state not in ('queued', 'working') or task.access != 'readonly' or old.envelope.get('access') != 'readonly':
            continue
        online = available_executors(db, task)
        if old.envelope.get('executor') in online:
            continue
        fallback_order = ('claude-code', 'codex', 'gemini', 'cursor', 'pi', 'opencode', 'goose')
        default_exec = task.dispatch_spec.get('executor')
        executor = default_exec if default_exec in online else next(
            (cid for cid in fallback_order if cid in online and (p := db.get(S.Setting, ('executor', cid))) and p.value.get('enabled') and task.access in p.value.get('allowed_access', [])),
            None,
        )
        if not executor:
            continue
        library = library_entries(db)
        selected = [*filter(old.envelope['goal'].__contains__, library), *(r['kind'] + ':' + r['slug'] for r in old.envelope.get('equipment', []))]
        equipment = resolve_task_equipment(db, access=task.access, executor=executor, task_id=task.id, selected=selected)
        env = {**old.envelope, 'executor': executor, 'equipment': equipment}
        (old.__setattr__('state', 'dead'), old.__setattr__('fencing_token', old.fencing_token + 1), old.__setattr__('updated_at', utcnow()), old.__setattr__('brief_result', '无匹配在线节点，已转交本卡默认执行器'), event(db, task, 'job_reassigned', old.brief_result, old), _enqueue(db, task, env, 'fallback_' + old.id, 0, old.step_id, old.role_label, old.parent_job_id), task.__setattr__('updated_at', utcnow()))
def resume(db, task, job, turn_id, correction):
    goal = job.envelope['goal']
    goal += '\n纠偏要求：' + correction[:200] if correction else ''
    return spawn(db, task, dict(goal=goal, step_id=job.step_id, executor=job.envelope.get('executor'), role_label=job.role_label or '继续'), turn_id, 0, prior=job, grace=not correction)
def rework(db, task, gate, note):
    prior = db.scalar(select(S.Job).where(S.Job.task_id == task.id, S.Job.iteration == task.iteration, S.Job.state == 'done').order_by(S.Job.updated_at.desc(), S.Job.id.desc()).limit(1))
    if prior and prior.envelope.get('review_target_job_id'):
        prior = db.get(S.Job, prior.envelope['review_target_job_id'])
    if prior and prior.envelope.get('template'):
        task.working_state = {k: v for k, v in task.working_state.items() if k != 'review_round'}
    task.iteration, task.latest_result = task.iteration + 1, None
    goal = task.dispatch_spec.get('goal') or task.goal
    goal += '\n本轮返工要求：' + note if note else ''
    item = dict(goal=goal, role_label='返工', step_id=prior.step_id if prior else 'rework', executor=prior.envelope.get('executor') if prior else None)
    spawn(db, task, item, 'rework_' + gate.id, 0, prior=prior, rework_note=note)
    task.state, task.phase = 'working', 'rework'
# Inlined from pivot_ledger/maintenance.py
import secrets
from datetime import datetime
from typing import Any, Callable
from sqlalchemy import text
from sqlalchemy.orm import Session
from pivot_ledger import schema as S
from pivot_ledger.guard import current_lease, lock_job, register_artifact, release_or_fail_job
from pivot_ledger.placement import supersede_job
from pivot_ledger.types import ArtifactRef, ExpireReport, LedgerError, Projection, TERMINAL_TASK_STATES
from pivot_ledger.views import project as project_view
class LedgerMaintenanceMixin:
    def put_artifact(self, worker_id: str, job_id: str, sha256_val: str, kind: str, title: str, size: int, *, lease_token: str | None=None, persist: Callable[[], None] | None=None) -> ArtifactRef:
        clean_title = redact_text(title or kind, field='artifact.title', max_chars=200)
        with self._tx() as db:
            task, job = lock_job(db, job_id)
            worker = db.get(S.Worker, worker_id)
            if not worker or worker.revoked or (not task) or (task.state in TERMINAL_TASK_STATES) or (not job) or (job.worker_id != worker_id) or (not current_lease(job, utcnow())) or (not lease_token) or (not secrets.compare_digest(sha256_text(lease_token), job.lease_token_hash)):
                raise LedgerError('forbidden', '执行租约无效，未登记产物', status=403)
            (persist() if persist else None, register_artifact(db, job, sha256_val, kind, clean_title, size))
            return ArtifactRef(sha256=sha256_val, kind=kind, title=clean_title, size=size, uri=f'/api/v1/user/artifacts/{sha256_val}')
    @staticmethod
    def _expire_leases_in_tx(db: Session, cur: datetime, changed: dict[str, str]) -> int:
        expired_rows = db.execute(select(S.Job, S.Task).join(S.Task, S.Job.task_id == S.Task.id).where(S.Job.state == 'leased', S.Job.lease_until < cur).with_for_update(skip_locked=True)).all()
        for job, task in expired_rows:
            if task is None:
                job.state, job.fencing_token, job.lease_token_hash, job.lease_until, job.updated_at = ('failed', job.fencing_token + 1, None, None, cur)
                continue
            (changed.__setitem__(task.id, task.session_id), (result := release_or_fail_job(db, task, job, cur, headline='执行租约超时', reason='lease_expired')), (st := result[0]), (bl := result[1]), (na := result[2]), (requeued := result[3]), db.execute(text('UPDATE tasks SET state = :st, blocker = :bl, next_action = :na, updated_at = :now WHERE id = :tid'), {'st': st, 'bl': bl, 'na': na, 'now': cur, 'tid': task.id}), db.execute(text("INSERT INTO events (id, task_id, job_id, kind, notify, summary, detail, actor, occurred_at, ingested_at) VALUES (:id, :tid, :jid, 'lease_expired', true, :sum, CAST(:det AS jsonb), 'ledger', :occ, :ing)"), {'id': f'evt_{uuid.uuid4().hex[:16]}', 'tid': task.id, 'jid': job.id, 'sum': f'租约超时且不再重试: {bl}', 'det': canonical_json({'job_id': job.id, 'attempts': job.attempts}), 'occ': cur, 'ing': cur}) if not requeued else None)
        return len(expired_rows)
    @staticmethod
    def _expire_gates_in_tx(db: Session, cur: datetime, changed: dict[str, str]) -> int:
        overdue = (S.Gate.state == 'open', S.Gate.expires_at <= cur)
        due_tasks = select(S.Gate.task_id).where(*overdue)
        locked = {t.id: t for t in db.scalars(select(S.Task).where(S.Task.id.in_(due_tasks)).order_by(S.Task.id).with_for_update(skip_locked=True))}
        gates = select(S.Gate).where(*overdue, S.Gate.task_id.is_(None) | S.Gate.task_id.in_(list(locked)))
        rows = db.scalars(gates.order_by(S.Gate.id).with_for_update(skip_locked=True).execution_options(populate_existing=True)).all()
        for g in rows:
            g.state, g.resolved_at = 'cancelled', cur
            changed.update({g.task_id: g.session_id} if g.task_id else {})
            if g.job_id and g.task_id:
                from pivot_ledger.wakes import finish_job
                (task := locked[g.task_id], db.flush(), job := db.get(S.Job, g.job_id, with_for_update=True))
                if job is not None and task is not None:
                    (job.__setattr__('state', 'dead'), job.__setattr__('fencing_token', job.fencing_token + 1), (result := finish_job(db, task, job, '门禁过期', [])), task.__setattr__('state', result[0]), task.__setattr__('blocker', result[1]), task.__setattr__('next_action', result[2]))
            elif g.task_id:
                (supersede_job(db, g.task_id, 'gate_expired'), db.execute(text('UPDATE tasks SET state = :st, blocker = :bl, next_action = NULL, updated_at = :now WHERE id = :tid'), {'st': 'failed' if g.kind == 'clarify' else 'cancelled', 'bl': '等待回答超时，请重发' if g.kind == 'clarify' else '审批超时已取消', 'now': cur, 'tid': g.task_id}))
        return len(rows)
    def expire(self, now: datetime | None=None) -> ExpireReport:
        cur, changed = (now or utcnow(), {})
        with self._tx() as db:
            from pivot_ledger.jobs import recover_unplaced
            (recover_unplaced(db), db.execute(text("DELETE FROM idempotency WHERE scope='worker_nonce' AND created_at < now() - interval '10 minutes'")))
            exp_leases, exp_gates = self._expire_leases_in_tx(db, cur, changed), self._expire_gates_in_tx(db, cur, changed)
            db.info.update({'skip_worker_wake': True} if exp_leases == 0 and exp_gates == 0 else {})
            channels = dict(db.execute(select(S.Session.session_id, S.Session.channel).where(S.Session.session_id.in_(set(changed.values())))).all()) if changed else {}
        return ExpireReport(expired_leases=exp_leases, expired_gates=exp_gates, changed_cards=[(tid, channels.get(sid, 'web')) for tid, sid in changed.items()])
    def project(self, session_id: str, budget: int=8000, current_text: str='', *, current_message_id: str | None=None, current_created_at: datetime | None=None) -> Projection:
        with self.readonly() as db:
            return project_view(db, session_id, budget=budget, current_text=current_text, current_message_id=current_message_id, current_created_at=current_created_at)
    def get_setting(self, namespace: str, key: str) -> dict[str, Any] | None:
        with self.readonly() as db:
            row = db.get(S.Setting, (namespace, key))
            return dict(row.value or {}) if row is not None else None
    def list_settings(self, namespace: str) -> dict[str, dict[str, Any]]:
        with self.readonly() as db:
            rows = db.query(S.Setting).filter(S.Setting.namespace == namespace).all()
            return {row.key: dict(row.value or {}) for row in rows}
    def upsert_setting(self, namespace: str, key: str, value: dict[str, Any]) -> None:
        with self._tx() as db:
            self.upsert_setting_in_tx(db, namespace, key, value)
    @staticmethod
    def upsert_setting_in_tx(db: Session, namespace: str, key: str, value: dict[str, Any]) -> None:
        row = db.get(S.Setting, (namespace, key))
        if row is None:
            db.add(S.Setting(namespace=namespace, key=key, value=dict(value), updated_at=utcnow()))
        else:
            row.value, row.updated_at = (dict(value), utcnow())
    def delete_setting(self, namespace: str, key: str) -> bool:
        with self._tx() as db:
            row = db.get(S.Setting, (namespace, key))
            if row is None:
                return False
            db.delete(row)
            return True

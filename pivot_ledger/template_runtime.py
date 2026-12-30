"""Job-local review policy and transactional follow-up dispatch."""
import re

from sqlalchemy import select

from pivot_ledger import schema as S
from pivot_ledger.coordination import event
from pivot_ledger.redact import redact_text
from pivot_ledger.types import canonical_json
from pivot_ledger.worker_templates import MAX_REVIEW_ROUNDS

_REVIEW_KEYS = ('review_round', 'review_target_job_id', 'review_target_template', 'auto_handoff', 'review_limit')
_VERDICT = re.compile(r'结论\s*[：:]\s*(需要返工|通过)')


def _limit(handoff):
    return min(MAX_REVIEW_ROUNDS, (handoff or {}).get('max_review_rounds', 2))


def _child(db, job, slug):
    return db.scalar(select(S.Job).where(
        S.Job.task_id == job.task_id, S.Job.iteration == job.iteration, S.Job.parent_job_id == job.id,
        S.Job.envelope['template']['slug'].as_string() == slug,
    ).limit(1))


def review_fields(db, task, tpl, prior, upstream, relay):
    if not tpl:
        return {'review_round': 0}
    if prior and prior.iteration == task.iteration:
        return {k: prior.envelope[k] for k in _REVIEW_KEYS if k in prior.envelope}
    if relay:
        return {'auto_handoff': True, **relay}
    slug = tpl['slug']
    for parent in upstream:
        if _child(db, parent, slug):
            raise ValueError('该作业已派发同一模板接力。')
        if parent.envelope.get('review_target_template') == slug:
            return _rework_fields(parent.envelope)
    # A fresh step name or omitted parent must not reset an exhausted cycle.
    if tpl.get('handoff'):
        revision = task.dispatch_spec.get('requirements', {}).get('revision', 1)
        rounds = db.scalars(select(S.Job.envelope).where(
            S.Job.task_id == task.id, S.Job.iteration == task.iteration,
            S.Job.envelope['template']['slug'].as_string() == slug,
            S.Job.envelope['revision'].as_integer() == revision,
            S.Job.envelope['review_round'].as_integer() > 0,
        ))
        if any(env['review_round'] >= min(_limit(tpl['handoff']), env.get('review_limit', MAX_REVIEW_ROUNDS))
               for env in rounds):
            raise ValueError('已达到自动复核返工轮次上限，请汇报遗留问题。')
    return {'review_round': 0}


def _rework_fields(env):
    count = env.get('review_round', 0)
    limit = min(MAX_REVIEW_ROUNDS, env.get('review_limit', MAX_REVIEW_ROUNDS))
    if count >= limit:
        raise ValueError('已达到自动复核返工轮次上限，请汇报遗留问题。')
    return {'review_round': count + 1, 'review_limit': limit}


def _review_text(db, job, text):
    verify = db.info.get('verify_blob')
    if verify:
        for ref in job.artifact_refs:
            if ref.get('kind') == 'report':
                data = verify(ref['sha256'])
                if isinstance(data, bytes) and data:
                    return data.decode('utf-8-sig', errors='replace')
    return text or job.brief_result


def blocking_findings(text):
    plain = text.replace('**', '')
    verdicts = _VERDICT.findall(plain)
    if verdicts and verdicts[-1] == '通过':
        return ''
    section = plain.partition('阻塞问题')[2]
    section = re.split('潜在风险|优化建议|结论', section, maxsplit=1)[0].strip(' \n\t:#：-*。')
    if not verdicts and (not section or section in {'无', '暂无', '没有'}):
        return ''
    return redact_text((section or plain)[:400], allow_code=True)


def _next_step(db, task, job, text):
    env = job.envelope
    tpl = env['template']
    count = env.get('review_round', 0)
    target = env.get('review_target_job_id')
    if target:
        original = db.get(S.Job, target)
        if not original or original.task_id != task.id or original.iteration != task.iteration:
            raise ValueError('复核目标已失效')
        handoff = original.envelope['template']['handoff']
        findings = blocking_findings(_review_text(db, job, text))
        if not findings:
            return None
        job.brief_result = '结论：需要返工。' + findings
        if not handoff.get('auto_rework_on_findings', True):
            return None
        fields = _rework_fields({**env, 'review_limit': min(_limit(handoff), env.get('review_limit', MAX_REVIEW_ROUNDS))})
        goal = original.envelope['goal'].split('\n本卡前序回执：', 1)[0]
        item = dict(template=env['review_target_template'], step_id=f'rework-{count + 1}-{job.id}',
                    goal=f"{goal[:1400]}\n根据复核意见返工，重新验证改动。")
        return item, fields, findings
    handoff = tpl.get('handoff') or {}
    limit = min(_limit(handoff), env.get('review_limit', MAX_REVIEW_ROUNDS))
    if not handoff.get('review_template') or count >= limit:
        return None
    item = dict(template=handoff['review_template'], step_id=f'review-{job.id}',
                goal=f"按原目标复核前序作业及其只读产物。原目标：{task.dispatch_spec['goal'][:1000]}")
    fields = dict(review_round=count, review_limit=limit, review_target_job_id=job.id, review_target_template=tpl['slug'])
    return item, fields, None


def advance_template(db, task, job, text=None):
    """Run under the task lock. A skipped handoff must still commit the parent's receipt."""
    from pivot_ledger.jobs import spawn
    if job.state != 'done' or not job.envelope.get('template'):
        return None
    db.flush()
    try:
        step = _next_step(db, task, job, text)
        if not step:
            return None
        item, fields, note = step
        existing = _child(db, job, item['template'])
        if existing:
            return existing if existing.state in ('pending', 'leased') else None
        child = spawn(db, task, {**item, 'parent_job_id': job.id}, 'relay_' + job.id, 0,
                      relay=fields, rework_note=note)
    except ValueError as exc:
        reason = f'已跳过自动接力，{exc}'
        event(db, task, 'coordination', reason, job, action='skip')
        job.brief_result = (reason + '。' + job.brief_result)[:480]
        return None
    memo = dict(task.working_state or {})
    memo['review_round'] = max(memo.get('review_round', 0), fields['review_round'])
    if len(canonical_json(memo).encode()) <= 3000:
        task.working_state = memo
    db.flush()
    return child

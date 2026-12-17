"""Super Agent handoffs. New cards can point only to existing same-session cards."""
import re

from pivot_ledger import schema as S
from pivot_ledger.delivery import artifact_gap, reports, successful
from pivot_ledger.types import LedgerError, utcnow


def resolve_source(ref, created):
    if not ref or not ref.startswith('@'):
        return ref
    if ref not in {f'@{i}' for i in range(1, len(created) + 1)}:
        raise LedgerError('bad_reference', '依赖只能指向本批已创建的前序任务')
    return created[int(ref[1:]) - 1]


def source_card(db, task, source):
    card = db.get(S.Task, source)
    if not card or card.session_id != task.session_id or card.id == task.id:
        raise LedgerError('bad_reference', '来源任务不存在或不可引用')
    return card


def _published(db, source):
    if source.state != 'done':
        return [], 'source_not_delivered'
    jobs = successful(db, source)
    if not jobs:
        return [], 'no_current_success'
    refs = []
    for job in jobs.values():
        for ref in job.artifact_refs:
            if ref['kind'] != 'report':
                continue
            if gap := artifact_gap(db, job, ref):
                return [], gap
            refs.append(dict(task_id=source.id, job_id=job.id, sha256=ref['sha256'],
                             title=ref.get('title', '')[:100], size=ref.get('size')))
    return refs, None if refs else 'no_report_ref'


def published(db, source):
    return _published(db, source)[0]


def initialise_sources(db, task, spec):
    refs = []
    for sid in spec.after_tasks or ([spec.after_task] if spec.after_task else []):
        source_card(db, task, sid)
    for source, digest in spec.references:
        upstream = source_card(db, task, source)
        ref = next((r for r in published(db, upstream) if r['sha256'] == digest), None)
        if not ref:
            raise LedgerError('bad_reference', '引用产物尚未交付或不可读取')
        refs.append(ref)
    return refs


def supplement(db, task, note):
    """A user may explicitly authorize a completed source at the existing gate."""
    ids = list(dict.fromkeys(re.findall(r'\btsk_[a-zA-Z0-9]+\b', note or '')))
    if not ids or not re.fullmatch(r'(?:请)?(?:补充来源|授权来源|添加来源|使用来源)[：: ]+tsk_[a-zA-Z0-9]+(?:[ ，、,]+tsk_[a-zA-Z0-9]+)*[。]?', note.strip()):
        return
    for sid in ids:
        card = source_card(db, task, sid)
        if card.state != 'done' or not published(db, card):
            raise LedgerError('bad_reference', '补充来源尚未完成或原件不齐')
    spec = task.dispatch_spec
    prior = spec.get('after_tasks') or ([task.after_task_id] if task.after_task_id else [])
    req = dict(spec.get('requirements', {}))
    if req and not set(ids).issubset(prior):
        req.update(revision=req['revision']+1, reuse=[])
    task.dispatch_spec = {**spec, 'requirements':req, 'after_tasks': list(dict.fromkeys([*prior,*ids])),
                          'bound_source':None, 'references':spec.get('explicit_refs', [])}


def ready(db, task):
    from pivot_ledger.coordination import event
    from pivot_ledger.guard import reuse_or_open_gate
    spec = task.dispatch_spec
    sources = spec.get('after_tasks') or ([task.after_task_id] if task.after_task_id else [])
    if not spec or not sources or spec.get('bound_source'):
        return True
    refs = list(spec.get('references', []))
    for sid in sources:
        source = source_card(db, task, sid)
        if source.state not in ('failed','cancelled','done'):
            task.phase = 'dependency'
            task.next_action = f'等待前序任务 {sid} 完成'
            task.updated_at = utcnow()
            return False
        group, gap = _published(db, source)
        if gap:
            task.state, task.phase = 'waiting', 'dependency'
            hint = '请核查报告原件是否可读取后重试。'
            if gap == 'source_not_delivered':
                hint = '请先核查前序任务的交付状态。'
            elif gap in ('no_current_success', 'no_report_ref', 'report_unregistered'):
                hint = '请让前序任务补交可核验的报告后重试。'
            task.blocker = task.next_action = f'前序任务 {sid} 未提供完整可读产物，{hint}'
            reuse_or_open_gate(db, session_id=task.session_id, task_id=task.id, kind='clarify',
                               payload={'question': task.blocker, 'dependency_reason': gap}, now=utcnow())
            return False
        refs.extend(r for r in group if r not in refs)
    task.dispatch_spec = {**spec, 'references':refs, 'bound_source':sources[0]}
    task.phase, task.blocker, task.next_action = 'planning', None, None
    event(db, task, 'source_bound', '已核验全部前序任务产物', source=sources[0],
          sources=sources, digests=[r['sha256'] for r in refs])
    return True


_UNREADABLE = '前序产物不可读，请核查来源后再继续。'


def _source_gap(position, parent):
    # Only a verified step on this card can supply a label, never a ref or file title.
    step = parent.step_id or ''
    label = f'（步骤 {step}）' if re.fullmatch(r'[\w-]{1,24}', step) else ''
    return f'本卡第{position}份来源{label}未通过核验，请检查这一步的产物和引用。'


class _MissingOriginal(ValueError):
    def __init__(self, position, parent):
        super().__init__('本卡接力原件缺失')
        self.blocker = _source_gap(position, parent)


def input_blocker(db, job) -> str | None:
    refs = job.envelope.get('references', [])
    verify = db.info.get('verify_blob')
    declared = job.envelope.get('parent_job_ids')
    # parents() verifies every local blob against its registration. Checking
    # these out of context first would discard which input failed.
    if refs and not verify:
        return _UNREADABLE
    if not all(verify(ref['sha256']) for ref in refs if not declared or ref['task_id'] != job.task_id):
        return _UNREADABLE
    card = db.get(S.Task, job.task_id)
    local = [r for r in refs if r['task_id'] == card.id]
    if declared:
        # Validate the declared join, not just whichever references survived.
        try:
            rows, expected = parents(db, card, job.envelope)
        except _MissingOriginal as exc:
            return exc.blocker
        except ValueError:
            return _UNREADABLE
        if local != expected:
            # Do not blame a source for extra, reordered or substituted refs.
            missing = {r['job_id'] for r in expected if r not in local}
            if len(rows) > 1 and len(missing) == 1 and local == [r for r in expected if r in local]:
                for position, parent in enumerate(rows, 1):
                    if parent.id in missing:
                        return _source_gap(position, parent)
            return _UNREADABLE
    elif local:
        valid = successful(db, card)
        for ref in local:
            parent = valid.get(ref['job_id'])
            if not parent or not any(a['sha256']==ref['sha256'] for a in reports(db, parent)):
                return _UNREADABLE
    for sid in {r['task_id'] for r in refs} - {job.task_id}:
        available = published(db, source_card(db, card, sid))
        if any(r not in available for r in refs if r['task_id'] == sid):
            return _UNREADABLE
    return None


def parents(db, task, item):
    """A join is atomic, including all registered items of each named parent."""
    ids = list(dict.fromkeys(k for k in (item.get('parent_job_id'), *item.get('parent_job_ids', [])) if k))
    if not ids:
        return [], []
    valid = successful(db, task)
    rows, refs = [], []
    for position, key in enumerate(ids, 1):
        parent = valid.get(key)
        if not parent or parent.envelope.get('hop',0) >= 3:
            raise ValueError('无效接力来源')
        verified = reports(db, parent)
        if len(verified) != len(parent.artifact_refs) or (len(ids)>1 and not verified):
            if len(ids) == 1:
                raise ValueError('本卡接力原件缺失')
            raise _MissingOriginal(position, parent)
        rows.append(parent)
        refs.extend(dict(task_id=task.id, job_id=parent.id, sha256=r['sha256']) for r in verified)
    return rows, refs

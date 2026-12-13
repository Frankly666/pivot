"""Super Agent handoffs. New cards can point only to existing same-session cards."""
from pivot_ledger import schema as S
from pivot_ledger.delivery import reports, successful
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


def published(db, source):
    if source.state != 'done':
        return []
    return [dict(task_id=source.id, job_id=job.id, sha256=a['sha256'],
                 title=a.get('title', '')[:100], size=a.get('size'))
            for job in successful(db, source).values() for a in reports(db, job)]


def initialise_sources(db, task, spec):
    refs = []
    if spec.after_task:
        source_card(db, task, spec.after_task)
    for source, digest in spec.references:
        upstream = source_card(db, task, source)
        ref = next((r for r in published(db, upstream) if r['sha256'] == digest), None)
        if not ref:
            raise LedgerError('bad_reference', '引用产物尚未交付或不可读取')
        refs.append(ref)
    return refs


def ready(db, task):
    """Lock held by caller. Snapshot evidence exactly once, before any child work."""
    if not task.dispatch_spec or not task.after_task_id or task.dispatch_spec.get('bound_source'):
        return True
    from pivot_ledger.coordination import event
    from pivot_ledger.guard import reuse_or_open_gate
    source = source_card(db, task, task.after_task_id)
    refs = published(db, source)
    if refs:
        existing = task.dispatch_spec.get('references', [])
        task.dispatch_spec = {**task.dispatch_spec, 'references': [*existing, *refs[:4]],
                              'bound_source': source.id}
        task.phase, task.blocker, task.next_action = 'planning', None, None
        event(db, task, 'source_bound', '已核验前序任务产物', source=source.id,
              digests=[r['sha256'] for r in refs[:4]])
        return True
    if source.state in ('failed', 'cancelled', 'done'):
        task.state, task.phase = 'waiting', 'dependency'
        task.blocker = task.next_action = f'前序任务 {source.id} 未提供可读产物，请核查来源后重试。'
        reuse_or_open_gate(db, session_id=task.session_id, task_id=task.id, kind='clarify',
                           payload={'question': task.blocker}, now=utcnow())
    return False


def check_inputs(db, job):
    refs = job.envelope.get('references', [])
    verify = db.info.get('verify_blob')
    return all(verify and verify(ref['sha256']) for ref in refs)

from sqlalchemy import select
from pivot_ledger import schema as S
from pivot_ledger.types import utcnow

MAX_WAKES = 8


def wake(task, reason, *, human=False):
    if human:
        task.wake_round = 0
    task.wake_version += 1
    task.progress_summary = str(reason)[:240]
    task.updated_at = utcnow()


def check_budget(db, task):
    from pivot_ledger.guard import reuse_or_open_gate
    from pivot_ledger.placement import supersede_job
    if task.wake_round < MAX_WAKES:
        task.wake_round += 1
        return True
    supersede_job(db, task.id, 'wake_limit')
    task.handled_version = task.wake_version
    task.state, task.phase = 'waiting', 'suspended'
    task.blocker = '已达到自动协调轮次上限，请确认下一步。'
    reuse_or_open_gate(db, session_id=task.session_id, task_id=task.id, kind='clarify',
                       payload={'question': task.blocker}, now=utcnow())
    return False


def finish_job(db, task, job, summary, artifacts, *, report_text=None):
    job.brief_result, job.artifact_refs = str(summary or job.state)[:480], artifacts
    job.lease_until = None
    if not task.dispatch_spec:
        # Direct SDK jobs predate card coordination and have no coordinator prompt.
        if job.state != 'done':
            return 'failed',job.brief_result,None
        if task.access == 'readonly':
            return 'done',None,None
        from pivot_ledger.guard import reuse_or_open_gate
        reuse_or_open_gate(db,session_id=task.session_id,task_id=task.id,kind='review',
            payload={'headline':job.brief_result},now=utcnow())
        return 'waiting',None,'等待验收'
    from pivot_ledger.template_runtime import advance_template
    if child := advance_template(db, task, job, report_text):
        # Invalidate stale decisions without scheduling a second dispatcher for this step.
        handled = task.handled_version == task.wake_version
        wake(task, f'已接力至「{child.role_label}」')
        if handled:
            task.handled_version = task.wake_version
        if sync_gates(db, task):
            return 'waiting', task.blocker, task.next_action
        task.phase = 'working'
        return 'working', None, task.progress_summary
    wake(task, job.brief_result)
    pending = db.scalar(select(S.Gate.id).where(S.Gate.task_id == task.id, S.Gate.state == 'open'))
    return ('waiting', task.blocker, task.next_action) if pending else ('working', None, '等待协调')


def sync_gates(db, task):
    db.flush()
    gates = list(db.scalars(select(S.Gate).where(S.Gate.task_id == task.id,
        S.Gate.state == 'open').order_by(S.Gate.created_at, S.Gate.id)))
    if gates:
        first = gates[0]
        task.state = 'waiting'
        task.phase = 'probe' if first.payload.get('probe') else first.kind
        task.blocker = first.payload.get('question') or first.payload.get('headline') or (
            '等待批准' if first.kind == 'approval' else '待你处理')
        task.next_action = task.blocker
    return gates

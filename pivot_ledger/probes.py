"""Probe transitions share the task fence with claims, cancellation and receipts."""
from sqlalchemy import select
from pivot_ledger import schema as S
from pivot_ledger.coordination import event
from pivot_ledger.guard import current_lease, reuse_or_open_gate
from pivot_ledger.jobs import resume
from pivot_ledger.types import utcnow


def apply(ledger, jid, token, verdict, reason):
    with ledger._tx() as db:
        task = db.scalar(select(S.Task).join(S.Job).where(S.Job.id==jid).with_for_update(of=S.Task))
        job = db.get(S.Job,jid,with_for_update=True)
        if not job or token != job.fencing_token or not current_lease(job, utcnow()):
            return True
        if verdict=='on_track':
            event(db,task,'probe_review',reason,job,verdict=verdict)
            return False
        job.fencing_token += 1
        job.lease_until,job.updated_at,job.brief_result = None,utcnow(),reason
        task.updated_at,task.progress_summary = utcnow(),reason
        if verdict=='soft_drift' and task.access=='readonly' and not task.working_state.get('corrected'):
            task.working_state = {**task.working_state,'corrected':True}
            job.state = 'dead'
            event(db,task,'probe_corrected',reason,job)
            resume(db,task,job,'fix_'+jid,reason)
        else:
            job.state = 'blocked'
            task.state,task.phase,task.blocker = 'waiting','probe',reason
            gate = reuse_or_open_gate(db,session_id=task.session_id,task_id=task.id,kind='clarify',
                payload={'question':reason,'job_id':jid,'probe':True},now=utcnow())
            from pivot_ledger.wakes import sync_gates
            sync_gates(db,task)
            event(db,task,'probe_blocked',reason,job,gate_id=gate.id)
        return True

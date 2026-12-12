from sqlalchemy import select
from sqlalchemy.orm import Session
from pivot_ledger import schema as S
from pivot_ledger.types import ActiveJobView

_ACTIVE_JOB_STATES = ("pending", "leased")
_TERMINAL_EVENT_KINDS = ("completed", "terminal_failure", "transient_error", "lease_expired")


def active_job_view(db: Session, task_id: str) -> ActiveJobView | None:
    """Pure read projection; no columns are added to jobs.

    Selection: the active job (pending/leased) wins; otherwise the most recently
    created job is the "current" view. Times are derived only when the existing
    data proves them — the job_leased event for start, a terminal event (or
    job.updated_at, when a start is known) for a terminal job's end. Otherwise null.
    """
    jobs = list(db.scalars(select(S.Job).where(S.Job.task_id == task_id).order_by(S.Job.created_at, S.Job.id)).all())
    if not jobs:
        return None
    job = next((j for j in reversed(jobs) if j.state in _ACTIVE_JOB_STATES), jobs[-1])
    evs = list(db.scalars(select(S.Event).where(S.Event.job_id == job.id).order_by(S.Event.occurred_at, S.Event.id)).all())
    terminal = job.state in ("done", "failed", "dead")

    # A leased/terminal job without its lease event has no provable start time.
    started = next((e.occurred_at for e in evs if e.kind == "job_leased"), None)

    completed = None
    if terminal:
        terminal_evs = [e.occurred_at for e in evs if e.kind in _TERMINAL_EVENT_KINDS]
        if terminal_evs:
            completed = max(terminal_evs)
        elif started is not None and job.updated_at >= started:
            completed = job.updated_at
        # No event and no derived safe pair -> leave completed_at null.

    worker = db.get(S.Worker, job.worker_id) if job.worker_id else None
    env = dict(job.envelope or {})
    executor = env.get("executor")
    return ActiveJobView(
        job_id=job.id, job_state=job.state,  # type: ignore[arg-type]
        worker_id=job.worker_id, worker_name=worker.name if worker else None,
        executor=str(executor) if executor is not None else None,
        started_at=started, completed_at=completed,
        attempts=job.attempts, fencing_token=job.fencing_token,
    )

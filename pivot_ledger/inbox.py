"""Internal wake rows share turn fencing. They are never projected as user input."""
import uuid
from sqlalchemy import exists, select
from pivot_ledger import schema as S
from pivot_ledger.types import utcnow, TERMINAL_TASK_STATES
from pivot_ledger.wakes import check_budget
from pivot_ledger.views import gate_to_view, task_to_view


def schedule_wakes(ledger):
    results = []
    with ledger._tx() as db:
        db.info["skip_worker_wake"] = True  # wake rows are for the runner, never a Worker
        if not ledger.accepts_new_work:
            return []
        paused = db.get(S.Setting, ('runtime', 'paused'))
        if paused and paused.value.get('paused'):
            return []
        busy = exists().where(S.Message.task_id == S.Task.id, S.Message.status.in_(('pending','processing')))
        gates = exists().where(S.Gate.task_id == S.Task.id, S.Gate.state == 'open')
        from sqlalchemy.orm import aliased
        from pivot_ledger.dependencies import ready
        source = aliased(S.Task)
        waiting = exists().where(source.id == S.Task.after_task_id,
                                 source.state.not_in(TERMINAL_TASK_STATES))
        query = select(S.Task).where(~waiting, S.Task.wake_version > S.Task.handled_version, ~busy, ~gates,
            S.Task.state.not_in(TERMINAL_TASK_STATES)).order_by(S.Task.updated_at).limit(8).with_for_update(skip_locked=True)
        tasks = db.scalars(query).all()
        session_ids = {task.session_id for task in tasks}
        sessions_by_id = (
            {s.session_id: s for s in db.scalars(select(S.Session).where(S.Session.session_id.in_(session_ids)))}
            if session_ids else {}
        )
        for task in tasks:
            session = sessions_by_id.get(task.session_id)
            channel = session.channel if session else 'web'
            if not ready(db, task):
                gate = db.scalar(select(S.Gate).where(S.Gate.task_id == task.id, S.Gate.state == 'open'))
                if gate:
                    results.append((task.session_id, channel, None, task_to_view(task).model_dump(mode='json'),
                                    gate_to_view(gate).model_dump(mode='json')))
                continue
            if not check_budget(db, task):
                gate = db.scalar(select(S.Gate).where(S.Gate.task_id==task.id, S.Gate.state=='open'))
                results.append((task.session_id, channel, None, task_to_view(task).model_dump(mode='json'),
                                gate_to_view(gate).model_dump(mode='json')))
                continue
            uid = uuid.uuid4().hex[:20]
            turn = 'trn_'+uid
            db.add(S.Message(id='msg_'+uid, session_id=task.session_id, task_id=task.id, channel=channel,
                client_message_id='wake_'+uid, role='wake', text='', blocks=[], status='pending',
                turn_id=turn, created_at=utcnow()))
            results.append((task.session_id, channel, turn, None, None))
    return results


def take_batch(db, row, view):
    # Followers remain pending under the leader's scope fence until the atomic commit.
    # Retry can reassemble the batch after a crash, stop never consumes followers.
    from pivot_ledger.presentation import eligible, request_mode
    task = db.get(S.Task, row.task_id) if row.task_id else None
    task_eligible = eligible(task)
    if (row.session_id.startswith('daily:') or row.role != 'user'
            or (request_mode(row) and task_eligible)
            or any(b.get('kind') in {'attachments', 'repo_pin'} for b in row.blocks)):
        return view, []
    rest = db.scalars(select(S.Message).where(S.Message.session_id==row.session_id,
        S.Message.task_id==row.task_id, S.Message.status=='pending', S.Message.id!=row.id)
        .order_by(S.Message.created_at, S.Message.id).limit(7))
    ids, lines = [], [row.text]
    for other in rest:
        if (other.channel != row.channel or other.blocks != row.blocks or other.role != 'user'
                or (request_mode(other) and task_eligible)):
            break
        if sum(map(len, lines)) + len(other.text) + len(lines) > 4000:
            break
        ids.append(other.id)
        lines.append(other.text)
    return view.model_copy(update={'text':'\n'.join(lines)}), ids

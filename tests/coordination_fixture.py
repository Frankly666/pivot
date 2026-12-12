"""Use actual claim/commit paths, supplying only a deterministic coordinator decision."""
import json
import time
from sqlalchemy import select
from pivot_ai import StreamEvent
from pivot_ledger import schema as S
from pivot_ledger.inbox import schedule_wakes
from pivot_ledger.turn_commit import TurnCommit


def with_coordinator(router):
    async def stream(system,messages,tools):
        if system.startswith('你是单卡协调代理'):
            data = json.loads(messages[0]['content'])
            result = decision(data['goal'],data['jobs'])
            yield StreamEvent(kind='text_delta',text=json.dumps(result))
            yield StreamEvent(kind='message_end')
        else:
            async for event in router(system,messages,tools):
                yield event
    return stream


def decision(goal,jobs):
    if not jobs:
        return dict(action='run',reply='安排核查',jobs=[dict(step_id='check',role_label='核查',goal=goal)])
    if all(j['state']=='done' for j in jobs):
        return dict(action='done',reply=jobs[0]['result'] or '已收到核查结果')
    return dict(action='wait',reply='等待核查')


def advance(ledger):
    scheduled = schedule_wakes(ledger)
    for _,_,turn,_,_ in scheduled:
        c = ledger.claim_turn(turn,'fixture')
        assert c
        with ledger.readonly() as db:
            task = db.get(S.Task,c.message.task_id)
            jobs = list(db.scalars(select(S.Job).where(S.Job.task_id==task.id)))
            plan = decision(task.dispatch_spec['goal'], [dict(state=j.state,result=j.brief_result) for j in jobs])
        ledger.commit_turn(TurnCommit(turn,'fixture',c.attempt,plan['reply'],version=c.version,card=plan))
    return len(scheduled)


def wait_jobs(client, count=1, *, state=None):
    ledger = client.app.state.ledger
    for _ in range(250):
        with ledger.readonly() as db:
            jobs = list(db.scalars(select(S.Job)))
            if len(jobs)==count and all(not state or db.get(S.Task,j.task_id).state==state for j in jobs):
                return
        time.sleep(.02)
    raise AssertionError(('unexpected job count or task state',len(jobs),state))

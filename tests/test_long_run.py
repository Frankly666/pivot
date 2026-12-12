"""Long-running governance and fault injection on disposable PostgreSQL."""
from sqlalchemy import select
from pivot_ledger import Ledger, TaskSpec, schema as S
from pivot_ledger.memory import pick, save
from pivot_ledger.turn_commit import TurnCommit
from pivot_ledger.inbox import schedule_wakes
from pivot_app.probe import apply
from tests.test_review34 import new


def test_thousand(database):
    ledger = Ledger(database)
    summarized = 0
    for i in range(1000):
        row = ledger.accept_message('s',str(i),'q'+str(i),channel='web')
        claim = ledger.claim_turn(row.turn_id,'owner')
        ledger.commit_turn(TurnCommit(row.turn_id,'owner',claim.attempt,'reply-'+str(i)))
        batch = pick(ledger)
        if batch:
            data,cursor,items = batch
            assert len(items)<=20 and items[-1][0]=='assistant'
            assert not save(ledger,data,cursor,'  ')
            assert save(ledger,data,cursor,'摘要'+str(i))
            assert not save(ledger,data,cursor,'过期结果')
            summarized += 1
        if i%10==9 or batch:
            text = ledger.project('s').text
            assert len(text)<8000 and 'reply-'+str(i) in text
        if i==499:
            ledger.dispose()
            ledger = Ledger(database)
    assert summarized>100
    ledger.dispose()


def test_disallow_stale_equipment(database):
    ledger,task,worker,(job,) = new(database)
    assert not apply(ledger,job.job_id,job.envelope['fencing_token'],'on_track','编译中')
    with ledger._tx() as db:
        cap = db.get(S.Setting, ('capability','skill:brief-check'))
        cap.value = {**cap.value,'enabled':False}
    assert apply(ledger,job.job_id,job.envelope['fencing_token'],'soft_drift','修正')
    next_job = ledger.claim_job(worker,1)
    assert next_job.job_id and not next_job.envelope['equipment']
    assert apply(ledger,next_job.job_id,next_job.envelope['fencing_token'],'soft_drift','再次偏离')
    assert not schedule_wakes(ledger)
    with ledger.readonly() as db:
        gate = db.scalar(select(S.Gate).where(S.Gate.state=='open'))
    ledger.resolve_gate('answer',gate.id,'user','answer','提交结果')
    ledger.dispose()
    ledger = Ledger(database)
    turn = schedule_wakes(ledger)[0][2]
    claimed = ledger.claim_turn(turn,'owner')
    pub = ledger.commit_turn(TurnCommit(turn,'owner',claimed.attempt,'完成',version=claimed.version,
        card={'action':'done','commitments':[]}))
    assert pub.tasks[0]['state']=='waiting' and '提交复核报告' in pub.tasks[0]['blocker']
    ledger.resolve_gate('retire',pub.gates[0]['id'],'user','answer','取消未完成承诺')
    assert schedule_wakes(ledger)
    with ledger.readonly() as db:
        assert db.get(S.Task,task.id).working_state['commitments']==[]
    ledger.dispose()


def test_quota(database):
    ledger=Ledger(database)
    workers=[ledger.enroll(ledger.create_join_code(),str(i),{'executor:claude-code':True},8).worker_id for i in range(2)]
    for i in range(9):
        ledger.create_task(str(i),TaskSpec('t','work','research'))
    assert all(ledger.claim_job(workers[i%2],1).job_id for i in range(8))
    assert not ledger.claim_job(workers[0],1).job_id
    ledger.dispose()


def test_parallel_partial_failure_and_relay(database):
    """The coordinator sees both receipts, can relay the good one and close explicitly."""
    from tests.test_kernel_hardening import _ev
    from pivot_ledger import WorkerEventKind as Kind
    from pivot_app.coordinator import Decision

    ledger = Ledger(database)
    workers = [ledger.enroll(ledger.create_join_code(), f'node-{i}',
        {'coordinator_v1':True,'executor:claude-code':True},1).worker_id for i in range(2)]
    task = ledger.create_task('parallel',TaskSpec('并行','资料核对','research',
        coordinated=True,model='workbuddy/hy4std'))

    def step(**decision):
        (entry,) = schedule_wakes(ledger)
        turn = entry[2]
        claim = ledger.claim_turn(turn,'test')
        assert claim.message.task_id == task.id
        plan = Decision(**decision)
        return ledger.commit_turn(TurnCommit(turn,'test',claim.attempt,plan.reply,
            card=plan.model_dump(),version=claim.version))

    step(action='run',reply='并行核对',jobs=[{'goal':'核查'+n,'step_id':n} for n in ('A','B')])
    one,two = (ledger.claim_job(w,1) for w in workers)
    assert one.job_id and two.job_id and one.job_id != two.job_id
    def receipt(worker, job, kind, summary):
        event = _ev(job,kind,'ev_'+job.job_id,summary=summary,headline=summary)
        assert ledger.ingest_event(worker,event).status == 'accepted'
    receipt(workers[0],one,Kind.COMPLETED,'第一份资料有七项记录')
    receipt(workers[1],two,Kind.TERMINAL_FAILURE,'第二份资料缺失')
    ledger.dispose()
    ledger = Ledger(database)
    with ledger.readonly() as db:
        assert db.get(S.Job,one.job_id).state == 'done'
        assert db.get(S.Job,two.job_id).state == 'failed'
        assert db.get(S.Task,task.id).state == 'working'
    step(action='run',reply='复查已完成部分',jobs=[dict(goal='复查',step_id='relay',parent_job_id=one.job_id)])
    relay = ledger.claim_job(workers[1],1)
    assert '第一份资料有七项记录' in relay.envelope['goal'] and relay.envelope['hop']==1
    receipt(workers[1],relay,Kind.COMPLETED,'七项记录复查无误')
    result = step(action='fail',reply='部分完成，第二份资料缺失')
    assert result.tasks[0]['state']=='failed'
    assert not schedule_wakes(ledger)
    with ledger.readonly() as db:
        assert db.get(S.Job,relay.job_id).parent_job_id == one.job_id
        assert db.get(S.Job,one.job_id).brief_result == '第一份资料有七项记录'
    ledger.dispose()

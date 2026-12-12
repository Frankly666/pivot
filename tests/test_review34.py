"""Independent acceptance fixtures. Temporary PostgreSQL only. No model, HTTP or live job."""
from sqlalchemy import select
from pivot_ledger import Ledger,TaskSpec,schema as S
from pivot_ledger.types import utcnow
from pivot_ledger.turn_commit import TurnCommit
from pivot_ledger.memory import pick,save
from pivot_ledger.inbox import schedule_wakes
from pivot_app.coordinator import Decision
from pivot_app.probe import apply
from pivot_app.api.handback import record
from types import SimpleNamespace
from hashlib import sha256

def new(database,n=1):
    l=Ledger(database)
    w=l.enroll(l.create_join_code(),'review',{'coordinator_v1':True,'executor:claude-code':True,'skill_context':True},2).worker_id
    with l._tx() as db:
        db.add(S.Setting(namespace='capability',key='skill:brief-check',updated_at=utcnow(),value=dict(kind='skill',slug='brief-check',name='核对摘要',sha256=sha256(b'check').hexdigest(),access_tier='readonly',enabled=True,auto_attach=False,executors=['claude-code'])))
    t=l.create_task('case',TaskSpec('check','核对摘要并交报告','research',coordinated=True,model='workbuddy/hy4std'))
    tr=schedule_wakes(l)[0][2]
    c=l.claim_turn(tr,'test')
    plan=Decision(action='run',reply='核对摘要',commitments=[dict(id='c1',text='提交复核报告',done=False)],jobs=[dict(goal='核对摘要',step_id=f'check{i}',equipment=['skill:brief-check']) for i in range(n)])
    l.commit_turn(TurnCommit(tr,'test',c.attempt,plan.reply,card=plan.model_dump(),version=c.version))
    jobs=[l.claim_job(w,1) for _ in range(n)]
    assert all(j.job_id and j.envelope['equipment'] for j in jobs)
    return l,t,w,jobs

def test_resume_skill(database):
    l,t,w,(j,)=new(database)
    assert apply(l,j.job_id,j.envelope['fencing_token'],'need_human','检查')
    with l.readonly() as db: gate=db.scalar(select(S.Gate))
    l.resolve_gate('resume',gate.id,'user','answer','继续执行')
    nextjob=l.claim_job(w,1)
    def skills(job):return [r['slug'] for r in job.envelope['equipment']]
    print('before',skills(j),'after',skills(nextjob),'grace',nextjob.envelope.get('grace'))
    assert skills(j)==skills(nextjob)

def test_unfinished_commitment(database):
    l,t,w,(j,)=new(database)
    assert apply(l,j.job_id,j.envelope['fencing_token'],'need_human','检查')
    with l.readonly() as db: gate=db.scalar(select(S.Gate))
    l.resolve_gate('answer',gate.id,'user','answer','请补交复核报告')
    tr=schedule_wakes(l)[0][2]
    c=l.claim_turn(tr,'test')
    plan=Decision(action='done',reply='收到')
    l.commit_turn(TurnCommit(tr,'test',c.attempt,plan.reply,card=plan.model_dump(),version=c.version))
    with l.readonly() as db:
        task=db.get(S.Task,t.id)
        print('state',task.state,'outstanding',task.working_state['commitments'],'artifacts',task.artifacts,'wakes',schedule_wakes(l))
        assert task.state!='done' or all(x['done'] for x in task.working_state['commitments'])

def test_pending_gate_after_return(database):
    l,t,w,jobs=new(database,2)
    for j in jobs:assert apply(l,j.job_id,j.envelope['fencing_token'],'need_human','检查')
    j=jobs[0]
    sess=SimpleNamespace(task_id=t.id,job_id=j.job_id,session_id='user:primary',worker_id=w,note='已检查第一个作业',fencing_token=j.envelope['fencing_token']+1,returned=False)
    record(l,SimpleNamespace(get=lambda _:sess,close=lambda _:None),w,dict(terminal_id='review',paths=[]))
    with l.readonly() as db:
        task=db.get(S.Task,t.id)
        opened=list(db.scalars(select(S.Gate).where(S.Gate.state=='open')))
        print('returned',sess.returned,'open',len(opened),'state',task.state,'blocker',task.blocker,'wakes',schedule_wakes(l))
        assert sess.returned and len(opened)==1 and task.state=='waiting'

def test_queued_history(database):
    l=Ledger(database)
    rows=[l.accept_message('s',str(i),'question'+str(i),channel='web',worker_model=['workbuddy/hy4std','workbuddy/hy4flash'][i%2]) for i in range(9)]
    for i,m in enumerate(rows):
        c=l.claim_turn(m.turn_id,'test')
        assert c and not c.batch
        l.commit_turn(TurnCommit(m.turn_id,'test',c.attempt,'reply'+str(i)))
    print('before',l.project('s').text)
    data,cursor,pairs=pick(l)
    print('compress input',pairs)
    assert save(l,data,cursor,'Summary of replies 0 to 4')
    text=l.project('s').text
    print('after',text)
    assert 'reply8' in text or any('reply8' in line for _,line in pairs)

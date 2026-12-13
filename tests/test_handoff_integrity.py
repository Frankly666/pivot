"""Exercise actual scope locks, gates, revisions, source binding and Worker inputs."""
from hashlib import sha256
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from pivot_app.blobs import verified_blob
from pivot_app.decision import Dispatch, Lookup
from pivot_app.turns import make_plan
from pivot_ledger import Ledger, TaskSpec, WorkerEventKind as K, schema as S
from pivot_ledger.inbox import schedule_wakes
from pivot_ledger.turn_commit import TurnCommit
from pivot_worker.references import with_sources
from tests.test_kernel_hardening import _ev
from tests.test_pending_claim import LABELS


def setup_card(database, path, goal):
    ledger = Ledger(database, verify_blob=lambda d: verified_blob(path,d))
    worker = ledger.enroll(ledger.create_join_code(),'node',LABELS,4).worker_id
    card = ledger.create_task('card',TaskSpec('月结', goal, 'research', coordinated=True))
    return ledger, worker, card.id


def commit(ledger, action, turn=None, **changes):
    turn = turn or schedule_wakes(ledger)[0][2]
    claim = ledger.claim_turn(turn, 'owner')
    plan = TurnCommit(turn,'owner',claim.attempt,'核查',version=claim.version,
                      card=dict(action=action, **changes),batch=claim.batch)
    return ledger.commit_turn(plan)


def work(step, **extra):
    return dict(goal='核算'+step, step_id=step, role_label='分析', **extra)


def report(ledger, worker, job, path, text):
    data = text.encode()
    digest = sha256(data).hexdigest()
    (path/digest).write_bytes(data)
    ref = ledger.put_artifact(worker,job.job_id,digest,'report','核查',len(data),lease_token=job.lease_token)
    event = _ev(job,K.COMPLETED,'ev_'+job.job_id,summary=text,artifacts=[ref.model_dump(mode='json')])
    assert ledger.ingest_event(worker,event).status == 'accepted'
    assert ledger.ingest_event(worker,event).status == 'duplicate'
    return digest


def receive(path, claim):
    client = SimpleNamespace(_request=lambda _,url:(200,(path/url.split('/')[-1]).read_bytes()))
    return with_sources(client,claim.envelope)['goal']


@pytest.mark.parametrize('merged,wrong,ok',[(False,True,False),(False,False,True),(True,False,True)])
def test_distinct_and_combined_reports(database,tmp_path,merged,wrong,ok):
    goal = '交付甲区、乙区两份独立报告' if not merged else '甲区和乙区合并提交一份报告'
    l,w,t = setup_card(database,tmp_path,goal)
    commit(l,'run',jobs=[work('A')] if merged else [work('A'),work('B')])
    first = l.claim_job(w,1)
    report(l,w,first,tmp_path,'甲区核对共7件'+('，乙区共5件' if merged else ''))
    if not merged:
        report(l,w,l.claim_job(w,1),tmp_path,'甲区合计7件' if wrong else '乙区核对共5件')
    result = commit(l,'done')
    assert (result.tasks[0]['state']=='done') == ok
    l.dispose()


def test_parallel_join_reads_every_original(database,tmp_path):
    l,w,t = setup_card(database,tmp_path,'合并交付一份报告，7件及5件')
    commit(l,'run',jobs=[work('A'),work('B')])
    jobs = [l.claim_job(w,1), l.claim_job(w,1)]
    assert all(j.job_id for j in jobs)
    for i,j in enumerate(jobs):
        report(l,w,j,tmp_path,['甲区核对共7件','乙区核对共5件'][i])
    commit(l,'run',jobs=[work('total',parent_job_ids=[j.job_id for j in jobs])])
    final = l.claim_job(w,1)
    body = receive(tmp_path,final)
    assert '甲区核对共7件' in body and '乙区核对共5件' in body
    report(l,w,final,tmp_path,'甲区7件、乙区5件，合计12件')
    assert commit(l,'done').tasks[0]['state']=='done'
    l.dispose()


def test_gate_adds_two_sources_to_original_card(database,tmp_path):
    l,w,first = setup_card(database,tmp_path,'交付一份报告')
    ids = [first]
    for i in range(2):
        if i:
            ids.append(l.create_task('second',TaskSpec('另一项','交付报告','research',coordinated=True)).id)
        commit(l,'run',jobs=[work('A')])
        report(l,w,l.claim_job(w,1),tmp_path,f'核对第{i}组共{i+5}件')
        assert commit(l,'done').tasks[0]['state']=='done'
    dest = l.create_task('join',TaskSpec('合并','交付一份综合报告','research',coordinated=True))
    gate = commit(l,'ask').gates[0]
    l.resolve_gate('add',gate['id'],'user','answer','补充来源：'+'，'.join(ids))
    commit(l,'run',jobs=[work('join')])
    job = l.claim_job(w,1)
    assert job.envelope['task_id'] == dest.id
    assert {ref['task_id'] for ref in job.envelope['references']} == set(ids)
    text = receive(tmp_path,job)
    assert '第0组共5件' in text and '第1组共6件' in text
    report(l,w,job,tmp_path,'核对共5件和6件，合计11件')
    assert commit(l,'done').tasks[0]['state']=='done'
    l.dispose()


def test_global_forward_once_and_scoped_query(database,tmp_path):
    l,w,t = setup_card(database,tmp_path,'核对数量')
    commit(l,'run',jobs=[work('first')])
    first = l.claim_job(w,1)
    report(l,w,first,tmp_path,'核对共5件')
    assert commit(l,'done').tasks[0]['state']=='done'
    session = 'user:primary'
    m = l.accept_message(session,'again','另加3件，请重新核算',channel='web')
    claim = l.claim_turn(m.turn_id,'owner')
    decision = Dispatch(plugin='research',goal='重新核算',title='修订',continue_task=t)
    plan = make_plan(m.turn_id,'owner',claim.attempt,decision,None,ledger=l,message=claim.message)
    assert l.commit_turn(plan).task_ids == [t]
    assert l.commit_turn(plan).duplicate
    assert l.accept_message(session,'again','另加3件，请重新核算',channel='web').turn_id == m.turn_id
    with l.readonly() as db:
        scoped, = db.scalars(select(S.Message).where(S.Message.task_id==t,S.Message.role=='user'))
        assert list(db.scalars(select(S.Task.id))) == [t]
    commit(l,'run',scoped.turn_id,jobs=[work('second')])
    job = l.claim_job(w,1)
    assert job.envelope['revision'] == 2
    report(l,w,job,tmp_path,'5件新增3件，合计8件')
    assert commit(l,'done').tasks[0]['state']=='done'
    q = l.accept_message(session,'query','进度如何？',channel='web',task_ref=t)
    assert 'done' in commit(l,'lookup',q.turn_id).messages[-1]['text']
    assert not l.claim_job(w,1).job_id
    with l.readonly() as db:
        assert len(list(db.scalars(select(S.Job)))) == 2
        assert db.get(S.Task,t).state=='done'
    missing = make_plan('q','owner',1,Lookup(task_id='absent',operation='cancel'),None,ledger=l,message=claim.message)
    assert not missing.effects and '未定位' in missing.reply
    l.dispose()

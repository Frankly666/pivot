from sqlalchemy import select
from pivot_ledger import Ledger,TaskSpec,schema as S
from pivot_ledger.inbox import schedule_wakes
from pivot_ledger.turn_commit import TurnCommit
from pivot_ledger.jobs import spawn
from pivot_ledger.wakes import wake


def test_receipt_during_model(database):
    ledger = Ledger(database)
    task = ledger.create_task('t',TaskSpec('title','goal','research',coordinated=True))
    turn = schedule_wakes(ledger)[0][2]
    one = ledger.claim_turn(turn,'agent')
    # A real receipt races the first decision. A wake with no job cannot prove delivery.
    from tests.test_kernel_hardening import _ev
    from pivot_ledger import WorkerEventKind
    worker = ledger.enroll(ledger.create_join_code(), 'node',
        {'coordinator_v1': True, 'executor:claude-code': True}, 1).worker_id
    with ledger._tx() as db:
        spawn(db, db.get(S.Task, task.id), dict(step_id='s', goal='核对', role_label='核对'), turn, 0)
    job = ledger.claim_job(worker, 1)
    receipt = _ev(job, WorkerEventKind.COMPLETED, 'ev_race', summary='核对完成，共三条记录')
    assert ledger.ingest_event(worker, receipt).status == 'accepted'
    old = TurnCommit(turn,'agent',one.attempt,'old',version=one.version,card={'action':'done'})
    assert ledger.commit_turn(old).duplicate
    two = ledger.claim_turn(turn,'agent')
    assert two.attempt>one.attempt and two.version>one.version
    result = ledger.commit_turn(TurnCommit(turn,'agent',two.attempt,'new',version=two.version,card={'action':'done'}))
    assert result.tasks[0]['latest_result']=='new'
    ledger.dispose()


def test_separate_approvals(database):
    ledger = Ledger(database)
    wid = ledger.enroll(ledger.create_join_code(),'worker',{'coordinator_v1':True,'executor:claude-code':True},2).worker_id
    task = ledger.create_task('t',TaskSpec('title','goal','external-publish',access='external',coordinated=True))
    with ledger._tx() as db:
        row = db.get(S.Task,task.id)
        for slot in range(2):
            spawn(db,row,{'step_id':'s','role_label':'review','goal':'audit'},'test',slot)
    with ledger.readonly() as db:
        gates = list(db.scalars(select(S.Gate)))
    assert len(gates)==2 and not ledger.claim_job(wid,2).job_id
    ledger.resolve_gate('first',gates[0].id,'user','approve')
    assert ledger.claim_job(wid,2).job_id==gates[0].job_id
    assert not ledger.claim_job(wid,1).job_id
    ledger.resolve_gate('next',gates[1].id,'user','reject')
    with ledger.readonly() as db:
        assert db.get(S.Job,gates[0].job_id).state=='leased'
    ledger.dispose()


def test_verified_skill_hint(tmp_path):
    from hashlib import sha256
    from pivot_worker.skill_context import describe
    doc = tmp_path/'skills'/'brief-check'/'SKILL.md'
    doc.parent.mkdir(parents=True)
    doc.write_text('按百分比核对')
    ref = {'kind':'skill','slug':'brief-check','source':'selected','sha256':sha256(doc.read_bytes()).hexdigest()}
    assert doc.read_text() in describe(tmp_path,[ref])

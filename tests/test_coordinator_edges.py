from sqlalchemy import select
from pivot_ledger import Ledger,TaskSpec,schema as S
from pivot_ledger.inbox import schedule_wakes
from pivot_ledger.turn_commit import TurnCommit
from pivot_ledger.jobs import spawn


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


def test_decision_strict_plan_and_commitment_models():
    import pytest
    from pydantic import ValidationError
    from pivot_app.coordinator import Decision

    for bad_commitment in (
        "not-a-dict",
        {"id": "c1", "text": "交付报告", "done": False, "evidence": "invalid"},
        {"id": "c1", "text": "交付报告"},
        {"id": "c1", "text": "交付报告", "done": False, "unexpected": 1},
    ):
        with pytest.raises(ValidationError):
            Decision(action="done", reply="ok", commitments=[bad_commitment])

    with pytest.raises(ValidationError):
        Decision(action="done", reply="ok", plan=[{"step_id": "s1", "title": "步骤", "status": "pending", "extra": True}])

    minimal = Decision(
        action="done",
        reply="ok",
        plan=[{"step_id": "s1", "title": "核对", "status": "done"}],
        commitments=[{"id": "c1", "text": "提交报告", "done": False}],
    )
    dumped = minimal.model_dump()
    assert dumped["commitments"] == [{"id": "c1", "text": "提交报告", "done": False}]
    assert dumped["plan"] == [{"step_id": "s1", "title": "核对", "status": "done"}]
    assert dumped["facts"] is None
    assert dumped["open_questions"] is None

    explicit_none = Decision(
        action="done",
        reply="ok",
        commitments=[{"id": "c1", "text": "提交报告", "done": False, "step_id": None, "job_id": None, "evidence": None}],
    )
    assert explicit_none.model_dump()["commitments"] == [{"id": "c1", "text": "提交报告", "done": False}]
    assert explicit_none.model_dump()["plan"] is None

    with_evidence = Decision(
        action="done",
        reply="ok",
        commitments=[{"id": "c1", "text": "核对结论", "done": True, "step_id": "s1", "job_id": "job_1", "evidence": "receipt"}],
    )
    assert with_evidence.model_dump()["commitments"] == [
        {"id": "c1", "text": "核对结论", "done": True, "step_id": "s1", "job_id": "job_1", "evidence": "receipt"}
    ]


def test_uncertain_coordinated_write_requires_explicit_verification(database):
    from datetime import timedelta
    import pytest
    from pivot_ledger import LedgerError, WorkerEventKind
    from pivot_ledger.guard import RETRY_CONFIRMED
    from pivot_ledger.types import utcnow
    from tests.test_kernel_hardening import _ev

    ledger = Ledger(database)
    try:
        worker = ledger.enroll(ledger.create_join_code(), "worker",
            {"coordinator_v1": True, "executor:claude-code": True}, 2).worker_id
        for reason in ("expired", "transient"):
            task = ledger.create_task(reason, TaskSpec("title", "goal", "external-publish",
                                       access="external", coordinated=True))
            with ledger._tx() as db:
                row = db.get(S.Task, task.id, with_for_update=True)
                job = spawn(db, row, dict(step_id="write", role_label="核对", goal="publish"), reason, 0)
                row.handled_version = row.wake_version
                approval = db.scalar(select(S.Gate).where(S.Gate.job_id == job.id))
            ledger.resolve_gate("approve_" + reason, approval.id, "user", "approve")
            lease = ledger.claim_job(worker, 1)
            assert lease.job_id == job.id
            if reason == "expired":
                report = ledger.expire(now=utcnow()+timedelta(seconds=121))
                assert (task.id, "web") in report.changed_cards
            else:
                receipt = _ev(lease, WorkerEventKind.TRANSIENT_ERROR, "ev_" + reason, summary="回执中断")
                assert ledger.ingest_event(worker, receipt).status == "accepted"
            assert not schedule_wakes(ledger)
            with ledger.readonly() as db:
                gate = db.scalar(select(S.Gate).where(S.Gate.job_id == job.id, S.Gate.state == "open"))
                assert gate.payload["verify_effect"] and gate.expires_at is None
                assert db.get(S.Task, task.id).state == "waiting"
            with pytest.raises(LedgerError):
                ledger.resolve_gate("ambiguous_" + reason, gate.id, "user", "answer", "继续")
            for attempt in range(8):
                with pytest.raises(ValueError, match="核对原作业"):
                    with ledger._tx() as db:
                        row = db.get(S.Task, task.id, with_for_update=True)
                        spawn(db, row, dict(step_id=str(attempt), role_label="重试", goal="publish"),
                              reason + str(attempt), 0)
            ledger.resolve_gate("verified_" + reason, gate.id, "user", "answer", RETRY_CONFIRMED)
            assert not ledger.claim_job(worker, 1).job_id
            with ledger._tx() as db:
                row = db.get(S.Task, task.id, with_for_update=True)
                new = spawn(db, row, dict(step_id="write", role_label="复查", goal="publish"), "new_"+reason, 0)
            assert new.id != job.id and not ledger.claim_job(worker, 1).job_id
            ledger.cancel_task("cancel_"+reason, task.id, "user")
    finally:
        ledger.dispose()

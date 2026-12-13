"""A failed summary must retry the decision, never the successful job."""
from sqlalchemy import select

from pivot_ledger import Ledger, TaskSpec, schema as S, WorkerEventKind as K
from pivot_ledger.inbox import schedule_wakes
from pivot_ledger.turn_commit import TurnCommit
from pivot_ledger.types import utcnow
from tests.test_kernel_hardening import _ev


def test_summary_restart_and_exhaustion(database):
    ledger = Ledger(database)
    w = ledger.enroll(ledger.create_join_code(), 'node',
        {'coordinator_v1': True, 'executor:claude-code': True}, 1).worker_id
    task = ledger.create_task('one', TaskSpec('校对', '核对记录', 'research', coordinated=True))
    turn = schedule_wakes(ledger)[0][2]
    c = ledger.claim_turn(turn, 'test')
    ledger.commit_turn(TurnCommit(turn, 'test', c.attempt, '核对', version=c.version,
        card=dict(action='run', jobs=[dict(goal='核对', step_id='check', role_label='复核')])))
    job = ledger.claim_job(w, 1)
    assert ledger.ingest_event(w, _ev(job, K.COMPLETED, 'ev_check',
        summary='结论为共三条记录')).status == 'accepted'
    turn = schedule_wakes(ledger)[0][2]
    for i in range(3):
        c = ledger.claim_turn(turn, 'test')
        result = ledger.commit_turn(TurnCommit(turn, 'test', c.attempt,
            'model_error；未创建任务。', failed=True, version=c.version))
        assert not ledger.claim_job(w, 1).job_id
        if i < 2:
            assert result.status == 'pending' and not result.gates
            ledger.dispose()
            ledger = Ledger(database)
            assert not ledger.claim_turn(turn, 'test')
            with ledger._tx() as db:
                meta = db.get(S.Setting, ('turn_owner', turn))
                meta.value = {**meta.value, 'lease_until': utcnow().isoformat()}
            assert turn in ledger.recoverable_turns()
    assert result.status == 'failed' and len(result.gates) == 1
    text = result.messages[-1]['text']
    assert task.id in text and '未创建' not in text and '汇总' in text
    ledger.resolve_gate('continue', result.gates[0]['id'], 'user', 'answer', '继续汇总')
    retry = schedule_wakes(ledger)[0][2]
    c = ledger.claim_turn(retry, 'resume')
    plan = TurnCommit(retry, 'resume', c.attempt, '共三条记录', version=c.version, card=dict(action='done'))
    assert ledger.commit_turn(plan).tasks[0]['state'] == 'done'
    assert ledger.commit_turn(plan).duplicate
    with ledger.readonly() as db:
        assert list(db.scalars(select(S.Job.id))) == [job.job_id]
    ledger.dispose()


def test_same_lease_correction_explains_missing_checks(database):
    ledger = Ledger(database)
    w = ledger.enroll(ledger.create_join_code(), 'node', {'executor:claude-code': True}, 1).worker_id
    ledger.create_task('evidence', TaskSpec('核对', '复核', 'research'))
    job = ledger.claim_job(w, 1)
    missing = _ev(job, K.COMPLETED, 'ev_empty_reason', summary='无需操作', headline='复核')
    ack = ledger.ingest_event(w, missing)
    assert ack.status == 'rejected_receipt' and ack.reason == 'no_action_without_checks_and_reason'
    corrected = _ev(job, K.COMPLETED, 'ev_full', summary='无需操作', points=['已核对，数量与清单一致'])
    assert ledger.ingest_event(w, corrected).status == 'accepted'
    assert ledger.ingest_event(w, corrected).status == 'duplicate'
    with ledger.readonly() as db:
        assert db.get(S.Job, job.job_id).attempts == 1
    ledger.dispose()

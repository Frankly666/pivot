"""Coordinated delivery, user revision and late callback regression."""
from hashlib import sha256

import pytest

from pivot_app.blobs import verified_blob
from pivot_ledger import Ledger, WorkerEventKind as K, schema as S
from pivot_ledger.inbox import schedule_wakes
from pivot_ledger.turn_commit import TurnCommit
from tests.test_kernel_hardening import _ev
from tests.test_review34 import new


@pytest.mark.parametrize('proof', ['valid', 'missing', 'corrupt', 'foreign'])
def test_promise_needs_bound_readable_report(database, tmp_path, proof):
    ledger, task, worker, (job,) = new(database)
    body = b'Example fixture: 3 records'
    digest = sha256(body).hexdigest()
    path = tmp_path / digest
    path.write_bytes(body)
    ref = ledger.put_artifact(worker, job.job_id, digest, 'report', 'example', len(body),
                              lease_token=job.lease_token)
    receipt = _ev(job, K.COMPLETED, 'ev_report', summary='共三条记录',
                  artifacts=[ref.model_dump(mode='json')])
    assert ledger.ingest_event(worker, receipt).status == 'accepted'
    ledger.dispose()
    if proof == 'missing':
        path.unlink()
    if proof == 'corrupt':
        path.write_bytes(b'changed')
    ledger = Ledger(database, verify_blob=lambda d: verified_blob(tmp_path, d))
    turn = schedule_wakes(ledger)[0][2]
    c = ledger.claim_turn(turn, 'test')
    promise = dict(id='c1', text='提交复核报告', done=True, evidence='receipt',
                   job_id='job_foreign' if proof == 'foreign' else job.job_id)
    plan = TurnCommit(turn, 'test', c.attempt, '已交付', version=c.version,
                      card=dict(action='done', commitments=[promise]))
    pub = ledger.commit_turn(plan)
    assert ledger.commit_turn(plan).duplicate
    with ledger.readonly() as db:
        card = db.get(S.Task, task.id)
        saved, = card.working_state['commitments']
        assert saved['done'] == (proof == 'valid')
        if proof == 'valid':
            assert card.state == 'done' and saved['sha256'] == digest
        else:
            assert card.state == 'waiting' and '已交付' not in pub.messages[-1]['text']
    ledger.dispose()


def test_revise_after_claim_fences_late_receipt(database):
    ledger, task, worker, (job,) = new(database)
    m = ledger.accept_message('user:primary', 'revised', '撤销旧范围，改为核对样本',
                              channel='web', task_ref=task.id)
    c = ledger.claim_turn(m.turn_id, 'test')
    change = dict(action='run', cancel_jobs=[job.job_id], withdraw=['c1'],
                  jobs=[dict(step_id='sample', goal='核对样本', role_label='核查')])
    plan = TurnCommit(m.turn_id, 'test', c.attempt, '已撤销', card=change, version=c.version)
    with pytest.raises(ValueError, match='用户指令'):
        ledger.commit_turn(plan)
    change['instruction'] = '撤销旧范围'
    assert ledger.commit_turn(plan).status == 'done'
    assert ledger.commit_turn(plan).duplicate
    late = _ev(job, K.COMPLETED, 'ev_late', summary='旧范围，共三条记录')
    assert ledger.ingest_event(worker, late).status == 'rejected_stale_fencing'
    with ledger.readonly() as db:
        assert db.get(S.Job, job.job_id).state == 'dead'
        assert not db.get(S.Task, task.id).working_state['commitments']
    assert ledger.claim_job(worker, 1).envelope['goal'] == '核对样本'
    ledger.dispose()

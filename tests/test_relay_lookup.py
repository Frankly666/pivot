"""Real PostgreSQL dependency and session-scoped history regression."""
from hashlib import sha256

import pytest
from sqlalchemy import select

from pivot_app.blobs import verified_blob
from pivot_ledger import Ledger, TaskSpec, WorkerEventKind as K, schema as S
from pivot_ledger.inbox import schedule_wakes
from pivot_ledger.turn_commit import TurnCommit, TurnEffect
from pivot_ledger.types import LedgerError
from pivot_tools.lookup import lookup_payload
from tests.test_kernel_hardening import _ev


def test_batch_dependency_after_real_report(database, tmp_path):
    ledger = Ledger(database, verify_blob=lambda d: verified_blob(tmp_path, d))
    worker = ledger.enroll(ledger.create_join_code(), 'node',
        {'coordinator_v1': True, 'executor:claude-code': True}, 1).worker_id
    turn = ledger.accept_message('s', '1', '先汇总再审核', channel='web').turn_id
    c = ledger.claim_turn(turn, 'test')
    specs = [TaskSpec('原表', '合计', 'research', coordinated=True),
             TaskSpec('独立审核', '核查原表', 'research', coordinated=True, after_task='@1')]
    plan = TurnCommit(turn, 'test', c.attempt, '已安排', effects=[TurnEffect('dispatch', s) for s in specs])
    source, dest = ledger.commit_turn(plan).task_ids
    assert ledger.commit_turn(plan).duplicate

    def decide(tid, action):
        wakes = schedule_wakes(ledger)
        assert len(wakes) == 1
        tr = wakes[0][2]
        claim = ledger.claim_turn(tr, 'test')
        assert claim.message.task_id == tid
        card = dict(action=action, jobs=[dict(step_id='s', goal='核对', role_label='审核')] if action=='run' else [])
        return ledger.commit_turn(TurnCommit(tr, 'test', claim.attempt, '核对记录', card=card, version=claim.version))

    decide(source, 'run')
    j = ledger.claim_job(worker, 1)
    assert not schedule_wakes(ledger)
    with ledger.readonly() as db:
        assert not db.scalar(select(S.Job).where(S.Job.task_id == dest))
    body = b'review reference 8 / 10'
    digest = sha256(body).hexdigest()
    (tmp_path / digest).write_bytes(body)
    ref = ledger.put_artifact(worker, j.job_id, digest, 'report', 'original', len(body),
                              lease_token=j.lease_token)
    receipt = _ev(j, K.COMPLETED, 'ev_source', summary='核对八条',
                  artifacts=[ref.model_dump(mode='json')])
    assert ledger.ingest_event(worker, receipt).status == 'accepted'
    decide(source, 'done')
    ledger.dispose()
    ledger = Ledger(database, verify_blob=lambda d: verified_blob(tmp_path, d))
    decide(dest, 'run')
    dep = ledger.claim_job(worker, 1)
    assert dep.task_id == dest
    assert dep.envelope['references'][0]['sha256'] == digest
    assert dep.envelope['references'][0]['task_id'] == source
    ledger.dispose()


def test_unknown_or_foreign_source(database):
    ledger = Ledger(database)
    other = ledger.create_task('private', TaskSpec('不可见', '不可见', 'research', session_id='other'))
    with pytest.raises(LedgerError):
        ledger.create_task('bad', TaskSpec('核对', '核对', 'research', coordinated=True, after_task=other.id))
    ledger.dispose()


def test_multiple_queries(database):
    ledger = Ledger(database)
    cards = [ledger.create_task(name, TaskSpec(name, name, 'research', session_id=sid)) for name, sid in
             [('样本甲组报告','s'), ('样本乙组报告','s'), ('样本乙组报告副本','private')]]
    result = lookup_payload(ledger, session_id='s', query='样本甲组、样本乙组和缺失对象')
    assert {c['id'] for c in result['details']['items']} == {cards[0].id, cards[1].id}
    assert '缺失对象' in result['content']
    assert cards[2].id not in result['content']
    ledger.dispose()


def test_forward_reference_rolls_back_whole_batch(database):
    ledger = Ledger(database)
    tr = ledger.accept_message('s', 'forward', '安排两项', channel='web').turn_id
    c = ledger.claim_turn(tr, 'test')
    effects = [TurnEffect('dispatch', TaskSpec('核对', '核对', 'research', coordinated=True,
                                               after_task=ref)) for ref in (None, '@2')]
    with pytest.raises(LedgerError):
        ledger.commit_turn(TurnCommit(tr, 'test', c.attempt, '执行', effects=effects))
    with ledger.readonly() as db:
        assert db.scalar(select(S.Task)) is None
    ledger.dispose()


def test_worker_validates_actual_source_bytes():
    from types import SimpleNamespace
    from pivot_worker.references import with_sources
    body = '原始表格：5/7'.encode()
    job = dict(goal='复核', references=[dict(task_id='a', sha256=sha256(body).hexdigest())])
    client = SimpleNamespace(_request=lambda *args: (200, body))
    assert body.decode() in with_sources(client, job)['goal']
    client._request = lambda *args: (200, b'different')
    with pytest.raises(RuntimeError):
        with_sources(client, job)


def test_cancelled_source_waits_without_work(database):
    ledger = Ledger(database)
    original = ledger.create_task('first', TaskSpec('来源', '原件', 'research', coordinated=True))
    dependent = ledger.create_task('second', TaskSpec('下游', '复核', 'research', coordinated=True,
                                                       after_task=original.id))
    ledger.cancel_task('cancel', original.id, 'user')
    entry, = schedule_wakes(ledger)
    assert entry[2] is None and entry[3]['state'] == 'waiting'
    assert entry[4]['task_id'] == dependent.id
    assert not schedule_wakes(ledger)
    with ledger.readonly() as db:
        assert not db.scalar(select(S.Job))
    ledger.dispose()


def test_retry_preserves_same_card_source(database):
    from pivot_ledger.jobs import resume
    ledger = Ledger(database)
    task = ledger.create_task('retry', TaskSpec('汇总', '汇总', 'research', coordinated=True))
    source = dict(task_id=task.id, job_id='prior', sha256='a'*64)
    from types import SimpleNamespace
    prior = SimpleNamespace(envelope=dict(goal='复核', references=[source], hop=1),
                            step_id='review', parent_job_id='prior', role_label='复核')
    with ledger.readonly() as db:
        t = db.get(S.Task, task.id)
        job = resume(db, t, prior, 'retry', '继续核查')
        assert job.envelope.get('references') == [source]
        assert job.envelope['hop'] == 1
    ledger.dispose()


def test_readonly_worker_knows_where_reports_go(tmp_path):
    from pivot_worker.executors import ClaudeCodeExecutor
    executor = ClaudeCodeExecutor()
    for access in ('readonly', 'worktree'):
        args = executor.build_cmd(dict(goal='按给定材料复核', access=access), tmp_path)
        goal = args[args.index('-p') + 1]
        assert '按给定材料复核' in goal
        assert ('自动登记' in goal) == (access == 'readonly')

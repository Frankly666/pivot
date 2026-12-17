"""The handoff explains the first missing proof without granting new access."""
from hashlib import sha256

import pytest

from pivot_app.blobs import verified_blob
from pivot_ledger import schema as S
from pivot_ledger.dependencies import published, ready
from pivot_ledger.types import LedgerError
from tests.test_release_assessment import Store
from tests.test_scalar_receipts import REQUEST, SOURCE
from tests.test_turn_priority import Rows


def finished():
    db = Store(REQUEST)
    assert db.ingest(SOURCE).status == 'accepted'
    db.finish('上游报告已交付。')
    assert db.task.state == 'done'
    assert db.task.artifacts[0]['sha256'] == db.digest
    db.job.artifact_refs[0].update(title='example-sensitive-title', uri='/not-for-the-gate')
    dest = S.Task(id='qa-dependent', session_id=db.task.session_id, state='queued', iteration=1,
                  dispatch_spec={'after_tasks': [db.task.id]})
    return db, dest


def blocked(db, dest, reason):
    assert not ready(db, dest)
    assert (dest.state, dest.phase) == ('waiting', 'dependency')
    assert 'bound_source' not in dest.dispatch_spec and 'references' not in dest.dispatch_spec
    assert 'source_bound' not in db.events
    gate, = db.created_gates
    assert (gate.task_id, gate.session_id, gate.kind) == (dest.id, dest.session_id, 'clarify')
    assert gate.payload == {'question': dest.blocker, 'dependency_reason': reason}
    assert '前序任务' in dest.blocker and '未提供完整可读产物' in dest.blocker
    assert all(x not in str(gate.payload) for x in (SOURCE, 'example-sensitive-title', '/not-for-the-gate', db.digest, db.job.id))
    assert not ready(db, dest) and len(db.created_gates) == 1
    assert published(db, db.task) == []


def test_current_artifact_binds_once_and_keeps_metadata(tmp_path):
    db, dest = finished()
    (tmp_path / db.digest).write_bytes(db.data)
    calls = []

    def verify(digest):
        calls.append(digest)
        return verified_blob(tmp_path, digest)

    db.info['verify_blob'] = verify
    assert ready(db, dest)
    assert calls == [db.digest] and not db.created_gates
    assert db.events.count('source_bound') == 1 and dest.dispatch_spec['bound_source'] == db.task.id
    assert dest.dispatch_spec['references'] == [dict(task_id=db.task.id, job_id=db.job.id, sha256=db.digest,
                                                      title='example-sensitive-title', size=len(db.data))]
    assert ready(db, dest)
    assert calls == [db.digest] and db.events.count('source_bound') == 1


@pytest.mark.parametrize('issue,reason', [
    ('failed_source', 'source_not_delivered'),
    ('outdated_revision', 'no_current_success'),
    ('latest_attempt_failed', 'no_current_success'),
    ('aggregate_only', 'no_report_ref'),
    ('file_only', 'no_report_ref'),
    ('unregistered', 'report_unregistered'),
    ('partly_unregistered', 'report_unregistered'),
    ('no_verifier', 'verifier_unavailable'),
])
def test_mismatch_shows_only_bounded_reason_and_no_worker_handoff(issue, reason):
    db, dest = finished()
    if issue == 'failed_source':
        db.task.state = 'failed'
    elif issue == 'outdated_revision':
        db.task.dispatch_spec['requirements']['revision'] += 1
    elif issue == 'latest_attempt_failed':
        newer = S.Job(id='qa-retry', task_id=db.task.id, step_id=db.job.step_id, iteration=1, state='failed',
                      artifact_refs=[], envelope={'revision': 1})
        rows = db.scalars
        db.scalars = lambda stmt: Rows([db.job, newer]) if stmt.column_descriptions[0]['entity'] is S.Job else rows(stmt)
    elif issue == 'aggregate_only':
        db.job.artifact_refs = []
    elif issue == 'file_only':
        db.job.artifact_refs[0]['kind'] = 'file'
    elif issue == 'unregistered':
        db.registered = False
    elif issue == 'partly_unregistered':
        db.job.artifact_refs.append(dict(db.job.artifact_refs[0], sha256='f'*64))
    else:
        db.info.clear()
    blocked(db, dest, reason)


@pytest.mark.parametrize('problem', ['missing', 'tampered', 'empty', 'symlink'])
def test_unverified_blob_keeps_dependency_waiting(problem, tmp_path):
    db, dest = finished()
    target = tmp_path / db.digest
    if problem == 'tampered':
        target.write_bytes(b'wrong bytes')
    elif problem == 'empty':
        target.write_bytes(b'')
    elif problem == 'symlink':
        real = tmp_path / 'valid-report'
        real.write_bytes(db.data)
        assert sha256(real.read_bytes()).hexdigest() == db.digest
        target.symlink_to(real)
    db.info['verify_blob'] = lambda digest: verified_blob(tmp_path, digest)
    blocked(db, dest, 'blob_unverified')


def test_partial_multi_source_does_not_bind_even_the_verified_first_source():
    db, dest = finished()
    other, _ = finished()
    other.task.id = other.job.task_id = 'qa-other-source'
    other.job.artifact_refs = []
    dest.dispatch_spec['after_tasks'].append(other.task.id)
    get, scalars = db.get, db.scalars
    db.get = lambda cls, key, **kw: other.task if cls is S.Task and key == other.task.id else get(cls, key, **kw)
    db.scalars = lambda stmt: (
        other.scalars(stmt) if stmt.column_descriptions[0]['entity'] is S.Job
        and other.task.id in stmt.compile().params.values() else scalars(stmt)
    )
    assert published(db, db.task)
    assert not ready(db, dest)
    gate, = db.created_gates
    assert gate.payload['dependency_reason'] == 'no_report_ref' and other.task.id in gate.payload['question']
    assert dest.dispatch_spec == {'after_tasks': [db.task.id, other.task.id]} and 'source_bound' not in db.events


def test_explicitly_reusable_job_keeps_published_reference():
    db, dest = finished()
    req = db.task.dispatch_spec['requirements']
    req.update(revision=req['revision'] + 1, reuse=[db.job.id])
    assert ready(db, dest)
    assert [(r['job_id'], r['sha256']) for r in dest.dispatch_spec['references']] == [(db.job.id, db.digest)]


def test_wrong_session_cannot_get_source_diagnosis():
    db, dest = finished()
    dest.session_id = 'another-session'
    with pytest.raises(LedgerError, match='不可引用'):
        ready(db, dest)
    assert not db.created_gates and 'source_bound' not in db.events

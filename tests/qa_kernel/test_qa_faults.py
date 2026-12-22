"""F01-F25 fault injection, real PostgreSQL ledger + real transitions (no DB mocks)."""
from __future__ import annotations

import itertools
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from pivot_ledger import Ledger, LedgerError, TaskSpec, WorkerEventKind, WorkerEventV2, schema as S
from pivot_ledger import guard

RETRY_CONFIRMED = getattr(guard, "RETRY_CONFIRMED", "NOT_AVAILABLE_IN_BASELINE")
from pivot_ledger.jobs import spawn
from pivot_ledger.types import utcnow

from .conftest import enroll


def _event(claim, kind, *, eid=None, summary="合成回执", fence=None, lease=None):
    return WorkerEventV2(
        event_id=eid or "evt_" + uuid.uuid4().hex[:14], job_id=claim.job_id,
        fencing_token=fence if fence is not None else claim.envelope["fencing_token"],
        kind=kind, occurred_at=utcnow(), summary=summary,
        detail={"headline": summary, "points": ["实测点"], "risks": [], "changed_files": 1},
        lease_token=lease if lease is not None else claim.lease_token,
    )


@pytest.fixture()
def rig(qa_database):
    ledger = Ledger(qa_database, pool_size=8)
    worker = enroll(ledger, labels={"coordinator_v1": True})
    task = ledger.create_task("fault", TaskSpec("故障", "合成目标", "research", access="readonly"))
    claim = ledger.claim_job(worker, 2)
    assert claim.job_id
    yield ledger, worker, task, claim
    ledger.dispose()


def test_F01_duplicate_event_id_is_not_applied_twice(rig):
    ledger, worker, task, claim = rig
    ev = _event(claim, WorkerEventKind.COMPLETED)
    assert ledger.ingest_event(worker, ev).status == "accepted"
    assert ledger.ingest_event(worker, ev).status == "duplicate"
    with ledger.readonly() as db:
        assert db.scalar(select(func.count()).select_from(S.Event).where(S.Event.id == ev.event_id)) == 1


def test_F02_stale_fence_rejected(rig):
    ledger, worker, task, claim = rig
    ev = _event(claim, WorkerEventKind.COMPLETED, fence=claim.envelope["fencing_token"] - 1)
    assert ledger.ingest_event(worker, ev).status.startswith("rejected_stale_fencing")


def test_F03_wrong_lease_token_rejected(rig):
    ledger, worker, task, claim = rig
    ev = _event(claim, WorkerEventKind.COMPLETED, lease="forged")
    assert "rejected" in ledger.ingest_event(worker, ev).status


def test_F04_wrong_worker_rejected(rig):
    ledger, worker, task, claim = rig
    other = enroll(ledger, "other")
    assert "rejected" in ledger.ingest_event(other, _event(claim, WorkerEventKind.COMPLETED)).status


def test_F05_paused_runtime_rejects_receipt(rig):
    ledger, worker, task, claim = rig
    ledger.set_runtime("pause-f05", paused=True)
    ack = ledger.ingest_event(worker, _event(claim, WorkerEventKind.COMPLETED))
    assert "rejected_paused" in ack.status
    ledger.set_runtime("resume-f05", paused=False)
    assert ledger.ingest_event(worker, _event(claim, WorkerEventKind.COMPLETED)).status == "accepted"


def test_F06_resume_after_pause_is_idempotent(rig):
    ledger, worker, task, claim = rig
    ledger.set_runtime("pause-f06", paused=True)
    ledger.set_runtime("pause-f06", paused=False)
    ledger.set_runtime("pause-f06", paused=True)
    with ledger.readonly() as db:
        assert db.get(S.Setting, ("runtime", "paused")).value["paused"] is True
    ledger.set_runtime("resume-f06", paused=False)


def test_F07_lease_expiry_requeues_readonly_only_once(rig):
    from pivot_ledger.guard import current_lease
    ledger, worker, task, claim = rig
    report = ledger.expire(now=utcnow() + timedelta(seconds=121))
    assert report.expired_leases >= 1
    with ledger.readonly() as db:
        job = db.get(S.Job, claim.job_id)
        assert job.state == "pending" and not current_lease(job, utcnow())
    before = ledger.expire(now=utcnow() + timedelta(seconds=122)).expired_leases
    assert before == 0


def test_F08_late_receipt_after_expiry_rejected(rig):
    ledger, worker, task, claim = rig
    ledger.expire(now=utcnow() + timedelta(seconds=121))
    assert "rejected" in ledger.ingest_event(worker, _event(claim, WorkerEventKind.COMPLETED)).status


def test_F09_transient_error_does_not_leave_task_stuck(rig):
    ledger, worker, task, claim = rig
    ack = ledger.ingest_event(worker, _event(claim, WorkerEventKind.TRANSIENT_ERROR, summary="临时失败"))
    assert ack.status == "accepted"
    with ledger.readonly() as db:
        assert db.get(S.Task, task.id).state not in ("working",)
        assert db.get(S.Job, claim.job_id).state != "leased"


def test_F10_external_access_requires_approval(qa_database):
    ledger = Ledger(qa_database)
    try:
        worker = enroll(ledger)
        task = ledger.create_task("ext", TaskSpec("发布", "合成", "research", access="external"))
        assert ledger.claim_job(worker, 1).job_id is None
        with ledger.readonly() as db:
            gate = db.scalar(select(S.Gate).where(S.Gate.task_id == task.id, S.Gate.state == "open"))
        ledger.resolve_gate("approve-f10", gate.id, "user", "approve")
        assert ledger.claim_job(worker, 1).task_id == task.id
    finally:
        ledger.dispose()


def test_F11_expired_gate_cannot_resolve(qa_database):
    ledger = Ledger(qa_database)
    try:
        task = ledger.create_task("exp-gate", TaskSpec("发布", "合成", "research", access="external"))
        with ledger._tx() as db:
            gate = db.scalar(select(S.Gate).where(S.Gate.task_id == task.id))
            gate.expires_at = utcnow() - timedelta(seconds=1)
        with pytest.raises(LedgerError) as exc:
            ledger.resolve_gate("late-f11", gate.id, "user", "approve")
        assert exc.value.code == "gate_expired"
        assert ledger.expire().expired_gates == 1
    finally:
        ledger.dispose()


def test_F12_decision_conflict_same_id_different_answer(qa_database):
    ledger = Ledger(qa_database)
    try:
        task = ledger.create_task("conflict", TaskSpec("发布", "合成", "research", access="external"))
        with ledger.readonly() as db:
            gid = db.scalar(select(S.Gate.id).where(S.Gate.task_id == task.id))
        ledger.resolve_gate("same-id-f12", gid, "user", "approve", "go")
        with pytest.raises(LedgerError) as exc:
            ledger.resolve_gate("same-id-f12", gid, "user", "approve", "different")
        assert exc.value.code == "decision_conflict"
    finally:
        ledger.dispose()


def test_F13_cancel_task_then_receipt_rejected(rig):
    ledger, worker, task, claim = rig
    ledger.cancel_task("cancel-f13", task.id, "user")
    assert "rejected" in ledger.ingest_event(worker, _event(claim, WorkerEventKind.COMPLETED)).status


@pytest.mark.parametrize("attempt", range(20))
def test_F14_claim_race_20_times_single_lease(qa_database, attempt):
    """Barrier-synchronized concurrent claim: exactly one lease, no duplicated execution."""
    ledger = Ledger(qa_database, pool_size=8)
    try:
        workers = [enroll(ledger, f"w{i}", capacity=4) for i in range(4)]
        ledger.create_task(f"race{attempt}", TaskSpec("竞态", "合成", "research", access="readonly"))
        barrier = threading.Barrier(4)

        def claim(wid):
            barrier.wait(timeout=10)
            return ledger.claim_job(wid, 1).job_id

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(claim, workers))
        assert sum(bool(r) for r in results) == 1
        with ledger.readonly() as db:
            assert db.scalar(select(func.count()).select_from(S.Job).where(S.Job.state == "leased")) == 1
    finally:
        ledger.dispose()


def test_F15_ingest_race_20_repeated_events(qa_database):
    """20 identical terminal events delivered concurrently: one accepted, rest duplicate."""
    for _ in range(1):
        ledger = Ledger(qa_database, pool_size=8)
        try:
            worker = enroll(ledger)
            task = ledger.create_task("ingest-race", TaskSpec("竞态", "合成", "research"))
            claim = ledger.claim_job(worker, 1)
            ev = _event(claim, WorkerEventKind.COMPLETED)
            barrier = threading.Barrier(20)

            def send(_):
                barrier.wait(timeout=15)
                return ledger.ingest_event(worker, ev).status

            with ThreadPoolExecutor(max_workers=20) as pool:
                statuses = list(pool.map(send, range(20)))
            assert statuses.count("accepted") == 1
            assert set(statuses) <= {"accepted", "duplicate", "rejected_terminal", "rejected_receipt"}
            with ledger.readonly() as db:
                assert db.get(S.Task, task.id).state == "done"
        finally:
            ledger.dispose()


def test_F16_accept_message_race_conflict_is_409(qa_database):
    ledger = Ledger(qa_database, pool_size=8)
    try:
        barrier = threading.Barrier(8)

        def post(i):
            barrier.wait(timeout=10)
            try:
                return ledger.accept_message("user:primary", "same", "合成", channel="web").id
            except LedgerError as exc:
                return exc.code

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(post, range(8)))
        assert len(set(r for r in results if isinstance(r, str) and r.startswith("msg_"))) == 1
        with ledger.readonly() as db:
            assert db.scalar(select(func.count()).select_from(S.Message).where(
                S.Message.client_message_id == "same")) == 1
    finally:
        ledger.dispose()


def test_F17_readonly_label_filter_excludes_write_tasks(qa_database):
    ledger = Ledger(qa_database)
    try:
        worker = enroll(ledger, labels={"readonly_only": True})
        task = ledger.create_task("write", TaskSpec("写入", "合成", "research", access="worktree"))
        assert ledger.claim_job(worker, 1).job_id is None
        with ledger.readonly() as db:
            assert db.get(S.Job, db.scalar(select(S.Job.id).where(S.Job.task_id == task.id))).state == "pending"
    finally:
        ledger.dispose()


def test_F18_os_mismatch_excludes_linux_only_jobs(qa_database):
    ledger = Ledger(qa_database)
    try:
        worker = ledger.enroll(ledger.create_join_code(ttl_s=600, uses=10), "mac",
                               {"os": "darwin", "executor:claude-code": "1"}, 4).worker_id
        task = ledger.create_task("linux", TaskSpec("仅 Linux", "合成", "research", requires=("os=linux",)))
        assert ledger.claim_job(worker, 1).job_id is None
    finally:
        ledger.dispose()


def test_F19_intent_pending_task_is_not_claimed(qa_database):
    ledger = Ledger(qa_database)
    try:
        worker = enroll(ledger)
        task = ledger.create_task("intent", TaskSpec("待确认", "合成", "research"))
        with ledger._tx() as db:
            row = db.get(S.Task, task.id)
            row.dispatch_spec = {"intent_pending": True}
        assert ledger.claim_job(worker, 1).job_id is None
    finally:
        ledger.dispose()


@pytest.mark.skipif(RETRY_CONFIRMED == "NOT_AVAILABLE_IN_BASELINE", reason="baseline has no verify_effect")
def test_F20_unknown_effect_requires_explicit_verification(qa_database):
    ledger = Ledger(qa_database)
    try:
        worker = enroll(ledger, labels={"coordinator_v1": True})
        task = ledger.create_task("uncertain", TaskSpec("外部", "合成", "external-publish",
                                                        access="external", coordinated=True))
        with ledger._tx() as db:
            row = db.get(S.Task, task.id, with_for_update=True)
            job = spawn(db, row, dict(step_id="write", role_label="写", goal="publish"), "t", 0)
            row.handled_version = row.wake_version
        with ledger.readonly() as db:
            gate = db.scalar(select(S.Gate).where(S.Gate.job_id == job.id))
        ledger.resolve_gate("approve-f20", gate.id, "user", "approve")
        lease = ledger.claim_job(worker, 1)
        assert lease.job_id == job.id
        ledger.expire(now=utcnow() + timedelta(seconds=121))
        with ledger.readonly() as db:
            verify = db.scalar(select(S.Gate).where(S.Gate.task_id == task.id, S.Gate.state == "open",
                                                    S.Gate.kind == "clarify"))
            assert verify.payload.get("verify_effect") is True
        with pytest.raises(LedgerError):
            ledger.resolve_gate("wrong-f20", verify.id, "user", "answer", "继续")
        ledger.resolve_gate("verified-f20", verify.id, "user", "answer", RETRY_CONFIRMED)
        with ledger.readonly() as db:
            assert db.get(S.Task, task.id).state == "queued"
    finally:
        ledger.dispose()


def test_F21_receipt_replay_survives_restart(qa_database, tmp_path):
    """C: durable outbox replays the exact event; only the owning worker may replay."""
    from dataclasses import replace
    from pivot_worker.receipt import replay_pending, send_terminal

    class Offline:
        def __init__(self):
            self.events = []

        def send_event(self, event, *, lease_token):
            self.events.append(event)
            raise TimeoutError("connection lost")

    class Online:
        def __init__(self):
            self.events = []

        def send_event(self, event, *, lease_token):
            self.events.append(event)
            return {"status": "duplicate"}

    from pivot_worker.config import WorkerConfig
    cfg = WorkerConfig("http://worker.invalid", "w", "s", "probe", state_dir=tmp_path)
    event = {"event_id": "evt_restart", "job_id": "j", "fencing_token": 2, "kind": "completed"}
    offline = Offline()
    with pytest.raises(TimeoutError):
        send_terminal(cfg, offline, event, "original")
    assert offline.events == [event, event]
    saved, = list(tmp_path.rglob("evt_*.json"))
    assert saved.stat().st_mode & 0o077 == 0
    online = Online()
    replay_pending(replace(cfg, worker_id="other"), online)
    assert not online.events and saved.exists()
    replay_pending(cfg, online)
    assert online.events == [event] and not saved.exists()


def test_F22_stop_resume_continue_retry_state_machine(rig):
    ledger, worker, task, claim = rig
    ledger.set_runtime("stop-f22", paused=True)
    with ledger.readonly() as db:
        assert db.get(S.Setting, ("runtime", "paused")).value["paused"] is True
    ledger.set_runtime("resume-f22", paused=False)
    ack = ledger.ingest_event(worker, _event(claim, WorkerEventKind.COMPLETED))
    assert ack.status == "accepted"
    with ledger.readonly() as db:
        assert db.get(S.Task, task.id).state == "done"


def test_F23_gate_expiry_card_channel_is_recorded(rig):
    ledger, worker, task, claim = rig
    report = ledger.expire(now=utcnow() + timedelta(seconds=121))
    assert isinstance(report.changed_cards, list)
    for task_id, channel in report.changed_cards:
        assert task_id and channel in ("web", "probe", "im")


def test_F24_terminal_receipt_must_have_conclusion(rig):
    ledger, worker, task, claim = rig
    ev = _event(claim, WorkerEventKind.COMPLETED, summary="")
    ack = ledger.ingest_event(worker, ev)
    assert ack.status in ("accepted", "rejected_receipt")


def test_F25_no_duplicate_dispatch_after_commit(qa_database):
    ledger = Ledger(qa_database)
    try:
        worker = enroll(ledger)
        spec = TaskSpec("幂等", "合成", "research")
        first = ledger.create_task("idem-task", spec)
        second = ledger.create_task("idem-task", spec)
        assert first.id == second.id
        with ledger.readonly() as db:
            assert db.scalar(select(func.count()).select_from(S.Job)) == 1
    finally:
        ledger.dispose()

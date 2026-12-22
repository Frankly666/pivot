"""10 database/transaction invariants on real PostgreSQL, concurrency via barriers."""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from pivot_ledger import Ledger, TaskSpec, WorkerEventKind, WorkerEventV2, schema as S
from pivot_ledger.types import utcnow

from .conftest import enroll


def _completed(claim):
    return WorkerEventV2(event_id="evt_" + claim.job_id, job_id=claim.job_id,
                         fencing_token=claim.envelope["fencing_token"], kind=WorkerEventKind.COMPLETED,
                         occurred_at=utcnow(), summary="已完成合成核对",
                         detail={"headline": "已完成合成核对", "points": ["实测"], "risks": [],
                                 "changed_files": 1}, lease_token=claim.lease_token)


@pytest.fixture()
def populated(qa_database):
    ledger = Ledger(qa_database, pool_size=8)
    worker = enroll(ledger, labels={"coordinator_v1": True})
    tasks = [ledger.create_task(f"inv{i}", TaskSpec("不变量", "合成", "research")) for i in range(10)]
    yield ledger, worker, tasks
    ledger.dispose()


def check_invariants(db):
    """Ten explicit invariants over the nine-table ledger."""
    jobs = list(db.scalars(select(S.Job)))
    tasks = {t.id: t for t in db.scalars(select(S.Task))}
    events = list(db.scalars(select(S.Event)))
    gates = list(db.scalars(select(S.Gate)))
    messages = list(db.scalars(select(S.Message)))
    results = {}
    results["I1_job_task_fk"] = all(j.task_id in tasks for j in jobs)
    results["I2_unique_job_id"] = len({j.id for j in jobs}) == len(jobs)
    results["I3_unique_event_id"] = len({e.id for e in events}) == len(events)
    results["I4_event_job_consistent"] = all(e.job_id is None or any(j.id == e.job_id for j in jobs) for e in events)
    results["I5_at_most_one_leased_per_task"] = all(
        sum(j.state == "leased" for j in jobs if j.task_id == tid) <= 1 for tid in tasks)
    results["I6_gate_task_fk"] = all(g.task_id is None or g.task_id in tasks for g in gates)
    results["I7_no_open_gate_on_done_task"] = all(
        tasks[g.task_id].state not in ("done", "cancelled") for g in gates
        if g.state == "open" and g.task_id in tasks)
    results["I8_fencing_token_positive"] = all((j.fencing_token or 0) >= 1 for j in jobs)
    results["I9_message_id_unique"] = len({m.id for m in messages}) == len(messages)
    results["I10_no_lease_without_hash"] = all(
        j.state != "leased" or (j.lease_token_hash and j.lease_until and j.worker_id) for j in jobs)
    return results


def test_invariants_hold_after_concurrent_claim_commit(populated):
    ledger, worker, tasks = populated
    barrier = threading.Barrier(8)

    def claim(_):
        barrier.wait(timeout=10)
        return ledger.claim_job(worker, 1)

    with ThreadPoolExecutor(max_workers=8) as pool:
        claims = list(pool.map(claim, range(8)))
    successful = [c for c in claims if c.job_id]
    assert len({c.job_id for c in successful}) == len(successful)
    with ledger.readonly() as db:
        assert all(check_invariants(db).values())

    for c in successful:
        ledger.ingest_event(worker, _completed(c))
    with ledger.readonly() as db:
        assert all(check_invariants(db).values())


def test_invariants_hold_after_expiry_and_gate_resolution(populated):
    ledger, worker, tasks = populated
    claim = ledger.claim_job(worker, 1)
    ledger.expire(now=utcnow() + timedelta(seconds=121))
    with ledger.readonly() as db:
        assert all(check_invariants(db).values())
    gate = ledger.open_gate(tasks[0].id, "clarify", {"question": "合成?"}, key="inv-gate")
    ledger.resolve_gate("inv-answer", gate.id, "user", "answer", "合成答案")
    with ledger.readonly() as db:
        assert all(check_invariants(db).values())


@pytest.mark.parametrize("repeat", range(20))
def test_invariants_hold_under_20_barrier_cycles(qa_database, repeat):
    ledger = Ledger(qa_database, pool_size=8)
    try:
        worker = enroll(ledger, labels={"coordinator_v1": True})
        ledger.create_task(f"cycle{repeat}", TaskSpec("循环", "合成", "research"))
        barrier = threading.Barrier(4)

        def contend(i):
            barrier.wait(timeout=10)
            if i == 0:
                return ledger.claim_job(worker, 1).job_id
            if i == 1:
                return ledger.expire()
            if i == 2:
                return ledger.project("user:primary").session_id
            return ledger.accept_message("user:primary", f"m{repeat}_{i}", "合成", channel="web").id

        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(contend, range(4)))
        with ledger.readonly() as db:
            assert all(check_invariants(db).values())
    finally:
        ledger.dispose()

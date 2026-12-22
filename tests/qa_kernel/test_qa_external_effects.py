"""C: countable real side-effect service across readonly/worktree/external tiers."""
from __future__ import annotations

import pytest
from sqlalchemy import select

from pivot_ledger import Ledger, TaskSpec, WorkerEventKind, WorkerEventV2, schema as S
from pivot_ledger.jobs import spawn
from pivot_ledger.types import utcnow

from .conftest import enroll
from .external_counter import Service, post


@pytest.mark.parametrize("access", ["readonly", "worktree", "external"])
def test_side_effect_service_counts_once_per_explicit_call(qa_database, access):
    """The external service is real HTTP on loopback; no mock of the side effect."""
    service = Service()
    try:
        assert post(service.url, access)["count"] == 1
        assert post(service.url, access)["count"] == 2
        assert service.counts == {access: 2}
        ledger = Ledger(qa_database)
        try:
            worker = enroll(ledger, labels={"coordinator_v1": True})
            task = ledger.create_task("effect", TaskSpec("副作用", "合成", "research", access=access,
                                                         requires=("coordinator_v1",)))
            with ledger.readonly() as db:
                assert db.get(S.Task, task.id).access == access
            claim = ledger.claim_job(worker, 1)
            if access in ("external", "worktree"):
                assert claim.job_id is None  # approval gate / pinned repo required
            else:
                assert claim.job_id
            assert service.counts[access] == 2  # ledger never invokes the external service
        finally:
            ledger.dispose()
    finally:
        service.close()


def test_uncertain_write_does_not_repeat_external_call(qa_database):
    """D: a lost receipt holds the card until human verification; side effect counted once."""
    from pivot_ledger.guard import RETRY_CONFIRMED

    service = Service()
    try:
        assert post(service.url, "publish")["count"] == 1
        ledger = Ledger(qa_database)
        try:
            worker = enroll(ledger, labels={"coordinator_v1": True})
            task = ledger.create_task("unclear", TaskSpec("外部", "合成", "external-publish",
                                                          access="external", coordinated=True))
            with ledger._tx() as db:
                row = db.get(S.Task, task.id, with_for_update=True)
                job = spawn(db, row, dict(step_id="write", role_label="写", goal="publish"), "t", 0)
                row.handled_version = row.wake_version
            with ledger.readonly() as db:
                gate = db.scalar(select(S.Gate).where(S.Gate.job_id == job.id))
            ledger.resolve_gate("approve", gate.id, "user", "approve")
            lease = ledger.claim_job(worker, 1)
            assert lease.job_id == job.id
            ledger.expire(now=utcnow() + __import__("datetime").timedelta(seconds=121))
            with ledger.readonly() as db:
                verify = db.scalar(select(S.Gate).where(S.Gate.task_id == task.id,
                                                        S.Gate.state == "open", S.Gate.kind == "clarify"))
                assert verify.payload.get("verify_effect") is True
                assert db.get(S.Task, task.id).state == "waiting"
            ledger.resolve_gate("verified", verify.id, "user", "answer", RETRY_CONFIRMED)
            assert service.counts["publish"] == 1
        finally:
            ledger.dispose()
    finally:
        service.close()

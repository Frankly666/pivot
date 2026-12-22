"""Minimal independent regressions for the four new backend failures + real-PG invariants."""
from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

from pivot_ledger import Ledger, LedgerError, TaskSpec, schema as S
from pivot_ledger.types import utcnow


def test_daily_apply_replay_returns_original_result(qa_database):
    """E: after an 'applying' claim, a second identical apply must not re-run the operation
    and must observe the original result, not a permanent 409."""
    from pivot_app import daily_config
    from pivot_app.sse import EventBus

    ledger, bus = Ledger(qa_database), EventBus()
    sid = "daily:" + uuid.uuid4().hex
    started, resume = Event(), Event()
    calls = []
    ctx = {"ledger": ledger, "bus": bus}
    blocks = [dict(kind="config_proposal", action="setup_local_worker", id=pid, status="pending",
                   summary="原提议", sha256="test") for pid in ("a", "b", "c")]

    def execute(ctx, block):
        calls.append(block["id"])
        started.set()
        assert resume.wait(5)
        return "已接入"

    def apply(pid):
        return daily_config._apply_once(ctx, sid, pid, execute=execute)

    try:
        with ledger._tx() as db:
            db.add(S.Message(id="proposals", role="assistant", session_id=sid, channel="web",
                             client_message_id="agent", status="done", created_at=utcnow(), blocks=blocks))
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(apply, "a")
            assert started.wait(5)
            with pytest.raises(LedgerError, match="核对"):
                apply("a")
            try:
                with pytest.raises(LedgerError, match="核对"):
                    daily_config.dismiss_proposal(ledger, bus, SimpleNamespace(), sid, "a")
                daily_config.dismiss_proposal(ledger, bus, SimpleNamespace(), sid, "b")
            finally:
                resume.set()
            result = future.result()
        assert result["status"] == "applied" and result["result"] == "已接入"
        replay = apply("a")
        assert replay["status"] == "applied" and replay["result"] == result["result"]
        assert calls == ["a"]
        with ledger.readonly() as db:
            stored = db.get(S.Message, "proposals").blocks
        assert [b["status"] for b in stored] == ["applied", "dismissed", "pending"]
        assert stored[0]["summary"] == "原提议"
    finally:
        ledger.dispose()


def test_daily_apply_keeps_uncertain_after_lost_response(qa_database):
    """E: a lost external response is never silently claimed as applied or re-executed."""
    from pivot_app import daily_config
    from pivot_app.sse import EventBus

    ledger, bus = Ledger(qa_database), EventBus()
    sid = "daily:" + uuid.uuid4().hex
    ctx = {"ledger": ledger, "bus": bus}
    blocks = [dict(kind="config_proposal", action="setup_local_worker", id="c", status="pending",
                   summary="原提议", sha256="test")]
    calls = []

    def execute(ctx, block):
        calls.append(block["id"])
        raise TimeoutError("lost setup response")

    try:
        with ledger._tx() as db:
            db.add(S.Message(id="proposals", role="assistant", session_id=sid, channel="web",
                             client_message_id="agent", status="done", created_at=utcnow(), blocks=blocks))
        with pytest.raises(TimeoutError):
            daily_config._apply_once(ctx, sid, "c", execute=execute)
        with pytest.raises(LedgerError, match="核对"):
            daily_config._apply_once(ctx, sid, "c", execute=execute)
        assert calls == ["c"]
        with ledger.readonly() as db:
            assert db.get(S.Message, "proposals").blocks[0]["status"] == "uncertain"
    finally:
        ledger.dispose()


@pytest.mark.parametrize("repeat", range(20))
def test_resolve_gate_same_decision_id_concurrent_replay(qa_database, repeat):
    """F: same command id from two threads must resolve once, and identical replay must
    return the same result. Divergent answers under the same id must be refused."""
    ledger = Ledger(qa_database)
    try:
        task = ledger.create_task("c" + str(repeat), TaskSpec("审批", "目标", "research", access="external"))
        with ledger.readonly() as db:
            gid = db.scalar(select(S.Gate.id).where(S.Gate.task_id == task.id))

        def approve(_):
            return ledger.resolve_gate("one-decision", gid, "user", "approve", "go")

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(approve, range(2)))
        assert results[0] == results[1] and results[0].status == "resolved"
        assert ledger.resolve_gate("one-decision", gid, "user", "approve", "go") == results[0]
        for decision, note in (("approve", "different"), ("reject", "go")):
            with pytest.raises(LedgerError) as exc:
                ledger.resolve_gate("one-decision", gid, "user", decision, note)
            assert exc.value.code == "decision_conflict"
        with ledger.readonly() as db:
            assert db.scalar(select(func.count()).select_from(S.Gate).where(
                S.Gate.task_id == task.id, S.Gate.state == "resolved")) == 1
    finally:
        ledger.dispose()


def test_message_idempotency_barrier(qa_database):
    """A/DB: 20 concurrent identical post_message receipts must create exactly one row."""
    ledger = Ledger(qa_database)
    try:
        def accept(_):
            return ledger.accept_message_with_receipt("user:primary", "same-id", "合成消息", channel="web")

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(accept, range(20)))
        assert sum(not r.duplicate for r in results) == 1
        with ledger.readonly() as db:
            assert db.scalar(select(func.count()).select_from(S.Message).where(
                S.Message.client_message_id == "same-id")) == 1
    finally:
        ledger.dispose()

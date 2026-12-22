"""Tests for pivot_ledger: 9 tables, 8-step guard, placement, redaction, and pure projection."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import timedelta

import pytest
from sqlalchemy import event, func, select, text
from sqlalchemy.exc import IntegrityError

from pivot_ledger import Ledger, LedgerError, RedactionError, TaskSpec, WorkerEventKind, WorkerEventV2
import pivot_ledger.api as ledger_api
from pivot_ledger import schema as S
from pivot_ledger.types import utcnow


@contextmanager
def _after_sql(ledger: Ledger, predicate, callback):
    fired = []

    def after_cursor_execute(conn, cursor, statement, parameters, context, executemany):
        if not fired and predicate(statement):
            fired.append(True)
            callback()

    event.listen(ledger._engine, "after_cursor_execute", after_cursor_execute)
    try:
        yield fired
    finally:
        event.remove(ledger._engine, "after_cursor_execute", after_cursor_execute)


def _enroll(ledger: Ledger, name: str = "w1", labels: dict | None = None, cap: int = 2) -> str:
    code = ledger.create_join_code(ttl_s=300, uses=5)
    cred = ledger.enroll(code, name, {"os": "linux", "git": "1", "executor:claude-code": "fake-1.0", **(labels or {})}, cap)
    return cred.worker_id


def test_redaction_fail_closed(database: str):
    ledger = Ledger(database)
    try:
        with pytest.raises(RedactionError):
            ledger.accept_message("user:primary", "m1", "-----BEGIN RSA PRIVATE KEY-----\nabc", channel="web")
        with pytest.raises(RedactionError):
            ledger.accept_message("user:primary", "m2", "def foo():\n    pass", channel="web")
        msg = ledger.accept_message("user:primary", "m3", "token=secret123456789", channel="web")
        assert msg.text == "token=secret123456789"
        msg2 = ledger.accept_message("user:primary", "m4", "Bearer abcdefghijklmnop", channel="web")
        assert "[REDACTED]" in msg2.text
    finally:
        ledger.dispose()


@pytest.mark.parametrize("sample", [
    "FOO=1\nBAR=2\nBAZ=3",
    "API_HOST=x\nDB_USER=y\nDB_PASS=z",
    "export KEY_ONE=val1\nexport KEY_TWO=val2\nexport KEY_THREE=val3",
    "FOO = 1\nBAR = 2\nBAZ = 3",
])
def test_redaction_blocks_multiline_env_blocks(sample: str):
    from pivot_ledger.redact import redact_text

    with pytest.raises(RedactionError, match="env_block"):
        redact_text(sample)


@pytest.mark.parametrize("sample", [
    "A=14，B=21，C=10",
    "A=14 B=21 C=10",
    "X=1\nY=2\nZ=3",
    "FOO=a BAR=b BAZ=c",
])
def test_redaction_allows_short_assignments(sample: str):
    from pivot_ledger.redact import redact_text

    assert redact_text(sample) == sample


def test_guard_every_rejection_and_fencing_before_terminal(database: str):
    ledger = Ledger(database)
    try:
        wid = _enroll(ledger)
        other_wid = _enroll(ledger, name="w2")
        ledger.accept_message("user:primary", "c1", "run", channel="web")
        t = ledger.create_task("k1", TaskSpec(title="调研", goal="做调研", plugin="research", access="readonly"))
        claim = ledger.claim_job(wid, 1)
        assert claim.job_id and claim.lease_token
        fencing = claim.envelope["fencing_token"]

        # 1. bad schema
        r_schema = ledger.ingest_event(wid, {"event_id": "e_bad", "bad": True})
        assert r_schema.status == "rejected_schema"
        # 2. identity mismatch
        ev_bad_id = WorkerEventV2(
            event_id="e_id", job_id=claim.job_id, fencing_token=fencing,
            kind=WorkerEventKind.PROGRESS, occurred_at=utcnow(), summary="ok", lease_token=claim.lease_token,
        )
        assert ledger.ingest_event(other_wid, ev_bad_id).status == "rejected_identity"
        # 3. stale fencing
        ev_stale = WorkerEventV2(
            event_id="e_stale", job_id=claim.job_id, fencing_token=fencing - 1,
            kind=WorkerEventKind.PROGRESS, occurred_at=utcnow(), summary="stale", lease_token=claim.lease_token,
        )
        assert ledger.ingest_event(wid, ev_stale).status == "rejected_stale_fencing"
        # 4. paused rejects event
        ledger.set_runtime("cmd_p1", paused=True)
        ev_paused = WorkerEventV2(
            event_id="e_paused", job_id=claim.job_id, fencing_token=fencing,
            kind=WorkerEventKind.PROGRESS, occurred_at=utcnow(), summary="paused", lease_token=claim.lease_token,
        )
        assert ledger.ingest_event(wid, ev_paused).status == "rejected_paused"
        ledger.set_runtime("cmd_p2", paused=False)
        # 5. complete then stale fencing MUST beat terminal (receipt must carry a real conclusion)
        ev_ok = WorkerEventV2(
            event_id="e_done", job_id=claim.job_id, fencing_token=fencing,
            kind=WorkerEventKind.COMPLETED, occurred_at=utcnow(), summary="已检查 3 项，无异常", lease_token=claim.lease_token,
        )
        assert ledger.ingest_event(wid, ev_ok).status == "accepted"
        assert ledger.ingest_event(wid, ev_ok).status == "duplicate"
        ev_stale_after_term = WorkerEventV2(
            event_id="e_stale2", job_id=claim.job_id, fencing_token=fencing - 1,
            kind=WorkerEventKind.PROGRESS, occurred_at=utcnow(), summary="old", lease_token=claim.lease_token,
        )
        assert ledger.ingest_event(wid, ev_stale_after_term).status == "rejected_stale_fencing"
        ev_term = WorkerEventV2(
            event_id="e_term", job_id=claim.job_id, fencing_token=fencing,
            kind=WorkerEventKind.PROGRESS, occurred_at=utcnow(), summary="late", lease_token=claim.lease_token,
        )
        assert ledger.ingest_event(wid, ev_term).status == "rejected_terminal"
    finally:
        ledger.dispose()


def test_concurrent_claim_only_one_wins(database: str):
    ledger = Ledger(database, pool_size=8)
    try:
        w1 = _enroll(ledger, "w1")
        w2 = _enroll(ledger, "w2")
        ledger.create_task("k_conc", TaskSpec(title="并发", goal="测试", plugin="research", access="readonly"))
        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(ledger.claim_job, w1, 1)
            f2 = pool.submit(ledger.claim_job, w2, 1)
            r1, r2 = f1.result(), f2.result()
        winners = [r for r in (r1, r2) if r.job_id is not None]
        assert len(winners) == 1
    finally:
        ledger.dispose()


def test_idempotency_expiry_and_no_cascade(database: str):
    ledger = Ledger(database)
    try:
        wid = _enroll(ledger)
        t1 = ledger.create_task("k_idem", TaskSpec(title="上游", goal="g1", plugin="research", access="readonly"))
        t1_dup = ledger.create_task("k_idem", TaskSpec(title="上游", goal="g1", plugin="research", access="readonly"))
        assert t1.id == t1_dup.id
        t2 = ledger.create_task("k_down", TaskSpec(title="下游", goal="g2", plugin="research", access="readonly", after_task=t1.id))
        c = ledger.claim_job(wid, 1)
        assert c.task_id == t1.id
        # Force lease expiry in the future
        rep = ledger.expire(utcnow() + timedelta(minutes=5))
        assert rep.expired_leases == 1
        # Claim again after the persisted backoff and fail terminally without cascading into another task
        c2 = ledger.claim_job(wid, 1, now=utcnow() + timedelta(minutes=5, seconds=31))
        assert c2.job_id and c2.envelope["fencing_token"] > c.envelope["fencing_token"]
        ev_fail = WorkerEventV2(
            event_id="e_fail", job_id=c2.job_id, fencing_token=c2.envelope["fencing_token"],
            kind=WorkerEventKind.TERMINAL_FAILURE, occurred_at=utcnow(), summary="失败", lease_token=c2.lease_token,
        )
        assert ledger.ingest_event(wid, ev_fail).status == "accepted"
        with ledger.readonly() as db:
            st = db.execute(text("SELECT state FROM tasks WHERE id = :id"), {"id": t2.id}).scalar_one()
            assert st == "queued"
            assert db.get(S.Task,t1.id).state == "failed"
    finally:
        ledger.dispose()


def test_pure_projection_constant_length_and_no_detail(database: str):
    ledger = Ledger(database)
    try:
        ledger.accept_message("user:primary", "m_proj", "看下上次那个任务", channel="web")
        wid = _enroll(ledger)
        secret_detail_marker = "SECRET_DETAIL_NEVER_IN_PROMPT_XYZ"
        # Create 1000 tasks (995 done + 5 active) via direct ledger API + fast SQL bulk for scale
        for i in range(5):
            ledger.create_task(f"act_{i}", TaskSpec(title=f"活跃{i}", goal=f"目标{i}", plugin="research", access="readonly"))
        with ledger._tx() as db:
            now = utcnow()
            for i in range(995):
                tid = f"tsk_bulk_{i}"
                db.execute(
                    text(
                        "INSERT INTO tasks (id, session_id, state, plugin, access, priority, goal, latest_result, artifacts, iteration, created_at, updated_at) "
                        "VALUES (:id, 'user:primary', 'done', 'research', 'readonly', 2, :g, :r, '[]'::jsonb, 1, :t, :t)"
                    ),
                    {"id": tid, "g": f"历史任务{i}", "r": f"结论{i}", "t": now - timedelta(minutes=i + 1)},
                )
                db.execute(
                    text(
                        "INSERT INTO events (id, task_id, kind, notify, summary, detail, actor, occurred_at, ingested_at) "
                        "VALUES (:eid, :tid, 'completed', false, '完成', CAST(:det AS jsonb), 'w1', :t, :t)"
                    ),
                    {"eid": f"evt_b_{i}", "tid": tid, "det": f'{{"headline":"{secret_detail_marker}"}}', "t": now},
                )
        p1 = ledger.project("user:primary", budget=8000)
        p2 = ledger.project("user:primary", budget=8000)
        assert p1.text == p2.text
        assert len(p1.text) <= 8000
        assert p1.active_count == 5
        assert p1.done_count == 10
        assert secret_detail_marker not in p1.text
    finally:
        ledger.dispose()


def test_external_requires_approval_gate_and_rejects_invalid_decision(database: str):
    ledger = Ledger(database)
    try:
        wid = _enroll(ledger)
        t = ledger.create_task("k_ext", TaskSpec(title="发PR", goal="开外部PR", plugin="code-change", access="external"))
        assert t.state == "waiting"
        assert ledger.claim_job(wid, 1).job_id is None
        with ledger.readonly() as db:
            gid = db.execute(text("SELECT id FROM gates WHERE task_id = :id"), {"id": t.id}).scalar_one()
        with pytest.raises(LedgerError):
            ledger.resolve_gate("dec_bad", gid, "user", "accept")
        res = ledger.resolve_gate("dec_ok", gid, "user", "approve")
        assert res.task and res.task.state == "queued"
        assert ledger.claim_job(wid, 1).job_id is not None
    finally:
        ledger.dispose()


def test_progress_headline_reaches_wall_but_heartbeat_does_not(database: str):
    ledger = Ledger(database)
    try:
        wid = _enroll(ledger)
        t = ledger.create_task("k_wall", TaskSpec(title="调研", goal="做调研", plugin="research", access="readonly"))
        claim = ledger.claim_job(wid, 1)
        assert claim.job_id and claim.lease_token
        fencing = claim.envelope["fencing_token"]

        def event(eid: str, kind: WorkerEventKind, headline: str) -> WorkerEventV2:
            return WorkerEventV2(
                event_id=eid, job_id=claim.job_id, fencing_token=fencing, kind=kind, occurred_at=utcnow(),
                summary=headline, detail={"headline": headline, "points": [], "risks": []}, lease_token=claim.lease_token,
            )

        def wall() -> tuple[str, str | None]:
            with ledger.readonly() as db:
                return db.execute(text("SELECT state, latest_result FROM tasks WHERE id = :id"), {"id": t.id}).one()

        assert ledger.ingest_event(wid, event("e_hb", WorkerEventKind.HEARTBEAT, "心跳")).status == "accepted"
        assert wall() == ("working", None)
        assert ledger.ingest_event(wid, event("e_pg", WorkerEventKind.PROGRESS, "已扫描 12 个文件，未见异常")).status == "accepted"
        assert wall() == ("working", "已扫描 12 个文件，未见异常")
        assert ledger.ingest_event(wid, event("e_hb2", WorkerEventKind.HEARTBEAT, "心跳")).status == "accepted"
        assert wall() == ("working", "已扫描 12 个文件，未见异常")
    finally:
        ledger.dispose()


def test_accept_message_rechecks_owner_after_locks_and_flushes(database: str):
    ledger = Ledger(database)
    try:
        allowed = [True]

        def check_owner():
            if not allowed[0]:
                raise LedgerError("owner_expired", "主人会话已失效。", status=403)

        def expire():
            allowed[0] = False

        with _after_sql(ledger, lambda sql: "pg_advisory_xact_lock" in sql, expire) as fired:
            with pytest.raises(LedgerError) as exc:
                ledger.accept_message_with_receipt(
                    "user:primary", "fresh-session-lock", "hello", channel="web", check_owner=check_owner)
        assert exc.value.status == 403 and fired == [True]

        allowed[0] = True
        with _after_sql(ledger, lambda sql: "FROM messages" in sql and "FOR UPDATE" in sql, expire) as fired:
            with pytest.raises(LedgerError) as exc:
                ledger.accept_message_with_receipt(
                    "user:primary", "fresh-message-lock", "hello", channel="web", check_owner=check_owner)
        assert exc.value.status == 403 and fired == [True]

        allowed[0] = True
        with _after_sql(ledger, lambda sql: "INSERT INTO idempotency" in sql, expire) as fired:
            with pytest.raises(LedgerError) as exc:
                ledger.accept_message_with_receipt(
                    "user:primary", "fresh-commit-boundary", "hello", channel="web", check_owner=check_owner)
        assert exc.value.status == 403 and fired == [True]

        with ledger.readonly() as db:
            assert db.scalar(select(func.count()).select_from(S.Message)) == 0
            assert db.scalar(select(func.count()).select_from(S.Idempotency)) == 0
            assert db.scalar(select(func.count()).select_from(S.Session)) == 0

        original = ledger.accept_message_with_receipt("user:primary", "replay-lock", "hello", channel="web")
        assert original.duplicate is False
        allowed[0] = True
        with _after_sql(ledger, lambda sql: "FROM messages" in sql and "FOR UPDATE" in sql, expire) as fired:
            with pytest.raises(LedgerError) as exc:
                ledger.accept_message_with_receipt(
                    "user:primary", "replay-lock", "hello", channel="web", check_owner=check_owner)
        assert exc.value.status == 403 and fired == [True]

        replay = ledger.accept_message_with_receipt("user:primary", "replay-lock", "hello", channel="web")
        assert replay.duplicate is True
        assert replay.view.id == original.view.id and replay.view.turn_id == original.view.turn_id
        public = ledger.accept_message("user:primary", "replay-lock", "hello", channel="web")
        assert public.id == original.view.id
        with ledger.readonly() as db:
            assert db.scalar(select(func.count()).select_from(S.Message).where(
                S.Message.session_id == "user:primary")) == 1
            assert db.scalar(select(func.count()).select_from(S.Idempotency)) == 1
    finally:
        ledger.dispose()


def test_accept_message_conflict_recovery_rechecks_owner_after_message_lock(database: str, monkeypatch):
    ledger = Ledger(database)
    try:
        original = ledger.accept_message_with_receipt("user:primary", "conflict-lock", "hello", channel="web")
        assert original.duplicate is False

        def raise_conflict(*args, **kwargs):
            raise IntegrityError("INSERT INTO messages", {}, RuntimeError("duplicate"))

        monkeypatch.setattr(ledger_api, "accept_message_in_tx", raise_conflict)
        allowed = [True]

        def check_owner():
            if not allowed[0]:
                raise LedgerError("owner_expired", "主人会话已失效。", status=403)

        recovered = ledger.accept_message_with_receipt(
            "user:primary", "conflict-lock", "hello", channel="web", check_owner=check_owner)
        assert recovered.duplicate is True
        assert recovered.view.id == original.view.id and recovered.view.turn_id == original.view.turn_id

        allowed[0] = True
        with _after_sql(ledger, lambda sql: "FROM messages" in sql and "FOR UPDATE" in sql,
                        lambda: allowed.__setitem__(0, False)) as fired:
            with pytest.raises(LedgerError) as exc:
                ledger.accept_message_with_receipt(
                    "user:primary", "conflict-lock", "hello", channel="web", check_owner=check_owner)
        assert exc.value.status == 403 and fired == [True]
        with ledger.readonly() as db:
            assert db.scalar(select(func.count()).select_from(S.Message).where(
                S.Message.session_id == "user:primary")) == 1
            assert db.scalar(select(func.count()).select_from(S.Idempotency)) == 1
    finally:
        ledger.dispose()


def test_claim_skips_incompatible_window_and_does_not_wake_other_pollers(database):
    from unittest.mock import Mock
    from pivot_ledger.inbox import schedule_wakes
    ledger = Ledger(database)
    try:
        worker = _enroll(ledger)
        for i in range(21):
            ledger.create_task(f"offline_{i}", TaskSpec("offline", "goal", "research",
                               requires=("os=linux",), executor="offline", priority=0))
        task = ledger.create_task("eligible", TaskSpec("eligible", "goal", "research", priority=1))
        ledger.set_runtime("pause", paused=True)
        ledger._notify_workers = Mock()
        for _ in range(4):
            assert ledger.claim_job(worker, 1).job_id is None
        assert not schedule_wakes(ledger)
        ledger._notify_workers.assert_not_called()
        ledger.set_runtime("unpause", paused=False)
        ledger._notify_workers.assert_called_once()
        assert ledger.claim_job(worker, 1).task_id == task.id
        assert not ledger.claim_job(worker, 1).job_id
        ledger._notify_workers.assert_called_once()
        with ledger.readonly() as db:
            assert db.scalar(select(func.count()).select_from(S.Job).where(S.Job.state == "pending")) == 21
    finally:
        ledger.dispose()


def test_expired_gate_cannot_be_resolved_before_sweep(database):
    ledger = Ledger(database)
    try:
        task = ledger.create_task("deadline", TaskSpec("publish", "publish", "research", access="external"))
        with ledger._tx() as db:
            gate = db.scalar(select(S.Gate).where(S.Gate.task_id == task.id))
            gate.expires_at = utcnow() - timedelta(seconds=1)
        with pytest.raises(LedgerError) as exc:
            ledger.resolve_gate("late", gate.id, "user", "approve")
        assert exc.value.code == "gate_expired"
        assert ledger.expire().expired_gates == 1
        with ledger.readonly() as db:
            assert db.get(S.Gate, gate.id).state == "cancelled"
            assert db.get(S.Task, task.id).state == "cancelled"
    finally:
        ledger.dispose()


def test_gate_replay_is_bound_to_answer_under_concurrency(database):
    ledger = Ledger(database)
    try:
        task = ledger.create_task("replay", TaskSpec("publish", "publish", "research", access="external"))
        with ledger.readonly() as db:
            gid = db.scalar(select(S.Gate.id).where(S.Gate.task_id == task.id))

        def approve(_):
            return ledger.resolve_gate("one-decision", gid, "user", "approve", "go")

        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = pool.map(approve, range(2))
        assert first == second and first.status == "resolved"
        for decision, note in [("approve", "different"), ("reject", "go")]:
            with pytest.raises(LedgerError) as exc:
                ledger.resolve_gate("one-decision", gid, "user", decision, note)
            assert exc.value.code == "decision_conflict"
    finally:
        ledger.dispose()

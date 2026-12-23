"""Tests for the Pivot Microkernel Host: EffectScope, PluginHost, Waterfall, ExecutorCatalog, and ReceiptPolicy."""

from __future__ import annotations

import asyncio
from pathlib import Path
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from pivot_app import AppSettings, create_app
from pivot_app.executor_catalog import DEFAULT_EXECUTORS, ExecutorCatalog, ExecutorSpec
from pivot_app.host import EffectScope, PluginHost


async def test_effect_scope_unwinds_in_lifo_order_and_stops_tasks_on_error():
    events: list[str] = []
    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def worker():
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.set()
            events.append("task_cancelled")
            raise

    with pytest.raises(RuntimeError, match="boom"):
        async with EffectScope("test") as scope:
            scope.effect(lambda: events.append("first"), label="first")
            scope.spawn("bg", worker)
            await started.wait()
            scope.effect(lambda: events.append("last"), label="last")
            assert scope.active_tasks == ("bg",)
            raise RuntimeError("boom")

    assert cancelled.is_set()
    assert events == ["last", "task_cancelled", "first"]


async def test_plugin_host_topological_mount_waterfall_and_rollback():
    log: list[str] = []

    class BasePlugin:
        name = "base"
        requires = ()
        provides = ("greeting",)

        def setup(self, host: PluginHost, scope: EffectScope) -> None:
            host.provide("greeting", "hello", scope=scope, dispose=lambda: log.append("dispose:base"))
            host.waterfall("transform", lambda val, nxt: f"base({nxt(val)})", priority=10, plugin=self.name, scope=scope)
            log.append("setup:base")

    class ChildPlugin:
        name = "child"
        requires = ("base", "greeting")

        def setup(self, host: PluginHost, scope: EffectScope) -> None:
            prefix = host.service("greeting")
            host.waterfall("transform", lambda val, nxt: nxt(f"{prefix}:{val}"), priority=20, plugin=self.name, scope=scope)
            scope.effect(lambda: log.append("dispose:child"), label="child")
            log.append("setup:child")

    host = PluginHost()
    order = host.mount_all([ChildPlugin(), BasePlugin()])
    assert order == ("base", "child")
    assert host.run_waterfall("transform", "world", lambda x: x.upper()) == "base(HELLO:WORLD)"

    await host.unmount("child")
    assert host.run_waterfall("transform", "world", lambda x: x.upper()) == "base(WORLD)"
    assert "dispose:child" in log

    await host.close()
    assert not host.has_service("greeting")
    assert log[-1] == "dispose:base"


def test_plugin_host_rolls_back_on_partial_mount_failure_and_rejects_cycles():
    cleaned: list[str] = []

    class Good:
        name = "good"
        requires = ()

        def setup(self, host: PluginHost, scope: EffectScope) -> None:
            host.provide("svc", 1, scope=scope, dispose=lambda: cleaned.append("good"))

    class Bad:
        name = "bad"
        requires = ("good",)

        def setup(self, host: PluginHost, scope: EffectScope) -> None:
            raise ValueError("broken plugin")

    host = PluginHost()
    with pytest.raises(ValueError, match="broken plugin"):
        host.mount_all([Good(), Bad()])
    assert cleaned == ["good"]
    assert not host.has_service("svc")
    assert host.mounted_plugins == ()

    class CycleA:
        name = "a"
        requires = ("b",)
        def setup(self, host, scope): pass

    class CycleB:
        name = "b"
        requires = ("a",)
        def setup(self, host, scope): pass

    with pytest.raises(ValueError, match="cyclic"):
        host.mount_all([CycleA(), CycleB()])


def test_executor_catalog_single_source_and_extensibility():
    assert DEFAULT_EXECUTORS.ids() == ("claude-code", "codex", "pi", "cursor")
    cat = ExecutorCatalog(DEFAULT_EXECUTORS._by_id.values() and tuple(DEFAULT_EXECUTORS._by_id.values()))
    cat.register(ExecutorSpec(
        id="dsh-headless",
        label="DeepSeek Harness",
        short_label="DSH",
        magpie_agent="dsh",
        cli_binary="dsh",
        version_cmd="dsh --version",
    ))
    assert "dsh-headless" in cat.ids()
    assert cat.labels()["dsh-headless"] == "DeepSeek Harness"
    assert cat.cli_binaries()["dsh-headless"] == "dsh"
    with pytest.raises(ValueError, match="duplicate"):
        cat.register(cat.get("dsh-headless"))  # type: ignore[arg-type]
    cat.unregister("dsh-headless")
    assert "dsh-headless" not in cat.ids()


def test_zero_kernel_edit_custom_feature_plugin_mounts_and_tears_down(database: str):
    """Proves a brand-new feature plugin mounts routes + supervised tasks cleanly into create_app."""
    lifecycle: list[str] = []

    class SampleExtension:
        name = "sample-ext"
        requires = ("app", "ledger")

        def setup(self, host: PluginHost, scope: EffectScope) -> None:
            app = host.service("app")

            @app.get("/api/ext/ping")
            def ping():
                return {"plugin": self.name, "mounted": list(host.mounted_plugins)}

            async def bg():
                lifecycle.append("bg_started")
                try:
                    await asyncio.Event().wait()
                except asyncio.CancelledError:
                    lifecycle.append("bg_stopped")
                    raise

            host.on_runtime(lambda rt: rt.spawn("sample-bg", bg), plugin=self.name, scope=scope)
            scope.effect(lambda: lifecycle.append("plugin_disposed"), label="sample-dispose")

    root = Path(__file__).resolve().parents[1]
    settings = replace(AppSettings.from_env(root_dir=root, database_url=database), use_fake_router=True)
    app = create_app(settings, extra_plugins=[SampleExtension()])
    with TestClient(app) as client:
        resp = client.get("/api/ext/ping")
        assert resp.status_code == 200
        body = resp.json()
        assert body["plugin"] == "sample-ext"
        assert {"core-loops", "feedback", "schedules", "sample-ext"} <= set(body["mounted"])
    assert "bg_started" in lifecycle
    assert "bg_stopped" in lifecycle
    assert "plugin_disposed" in lifecycle


def test_custom_receipt_policy_intercepts_ledger_without_modifying_kernel(database: str):
    """Proves Ledger accepts pluggable ReceiptPolicy without editing guard.py or coordination.py."""
    from pivot_ledger import Ledger, TaskSpec, WorkerEventV2
    from pivot_ledger.types import WorkerEventKind, utcnow

    seen: list[str] = []

    class StrictWordPolicy:
        def hold_review_revision(self, task):
            return None

        def check_receipt(self, db, job, task, summary, detail, artifacts, *, hold_review, base_error):
            seen.append(summary)
            if "FORBIDDEN_TOKEN" in summary:
                return "custom_policy_blocked"
            return base_error

        def evaluate_delivery(self, db, task, plan, successes, missing, *, hold_review, review_revision):
            return None

    ledger = Ledger(database, receipt_policy=StrictWordPolicy())
    try:
        code = ledger.create_join_code(ttl_s=600, uses=1)
        wid = ledger.enroll(code, "w1", {"os": "linux", "executor:claude-code": "1"}, 2).worker_id
        ledger.create_task("k1", TaskSpec("标题", "目标", "research"))
        claim = ledger.claim_job(wid, 1)
        assert claim.job_id
        ev = WorkerEventV2(
            event_id="evt_custom_pol_1",
            job_id=claim.job_id,
            fencing_token=claim.envelope["fencing_token"],
            kind=WorkerEventKind.COMPLETED,
            occurred_at=utcnow(),
            summary="包含 FORBIDDEN_TOKEN 的结论",
            detail={"headline": "测试结论", "points": ["点1"]},
            lease_token=claim.lease_token,
        )
        ack = ledger.ingest_event(wid, ev)
        assert ack.status == "rejected_receipt"
        assert ack.reason == "custom_policy_blocked"
        assert seen == ["包含 FORBIDDEN_TOKEN 的结论"]
    finally:
        ledger.dispose()


def test_claim_job_uses_inflight_partial_index_without_messages_seq_scan(database: str):
    """Proves Alembic 0005 partial index eliminates full Seq Scan on messages in claim_job."""
    from sqlalchemy import text
    from sqlalchemy.ext.compiler import compiles
    from sqlalchemy.sql.expression import ClauseElement, Executable
    from pivot_ledger import Ledger, schema as S
    from pivot_ledger.placement import _candidates
    from pivot_ledger.types import utcnow

    class _Explain(Executable, ClauseElement):
        inherit_cache = False

        def __init__(self, stmt):
            self.statement = stmt

    @compiles(_Explain, "postgresql")
    def _pg_explain(element, compiler, **kw):
        return "EXPLAIN (ANALYZE) " + compiler.process(element.statement, **kw)

    ledger = Ledger(database)
    try:
        now = utcnow()
        with ledger._tx() as db:
            db.add(S.Worker(
                id="wrk_idx", name="w1", labels={"os": "linux", "executor:claude-code": "1"},
                capacity=10, secret_hash="h", revoked=False, paused=False, last_seen_at=now, created_at=now,
            ))
            db.add_all([
                S.Task(id=f"tsk_{i:04d}", session_id="user:primary", state="queued", plugin="research",
                       access="readonly", priority=i % 4, goal=f"g{i}", created_at=now, updated_at=now, dispatch_spec={})
                for i in range(200)
            ])
            db.flush()
            db.add_all([
                S.Job(id=f"job_{i:04d}", task_id=f"tsk_{i:04d}", state="pending",
                      envelope={"goal": f"g{i}"}, requires=["os=linux", "executor:claude-code"],
                      idempotency_key=f"ik_{i}", available_at=now, created_at=now, updated_at=now)
                for i in range(200)
            ])
            db.add_all([
                S.Message(id=f"msg_{i:05d}", session_id="user:primary", task_id=f"tsk_{i % 200:04d}",
                          channel="web", client_message_id=f"cm_{i}", role="user", text="done",
                          status="done", created_at=now)
                for i in range(3000)
            ])
        with ledger._engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            conn.execute(text("ANALYZE messages"))
            conn.execute(text("ANALYZE tasks"))
            conn.execute(text("ANALYZE jobs"))
        stmt = _candidates("wrk_idx", now, False, {"os": "linux", "executor:claude-code": "1"}, None)
        with ledger._tx() as db:
            plan = "\n".join(db.execute(_Explain(stmt)).scalars().all())
        assert "ix_messages_task_inflight" in plan, plan
        assert "Seq Scan on messages" not in plan, plan
    finally:
        ledger.dispose()

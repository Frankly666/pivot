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


class _SampleDiscoveredPlugin:
    name = "sample-discovered"
    requires = ("user_router",)

    def setup(self, host: PluginHost, scope: EffectScope) -> None:
        router = host.service("user_router")

        @router.get("/ext/discovered")
        def _discovered():
            return {"ok": True, "source": "env"}


def test_discover_feature_plugins_and_host_introspection(database: str, tmp_path):
    """Proves third-party plugins load declaratively via AppSettings.feature_plugins with zero kernel edits."""
    from fastapi.testclient import TestClient
    from pivot_app.host import discover_feature_plugins
    from pivot_app.main import create_app
    from pivot_app.settings import AppSettings

    spec = f"{__name__}:_SampleDiscoveredPlugin"
    loaded = discover_feature_plugins((spec,))
    assert [p.name for p in loaded] == ["sample-discovered"]

    cfg = AppSettings(
        database_url=database,
        admin_token="t",
        model_gateway_url="http://127.0.0.1:9",
        model_api_key="k",
        router_model="fake/model",
        root_dir=Path(__file__).resolve().parents[1],
        artifacts_dir=tmp_path / "blobs",
        use_fake_router=True,
        feature_plugins=(spec,),
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        ext_resp = client.get("/api/v1/user/ext/discovered")
        assert ext_resp.status_code == 200
        assert ext_resp.json() == {"ok": True, "source": "env"}

        meta = client.get("/api/v1/user/host/plugins").json()
        mounted = {item["name"] for item in meta["plugins"]}
        assert {"core-loops", "executors", "capabilities", "takeover", "feedback", "schedules", "sample-discovered"} <= mounted


def test_host_receipt_policy_waterfall_and_turn_hooks(database: str, tmp_path):
    """Plugins intercept receipts and turn commits via PluginHost waterfalls without editing kernel."""
    from dataclasses import replace
    from fastapi.testclient import TestClient
    from pivot_app.main import create_app
    from pivot_app.settings import AppSettings
    from pivot_ledger.types import TaskSpec, WorkerEventKind, WorkerEventV2, utcnow

    post_events: list[dict] = []

    class _PolicyAndTurnPlugin:
        name = "policy-turn-interceptor"
        requires = ("ledger",)

        def setup(self, host: PluginHost, scope: EffectScope) -> None:
            def _block_secret_receipt(payload, nxt):
                if "SECRET_MARKER" in str(payload.get("summary", "")):
                    return "waterfall_blocked_secret"
                return nxt()

            def _tag_turn(payload, nxt):
                plan = payload["plan"]
                return replace(plan, reply=plan.reply + " [plugin-tagged]")

            host.waterfall("receipt/check", _block_secret_receipt, priority=10, plugin=self.name, scope=scope)
            host.waterfall("turn/pre-commit", _tag_turn, priority=10, plugin=self.name, scope=scope)
            host.on("turn/post-commit", lambda ev: post_events.append(ev), plugin=self.name, scope=scope)

    cfg = AppSettings(
        database_url=database,
        admin_token="t",
        model_gateway_url="http://127.0.0.1:9",
        model_api_key="k",
        router_model="fake/model",
        root_dir=Path(__file__).resolve().parents[1],
        artifacts_dir=tmp_path / "blobs",
        use_fake_router=True,
    )
    app = create_app(cfg, extra_plugins=(_PolicyAndTurnPlugin(),))
    with TestClient(app) as client:
        # 1) ReceiptPolicy waterfall intercepts worker receipt without modifying pivot_ledger.
        ledger = app.state.ledger
        code = ledger.create_join_code(ttl_s=600, uses=1)
        wid = ledger.enroll(code, "w1", {"os": "linux", "executor:claude-code": "1"}, 2).worker_id
        ledger.create_task("k_wf", TaskSpec("标题", "目标", "research"))
        claim = ledger.claim_job(wid, 1)
        ack = ledger.ingest_event(wid, WorkerEventV2(
            event_id="evt_wf_1", job_id=claim.job_id, fencing_token=claim.envelope["fencing_token"],
            kind=WorkerEventKind.COMPLETED, occurred_at=utcnow(),
            summary="包含 SECRET_MARKER 的回执", detail={"headline": "结论", "points": ["1"]},
            lease_token=claim.lease_token,
        ))
        assert ack.status == "rejected_receipt"
        assert ack.reason == "waterfall_blocked_secret"

        # 2) turn/pre-commit & turn/post-commit hooks run around real TurnRunner commit.
        import asyncio
        runner = app.state.runner
        msg = ledger.accept_message("user:primary", "cm_hook_1", "你好", channel="web")
        asyncio.run(runner.process(msg.turn_id, session_id="user:primary", channel="web"))
        assert len(post_events) >= 1
        assert post_events[-1]["turn_id"] == msg.turn_id
        msgs = client.get("/api/v1/user/messages").json()
        assistant_texts = [m["text"] for m in msgs if m["role"] == "assistant"]
        assert any("[plugin-tagged]" in t for t in assistant_texts)


def test_daily_proposal_reconcile_recovers_stuck_applying_and_uncertain(database: str, tmp_path):
    """Explicit owner reconciliation safely recovers stuck applying/uncertain Daily proposals."""
    from fastapi.testclient import TestClient
    from pivot_app.main import create_app
    from pivot_app.settings import AppSettings
    from pivot_ledger import schema as S
    from pivot_ledger.types import sha256_text, utcnow

    cfg = AppSettings(
        database_url=database,
        admin_token="t",
        model_gateway_url="http://127.0.0.1:9",
        model_api_key="k",
        router_model="fake/model",
        root_dir=Path(__file__).resolve().parents[1],
        artifacts_dir=tmp_path / "blobs",
        use_fake_router=True,
    )
    app = create_app(cfg)
    thread = "11111111-1111-4111-8111-111111111111"
    sid = "daily:" + sha256_text("user:primary") + ":" + thread
    with app.state.ledger._tx() as db:
        now = utcnow()
        db.add(S.Session(session_id=sid, channel="web", created_at=now, updated_at=now))
        db.add(S.Message(
            id="msg_prop_1", session_id=sid, channel="web", client_message_id="cm_p1",
            role="assistant", text="已生成变更卡", status="done", created_at=now,
            blocks=[
                {
                    "kind": "config_proposal", "id": "prop_stuck_1", "action": "setup_local_worker",
                    "status": "applying", "operation_id": "op_dead",
                    "original_summary": "原始摘要", "summary": "正在应用变更。原始摘要",
                    "payload": {}, "sha256": "a" * 64,
                },
                {
                    "kind": "config_proposal", "id": "prop_uncertain_2", "action": "add_builtin_skill",
                    "status": "uncertain", "error": "timeout",
                    "summary": "执行结果未确认。添加技能", "payload": {}, "sha256": "b" * 64,
                },
            ],
        ))

    with TestClient(app) as client:
        # 1) Stuck applying -> confirmed_not_applied resets safely to pending for manual retry/dismiss.
        r1 = client.post(
            f"/api/v1/user/daily/{thread}/proposals/prop_stuck_1/reconcile",
            json={"outcome": "confirmed_not_applied", "note": "已核对本机未写入"},
        )
        assert r1.status_code == 200
        body1 = r1.json()
        assert body1["status"] == "pending"
        assert body1["summary"] == "原始摘要"
        assert "operation_id" not in body1
        assert body1["reconcile_outcome"] == "confirmed_not_applied"

        # 2) Reconciling a non-stuck proposal returns 409.
        r_dup = client.post(
            f"/api/v1/user/daily/{thread}/proposals/prop_stuck_1/reconcile",
            json={"outcome": "confirmed_applied"},
        )
        assert r_dup.status_code == 409

        # 3) Uncertain -> confirmed_applied seals cleanly as applied without re-execution.
        r2 = client.post(
            f"/api/v1/user/daily/{thread}/proposals/prop_uncertain_2/reconcile",
            json={"outcome": "confirmed_applied", "note": "已核对技能已存在"},
        )
        assert r2.status_code == 200
        body2 = r2.json()
        assert body2["status"] == "applied"
        assert body2["reconcile_outcome"] == "confirmed_applied"
        assert body2["resolved_at"]


def test_dropin_extensions_scaffold_discovery_and_fault_isolation(database: str, tmp_path: Path):
    """Proves `./pivot plugin new` drop-in extensions auto-load with zero kernel edits and broken ones are isolated."""
    from fastapi.testclient import TestClient
    from pivot_app.main import create_app
    from pivot_app.settings import AppSettings
    from scripts.pivot_plugin import list_plugins, scaffold_plugin

    ext_root = tmp_path / "extensions"
    created = scaffold_plugin("weekly-digest", title="周报摘要", base_dir=ext_root)
    assert (created / "plugin.toml").is_file()
    assert (created / "backend.py").is_file()
    assert (created / "frontend.ts").is_file()

    # Drop a deliberately broken extension alongside the healthy one to prove fault isolation.
    broken = ext_root / "broken-ext"
    broken.mkdir(parents=True)
    (broken / "plugin.toml").write_text(
        '[plugin]\nid = "broken-ext"\nname = "Broken"\nbackend = "missing_mod:Oops"\n',
        encoding="utf-8",
    )

    listing = list_plugins(ext_root)
    assert [e["id"] for e in listing["extensions"]] == ["broken-ext", "weekly-digest"]
    assert len(listing["diagnostics"]) == 1

    cfg = AppSettings(
        database_url=database,
        admin_token="t",
        model_gateway_url="http://127.0.0.1:9",
        model_api_key="k",
        router_model="fake/model",
        root_dir=Path(__file__).resolve().parents[1],
        artifacts_dir=tmp_path / "blobs",
        use_fake_router=True,
        extension_dirs=(ext_root,),
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        # Healthy drop-in extension works immediately with zero kernel edits.
        ping = client.get("/api/v1/user/ext/weekly-digest/ping")
        assert ping.status_code == 200
        assert ping.json() == {
            "ok": True,
            "plugin": "weekly-digest",
            "name": "周报摘要",
            "greeting": "周报摘要 就绪",
            "hits": 0,
        }

        # Broken extension did not crash the server and is surfaced in introspection diagnostics.
        info = client.get("/api/v1/user/host/plugins").json()
        mounted = {p["name"] for p in info["plugins"]}
        assert "weekly-digest" in mounted
        assert any(d["name"] == "broken-ext" and d["status"] == "error" for d in info["diagnostics"])


def test_cvm_owner_workbench_unlocks_full_capabilities_while_default_cloud_stays_restricted(database: str, tmp_path: Path):
    """CVM owner_workbench=True unlocks full workbench capabilities without weakening restricted public cloud."""
    from pivot_app.main import create_app
    from pivot_app.settings import AppSettings

    restricted = AppSettings(
        database_url=database,
        admin_token="t",
        model_gateway_url="http://127.0.0.1:9",
        model_api_key="k",
        router_model="",
        root_dir=Path(__file__).resolve().parents[1],
        artifacts_dir=tmp_path / "blobs_r",
        use_fake_router=False,
        coding_projects={},
        terminal_cookie="x" * 40,
        cloud_origin="https://public.pivot.test",
        owner_workbench=False,
    )
    assert restricted.cloud_restricted is True

    cvm_full = AppSettings(
        database_url=database,
        admin_token="t",
        model_gateway_url="http://127.0.0.1:9",
        model_api_key="k",
        router_model="fake/model",
        root_dir=Path(__file__).resolve().parents[1],
        artifacts_dir=tmp_path / "blobs_c",
        use_fake_router=True,
        coding_projects={},
        terminal_cookie="x" * 40,
        cloud_origin="https://cvm.pivot.test",
        owner_workbench=True,
    )
    assert cvm_full.cloud_restricted is False
    app = create_app(cvm_full)
    try:
        assert app.state.runner._cloud is False
    finally:
        app.state.ledger.dispose()


def test_worker_runtime_executor_adapter_plugin_is_reversible():
    """Proves a 5th Worker ExecutorAdapter plugs into discover_executors() with zero worker kernel edits."""
    from pivot_worker.executors import FakeExecutor, discover_executors
    from pivot_worker.registry import register_executor_plugin

    custom = FakeExecutor("dsh-headless")
    dispose = register_executor_plugin("dsh-headless", custom)
    try:
        discovered = discover_executors()
        assert discovered["dsh-headless"] is custom
    finally:
        dispose()
    assert "dsh-headless" not in discover_executors()


async def test_extension_sdk_base_registers_routes_hooks_and_reversibly_unregisters_executor(database: str, tmp_path: Path):
    """Proves ExtensionBase + ExtensionContext registers routes, hooks, and custom ExecutorSpec with LIFO cleanup."""
    from fastapi.testclient import TestClient
    from pivot_app.ext_sdk import ExtensionBase, ExtensionContext
    from pivot_app.main import create_app
    from pivot_app.settings import AppSettings

    class _DemoSdkExt(ExtensionBase):
        name = "sdk-demo"
        requires = ("user_router", "executors")
        provides = ("sdk_demo_svc",)

        def configure(self, ctx: ExtensionContext) -> None:
            ctx.provide("sdk_demo_svc", {"ready": True})
            ctx.register_executor(ExecutorSpec(
                id="sdk-custom-cli",
                label="SDK Custom CLI",
                short_label="SDK CLI",
                magpie_agent="sdk-cli",
                cli_binary="sdk-cli",
                version_cmd="sdk-cli --version",
            ))

            @ctx.get("/ext/sdk-demo/status")
            def _status():
                return {"ok": True, "service": ctx.service("sdk_demo_svc")}

    cfg = AppSettings(
        database_url=database,
        admin_token="t",
        model_gateway_url="http://127.0.0.1:9",
        model_api_key="k",
        router_model="fake/model",
        root_dir=Path(__file__).resolve().parents[1],
        artifacts_dir=tmp_path / "blobs",
        use_fake_router=True,
    )
    app = create_app(cfg, extra_plugins=(_DemoSdkExt(),))
    try:
        assert "sdk-custom-cli" in app.state.executors.ids()
        with TestClient(app) as client:
            resp = client.get("/api/v1/user/ext/sdk-demo/status")
            assert resp.status_code == 200
            assert resp.json() == {"ok": True, "service": {"ready": True}}
        await app.state.host.unmount("sdk-demo")
        assert "sdk-custom-cli" not in app.state.executors.ids()
        assert not app.state.host.has_service("sdk_demo_svc")
    finally:
        app.state.ledger.dispose()


def test_runtime_pulse_reference_extension_and_hot_toggle_persistence(database: str, tmp_path: Path):
    """Proves official extensions/runtime-pulse auto-loads, tracks live turns, and hot-toggles across restarts."""
    from fastapi.testclient import TestClient
    from pivot_app.main import create_app
    from pivot_app.settings import AppSettings

    cfg = AppSettings(
        database_url=database,
        admin_token="t",
        model_gateway_url="http://127.0.0.1:9",
        model_api_key="k",
        router_model="fake/model",
        root_dir=Path(__file__).resolve().parents[1],
        artifacts_dir=tmp_path / "blobs",
        use_fake_router=True,
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        # 1) Auto-discovered from repo extensions/runtime-pulse with zero kernel edits.
        m0 = client.get("/api/v1/user/ext/runtime-pulse/metrics")
        assert m0.status_code == 200
        assert m0.json()["plugin"] == "runtime-pulse"
        assert m0.json()["turns_committed"] == 0

        # 2) Real turn commit increments runtime-pulse counter via turn/post-commit event.
        msg = app.state.ledger.accept_message("user:primary", "cm_pulse_1", "你好", channel="web")
        asyncio.run(app.state.runner.process(msg.turn_id, session_id="user:primary", channel="web"))
        m1 = client.get("/api/v1/user/ext/runtime-pulse/metrics").json()
        assert m1["turns_committed"] >= 1
        assert m1["last_turn_at"] is not None

        # 3) Hot-disable unmounts extension AND immediately removes its HTTP route (404)!
        off = client.post("/api/v1/user/host/extensions/runtime-pulse/toggle", json={"enabled": False})
        assert off.status_code == 200
        assert off.json() == {"id": "runtime-pulse", "enabled": False, "mounted": False}
        assert "runtime-pulse" not in app.state.host.mounted_plugins
        assert client.get("/api/v1/user/ext/runtime-pulse/metrics").status_code == 404

    # Fresh restart honors persisted disabled state (route is 404 on boot), then live hot-enable mounts it immediately (200)!
    app2 = create_app(cfg)
    with TestClient(app2) as client2:
        assert "runtime-pulse" not in app2.state.host.mounted_plugins
        assert client2.get("/api/v1/user/ext/runtime-pulse/metrics").status_code == 404
        on = client2.post("/api/v1/user/host/extensions/runtime-pulse/toggle", json={"enabled": True})
        assert on.status_code == 200
        assert on.json() == {"id": "runtime-pulse", "enabled": True, "mounted": True}
        assert "runtime-pulse" in app2.state.host.mounted_plugins

        # Route immediately answers 200 with persisted ctx.storage count — zero restart required!
        m2 = client2.get("/api/v1/user/ext/runtime-pulse/metrics")
        assert m2.status_code == 200
        assert m2.json()["turns_committed"] == m1["turns_committed"]


def test_extension_storage_kv_is_namespace_isolated_and_acid(database: str, tmp_path: Path):
    """Proves ctx.storage persists JSON values durably in PostgreSQL and isolates namespaces per plugin."""
    from pivot_app.ext_sdk import ExtensionBase, ExtensionContext
    from pivot_app.main import create_app
    from pivot_app.settings import AppSettings

    seen: dict[str, object] = {}

    class _ExtA(ExtensionBase):
        name = "kv-alpha"
        requires = ("ledger",)

        def configure(self, ctx: ExtensionContext) -> None:
            ctx.storage.set("cursor", {"offset": 42})
            seen["a"] = ctx.storage.get("cursor")
            seen["a_all"] = ctx.storage.all()

    class _ExtB(ExtensionBase):
        name = "kv-beta"
        requires = ("ledger",)

        def configure(self, ctx: ExtensionContext) -> None:
            seen["b_missing"] = ctx.storage.get("cursor", "none")
            ctx.storage.set("cursor", {"offset": 99})
            assert ctx.storage.delete("cursor") is True
            assert ctx.storage.delete("cursor") is False
            seen["b_after_delete"] = ctx.storage.get("cursor", "gone")

    cfg = AppSettings(
        database_url=database,
        admin_token="t",
        model_gateway_url="http://127.0.0.1:9",
        model_api_key="k",
        router_model="fake/model",
        root_dir=Path(__file__).resolve().parents[1],
        artifacts_dir=tmp_path / "blobs",
        use_fake_router=True,
    )
    app = create_app(cfg, extra_plugins=(_ExtA(), _ExtB()))
    try:
        assert seen["a"] == {"offset": 42}
        assert seen["a_all"] == {"cursor": {"offset": 42}}
        assert seen["b_missing"] == "none"
        assert seen["b_after_delete"] == "gone"
        # Deleting kv-beta's key must never touch kv-alpha's persisted key.
        assert app.state.ledger.get_setting("ext:kv-alpha", "cursor") == {"value": {"offset": 42}}
    finally:
        app.state.ledger.dispose()


def test_extension_hot_reload_and_declarative_config_schema(database: str, tmp_path: Path):
    """Proves live zero-restart hot-reload from disk AND validated [config.*] schema persistence."""
    from fastapi.testclient import TestClient
    from pivot_app.main import create_app
    from pivot_app.settings import AppSettings

    ext_root = tmp_path / "extensions"
    ext_dir = ext_root / "live-reload-demo"
    ext_dir.mkdir(parents=True)
    (ext_dir / "plugin.toml").write_text(
        '[plugin]\nid = "live-reload-demo"\nname = "Live Demo"\nbackend = "backend:LiveDemoPlugin"\n\n'
        '[config.greeting]\ntype = "string"\nlabel = "问候语"\ndefault = "hello"\n\n'
        '[config.limit]\ntype = "int"\nlabel = "上限"\ndefault = 5\n',
        encoding="utf-8",
    )
    backend_py = ext_dir / "backend.py"
    backend_py.write_text(
        'from pivot_app.ext_sdk import ExtensionBase, ExtensionContext\n'
        'class LiveDemoPlugin(ExtensionBase):\n'
        '    name = "live-reload-demo"\n'
        '    requires = ("user_router", "ledger")\n'
        '    def configure(self, ctx: ExtensionContext) -> None:\n'
        '        @ctx.get("/ext/live-reload-demo/v")\n'
        '        def _v():\n'
        '            return {"rev": 1, "greeting": ctx.config.get("greeting"), "limit": ctx.config.get("limit")}\n',
        encoding="utf-8",
    )
    cfg = AppSettings(
        database_url=database,
        admin_token="t",
        model_gateway_url="http://127.0.0.1:9",
        model_api_key="k",
        router_model="fake/model",
        root_dir=Path(__file__).resolve().parents[1],
        artifacts_dir=tmp_path / "blobs",
        use_fake_router=True,
        extension_dirs=(ext_root,),
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        assert client.get("/api/v1/user/ext/live-reload-demo/v").json() == {"rev": 1, "greeting": "hello", "limit": 5}

        # 1) Typed [config.*] validation rejects unknown keys and wrong types.
        assert client.put("/api/v1/user/host/extensions/live-reload-demo/config", json={"unknown": 1}).status_code == 422
        assert client.put("/api/v1/user/host/extensions/live-reload-demo/config", json={"limit": "bad"}).status_code == 422

        # 2) Valid config update takes effect immediately in ctx.config.
        upd = client.put("/api/v1/user/host/extensions/live-reload-demo/config", json={"greeting": "你好", "limit": 9})
        assert upd.status_code == 200
        assert upd.json()["config"] == {"greeting": "你好", "limit": 9}
        assert client.get("/api/v1/user/ext/live-reload-demo/v").json() == {"rev": 1, "greeting": "你好", "limit": 9}

        # 3) Edit backend.py on disk -> call /reload -> rev 2 serves immediately with ZERO restart!
        backend_py.write_text(backend_py.read_text(encoding="utf-8").replace('"rev": 1', '"rev": 2'), encoding="utf-8")
        reloaded = client.post("/api/v1/user/host/extensions/live-reload-demo/reload")
        assert reloaded.status_code == 200
        assert reloaded.json() == {"id": "live-reload-demo", "reloaded": True, "enabled": True, "mounted": True}
        assert client.get("/api/v1/user/ext/live-reload-demo/v").json() == {"rev": 2, "greeting": "你好", "limit": 9}

        # 4) Broken code on disk returns 422 and isolates fault without crashing server.
        backend_py.write_text("def broken(:\n", encoding="utf-8")
        bad = client.post("/api/v1/user/host/extensions/live-reload-demo/reload")
        assert bad.status_code == 422
        assert client.get("/api/v1/user/ext/live-reload-demo/v").status_code == 404


def test_scaffold_plugin_includes_declarative_config_and_storage(database: str, tmp_path: Path) -> None:
    from fastapi.testclient import TestClient
    from pivot_app.main import create_app
    from pivot_app.settings import AppSettings
    from scripts.pivot_plugin import scaffold_plugin

    created = scaffold_plugin("daily-pulse", title="Daily Pulse", base_dir=tmp_path)
    assert (created / "plugin.toml").is_file()
    cfg = AppSettings(
        database_url=database,
        admin_token="t",
        model_gateway_url="http://127.0.0.1:9",
        model_api_key="k",
        router_model="fake/model",
        root_dir=Path(__file__).resolve().parents[1],
        artifacts_dir=tmp_path / "blobs",
        use_fake_router=True,
        extension_dirs=(tmp_path,),
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        res = client.get("/api/v1/user/ext/daily-pulse/ping")
        assert res.status_code == 200
        body = res.json()
        assert body["plugin"] == "daily-pulse"
        assert body["greeting"] == "Daily Pulse 就绪"
        assert body["hits"] == 0
        upd = client.put("/api/v1/user/host/extensions/daily-pulse/config", json={"greeting": "已自定义"})
        assert upd.status_code == 200
        assert client.get("/api/v1/user/ext/daily-pulse/ping").json()["greeting"] == "已自定义"

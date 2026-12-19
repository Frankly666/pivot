"""Authenticated updater/control and real PostgreSQL write-fence contracts.

Local ReleaseSupervisor tests use the existing synthetic subprocess adapter; this
suite is not a systemd or a two-build browser acceptance run.
"""
import asyncio
from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
import json
import os
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
import psycopg
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from pivot_app.main import _deferred_runtime
import pivot_app.feedback.runtime as feedback_runtime
from pivot_app.feedback.github import sync
from pivot_app.feedback.runtime import Feedback
from pivot_ledger.api import Ledger
from pivot_ledger.feedback import FeedbackStore
from pivot_ledger.types import LedgerError
from pivot_release_update import host as release_host
from pivot_release_update.control import Inventory, Journal, RELEASE_BASIS, ReleaseController, SLOT_ROOTS
from pivot_release_update.discovery import COMPAT_PATH, PluginContract
from pivot_release_update.fence import Admission, FENCE_ID, WriteFence, fence_key
from pivot_release_update.manifest import Release, UpdateError, canonical_json
from pivot_release_update.notes import NOTES_PATH
from pivot_release_update.supervisor import ReleaseSupervisor, State
from pivot_release_update.web import CONTROL_PREFIX, register_release_status
from tests.test_release_update import FixtureSource, Host, package, sha, tarfile

OLD, NEW = "a" * 40, "b" * 40
BASIS = "c" * 64
BIND, OTHER = "intranet-owner-session", "different-owner-session"


def protected(path, data):
    path.write_bytes(canonical_json(data))
    path.chmod(0o600)


class Source(FixtureSource):
    def __init__(self, key):
        super().__init__()
        self.key, self.metadata, self.changes = key, [], {}
        self.new_files = {
            **{f"{p}/__init__.py": b"" for p in SLOT_ROOTS},
            "pivot_app/main.py": b"# product fixture",
            "frontend/dist/index.html": b"<head></head>",
            "frontend/dist/assets/index.js": b"/* fixture */",
            COMPAT_PATH: canonical_json({"v": 1, "build_id": NEW, "apis": ["pivot.plugin/v1"],
                                        "runners": ["claude-code"], "renderers": ["generic"], "builtins": []}),
            RELEASE_BASIS: canonical_json({"v": 1, "base_sha256": BASIS}),
            NOTES_PATH: canonical_json({"v": 1, "locale": "zh-CN", "build_id": NEW, "version": "1.1.0",
                                        "features": ["更新记录"], "improvements": [], "fixes": []}),
        }
        self.untrusted_notes = False

    def read_manifest(self):
        self.metadata.append("manifest")
        self.data = package([(name, value, tarfile.REGTYPE) for name, value in sorted(self.new_files.items())])
        fields = {"v": 1, "channel": "stable", "version": "1.1.0", "sequence": 2, "build_id": NEW,
                  "published_at": "2026-12-14T00:00:00Z", "expires_at": "2026-12-16T00:00:00Z",
                  "os": "linux", "arch": "amd64", "updater_protocol": 1, "schema": "pg-1",
                  "worker_protocol": 2, "archive_sha256": sha(self.data), "archive_size": len(self.data),
                  "files": {name: sha(value) for name, value in self.new_files.items()}, **self.changes}
        raw = canonical_json(fields)
        return raw, self.key.sign(raw)

    def read_compatibility(self, digest):
        self.metadata.append("compatibility")
        return next(value for value in self.new_files.values() if sha(value) == digest)

    def read_notes(self, digest):
        self.metadata.append("notes")
        return self.new_files[NOTES_PATH] if not self.untrusted_notes else b'{}'


@pytest.fixture
def service(tmp_path):
    root = tmp_path / "releases-stage"
    root.mkdir(mode=0o700)
    (root / "releases").mkdir(mode=0o700)
    (root / "releases" / OLD).mkdir(mode=0o700)
    (root / "current").symlink_to(f"releases/{OLD}")
    (root / "lock").touch(mode=0o600)
    protected(root / "state.json", asdict(State("installation", Release("1.0.0", OLD, 1, "pg-1", 2), None, 1, None)))
    journal = tmp_path / "controller"
    journal.mkdir(mode=0o700)
    key = Ed25519PrivateKey.generate()
    source, host = Source(key), Host()
    context = SimpleNamespace(now=datetime(2026, 12, 15, tzinfo=timezone.utc),
                              inventory=Inventory(BASIS, (), ()), verified=[], boot_verified=[])
    manager = ReleaseSupervisor(root, install_id="installation", public_key=key.public_key().public_bytes_raw(),
                               host_os="linux", arch="amd64", source=source, adapter=host, now=lambda: context.now)
    host.old_boot = host.restore(manager.status().current).boot_id
    controller = ReleaseController(
        supervisor=manager, source=source, key=key.public_key().public_bytes_raw(), platform=("linux", "amd64"),
        ready=lambda: True, inventory=lambda: context.inventory,
        validate_slot=lambda manifest, payload, old: context.verified.append((manifest.release.build_id, old)),
        validate_boot=lambda release, old: context.boot_verified.append((release.build_id, old)),
        journal=Journal(journal / "operation.json"), now=lambda: context.now,
    )
    try:
        yield SimpleNamespace(root=root, source=source, host=host, context=context, manager=manager, ctrl=controller)
    finally:
        wait_for(lambda: not controller.active)
        host.close()


def wait_for(test):
    deadline = monotonic() + 5
    while monotonic() < deadline:
        if value := test():
            return value
        sleep(.01)
    raise AssertionError("test update did not reach the expected phase")


def terminal(svc, phase):
    op = wait_for(lambda: (not svc.ctrl.active) and svc.ctrl.read()["operation"])
    assert op["phase"] == phase
    return op


def test_signed_metadata_check_is_not_download_or_apply(service):
    svc = service
    assert svc.ctrl.read()["state"] == "unchecked" and not svc.source.metadata
    svc.ctrl.refresh()
    assert svc.ctrl.read()["state"] == "available"
    assert svc.ctrl.read()["notes"]["features"] == ("更新记录",)
    assert svc.source.metadata == ["manifest", "compatibility", "compatibility", "notes"]
    nonce = svc.ctrl.check(BIND)["confirmation"]
    assert svc.source.calls == 0 and os.readlink(svc.root / "current") == f"releases/{OLD}"
    with pytest.raises(UpdateError, match="unknown"):
        svc.ctrl.confirm(nonce, OTHER)
    assert svc.source.calls == 0
    svc.ctrl.confirm(nonce, BIND)
    assert terminal(svc, "installed")["target_build"] == NEW
    assert svc.source.calls == 1
    assert svc.manager.status().current.build_id == NEW and svc.host.read(svc.manager.status().current).writes_enabled
    assert svc.context.verified == svc.context.boot_verified == [(NEW, Inventory(BASIS, (), ()))]
    with pytest.raises(UpdateError, match="unknown"):
        svc.ctrl.confirm(nonce, BIND)


def test_signer_expiry_and_live_inventory_mutation_prevent_apply(service):
    svc = service
    svc.ctrl.refresh()
    nonce = svc.ctrl.check(BIND)["confirmation"]
    svc.context.now += timedelta(minutes=11)
    with pytest.raises(UpdateError, match="stale"):
        svc.ctrl.confirm(nonce, BIND)
    assert svc.source.calls == 0
    svc.ctrl._next = 0
    svc.ctrl.refresh()
    nonce = svc.ctrl.check(BIND)["confirmation"]
    svc.context.inventory = Inventory(BASIS, (), (("user-plugin", "e" * 64),))
    svc.ctrl.confirm(nonce, BIND)
    terminal(svc, "failed")
    assert svc.source.calls == 0 and svc.manager.status().high_water == 1


@pytest.mark.parametrize("problem,code", [
    ("schema", "migration_required"),
    ("notes", "notes_unverified"),
    ("unknown-base", "release_base_incompatible"),
    ("plugin-in-update", "release_files_incomplete"),
    ("plugin-api", "plugin_api_unsupported"),
])
def test_breaking_or_unproven_updates_block_without_archive(service, problem, code):
    svc = service
    if problem == "schema":
        svc.source.changes["schema"] = "pg-2"
    if problem == "notes":
        svc.source.untrusted_notes = True
    if problem == "unknown-base":
        svc.context.inventory = Inventory("d" * 64, (), ())
    if problem == "plugin-in-update":
        svc.source.new_files["plugins/custom/definition.json"] = b"{}"
    if problem == "plugin-api":
        svc.context.inventory = Inventory(BASIS, (PluginContract("personal", "1", "d" * 64,
                                                                   "pivot.plugin/v2", "claude-code", "generic", ()),), ())
    svc.ctrl.refresh()
    view = svc.ctrl.check(BIND)
    assert view["state"] == "blocked" and code in {row["code"] for row in view["findings"]}
    assert view["confirmation"] is None and svc.source.calls == 0


def test_cancel_download_does_not_claim_or_mutate_original_state(service):
    svc, reached, proceed = service, Event(), Event()
    def delay():
        reached.set()
        assert proceed.wait(5)

    svc.source.during_download = delay
    before = (svc.root / "state.json").read_bytes()
    svc.ctrl.refresh()
    svc.ctrl.confirm(svc.ctrl.check(BIND)["confirmation"], BIND)
    try:
        assert reached.wait(5)
        op = svc.ctrl.read()["operation"]
        assert op["phase"] == "download" and op["received_bytes"] == 0 and op["signed_total_bytes"] == len(svc.source.data)
        svc.ctrl.cancel(op["operation_id"])
    finally:
        proceed.set()
    terminal(svc, "cancelled")
    assert os.readlink(svc.root / "current") == f"releases/{OLD}" and (svc.root / "state.json").read_bytes() == before


def test_wrong_candidate_boot_restores_original_before_writes_and_replay_is_blocked(service):
    svc = service
    svc.host.failure = "stale-boot"
    svc.ctrl.refresh()
    svc.ctrl.confirm(svc.ctrl.check(BIND)["confirmation"], BIND)
    terminal(svc, "rolled_back")
    assert svc.manager.status().current.build_id == OLD and svc.manager.status().high_water == 2
    assert os.readlink(svc.root / "current") == f"releases/{OLD}"
    assert NEW not in svc.host.activated and svc.host.read(svc.manager.status().current).writes_enabled
    svc.ctrl.refresh()
    assert svc.ctrl.check(BIND)["confirmation"] is None


def test_http_contract_is_owner_only_bounded_and_no_store(service):
    app = FastAPI()

    def binding(request: Request):
        if request.headers.get("x-test-fixture-owner") != "present":
            raise HTTPException(403)
        return BIND

    register_release_status(app, authorize=binding, authorized_binding=binding, control=service.ctrl)
    service.ctrl.refresh()
    client = TestClient(app)
    get = "/api/v1/user/release-status"
    owner = {"x-test-fixture-owner": "present", "x-pivot-intent": "cloud"}
    assert client.get(get).status_code == 403
    good = client.get(get, headers=owner)
    assert good.status_code == 200 and good.headers["cache-control"] == "no-store"
    assert client.post(CONTROL_PREFIX + "/check", json={}).status_code == 403
    assert client.post(CONTROL_PREFIX + "/check?path=extra", json={}, headers=owner).status_code == 403
    assert client.post(CONTROL_PREFIX + "/check", json={"extra": True}, headers=owner).status_code == 422
    assert client.post(CONTROL_PREFIX + "/check", json={}, headers=owner).json()["confirmation"]
    assert not service.source.calls


def test_real_postgresql_write_fence_and_read_only_transaction(database, tmp_path):
    path = tmp_path / "admission.json"
    expected = Admission("installation", NEW, "c"*32, "maintenance", "1.1.0", "pg-1")
    protected(path, asdict(expected))
    fence = WriteFence(path, os.geteuid(), expected)
    ledger = Ledger(database, release_fence=fence)
    try:
        with ledger._engine.begin() as db:
            db.execute(text("CREATE TABLE updater_probe (proof integer)"))
        with pytest.raises(LedgerError):
            with ledger._tx() as db:
                db.execute(text("INSERT INTO updater_probe VALUES (1)"))
        with pytest.raises(DBAPIError):
            with ledger.readonly() as db:
                db.execute(text("INSERT INTO updater_probe VALUES (2)"))
        protected(path, {**asdict(expected), "phase": "active"})
        with ledger._engine.begin() as exclusive:
            assert exclusive.execute(text("SELECT pg_try_advisory_xact_lock(:n, :k)"),
                                     {"n": FENCE_ID, "k": fence.key}).scalar_one()
            with pytest.raises(LedgerError):
                with ledger._tx():
                    pytest.fail("old writer entered while exclusive DB fence held")
        with ledger._tx() as db:
            db.execute(text("INSERT INTO updater_probe VALUES (3)"))
        with ledger.readonly() as db:
            assert db.execute(text("SELECT proof FROM updater_probe")).scalars().all() == [3]
        confirm_drain_in_postgresql(ledger, path, expected)
        protected(path, {**asdict(expected), "phase": "active", "boot_id": "d"*32})
        with pytest.raises(LedgerError):
            with ledger._tx():
                pytest.fail("stale process must not be admitted")
    finally:
        ledger.dispose()


def test_draining_blocks_claim_but_allows_proven_original_release_and_finish(database, tmp_path):
    path = tmp_path / "admission.json"
    expected = Admission("installation", NEW, "a" * 32, "active", "1.1.0", "pg-1")
    protected(path, asdict(expected))
    fence = WriteFence(path, os.geteuid(), expected)
    ledger = Ledger(database, release_fence=fence)
    try:
        store = FeedbackStore(ledger)
        first_id = store.accept("owner", uuid4(), "第一条", [], [])
        second_id = store.accept("owner", uuid4(), "第二条", [], [])
        analysis = dict(title="测试", category="其他", summary="摘要", actual="未说明",
                        expected="未说明", investigation="待检查")
        with ledger._tx() as db:
            db.execute(text("""
                UPDATE feedback_inbox
                SET analysis=CAST(:analysis AS jsonb), destination='team/pivot',
                    status='processing', failures=2, due=now()
                WHERE id IN (:first, :second)
            """), dict(first=first_id, second=second_id, analysis=json.dumps(analysis)))
        first = store.claim("team/pivot")
        second = store.claim("team/pivot")
        assert {first["id"], second["id"]} == {first_id, second_id}
        assert first["lease"] != second["lease"]
        with ledger._tx() as db:
            db.execute(text("UPDATE feedback_inbox SET due=now()-interval '1 hour'"))
        protected(path, {**asdict(expected), "phase": "draining"})
        assert not ledger.accepts_new_work
        assert store.claim("team/pivot") is None
        assert store.mark_uncertain(first) is False
        assert store.release(first) == 1
        with ledger.readonly() as db:
            released = db.execute(text("""
                SELECT lease, analysis, destination, post_uncertain, status, failures
                FROM feedback_inbox WHERE id=:id
            """), dict(id=first["id"])).mappings().one()
        assert released["lease"] is None and released["post_uncertain"] is False
        assert released["analysis"] == analysis and released["destination"] == "team/pivot"
        assert released["status"] == "processing" and released["failures"] == 2
        assert store.finish(second, issue=41, status="verifying", post_uncertain=False) == 1
        with ledger.readonly() as db:
            finished = db.execute(text("""
                SELECT lease, issue, destination, post_uncertain, status, failures
                FROM feedback_inbox WHERE id=:id
            """), dict(id=second["id"])).mappings().one()
        assert finished["lease"] is None and finished["issue"] == 41
        assert finished["destination"] == "team/pivot" and finished["post_uncertain"] is False
        assert finished["status"] == "verifying" and finished["failures"] == 0
        protected(path, {**asdict(expected), "phase": "active"})
        assert store.claim("team/other") is None
    finally:
        protected(path, {**asdict(expected), "phase": "active"})
        ledger.dispose()


def test_host_quiesce_refuses_freeze_with_expired_feedback_lease(database, tmp_path, monkeypatch):
    gate = tmp_path / "admission.json"
    expected = Admission("installation", OLD, "a" * 32, "active", "1.0.0", "pg-1")
    protected(gate, asdict(expected))
    raw_dsn = database.replace("postgresql+psycopg://", "postgresql://", 1)
    with psycopg.connect(raw_dsn) as conn:
        data_directory = conn.execute("SHOW data_directory").fetchone()[0]
    ledger = Ledger(database)
    try:
        store = FeedbackStore(ledger)
        row_id = store.accept("owner", uuid4(), "live old worker", [], [])
        job = store.claim(None)
        assert job["id"] == row_id
        with ledger._tx() as db:
            db.execute(text("""
                UPDATE feedback_inbox SET due=now()-interval '1 hour' WHERE id=:id
            """), dict(id=row_id))
        host = object.__new__(release_host.SystemdHost)
        host.profile = SimpleNamespace(
            installation="installation", gate=gate, release_root=tmp_path / "slot",
            controller_uid=os.geteuid(), sharing_gid=os.getgid(),
        )
        host.key = fence_key("installation")
        host._dsn = raw_dsn
        host._data = data_directory
        host._report = lambda **_: {
            "build_id": OLD, "boot_id": "a" * 32, "version": "1.0.0", "schema": "pg-1",
            "assets_ok": True, "database_ok": True, "writes_enabled": True,
        }
        release = Release("1.0.0", OLD, 1, "pg-1", 2)
        ticks = iter([0.0, 0.0, 100.0])
        monkeypatch.setattr(release_host, "monotonic", lambda: next(ticks))
        monkeypatch.setattr(release_host, "sleep", lambda _: None)
        with pytest.raises(UpdateError, match="not drained"):
            host.quiesce(release)
        assert release_host.read_admission(gate, os.geteuid()).phase == "active"
        with ledger.readonly() as db:
            assert db.scalar(text("SELECT lease FROM feedback_inbox WHERE id=:id"),
                             {"id": row_id}) == job["lease"]
        assert store.release(job) == 1
        ticks = iter([0.0, 0.0])
        monkeypatch.setattr(release_host, "monotonic", lambda: next(ticks))
        host.quiesce(release)
        assert release_host.read_admission(gate, os.geteuid()).phase == "frozen"
    finally:
        ledger.dispose()


async def test_host_quiesce_freezes_after_live_feedback_transport_finishes(
    database, tmp_path, monkeypatch
):
    monkeypatch.setattr(feedback_runtime, "PUBLISH_TIMEOUT", 0.03)
    monkeypatch.setattr(feedback_runtime, "CLEANUP_TIMEOUT", 0.03)
    gate = tmp_path / "admission.json"
    expected = Admission("installation", OLD, "a" * 32, "active", "1.0.0", "pg-1")
    protected(gate, asdict(expected))
    fence = WriteFence(gate, os.geteuid(), expected)
    ledger = Ledger(database, release_fence=fence)
    raw_dsn = database.replace("postgresql+psycopg://", "postgresql://", 1)
    with psycopg.connect(raw_dsn) as conn:
        data_directory = conn.execute("SHOW data_directory").fetchone()[0]
    host = object.__new__(release_host.SystemdHost)
    host.profile = SimpleNamespace(
        installation="installation", gate=gate, release_root=tmp_path / "slot",
        controller_uid=os.geteuid(), sharing_gid=os.getgid(),
    )
    host.key = fence_key("installation")
    host._dsn = raw_dsn
    host._data = data_directory
    host._report = lambda **_: {
        "build_id": OLD, "boot_id": "a" * 32, "version": "1.0.0", "schema": "pg-1",
        "assets_ok": True, "database_ok": True, "writes_enabled": True,
    }
    release = Release("1.0.0", OLD, 1, "pg-1", 2)
    settings = SimpleNamespace(
        feedback_repository="team/pivot", feedback_publish=True, use_fake_router=True
    )
    worker = Feedback(ledger, settings, SimpleNamespace(capability=lambda _: None))
    analysis = dict(title="测试", category="其他", summary="摘要", actual="未说明",
                    expected="未说明", investigation="待检查")
    row_id = worker.store.accept("owner", uuid4(), "live transport", [], [])
    with ledger._tx() as db:
        db.execute(text("""
            UPDATE feedback_inbox
            SET analysis=CAST(:analysis AS jsonb), destination='team/pivot',
                status='processing', due=now()
            WHERE id=:id
        """), dict(id=row_id, analysis=json.dumps(analysis)))
    live = asyncio.Event()
    finish_transport = asyncio.Event()
    posts = []

    async def request(path, payload=None):
        if path == "repos/team/pivot":
            return dict(
                private=True, visibility="private", has_issues=True, full_name="team/pivot"
            )
        if payload is not None:
            posts.append(payload)
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                live.set()
                await finish_transport.wait()
                return dict(number=9, labels=[], state="open", **payload)
        return []

    try:
        assert await worker.step(lambda job: sync(job, request))
        assert live.is_set() and len(posts) == 1
        with ledger._tx() as db:
            db.execute(text("""
                UPDATE feedback_inbox SET due=now()-interval '1 hour' WHERE id=:id
            """), dict(id=row_id))
        with ledger.readonly() as db:
            active = db.execute(text("""
                SELECT lease, post_uncertain, issue, analysis, status, failures, destination
                FROM feedback_inbox WHERE id=:id
            """), dict(id=row_id)).mappings().one()
        assert active["lease"] is not None
        assert active["post_uncertain"] is True and active["issue"] is None
        ticks = iter([0.0, 0.0, 100.0])
        monkeypatch.setattr(release_host, "monotonic", lambda: next(ticks))
        monkeypatch.setattr(release_host, "sleep", lambda _: None)
        with pytest.raises(UpdateError, match="not drained"):
            host.quiesce(release)
        assert release_host.read_admission(gate, os.geteuid()).phase == "active"
        with ledger.readonly() as db:
            assert db.scalar(text("SELECT lease FROM feedback_inbox WHERE id=:id"),
                             {"id": row_id}) == active["lease"]
        protected(gate, {**asdict(expected), "phase": "draining"})
        assert not ledger.accepts_new_work
        assert worker.store.claim("team/pivot") is None
        finish_transport.set()
        deadline = asyncio.get_running_loop().time() + 2
        while worker._pending_tasks and asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(0.01)
        assert not worker._pending_tasks
        with ledger.readonly() as db:
            after = db.execute(text("""
                SELECT lease, post_uncertain, issue, analysis, status, failures, destination
                FROM feedback_inbox WHERE id=:id
            """), dict(id=row_id)).mappings().one()
        assert after["lease"] is None
        assert after["post_uncertain"] is True and after["issue"] is None
        assert after["analysis"] == active["analysis"]
        assert after["status"] == "processing" and after["failures"] == 0
        assert after["destination"] == "team/pivot"
        assert len(posts) == 1
        ticks = iter([0.0, 0.0])
        monkeypatch.setattr(release_host, "monotonic", lambda: next(ticks))
        host.quiesce(release)
        assert release_host.read_admission(gate, os.geteuid()).phase == "frozen"
    finally:
        finish_transport.set()
        deadline = asyncio.get_running_loop().time() + 2
        while worker._pending_tasks and asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(0.01)
        protected(gate, {**asdict(expected), "phase": "active"})
        ledger.dispose()


@pytest.mark.parametrize("stream_kind", ["close_error", "no_aclose"])
async def test_host_quiesce_refuses_freeze_after_feedback_stream_end_unproven(
    database, tmp_path, monkeypatch, stream_kind
):
    gate = tmp_path / "admission.json"
    expected = Admission("installation", OLD, "a" * 32, "active", "1.0.0", "pg-1")
    protected(gate, asdict(expected))
    raw_dsn = database.replace("postgresql+psycopg://", "postgresql://", 1)
    with psycopg.connect(raw_dsn) as conn:
        data_directory = conn.execute("SHOW data_directory").fetchone()[0]
    ledger = Ledger(database)
    try:
        settings = SimpleNamespace(
            feedback_repository="team/pivot", feedback_publish=True, use_fake_router=True
        )
        worker = Feedback(ledger, settings, SimpleNamespace(capability=lambda _: None))
        row_id = worker.store.accept("owner", uuid4(), "close failed keeps lease", [], [])
        finishes, releases = [], []
        original_finish = worker.store.finish
        original_release = worker.store.release

        def record_finish(job, **result):
            finishes.append(dict(job))
            return original_finish(job, **result)

        def record_release(job):
            releases.append(dict(job))
            return original_release(job)

        worker.store.finish = record_finish
        worker.store.release = record_release
        analysis = dict(title="测试", category="其他", summary="摘要", actual="未说明",
                        expected="未说明", investigation="待检查")

        class ScriptedStream:
            def __init__(self):
                self.events = [
                    SimpleNamespace(kind="text_delta", text=json.dumps(analysis)),
                    SimpleNamespace(kind="message_end", stop_reason="end_turn"),
                ]

            def __aiter__(self):
                return self

            async def __anext__(self):
                if not self.events:
                    raise StopAsyncIteration
                return self.events.pop(0)

        class CloseFailureStream(ScriptedStream):
            async def aclose(self):
                raise RuntimeError("private-test")

        class NoCloseStream(ScriptedStream):
            pass

        stream_types = {
            "close_error": CloseFailureStream,
            "no_aclose": NoCloseStream,
        }
        worker.stream = lambda *args: stream_types[stream_kind]()
        assert await worker.step()
        await asyncio.sleep(0.05)
        assert not worker._pending_tasks
        with ledger._tx() as db:
            db.execute(text("""
                UPDATE feedback_inbox SET due=now()-interval '1 hour' WHERE id=:id
            """), dict(id=row_id))
        query = """
            SELECT lease, analysis, destination, post_uncertain, issue, status,
                failures, reason_code
            FROM feedback_inbox WHERE id=:id
        """
        with ledger.readonly() as db:
            active = db.execute(text(query), dict(id=row_id)).mappings().one()
        assert active["lease"] is not None
        assert active["analysis"] is None and active["destination"] is None
        assert active["post_uncertain"] is False and active["issue"] is None
        assert active["status"] == "pending" and active["failures"] == 0
        assert active["reason_code"] is None
        assert finishes == [] and releases == []
        host = object.__new__(release_host.SystemdHost)
        host.profile = SimpleNamespace(
            installation="installation", gate=gate, release_root=tmp_path / "slot",
            controller_uid=os.geteuid(), sharing_gid=os.getgid(),
        )
        host.key = fence_key("installation")
        host._dsn = raw_dsn
        host._data = data_directory
        host._report = lambda **_: {
            "build_id": OLD, "boot_id": "a" * 32, "version": "1.0.0", "schema": "pg-1",
            "assets_ok": True, "database_ok": True, "writes_enabled": True,
        }
        release = Release("1.0.0", OLD, 1, "pg-1", 2)
        ticks = iter([0.0, 0.0, 100.0])
        monkeypatch.setattr(release_host, "monotonic", lambda: next(ticks))
        monkeypatch.setattr(release_host, "sleep", lambda _: None)
        with pytest.raises(UpdateError, match="not drained"):
            host.quiesce(release)
        assert release_host.read_admission(gate, os.geteuid()).phase == "active"
        with ledger.readonly() as db:
            after = db.execute(text(query), dict(id=row_id)).mappings().one()
        assert dict(after) == dict(active)
        assert finishes == [] and releases == []
    finally:
        ledger.dispose()


def test_selected_runtime_waits_for_real_sibling_and_gate_then_starts(tmp_path):
    path = tmp_path / "admission.json"
    expected = Admission("installation", NEW, "a"*32, "maintenance", "1.1.0", "pg-1")
    protected(path, asdict(expected))
    fence = WriteFence(path, os.geteuid(), expected)
    app = SimpleNamespace(state=SimpleNamespace(release_sibling_ready=False, release_runtime_ready=False))

    async def check():
        started = asyncio.Event()

        @asynccontextmanager
        async def real_runtime(_):
            started.set()
            yield

        async with _deferred_runtime(real_runtime, fence)(app):
            await asyncio.sleep(.01)
            assert not started.is_set()
            protected(path, {**asdict(expected), "phase": "active"})
            await asyncio.sleep(.17)
            assert not app.state.release_runtime_ready
            app.state.release_sibling_ready = True
            await asyncio.wait_for(started.wait(), 2)
            assert app.state.release_runtime_ready
        assert not app.state.release_runtime_ready

    asyncio.run(check())



def test_restart_continuity_uses_real_disk_not_the_old_application_cache(tmp_path, monkeypatch):
    from pivot_app.plugin.loader import PluginRegistry
    from pivot_release_update.attestation import _restart_pin

    base = tmp_path / "foundation"; base.mkdir()
    root = base / "proof-plugin"; root.mkdir()
    doc = root / "plugin.yaml"
    original = "name: proof-plugin\nsummary: 原始归档\nwhen_to_use: 待核对\n"
    doc.write_text(original)
    registry = PluginRegistry([base])
    pin = registry.get(root.name).sha256
    with pytest.raises(UpdateError, match="read-only"):
        _restart_pin(registry, root.name, pin, 4096)
    # Emulate a read-only mount signal only; all plugin contents and bytes below
    # are real on disk and hashed by the original registry's archive algorithm.
    monkeypatch.setattr(os, "statvfs", lambda _: SimpleNamespace(f_flag=os.ST_RDONLY))
    assert _restart_pin(registry, root.name, pin, 4096) == len(doc.read_bytes())

    doc.write_text(original.replace("原始归档", "新版本"))
    assert registry.get_archive(root.name, pin) is not None
    with pytest.raises(UpdateError, match="bytes no longer match"):
        _restart_pin(registry, root.name, pin, 4096)
    registry.reload()
    assert registry.get_archive(root.name, pin) is not None
    fresh = PluginRegistry([base])
    assert fresh.get_archive(root.name, pin) is None
    with pytest.raises(UpdateError, match="revision is not reproducible"):
        _restart_pin(registry, root.name, pin, 4096)
    target = root / "content.txt"
    target.write_text("normal installed file")
    (root / "alias.txt").symlink_to("content.txt")
    with pytest.raises(UpdateError, match="not safe"):
        _restart_pin(registry, root.name, registry.get(root.name).sha256, 4096)


def test_unavailable_restart_continuity_is_visible_as_blocked_without_archive(service):
    service.context.inventory = None
    service.ctrl.refresh()
    status = service.ctrl.check(BIND)
    assert status["state"] == "blocked"
    assert status["findings"] == [{"code": "plugin_inventory_unknown", "plugin": None}]
    assert status["confirmation"] is None and not service.source.calls
    assert service.manager.status().current.build_id == OLD


def test_compiled_identity_must_be_in_a_signed_html_entry(tmp_path):
    from pivot_release_update.managed import check_web_slot

    path = tmp_path / "frontend" / "dist"
    assets = path / "assets"; assets.mkdir(parents=True)
    index = path / "index.html"
    script = assets / "index.js"
    index.write_text('<head><script type="module" src="/pivot2/assets/index.js"></script></head>')
    script.write_text("document.title = 'release';")
    (assets / "not-imported.js").write_text("document.documentElement.dataset.pivotBuild = '" + NEW + "'")
    with pytest.raises(UpdateError, match="actual startup"):
        check_web_slot(tmp_path, NEW)
    script.write_text("document.documentElement.dataset.pivotBuild = '" + NEW + "'")
    signed = {"frontend/dist/index.html": sha(index.read_bytes()),
              "frontend/dist/assets/index.js": sha(script.read_bytes())}
    check_web_slot(tmp_path, NEW, signed)
    script.write_text(script.read_text() + ";")
    with pytest.raises(UpdateError, match="contents are not signed"):
        check_web_slot(tmp_path, NEW, signed)


def test_managed_gateway_serves_selected_web_root_and_refuses_uid_collision(tmp_path):
    from pivot_cloud.gateway import Gateway

    selected, original = tmp_path / "selected", tmp_path / "foundation"
    for slot, label in ((selected, "actual signed trial"), (original, "immutable app foundation")):
        site = slot / "frontend" / "dist"
        site.mkdir(parents=True)
        (site / "index.html").write_text("<head></head><body>" + label + "</body>")
    profile = SimpleNamespace(controller_uid=1002, app_uid=1001)
    app = SimpleNamespace(state=SimpleNamespace(
        settings=SimpleNamespace(root_dir=original, intranet_ingress_uid=1003, cloud_origin="http://pivot.invalid"),
        release_profile=profile,
    ))
    config = {"version": "1.1.0", "instance_id": "test"}
    (tmp_path / "owner.key").write_text("a" * 48)
    (tmp_path / "owner.key").chmod(0o600)
    edge = Gateway(app, config, None, "/selected/owner.sock", set(), web_root=selected, owner_state=tmp_path)
    assert edge.directory == selected / "frontend" / "dist"
    assert "actual signed trial" in edge.page and "immutable app foundation" not in edge.page
    assert app.state.settings.root_dir == original
    with pytest.raises(ValueError, match="selected Web slot"):
        Gateway(app, config, None, "/selected/owner.sock", set())
    profile.controller_uid = app.state.settings.intranet_ingress_uid
    with pytest.raises(ValueError, match="three separate identities"):
        Gateway(app, config, None, "/selected/owner.sock", set(), web_root=selected)


def confirm_drain_in_postgresql(ledger, path, gate):
    from sqlalchemy import event
    from uuid import uuid4
    from pivot_ledger.feedback import FeedbackStore
    from pivot_ledger.inbox import schedule_wakes
    from pivot_ledger.memory import pick
    from pivot_ledger.schedules import ScheduleStore
    from pivot_ledger.turn_commit import TurnCommit

    a = ledger.accept_message("test:active", "previously-admitted", "already granted", channel="web")
    b = ledger.accept_message("test:queued", "pending-not-started", "must wait intact", channel="web")
    owner = "updater-functional-test"
    claimed = ledger.claim_turn(a.turn_id, owner)
    assert claimed is not None
    feedback = FeedbackStore(ledger)
    feedback.accept("test", uuid4(), "no new publication while draining", [], [])
    protected(path, {**asdict(gate), "phase": "draining"})
    statements = []

    def observe(_conn, _cursor, statement, _parameters, _context, _many):
        statements.append(statement)

    event.listen(ledger._engine, "before_cursor_execute", observe)
    try:
        assert ledger.claim_turn(b.turn_id, owner) is None
        assert schedule_wakes(ledger) == []
        assert ScheduleStore(ledger, "test").tick() is False
        assert feedback.claim(None) is None
        assert pick(ledger) is None
    finally:
        event.remove(ledger._engine, "before_cursor_execute", observe)
    assert len(statements) == 5 and all("pg_try_advisory_xact_lock_shared" in sql for sql in statements)
    assert ledger.next_pending_turn("test:queued") == b.turn_id
    assert ledger.renew_turn_lease(a.turn_id, owner, claimed.attempt)
    publication = ledger.commit_turn(TurnCommit(a.turn_id, owner, claimed.attempt, "existing turn completed during drain"))
    assert publication.status == "done"
    assert any(m.get("text") == "existing turn completed during drain" for m in publication.messages)
    protected(path, {**asdict(gate), "phase": "active"})
    first = ledger.claim_turn(b.turn_id, owner)
    assert first is not None and first.attempt == 1 and first.message.text == b.text
    assert ledger.claim_turn(b.turn_id, owner) is None


@pytest.mark.parametrize("damaged", [None, "boot", "selected"])
def test_prepared_recovery_returns_real_admission_from_draining(service, monkeypatch, damaged):
    from pivot_release_update.host import SystemdHost
    from pivot_release_update.supervisor import Operation

    current = service.manager.status().current
    target = Release("1.1.0", NEW, 2, "pg-1", 2)
    initial_boot = "1" * 32
    actual = Admission("installation", OLD, initial_boot, "draining", "1.0.0", "pg-1")
    path = service.root / "admission.json"
    protected(path, {**asdict(actual), "boot_id": "2" * 32 if damaged == "boot" else initial_boot})
    if damaged == "selected":
        (service.root / "current").unlink()
        (service.root / "current").symlink_to("releases/unknown")
    pending = Operation("interrupted", "3" * 64, current, target, initial_boot, "prepared")
    protected(service.root / "state.json", asdict(State("installation", current, None, 2, pending)))
    fence = WriteFence(path, os.geteuid(), actual)
    host = object.__new__(SystemdHost)
    host.profile = SimpleNamespace(installation="installation", gate=path, release_root=service.root,
                                   controller_uid=os.geteuid(), sharing_gid=os.getgid())
    monkeypatch.setattr(host, "_pid", lambda: 24680)
    monkeypatch.setattr(host, "_report", lambda: {
        "build_id": OLD, "boot_id": initial_boot, "version": "1.0.0", "schema": "pg-1",
        "assets_ok": True, "database_ok": True,
        "writes_enabled": fence.writes_enabled, "accepts_new_work": fence.claims_enabled,
    })
    monkeypatch.setattr(host, "_unit", lambda action: pytest.fail("no real service action is allowed"))
    service.manager._adapter = host
    assert not fence.claims_enabled
    if damaged:
        with pytest.raises(UpdateError):
            service.manager.recover()
        assert service.manager.status().operation.phase == "prepared" and not fence.claims_enabled
    else:
        assert fence.writes_enabled  # This alone must not count as a restored workspace.
        recovered = service.manager.recover()
        assert recovered.operation.phase == "rolled_back" and recovered.current == current
        assert fence.claims_enabled and fence.phase == "active"
        assert os.readlink(service.root / "current") == f"releases/{OLD}"
        assert service.host.started == [OLD]  # The unit simulator never launched the candidate.

"""Regression tests for the process-group production installation."""
import io
import json
import os
from pathlib import Path
import tarfile
from types import SimpleNamespace

import pytest

from deploy import production as host
from scripts import pivot_production_release as cli


def metadata(letter, version):
    return {"channel": "production", "version": version, "build_id": letter * 40,
            "commit_sha": letter * 40, "artifact_sha256": "c" * 64}


@pytest.fixture
def slots(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    run = root / ".artifacts/production"
    releases = run / "releases"
    private = run / "controller"
    private.mkdir(parents=True, mode=0o700)
    releases.mkdir()
    for key, path in dict(ROOT=root, STATE=run.parent, RUN=run, CURRENT=run / "current", SLOTS=releases,
                          PRIVATE=private, JOURNAL=private / "operation.json", GATE=private / "admission.json",
                          SOCKET=private / "rpc").items():
        monkeypatch.setattr(host, key, path)
    previous = metadata("a", "2.0.202612200315")
    old = releases / previous["build_id"]
    old.mkdir()
    host.save(old / "production-release.json", previous)
    host.switch(old)
    candidate = metadata("b", "2.0.20261220041645000000")
    return SimpleNamespace(old=old, new=releases / candidate["build_id"], root=root, previous=previous,
                           candidate=candidate, meta={"previous": previous, "release": candidate})


def make_archive(root, extra=""):
    archive = root / "build.tar"
    with tarfile.open(archive, "w:") as output:
        for name in ("pivot_app/main.py", "frontend/dist/index.html", "pivot_worker/__main__.py",
                     "pivot_release_update/fence.py", "deploy/production.py", extra):
            if not name:
                continue
            data = Path(host.__file__).read_bytes() if name == "deploy/production.py" else name.encode()
            entry = tarfile.TarInfo(name)
            entry.size = len(data)
            output.addfile(entry, io.BytesIO(data))
    return archive


def test_reproducible_package_excludes_evidence_and_ignored_data(slots, monkeypatch):
    tree = slots.root
    monkeypatch.setattr(cli, "RUNTIME", ("pivot_app",))
    for name in ("pivot_app/main.py", "frontend/dist/index.html", "evidence/private", ".env"):
        path = tree / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("sample")
    first = cli.package(tree, tree / "a.tar")
    os.utime(tree / "pivot_app/main.py", (1, 1))
    assert cli.package(tree, tree / "b.tar") == first
    with tarfile.open(tree / "a.tar") as archive:
        assert archive.getnames() == ["frontend/dist/index.html", "pivot_app/main.py"]
    (tree / "pivot_app/main.py").write_text("new")
    assert cli.package(tree, tree / "c.tar") != first


def test_unpack_verifies_whole_archive_and_preserves_immutable_slot(slots):
    archive = make_archive(slots.root)
    slots.candidate["artifact_sha256"] = host.digest(archive)
    original = archive.read_bytes()
    archive.write_bytes(original.replace(b"pivot_app/main.py", b"pivot_app/hack.py"))
    with pytest.raises(RuntimeError, match="checksum"):
        host.unpack(archive, slots.candidate)
    assert not slots.new.exists()
    archive.write_bytes(original)
    assert host.unpack(archive, slots.candidate) == slots.new
    assert host.identity(slots.new) == slots.candidate
    assert host.CURRENT.resolve() == slots.old
    with pytest.raises(RuntimeError, match="immutable"):
        host.unpack(archive, slots.candidate)


@pytest.mark.parametrize("bad", ["../../escape", "/absolute", "pivot_app/main.py", "production-release.json"])
def test_malformed_files_cannot_escape_staging(slots, bad):
    archive = make_archive(slots.root, bad)
    slots.candidate["artifact_sha256"] = host.digest(archive)
    with pytest.raises(RuntimeError, match="archive_member"):
        host.unpack(archive, slots.candidate)
    assert host.CURRENT.resolve() == slots.old and not slots.new.exists()


@pytest.mark.parametrize("key,value", [("SSH", "-oProxyCommand=other"), ("ROOT", "/app/../else"),
                                       ("URL", "http://example.invalid/pivot2/"),
                                       ("URL", "https://name@example.invalid/pivot2/")])
def test_rejects_untrusted_target_inputs(key, value):
    config = {"SSH": "alias", "ROOT": "/opt/pivot", "URL": "https://example.invalid/pivot2/"}
    config[key] = value
    with pytest.raises(RuntimeError):
        cli.target({"PIVOT_PRODUCTION_" + name: item for name, item in config.items()})


def test_heartbeat_requires_the_restarted_enrolled_worker(slots, monkeypatch):
    monkeypatch.setattr(host, "CONFIG", slots.root / "worker.toml")
    host.CONFIG.write_text(f'state_dir = "{slots.root}"')
    host.save(slots.root / "enrollment.json", {"worker_id": "enrolled"})
    row = {"id": "other", "last_seen_at": "2026-12-20T03:15:54Z", "paused": False, "revoked": False}
    monkeypatch.setattr(host, "get", lambda *args: json.dumps([row]))
    now = host.datetime.fromisoformat(row["last_seen_at"]).timestamp()
    monkeypatch.setattr(host.time, "time", lambda: now)
    with pytest.raises(RuntimeError, match="heartbeat"):
        host.heartbeat(now)
    row["id"] = "enrolled"
    with pytest.raises(RuntimeError, match="heartbeat"):
        host.heartbeat(now + 1)
    assert host.heartbeat(now) == now


def test_artifact_store_rejects_missing_or_mismatched_historical_reference(slots):
    blobs = slots.root / ".artifacts/blobs"
    blobs.mkdir(parents=True)
    payload = b"report"
    import hashlib
    good = hashlib.sha256(payload).hexdigest()
    (blobs / good).write_bytes(payload)

    class Result:
        def __init__(self, rows): self.rows = rows
        def __iter__(self): return iter(self.rows)

    class Db:
        def execute(self, query):
            return Result([([{"sha256": good}],)] if "tasks" in query else [([],)])

    assert host.verify_artifact_store(Db()) == 1
    (blobs / good).write_bytes(b"changed")
    with pytest.raises(RuntimeError, match="artifact_gap"):
        host.verify_artifact_store(Db())


def test_exclusive_check_rejects_in_flight_work_before_signalling(slots, monkeypatch):
    from contextlib import nullcontext
    monkeypatch.setattr(host, "database", lambda: nullcontext(None))
    monkeypatch.setattr(host, "busy", lambda db: True)
    monkeypatch.setattr(host, "stop", lambda *args: pytest.fail("stopped a busy worker"))
    with pytest.raises(RuntimeError, match="work_in_progress"):
        host.quiesce(slots.old, slots.meta)
    assert not host.JOURNAL.exists()


@pytest.mark.parametrize("failure", [True, False])
def test_recovery_verifies_old_slot_before_resuming_install(slots, monkeypatch, failure):
    from contextlib import nullcontext
    archive = make_archive(slots.root)
    digest = slots.candidate["artifact_sha256"] = host.digest(archive)
    archive.rename(host.PRIVATE / (digest + ".tar"))
    launches = []
    activations = []

    def quiesce(slot, operation):
        operation["witness"] = {}
        host.save(host.JOURNAL, operation)

    def checks(url, slot, since):
        launches.append(slot)
        assert host.CURRENT.resolve() == slot
        if failure and slot == slots.new:
            raise RuntimeError("bad_asset")
        return {"current": host.identity(slot)}

    monkeypatch.setattr(host, "quiesce", quiesce)
    monkeypatch.setattr(host, "migrate", lambda slot: "0005")
    monkeypatch.setattr(host, "database", lambda: nullcontext(None))
    monkeypatch.setattr(host, "schema_version", lambda db: "0005")
    monkeypatch.setattr(host, "health", lambda *args: None)
    monkeypatch.setattr(host, "process", lambda *args: None)
    monkeypatch.setattr(host, "start", lambda *args: None)
    monkeypatch.setattr(host, "checks", checks)
    monkeypatch.setattr(host, "verify_data", lambda _: {})
    monkeypatch.setattr(host, "activate", activations.append)
    if failure:
        with pytest.raises(RuntimeError, match="bad_asset"):
            host.install("", slots.meta, False)
        assert launches == [slots.new, slots.old]
        assert activations == [slots.old]
        assert host.CURRENT.resolve() == slots.old
    else:
        proof = host.install("", slots.meta, True)
        assert proof["drill"]["recovered"]["current"] == slots.previous
        assert launches == [slots.new, slots.old, slots.new]
        assert activations == [slots.old, slots.new]
        assert host.CURRENT.resolve() == slots.new
    assert not host.JOURNAL.exists()


def test_real_private_app_and_worker_drain_then_resume(database, slots, monkeypatch):
    """Fresh migrated PostgreSQL and loopback only. No external service or model."""
    from contextlib import ExitStack
    import secrets
    import socket
    import subprocess
    import sys
    import time

    from pivot_ledger import Ledger
    from pivot_ledger.types import sha256_text

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    monkeypatch.setattr(host, "API", f"http://127.0.0.1:{port}/")
    monkeypatch.setattr(host, "CONFIG", slots.root / "worker.toml")
    monkeypatch.setattr(host, "PYTHON", Path(sys.executable))
    host.CONFIG.write_text(f'state_dir = "{slots.root}"\nserver_url = "{host.API}"\nreadonly_only = true')
    (host.STATE / "local-stack").mkdir()
    ledger = Ledger(database)
    join = secrets.token_hex(24)
    try:
        ledger.issue_join_code(code_id="temporary", digest=sha256_text(join), ttl_s=60, uses=1, classes=["codex"])
        worker = ledger.enroll(join, "temporary-worker", {}, 1)
        host.save(slots.root / "enrollment.json", {"worker_id": worker.worker_id, "secret": worker.secret})
    finally:
        ledger.dispose()
    for name in cli.RUNTIME:
        if name.startswith("pivot_") or name in {"plugins", "agent"}:
            import shutil
            shutil.copytree(cli.ROOT / name, slots.old / name, ignore=shutil.ignore_patterns("__pycache__"))
    host.admit(slots.old, "draining", fresh=True, schema="0005")
    env = {"PIVOT_DATABASE_URL": database, "PIVOT_ADMIN_TOKEN": secrets.token_hex(24),
           "PIVOT_PORT": str(port), "HOME": str(slots.root), "PATH": os.environ["PATH"]}
    with ExitStack() as stack:
        for role, args in (("8441", ["-I", "-B", host.__file__, "app"]),
                           ("worker", ["-B", "-m", "pivot_worker", "run", "--config", str(host.CONFIG)])):
            started = time.time()
            child = subprocess.Popen([sys.executable, *args], cwd=slots.old, env=env,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     start_new_session=True)
            stack.callback(child.wait, timeout=12)
            stack.callback(child.terminate)
            if role == "8441":
                host.retry(lambda: host.health(host.API, slots.previous), 8)
                host.get(host.API, "api/v1/user/release-status", 403)
            else:
                assert host.retry(lambda: host.heartbeat(started), 8) >= started
        host.activate(slots.old)
        assert host.read(host.GATE)["phase"] == "active"


def test_resident_socket_reuses_process_and_requires_matching_receipt(slots, monkeypatch):
    """Exercise the real detached controller on a short, private Unix socket path."""
    import contextlib
    import sys
    import tempfile

    with tempfile.TemporaryDirectory(dir="/tmp") as directory:
        root = Path(directory).resolve()
        run = root / ".artifacts/production"
        private = run / "controller"
        private.mkdir(parents=True, mode=0o700)
        (run / "releases").mkdir()
        previous = run / "releases" / slots.previous["build_id"]
        previous.mkdir()
        host.save(previous / "production-release.json", slots.previous)
        (run / "current").symlink_to(previous)
        host.save(run / "status.json", {})
        for key, path in dict(ROOT=root, PRIVATE=private, SOCKET=private / "rpc",
                              PYTHON=Path(sys.executable)).items():
            monkeypatch.setattr(host, key, path)
        origin = "https://example.invalid/pivot2/"
        code = Path(host.__file__).read_bytes()
        try:
            status = host.resident(code, origin)
            assert not status["verified"]
            assert host.resident(code, origin)["updater_pid"] == status["updater_pid"]
            host.save(run / "status.json", {"current": slots.previous})
            assert host.rpc({"action": "status"})["verified"]
            assert host.resident(code + b"\n", origin)["updater_pid"] != status["updater_pid"]
            with pytest.raises(RuntimeError, match="wrong_origin"):
                host.resident(code, origin + "/else")
        finally:
            with contextlib.suppress(OSError):
                host.rpc({"action": "retire"}, timeout=3)


def test_private_target_is_used_without_mixing_environment_overrides(tmp_path, monkeypatch):
    directory = tmp_path.resolve()
    monkeypatch.setattr(cli, "OUTPUT", directory)
    profile = directory / "target.json"
    profile.write_text(json.dumps({"PIVOT_PRODUCTION_SSH": "approved", "PIVOT_PRODUCTION_ROOT": "/opt/pivot",
                                   "PIVOT_PRODUCTION_URL": "https://example.invalid/pivot2/"}))
    profile.chmod(0o600)
    ssh, root, _ = cli.target({})
    assert ssh[-1] == "approved" and root == "/opt/pivot"
    with pytest.raises(RuntimeError, match="missing"):
        cli.target({"PIVOT_PRODUCTION_SSH": "other"})
    profile.chmod(0o644)
    with pytest.raises(RuntimeError, match="unsafe"):
        cli.target({})


@pytest.mark.parametrize("script,cmd", [
    ("pivot_release_flow.py", ["release", "0.1.40"]),
    ("pivot_release_flow.py", ["accept", "--version", "0.1.40", "--commit", "x", "--state", ".", "--run-id", "1"]),
    ("pivot_release_flow.py", ["tag", "--version", "0.1.40", "--commit", "x", "--state", ".", "--execute"]),
    ("pivot_github_native_release.py", ["promote", "--version", "0.1.40", "--commit", "x", "--repo", ".",
                                        "--run-id", "1", "--directory", ".", "--gh", ".", "--execute"]),
])
def test_retired_cli_writes_stop_before_remote_access(script, cmd):
    import subprocess
    import sys
    result = subprocess.run([sys.executable, cli.ROOT / "scripts" / script, *cmd], capture_output=True)
    assert result.returncode == 2 and b"Use ./pivot release" in result.stderr


def test_migrations_allowed_pins_forward_compatible_0004():
    migration_0004 = cli.ROOT / "migrations/versions/0004_perf_indexes.py"
    migration_0005 = cli.ROOT / "migrations/versions/0005_claim_index.py"
    sha_0004 = host.digest(migration_0004)
    sha_0005 = host.digest(migration_0005)
    assert host.ALLOWED_NEW_MIGRATIONS == {
        "0004_perf_indexes.py": sha_0004,
        "0005_claim_index.py": sha_0005,
    }
    current = {"0001_initial_9_tables.py": "1" * 64, "0003_scopes.py": "3" * 64}
    assert host.migrations_allowed(current, current)
    assert host.migrations_allowed(current, {**current, "0004_perf_indexes.py": sha_0004})
    assert host.migrations_allowed(current, {**current, "0004_perf_indexes.py": sha_0004, "0005_claim_index.py": sha_0005})
    assert not host.migrations_allowed(current, {**current, "0003_scopes.py": "f" * 64})
    assert not host.migrations_allowed(current, {**current, "0004_perf_indexes.py": "f" * 64})
    assert not host.migrations_allowed(current, {**current, "0005_unknown.py": "5" * 64})


def test_migrate_skips_when_already_at_target_and_restores_on_failure(slots, monkeypatch):
    from contextlib import nullcontext

    monkeypatch.setattr(host, "database", lambda: nullcontext(None))
    monkeypatch.setattr(host, "schema_version", lambda db: host.TARGET_SCHEMA)
    assert host.migrate(slots.new) == host.TARGET_SCHEMA

    archive = make_archive(slots.root)
    digest = slots.candidate["artifact_sha256"] = host.digest(archive)
    archive.rename(host.PRIVATE / (digest + ".tar"))
    restored = []

    def quiesce(slot, operation):
        operation["witness"] = {}
        host.save(host.JOURNAL, operation)

    def fail_migrate(slot):
        raise RuntimeError("migration_failed")

    monkeypatch.setattr(host, "quiesce", quiesce)
    monkeypatch.setattr(host, "migrate", fail_migrate)
    monkeypatch.setattr(host, "restore", lambda url, op: restored.append(op) or {"current": slots.previous})
    with pytest.raises(RuntimeError, match="migration_failed"):
        host.install("", slots.meta, False)
    assert len(restored) == 1
    assert host.STAGE == "migrate_rolled_back"


def test_stop_escalates_to_sigkill_after_graceful_timeout(slots, monkeypatch):
    signals = []
    alive = [True, True, True, False]
    clock = iter([0.0, 0.5, 16.0, 16.1, 16.2])
    pidfile = slots.root / "8441.pid"
    pidfile.write_text("4242")

    monkeypatch.setattr(host, "pidfile", lambda role: pidfile)
    monkeypatch.setattr(host, "process", lambda role, slot: 4242 if (alive and alive.pop(0)) else None)
    monkeypatch.setattr(host.os, "killpg", lambda pid, sig: signals.append((pid, sig)))
    monkeypatch.setattr(host.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(host.time, "sleep", lambda _: None)

    host.stop("8441", slots.old)
    assert signals == [(4242, host.signal.SIGTERM), (4242, host.signal.SIGKILL)]
    assert not pidfile.exists()


def test_preflight_distinguishes_uninitialized_from_detached_data(slots, monkeypatch):
    empty = slots.root / "empty"
    for name, path in {"CURRENT": "current", "SLOTS": "slots", "STATE": "state",
                       "PG": "pg", "CONFIG": "config", "JOURNAL": "journal"}.items():
        monkeypatch.setattr(host, name, empty / path)
    with pytest.raises(RuntimeError, match="initial_install_required"):
        host.preflight(host.API)
    assert not empty.exists()
    host.PG.mkdir(parents=True)
    previous = host.PG / "PG_VERSION"
    previous.write_text("16")
    with pytest.raises(RuntimeError, match="existing_data_without_live_slot"):
        host.preflight(host.API)
    assert previous.read_text() == "16" and not host.CURRENT.exists()


def test_manifest_input_mismatch_leaves_previous_slot_live(slots):
    archive = make_archive(slots.root)
    slots.candidate.update(artifact_sha256=host.digest(archive), inputs=cli.release_inputs(cli.ROOT))
    with pytest.raises(RuntimeError, match="release_inputs_mismatch"):
        host.unpack(archive, slots.candidate)
    assert host.CURRENT.resolve() == slots.old and not slots.new.exists()

"""Synthetic source data, real detached worktrees, real PG and signed ASGI entrances."""
from dataclasses import replace
from datetime import timedelta
import hashlib
import json
import os
import subprocess
from unittest.mock import Mock

from fastapi import FastAPI
import httpx
import pytest
from sqlalchemy import select

from pivot_app.api.user import make_user_router
from pivot_app.api.worker import make_worker_router
from pivot_app.settings import CodingProject
from pivot_app.sse import EventBus
from pivot_ledger import Ledger, schema as S
from pivot_app.api.git_evidence import GitCapture
from pivot_ledger.git_evidence import STAGED_KIND
from pivot_worker.git_contract import MAX_BODY, MAX_TEXT_BYTES, valid_path
from pivot_ledger.types import sha256_text, utcnow
from pivot_worker.config import WorkerConfig
from pivot_worker.git_evidence import capture
from pivot_worker.host import _make_event
from pivot_worker.protocol import WorkerHttpClient
from pivot_worker.workspace import prepare_workspace
from tests.test_pinned_coding import API, COOKIE, HOST, KEY, OWNER, REGISTRY, cfg

APPROVED = ("added.txt", "removed.txt", "nested/modified.txt", "unmodified.txt",
            "non-text.txt", "large.txt", "symlink.txt", "hardlink.txt", "blocked/file.txt",
            "base-link.txt")


def git(repo, *argv):
    return subprocess.check_output(["git", "-C", str(repo), *argv], stderr=subprocess.DEVNULL).decode().strip()


@pytest.fixture()
def evidence(tmp_path):
    root = tmp_path / "projects"
    checkout = root / "fixture"
    checkout.mkdir(parents=True)
    git(checkout, "init")
    git(checkout, "config", "user.email", "fixture@example.invalid")
    git(checkout, "config", "user.name", "Fixture")
    (checkout / "nested").mkdir()
    (checkout / "nested/modified.txt").write_bytes(b"before\r\n")
    (checkout / "removed.txt").write_bytes(b"gone next\n")
    (checkout / "unmodified.txt").write_bytes(b"stay\n")
    (checkout / "base-link.txt").symlink_to("removed.txt")
    git(checkout, "add", "--all")
    git(checkout, "commit", "-m", "base")
    base = git(checkout, "rev-parse", "HEAD")
    (checkout / "nested/modified.txt").write_text("unrelated current HEAD\n")
    git(checkout, "commit", "-a", "-m", "unrelated head")
    other = git(checkout, "rev-parse", "HEAD")
    worker = WorkerConfig(HOST, "worker", "secret", "fixture", state_dir=tmp_path / "worker",
                          project_root=root, projects={KEY: {"directory": "fixture", "base_sha": base}},
                          git_snapshot_paths={KEY: APPROVED + ("only-local.txt",)})
    job = {"job_id": "job_fixture", "access": "worktree", "repo": {"key": KEY, "base_sha": base},
           "git_snapshot_paths": APPROVED + ("only-server.txt",)}
    work = prepare_workspace(job, worker.state_dir, project_root=root, projects=worker.projects)
    (work / "nested/modified.txt").write_bytes(b"after\r\n")
    (work / "added.txt").write_bytes(b"")
    (work / "removed.txt").unlink()
    (work / "non-text.txt").write_bytes(b"\x00BIN\x80")
    (work / "large.txt").write_bytes(b"A" * (MAX_TEXT_BYTES + 1))
    (work / "outside-scope.txt").write_bytes(b"MUST NOT LEAVE THE WORKER")
    (work / "symlink.txt").symlink_to("outside-scope.txt")
    os.link(work / "outside-scope.txt", work / "hardlink.txt")
    (work / "blocked").symlink_to(tmp_path, target_is_directory=True)
    (work / "only-local.txt").write_bytes(b"STOP LOCAL")
    (work / "only-server.txt").write_bytes(b"STOP SERVER")
    return worker, job, work, checkout, other


def test_real_git_capture(evidence):
    worker, job, work, checkout, other = evidence
    base = job["repo"]["base_sha"]
    status_before = git(work, "status", "--porcelain=v1")
    git(checkout, "config", "diff.external", "/nonexistent-pivot-test-diff")
    git(checkout, "config", "core.fsmonitor", "/nonexistent-pivot-test-monitor")
    raw = capture(job, work, worker)
    assert raw
    assert b"MUST NOT LEAVE" not in raw and b"STOP SERVER" not in raw and b"STOP LOCAL" not in raw
    bundle = GitCapture.model_validate_json(raw)
    assert (bundle.base_sha, bundle.head_sha, bundle.ref_name) == (base, base, None)
    assert git(checkout, "-c", "core.fsmonitor=false", "rev-parse", "HEAD") == other != base
    assert git(work, "-c", "core.fsmonitor=false", "status", "--porcelain=v1") == status_before
    assert {"non-text.txt", "large.txt", "symlink.txt", "hardlink.txt", "blocked/file.txt",
            "base-link.txt"} == set(bundle.omitted_paths)
    assert {f.path: (f.status, f.before, f.after) for f in bundle.files} == {
        "added.txt": ("added", None, ""),
        "removed.txt": ("deleted", "gone next\n", None),
        "nested/modified.txt": ("modified", "before\r\n", "after\r\n"),
    }
    assert capture(job, work, replace(worker, git_snapshot_paths={})) is None


@pytest.mark.parametrize("path", ["../out", "/tmp/out", ".git/config", "root/.env", "dot/../file",
                                  "keys/server.key", "dir/credentials.json", "foo\\bar", "dir//file"])
def test_deny_unsafe_scope(path):
    assert not valid_path(path)
    with pytest.raises(ValueError):
        CodingProject("a" * 40, ("fixture",), (path,))


def _seed(ledger, label, base, wid, *, session="user:primary", opened=True):
    now = utcnow()
    tid, jid = "tsk_" + label, "job_" + label
    pin = {"key": KEY, "base_sha": base}
    lease = "synthetic-" + label
    with ledger._tx() as db:
        if not db.get(S.Session, session):
            db.add(S.Session(session_id=session, channel="web", created_at=now, updated_at=now))
        db.add(S.Task(id=tid, session_id=session, state="working", plugin="code-change", access="worktree",
                      repo=KEY, goal="修复合成库存", dispatch_spec={"repo_pin": pin, "requirements": {"revision": 4}},
                      iteration=3, created_at=now, updated_at=now))
        db.flush()
        db.add(S.Job(id=jid, task_id=tid, iteration=3, state="leased", attempts=2, fencing_token=5,
                     worker_id=wid, lease_token_hash=sha256_text(lease),
                     lease_until=now + timedelta(seconds=(120 if opened else -1)),
                     envelope={"repo": pin, "access": "worktree", "executor": "claude-code", "revision": 4},
                     idempotency_key=jid, created_at=now, updated_at=now))
    return tid, jid, lease


async def test_owner_reads_only_exact_accepted_snapshot(database, tmp_path, evidence):
    worker, job, work, _, _ = evidence
    base = job["repo"]["base_sha"]
    body = capture(job, work, worker)
    digest = hashlib.sha256(body).hexdigest()
    ledger = Ledger(database)
    credential = ledger.enroll(ledger.create_join_code(ttl_s=300, uses=1), "evidence-fixture", {"os": "linux"}, 2)
    wid = credential.worker_id
    signed = WorkerHttpClient(HOST, wid, credential.secret)
    settings = replace(cfg(base), database_url=database, artifacts_dir=tmp_path / "products",
                       coding_projects={KEY: CodingProject(base, (wid,), APPROVED)})
    bus = EventBus()

    def app_at(s):
        built = FastAPI()
        built.include_router(make_user_router(ledger, REGISTRY, Mock(), bus, s, catalog=Mock()))
        built.include_router(make_worker_router(ledger, REGISTRY, bus, s))
        return built

    app = app_at(settings)
    tid, jid, lease = _seed(ledger, "source", base, wid)
    other_tid, _, _ = _seed(ledger, "other-task", base, wid)
    foreign, _, _ = _seed(ledger, "foreign-session", base, wid, session="peer:outside")
    _, expired, expired_lease = _seed(ledger, "expired", base, wid, opened=False)
    route = f"{API}/tasks/{tid}/git-snapshots"

    async def put(client, data=body, job_id=jid, token=lease, fence=5):
        addr = f"/api/v1/worker/jobs/{job_id}/git-snapshots/{hashlib.sha256(data).hexdigest()}"
        headers = signed._signed_headers("PUT", addr, data, {"Content-Type": "application/json",
                         "X-Pivot-Lease": token, "X-Pivot-Fence": str(fence)})
        return await client.put(addr, content=data, headers=headers)

    async def receipt(client, event, token=lease):
        addr = "/api/v1/worker/events"
        data = json.dumps(event).encode()
        headers = signed._signed_headers("POST", addr, data, {"Content-Type": "application/json", "X-Pivot-Lease": token})
        return await client.post(addr, content=data, headers=headers)

    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=HOST) as client:
            assert (await client.get(route)).status_code == 403
            assert (await client.get(route, params={"line_counts": "1"})).status_code == 403
            assert (await client.get(route, headers={**OWNER, "Origin": "https://outside.invalid"})).status_code == 403
            assert (await put(client, job_id=expired, token=expired_lease)).status_code == 403
            assert (await put(client, token="wrong")).status_code == 403
            assert (await put(client, fence=4)).status_code == 403
            assert (await put(client, b" " * (MAX_BODY + 1))).status_code == 413
            assert (await put(client, b'{"base_sha":"bad"}')).status_code == 422
            assert (await put(client)).status_code == 204
            assert (await put(client)).status_code == 204  # same validated capture is idempotent
            assert (await put(client, body + b" ")).status_code == 409
            assert (await client.get(route, headers=OWNER)).json() == {"snapshots": []}
            with ledger.readonly() as db:
                rows = db.scalars(select(S.Event).where(S.Event.kind == STAGED_KIND)).all()
                assert len(rows) == 1 and rows[0].detail["fence"] == 5
            denied = _make_event({"job_id": jid, "fencing_token": 5}, "completed", "", {})
            assert (await receipt(client, denied)).json()["status"] == "rejected_receipt"
            assert (await client.get(route, headers=OWNER)).json() == {"snapshots": []}
            old = _make_event({"job_id": jid, "fencing_token": 4}, "completed", "已修改 nested/modified.txt", {})
            assert (await receipt(client, old)).json()["status"] == "rejected_stale_fencing"
            done = _make_event({"job_id": jid, "fencing_token": 5}, "completed", "已修改 nested/modified.txt", {"changed_files": 3})
            assert (await receipt(client, done)).json()["status"] == "accepted"
            assert (await receipt(client, done)).json()["status"] == "duplicate"
            listing = await client.get(route, headers=OWNER)
            assert listing.headers["cache-control"] == "private, no-store"
            assert "after\\r\\n" not in listing.text and "before\\r\\n" not in listing.text
            (meta,) = listing.json()["snapshots"]
            assert all("line_counts" not in entry for entry in meta["files"])
            counted = await client.get(route, headers=OWNER, params={"line_counts": "1"})
            assert counted.headers["cache-control"] == "private, no-store"
            assert "gone next" not in counted.text
            (count_meta,) = counted.json()["snapshots"]
            counted_files = {entry["path"]: entry for entry in count_meta["files"]}
            assert counted_files["added.txt"]["line_counts"] == {"added": 0, "deleted": 0}
            assert counted_files["removed.txt"]["line_counts"] == {"added": 0, "deleted": 1}
            assert "line_counts" not in counted_files["nested/modified.txt"]
            assert all("before" not in entry and "after" not in entry for entry in count_meta["files"])
            for other in (other_tid, foreign):
                not_owner = await client.get(f"{API}/tasks/{other}/git-snapshots", headers=OWNER, params={"line_counts": "1"})
                assert not_owner.status_code == (404 if other == foreign else 200)
                if other != foreign:
                    assert not_owner.json() == {"snapshots": []}
            assert (meta["id"], meta["sha256"], meta["task_id"], meta["job_id"]) == (done["event_id"], digest, tid, jid)
            assert (meta["iteration"], meta["revision"], meta["attempt"], meta["fence"]) == (3, 4, 2, 5)
            assert set(meta["omitted_paths"]) == {"non-text.txt", "large.txt", "symlink.txt", "hardlink.txt",
                                                 "blocked/file.txt", "base-link.txt"}
            file_id = next(x["id"] for x in meta["files"] if x["path"] == "nested/modified.txt")
            relative = f"/git-snapshots/{meta['id']}/files/{file_id}"
            read = await client.get(f"{API}/tasks/{tid}{relative}", headers=OWNER)
            assert read.json() == {"id": file_id, "path": "nested/modified.txt", "status": "modified",
                                   "before": "before\r\n", "after": "after\r\n"}
            for other in (other_tid, foreign):
                assert (await client.get(f"{API}/tasks/{other}{relative}", headers=OWNER)).status_code == 404
            assert (await client.get(f"{API}/artifacts/{digest}", headers=OWNER)).status_code == 404
            generic_worker = f"/api/v1/worker/artifacts/{digest}"
            h = signed._signed_headers("GET", generic_worker, b"")
            assert (await client.get(generic_worker, headers=h)).status_code == 404
            task = (await client.get(f"{API}/tasks/{tid}", headers=OWNER)).json()
            assert digest not in json.dumps(task) and STAGED_KIND not in json.dumps(task)
            assert task["task"]["state"] != "done"  # accepted Job is not task delivery
            narrowed = replace(settings, coding_projects={KEY: CodingProject(base, (wid,), ("added.txt",))})
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app_at(narrowed)), base_url=HOST) as limited:
                assert (await limited.get(f"{API}/tasks/{tid}{relative}", headers=OWNER)).status_code == 404
                assert (await limited.get(route, headers=OWNER, params={"line_counts": "1"})).json() == {"snapshots": []}
            with ledger._tx() as db:
                db.get(S.Worker, wid).revoked = True
            assert (await client.get(route, headers=OWNER, params={"line_counts": "1"})).json() == {"snapshots": []}
            with ledger._tx() as db:
                db.get(S.Worker, wid).revoked = False
                db.get(S.Event, done["event_id"]).ingested_at -= timedelta(days=8)
            assert (await client.get(f"{API}/tasks/{tid}{relative}", headers=OWNER)).status_code == 404
            assert (await client.get(route, headers=OWNER, params={"line_counts": "1"})).json() == {"snapshots": []}
    finally:
        ledger.dispose()


def test_staged_identity_and_rev_change_without_pg(tmp_path, monkeypatch, evidence):
    """Exercise the real registration method and exact pointer binder, not a database engine."""
    from contextlib import contextmanager
    from types import SimpleNamespace
    from pivot_ledger import LedgerError
    from pivot_ledger.git_evidence import accepted_pointer, stage_id

    worker, spec, work, _, _ = evidence
    capture_body = capture(spec, work, worker)
    cap = GitCapture.model_validate_json(capture_body)
    base = spec["repo"]["base_sha"]
    digest = hashlib.sha256(capture_body).hexdigest()
    task = S.Task(id="tsk_stub", session_id="user:primary", state="working", access="worktree", repo=KEY,
                  dispatch_spec={"repo_pin": spec["repo"], "requirements": {"revision": 2}}, iteration=1)
    job = S.Job(id="job_stub", task_id=task.id, worker_id="w", state="leased", attempts=1, fencing_token=2,
                envelope={"repo": spec["repo"], "access": "worktree", "executor": "claude-code", "revision": 2},
                iteration=1, lease_until=utcnow() + timedelta(seconds=120), lease_token_hash=sha256_text("test-lease"))
    node = S.Worker(id="w", revoked=False, paused=False)
    records = {(S.Worker, node.id): node}
    db = SimpleNamespace(get=lambda table, key: records.get((table, key)),
                         add=lambda row: records.__setitem__((S.Event, row.id), row))

    @contextmanager
    def tx():
        yield db

    fake = SimpleNamespace(_tx=tx)
    projects = {KEY: CodingProject(base, ("w",), APPROVED)}
    monkeypatch.setattr("pivot_ledger.api.lock_job", lambda _db, _key: (task, job))
    persist = Mock()

    def stage(fence=2, sha=digest, token="test-lease", who="w", cfg=projects):
        Ledger.stage_git_snapshot(fake, who, job.id, sha, cap, cfg, token, fence, persist)

    assert accepted_pointer(db, task, job) is None
    for args in ({"fence": 1}, {"token": "old"}, {"who": "other"}, {"cfg": {}}):
        with pytest.raises(LedgerError) as exc:
            stage(**args)
        assert exc.value.status == 403
    with pytest.raises(LedgerError):
        stage(cfg={KEY: CodingProject(base, ("w",), ("added.txt",))})
    persist.assert_not_called()
    stage()
    stage()
    assert accepted_pointer(db, task, job) == digest
    assert db.get(S.Event, stage_id(job.id, 2)).actor == "w"
    assert persist.call_count == 2  # idempotent registration, integrity checked on upload replay
    with pytest.raises(LedgerError) as exc:
        stage(sha="c" * 64)
    assert exc.value.status == 409
    job.attempts, job.fencing_token = 2, 3
    assert accepted_pointer(db, task, job) is None
    with pytest.raises(LedgerError):
        stage()
    stage(fence=3)
    assert accepted_pointer(db, task, job) == digest
    task.dispatch_spec = {"repo_pin": spec["repo"], "requirements": {"revision": 3}}
    assert accepted_pointer(db, task, job) is None
    task.iteration += 1
    assert accepted_pointer(db, task, job) is None


def test_shipped_worker_reads_using_only_stdlib(tmp_path, evidence):
    """The exact bootstrap archive, no installed Pivot server or site packages."""
    import io
    from pathlib import Path
    import sys
    import tarfile
    from pivot_app.onboarding import worker_package

    package, digest = worker_package(str(Path(__file__).resolve().parents[1]))
    assert hashlib.sha256(package).hexdigest() == digest
    standalone = tmp_path / "standalone"
    standalone.mkdir()
    with tarfile.open(fileobj=io.BytesIO(package), mode="r:gz") as archive:
        archive.extractall(standalone, filter="data")
    worker, job, ws, _, _ = evidence
    config = dict(server_url=HOST, worker_id="fixture", secret="test-only", name="fixture",
                  state_dir=str(worker.state_dir), project_root=str(worker.project_root),
                  projects=worker.projects, git_snapshot_paths=worker.git_snapshot_paths)
    child = (
        "import json, sys, importlib.util\nfrom pathlib import Path\n"
        "sys.path.insert(0, sys.argv[1])\n"
        "assert importlib.util.find_spec('pivot_ledger') is None\n"
        "assert importlib.util.find_spec('pydantic') is None\n"
        "from pivot_worker.config import WorkerConfig\n"
        "from pivot_worker.git_evidence import capture\n"
        "c = json.loads(sys.argv[2]); c['state_dir'] = Path(c['state_dir']); c['project_root'] = Path(c['project_root'])\n"
        "sys.stdout.buffer.write(capture(json.loads(sys.argv[3]), Path(sys.argv[4]), WorkerConfig(**c)))\n"
    )
    raw = subprocess.check_output([sys.executable, "-I", "-S", "-B", "-c", child, str(standalone),
                                   json.dumps(config), json.dumps(job), str(ws)], cwd=standalone)
    assert [row.path for row in GitCapture.model_validate_json(raw).files] == [
        "added.txt", "nested/modified.txt", "removed.txt"
    ]


def test_git_snapshot_store_rejects_symlink_unsafe_directory_and_file(tmp_path):
    from pivot_app.api.git_evidence import _store

    outside = tmp_path / "outside"
    outside.mkdir(mode=0o700)
    protected = tmp_path / "evidence"
    protected.symlink_to(outside, target_is_directory=True)
    with pytest.raises(OSError):
        _store(protected / "digest", b"synthetic")
    assert not list(outside.iterdir())
    protected.unlink()
    protected.mkdir()
    protected.chmod(0o755)  # Independent of a private test-runner umask.
    with pytest.raises(PermissionError):
        _store(protected / "digest", b"synthetic")
    protected.chmod(0o700)
    trapped = outside / "protected.txt"
    trapped.write_text("fixture-private")
    (protected / "digest").symlink_to(trapped)
    with pytest.raises(OSError):
        _store(protected / "digest", b"synthetic")
    assert trapped.read_text() == "fixture-private"


def test_git_capture_does_not_expand_configured_directory(evidence):
    worker, job, ws, _, _ = evidence
    raw = capture({**job, "git_snapshot_paths": ["nested"]}, ws,
                  replace(worker, git_snapshot_paths={KEY: ("nested",)}))
    cap = GitCapture.model_validate_json(raw)
    assert cap.scanned_paths == [] and cap.omitted_paths == ["nested"] and cap.files == []


def test_optional_capture_failure_does_not_change_regular_receipt(evidence, monkeypatch):
    from types import SimpleNamespace
    from pivot_worker.host import WorkerHost

    worker, job, workspace, _, _ = evidence
    def fail_capture(*_):
        raise ImportError("missing optional module")

    monkeypatch.setattr("pivot_worker.git_evidence.capture", fail_capture)
    final = SimpleNamespace(kind="completed", detail={"changed_files": 3},
                            summary="已修改 nested/modified.txt", report="", question=None)
    client = Mock()
    sent = Mock(return_value={"status": "accepted"})
    host = SimpleNamespace(cfg=worker, client=client, _send=sent, _refuse=Mock())
    result = WorkerHost._report(host, job, "test-lease", final, 0, [], final_workspace=workspace)
    assert result == {"status": "accepted"}
    client.stage_git_snapshot.assert_not_called()
    sent.assert_called_once()
    assert sent.call_args.args[2] == "completed"

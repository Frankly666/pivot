"""HTTPS updater transport over real stdlib parsing, without sockets or services."""

from dataclasses import asdict
from datetime import datetime, timedelta, timezone
import hashlib
from http.client import BadStatusLine, HTTPException, HTTPResponse, IncompleteRead
from io import BytesIO
from threading import Lock
from types import SimpleNamespace
from urllib.error import HTTPError

import pytest

from pivot_release_update import artifact, control, discovery, supervisor
from pivot_release_update.manifest import Manifest, Release, UpdateError, canonical_json
from pivot_release_update.notes import NOTES_PATH
from pivot_release_update.supervisor import Health, ReleaseSupervisor, State

ORIGIN = "https://release.test"
NOW = datetime(2026, 12, 15, tzinfo=timezone.utc)
OLD = Release("1.0.0", "a" * 40, 1, "pg-1", 1)
BASIS, KEY, SIG = "c" * 64, bytes(32), bytes(64)
MANIFEST, SIGNATURE = "/stable/manifest.json", "/stable/manifest.sig"
BINDING = "synthetic-owner"
CHUNK_EOF = b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n8\r\nabc"
SHORT_BODY = b"HTTP/1.1 200 OK\r\nContent-Length: 8\r\n\r\nabc"


def sha(data):
    return hashlib.sha256(data).hexdigest()


class Response(HTTPResponse):
    def __init__(self, url, raw, fail_on_close=False):
        super().__init__(SimpleNamespace(makefile=lambda *a, **kw: BytesIO(raw)))
        self.url, self.fail_on_close = url, fail_on_close

    def geturl(self):
        return self.url

    def __exit__(self, *args):
        super().__exit__(*args)
        if self.fail_on_close:
            raise HTTPException("synthetic close failure")


class Opener:
    def __init__(self):
        self.payloads, self.calls, self.faults = {}, [], {}

    def open(self, req, timeout):
        assert req.full_url.startswith(ORIGIN + "/") and timeout == 12
        assert req.get_method() == "GET"
        path = req.full_url[len(ORIGIN):]
        self.calls.append(path)
        fault = self.faults.pop(path, None)
        if isinstance(fault, Exception):
            raise fault
        body = self.payloads[path]
        raw = b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % len(body) + body
        response = Response(req.full_url, fault if isinstance(fault, bytes) else raw, fault == "close")
        try:
            response.begin()
        except BaseException:
            response.close()
            raise
        return response


@pytest.fixture
def source(monkeypatch):
    opener = Opener()
    monkeypatch.setattr(artifact, "build_opener", lambda *args: opener)
    return artifact.HttpsSource(ORIGIN), opener


@pytest.mark.parametrize(("fault", "cause"), [
    (b"invalid status line\r\n\r\n", BadStatusLine),
    (CHUNK_EOF, IncompleteRead),
    ("close", HTTPException),
    (TimeoutError("synthetic timeout"), TimeoutError),
    (HTTPError(ORIGIN, 503, "synthetic status", None, None), HTTPError),
], ids=["open", "body", "exit", "timeout", "503"])
def test_https_source_maps_protocol_and_io_errors(source, fault, cause):
    client, opener = source
    opener.payloads[MANIFEST] = b"metadata"
    opener.faults[MANIFEST] = fault
    with pytest.raises(UpdateError, match="^release origin unavailable$") as failure:
        client.read_manifest()
    assert type(failure.value.__cause__) is cause
    assert opener.calls == [MANIFEST]


def test_https_source_does_not_hide_programming_errors(source):
    client, opener = source
    opener.faults[MANIFEST] = RuntimeError("not a transport failure")
    with pytest.raises(RuntimeError, match="not a transport failure"):
        client.read_manifest()


class Clock:
    elapsed = 0

    def monotonic(self):
        return self.elapsed

    def wait(self, seconds):
        self.elapsed += seconds

    @staticmethod
    def wall():
        return NOW  # A→B→A cannot rely on checked_at differing to revoke a nonce.


def bundle(build, sequence):
    release = Release(f"1.{sequence - 1}.0", build * 40, sequence, OLD.schema, OLD.worker_protocol)
    raw = release.build_id.encode()
    compat = canonical_json(dict(v=1, build_id=release.build_id, apis=[], runners=[], renderers=[], builtins=[]))
    base = canonical_json(dict(v=1, base_sha256=BASIS))
    notes = canonical_json(dict(v=1, build_id=release.build_id, version=release.version, locale="zh-CN",
                                features=["合成更新说明"], improvements=[], fixes=[]))
    files = {
        **{f"{root}/__init__.py": sha(b"") for root in control.SLOT_ROOTS},
        "frontend/dist/assets/index.js": sha(b"fixture"),
        discovery.COMPAT_PATH: sha(compat),
        control.RELEASE_BASIS: sha(base),
        NOTES_PATH: sha(notes),
    }
    archive = b"synthetic pre-admission fixture"
    manifest = Manifest(release, "linux", "amd64", 1, len(archive), sha(archive),
                        tuple(files.items()), sha(raw), NOW + timedelta(hours=1))
    payloads = {MANIFEST: raw, SIGNATURE: SIG, f"/compat/{sha(compat)}.json": compat,
                f"/compat/{sha(base)}.json": base, f"/notes/{sha(notes)}.json": notes,
                f"/artifacts/{sha(archive)}.tar": archive}
    return manifest, payloads


@pytest.fixture
def qa(source, monkeypatch):
    client, opener = source
    manifests, clock, journal = {}, Clock(), []

    def authorize(raw, sig, key, *, now):
        if raw not in manifests or sig != SIG or key != KEY or now != NOW:
            raise UpdateError("unverified synthetic metadata")
        return manifests[raw]

    for component in (control, discovery, supervisor):
        monkeypatch.setattr(component, "authenticate", authorize)
    monkeypatch.setattr(control, "monotonic", clock.monotonic)

    def load(build="b", sequence=2):
        manifest, payloads = bundle(build, sequence)
        manifests[payloads[MANIFEST]] = manifest
        opener.payloads = payloads
        return manifest, tuple(payloads)

    def controller(host=None, validate=lambda *args: None):
        host = host or SimpleNamespace(status=lambda: State("offline", OLD, None, 1, None))
        return control.ReleaseController(
            supervisor=host, source=client, key=KEY, platform=("linux", "amd64"), ready=lambda: True,
            inventory=lambda: control.Inventory(BASIS, (), ()), validate_slot=validate, validate_boot=validate,
            journal=SimpleNamespace(read=lambda: None, write=journal.append), now=clock.wall,
        )

    return SimpleNamespace(clock=clock, load=load, controller=controller, journal=journal,
                           client=client, opener=opener)


@pytest.mark.parametrize(("path_index", "fault", "expected", "reason"), [
    (0, CHUNK_EOF, "unchecked", None),
    (1, CHUNK_EOF, "unchecked", None),
    (2, CHUNK_EOF, "blocked", "compatibility_unknown"),
    (3, CHUNK_EOF, "blocked", "release_base_incompatible"),
    (4, CHUNK_EOF, "blocked", "notes_unverified"),
    (0, b"invalid status line\r\n\r\n", "unchecked", None),
    (0, SHORT_BODY, "unchecked", None),
], ids=["manifest", "signature", "compat", "foundation", "notes", "bad-status", "plain-eof"])
def test_poll_recovers_and_revokes_preexisting_confirmation(qa, path_index, fault, expected, reason):
    _, paths = qa.load()
    ctrl = qa.controller()
    ctrl.refresh()
    previous = ctrl.candidate
    old_nonce = ctrl.check(BINDING)["confirmation"]
    assert previous is not None and old_nonce
    qa.clock.wait(300)
    qa.opener.faults[paths[path_index]] = fault
    rounds = []

    def wait(interval):
        result = ctrl.read()
        rounds.append(result["state"])
        if len(rounds) == 1:
            assert result["state"] == expected and result["notes"] is None
            assert [row["code"] for row in result["findings"]] == ([reason] if reason else [])
            assert ctrl.candidate is None and ctrl.confirmations == {}
            assert ctrl.check(BINDING)["confirmation"] is None
            assert ctrl._next - qa.clock.elapsed == (60 if reason is None else 10)
        with pytest.raises(UpdateError, match="stale"):
            ctrl.confirm(old_nonce, BINDING)
        qa.clock.wait(interval)

    ctrl.poll(SimpleNamespace(is_set=lambda: len(rounds) == 2, wait=wait))
    assert rounds == [expected, "available"] and ctrl.candidate == previous
    assert ctrl.check(BINDING)["confirmation"] not in (None, old_nonce)
    assert not qa.journal and paths[-1] not in qa.opener.calls


def test_refresh_holds_single_flight_until_publish_and_never_reuses_nonce(qa):
    qa.load()
    ctrl = qa.controller()
    original, releases = Lock(), []

    def release():
        with ctrl._gate:
            target = ctrl.read()["target"]
            releases.append((original.locked(), target and target["build_id"], tuple(ctrl.confirmations)))
        original.release()

    ctrl._check = SimpleNamespace(acquire=original.acquire, release=release)
    ctrl.refresh()
    old_nonce = ctrl.check(BINDING)["confirmation"]
    qa.clock.wait(300)
    qa.load("f", 3)
    ctrl.refresh()
    qa.clock.wait(300)
    qa.load()
    ctrl.refresh()
    assert releases == [(True, "b" * 40, ()), (True, "f" * 40, ()), (True, "b" * 40, ())]
    with pytest.raises(UpdateError, match="stale"):
        ctrl.confirm(old_nonce, BINDING)
    assert not qa.journal


def test_cold_failure_can_be_checked_manually_after_backoff(qa, monkeypatch):
    _, paths = qa.load()
    ctrl = qa.controller()
    qa.opener.faults[MANIFEST] = CHUNK_EOF
    started = []
    monkeypatch.setattr(control, "Thread", lambda *, target, name, daemon: SimpleNamespace(
        start=lambda: (started.append(name), target())))
    ctrl.refresh()
    assert ctrl.read()["state"] == "unchecked"
    assert ctrl.check(BINDING)["confirmation"] is None and not started
    qa.clock.wait(60)
    assert ctrl.check(BINDING)["confirmation"] is None
    assert started == ["pivot-update-check"] and ctrl.read()["state"] == "available"
    assert paths[-1] not in qa.opener.calls and not qa.journal


def immediate_update(monkeypatch):
    def thread(*, target, args, name, daemon):
        assert name == "pivot-release" and not daemon
        return SimpleNamespace(start=lambda: target(*args))
    monkeypatch.setattr(control, "Thread", thread)


def test_confirmation_recheck_protocol_failure_does_not_download(qa, monkeypatch):
    _, paths = qa.load()
    calls = []
    host = SimpleNamespace(status=lambda: State("offline", OLD, None, 1, None),
                           apply=lambda *a, **kw: calls.append("apply"))
    ctrl = qa.controller(host)
    ctrl.refresh()
    nonce = ctrl.check(BINDING)["confirmation"]
    assert nonce
    qa.opener.faults[MANIFEST] = CHUNK_EOF
    immediate_update(monkeypatch)
    result = ctrl.confirm(nonce, BINDING)["operation"]
    assert (result["phase"], result["reason"]) == ("failed", "release_recheck_failed")
    assert ctrl.read()["state"] == "unchecked" and ctrl.candidate is None
    assert not calls and paths[-1] not in qa.opener.calls


def test_archive_protocol_failure_does_not_admit_candidate(qa, monkeypatch, tmp_path):
    manifest, paths = qa.load()
    root = tmp_path / "fixture"
    root.mkdir(mode=0o700)
    (root / "releases").mkdir(mode=0o700)
    old_path = root / "releases" / OLD.build_id
    old_path.mkdir(mode=0o700)
    (root / "current").symlink_to(old_path.relative_to(root))
    (root / "lock").touch(mode=0o600)
    state_file = root / "state.json"
    before = canonical_json(asdict(State("offline", OLD, None, 1, None)))
    state_file.write_bytes(before)
    state_file.chmod(0o600)
    reads, changes = [], []
    health = Health(OLD.build_id, "fixture-boot", OLD.schema, True, True, True)

    def read(release):
        reads.append(release)
        return health if release == OLD else None

    def mutate(*args):
        changes.append(args)
        raise AssertionError("service transition before archive verified")

    host = SimpleNamespace(read=read, quiesce=mutate, stop=mutate, start_maintenance=mutate,
                           activate=mutate, restore=mutate)
    manager = ReleaseSupervisor(root, install_id="offline", public_key=KEY, host_os="linux", arch="amd64",
                                source=qa.client, adapter=host, now=qa.clock.wall)
    ctrl = qa.controller(manager, mutate)
    ctrl.refresh()
    nonce = ctrl.check(BINDING)["confirmation"]
    assert nonce
    qa.opener.faults[paths[-1]] = CHUNK_EOF
    immediate_update(monkeypatch)
    result = ctrl.confirm(nonce, BINDING)["operation"]
    assert (result["phase"], result["reason"]) == ("failed", "release_verification_failed")
    assert any(row.phase == "download" and row.signed_total_bytes == manifest.archive_size for row in qa.journal)
    assert qa.opener.calls.count(paths[-1]) == 1 and reads == [OLD] and not changes
    assert state_file.read_bytes() == before and manager.status().high_water == 1
    assert (root / "current").resolve() == old_path and list((root / "releases").iterdir()) == [old_path]

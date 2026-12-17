"""Real Ed25519, feed codec, archive and disk slot; fixture identities/systemd/HTTP only."""
from pathlib import Path
from types import SimpleNamespace
import json
import os
import stat

from cryptography.hazmat.primitives.serialization import load_pem_private_key
import pytest

from deploy import cloud_service, initialize_github_update as init
from pivot_release_update import github_source as gh, managed
from pivot_release_update.fence import read_admission
from pivot_release_update.manifest import UpdateError, canonical_json as encode
from pivot_release_update.supervisor import ReleaseSupervisor
from tests.install import test_source_intranet as sample
from tests.test_release_github_source import ASSET_BASE, FOUNDATION, Opener, http, package, sha


@pytest.fixture
def installation(tmp_path, monkeypatch):
    sample_source = sample.SignedSnapshot()
    sample_source.setUp()
    try:
        sample_source.stable_archive()
        key = load_pem_private_key(sample_source.private.read_bytes(), None)
        first = sample_source.build
        receipt = sample_source.dist
        installation = {"mode": "intranet-http", "origin": sample.ORIGIN, "version": sample.VERSION,
                        "ingress_uid": sample.UID, "manifest_sha256": sha((receipt / "manifest.json").read_bytes()),
                        "build": sample.COMMIT, "tree": sample.TREE, "sequence": 1}
        runtime = encode({"bootstrap": first["bootstrap_sha256"], "installation_sha256": sha(encode(installation))})
        proof = encode({"v": 1, "instance": sample.INSTANCE, "profile_sha256": "e"*64, "schema": "0003",
                        "worker_protocol": 2, "runtime_sha256": sha(runtime),
                        "manifest_sha256": installation["manifest_sha256"]})
        (receipt / "approval.json").write_bytes(proof)
        (receipt / "runtime.seal").write_bytes(runtime)
        (receipt / "installation.json").write_bytes(encode(installation))
        args = SimpleNamespace(profile=tmp_path / "profile.json", profile_sha256="e"*64, receipt=receipt,
                               approval_sha256=sha(proof), check=False)
        root = tmp_path / "isolated"
        root.mkdir()
        root.chmod(0o710)
        base = tmp_path / "private-app"
        base.mkdir(mode=0o700)
        descriptor = tmp_path / "controller.json"
        descriptor.write_bytes(encode({"dsn": "postgresql://reader@127.0.0.1:18772/unit",
                                       "data_directory": str(base / "state/postgres")}))
        descriptor.chmod(0o600)
        profile = managed.Profile(sample.INSTANCE, base, root, os.getuid(), sample.UID+5, os.getgid(),
                                  sample.ORIGIN, None, key.public_key().public_bytes_raw(), FOUNDATION,
                                  None, descriptor, managed.GITHUB_SOURCE)
        original = Path.stat

        def app_owner(path, *a, **kw):
            info = original(path, *a, **kw)
            if path == base:
                return SimpleNamespace(st_uid=profile.app_uid, st_gid=os.getgid(), st_mode=info.st_mode)
            return info
        monkeypatch.setattr(Path, "stat", app_owner)
        monkeypatch.setattr(init, "approved_profile", lambda *_: profile)
        monkeypatch.setattr(init, "_read", lambda folder, name, maximum: (folder / name).read_bytes())
        monkeypatch.setattr(init.SystemdHost, "_pid", lambda host: None)
        opener = Opener()
        monkeypatch.setattr(gh, "build_opener", lambda *_: opener)
        compat = encode(dict(v=1, build_id=sample.COMMIT, apis=[], runners=[], renderers=[], builtins=[]))
        basis = encode(dict(v=1, base_sha256=FOUNDATION))
        notes = encode(dict(v=1, build_id=sample.COMMIT, version=sample.VERSION, locale="zh-CN",
                            features=["测试"], improvements=[], fixes=[]))
        data = {p: (sample_source.app / p).read_bytes() for p in first["files"]
                if p.split("/", 1)[0] in init.SLOT_ROOTS or p.startswith("frontend/dist/")}
        data.update({init.COMPAT_PATH: compat, init.RELEASE_BASIS: basis, init.NOTES_PATH: notes})

        def publish(*, edit=None, changes=None):
            files = {**data, **(edit or {})}
            payload = package(files)
            body = {k: first[k] for k in ("v", "channel", "sequence", "version", "build_id", "published_at",
                                           "expires_at", "os")}
            body.update(arch="amd64", schema="0003", worker_protocol=2, updater_protocol=1,
                        archive_size=len(payload), archive_sha256=sha(payload),
                        files={k: sha(v) for k, v in files.items()})
            raw = encode({**body, **(changes or {})})
            feed = gh.encode_feed(raw, key.sign(raw), compat, basis, notes)
            asset = f"{ASSET_BASE}/v{sample.VERSION}/{sha(payload)}.tar"
            opener.responses = {gh.FEED_URL: http(feed), asset: http(payload)}
            return asset
        asset = publish()
        yield SimpleNamespace(root=root, args=args, profile=profile, publish=publish, opener=opener, asset=asset)
    finally:
        sample_source.doCleanups()


def test_initialize_and_recover_authenticated_slot(installation, monkeypatch):
    i, profile = installation, installation.profile
    i.args.check = True
    init.initialize(i.args)
    assert not any(i.root.iterdir())
    assert i.opener.calls == [gh.FEED_URL, i.asset, gh.FEED_URL]
    i.args.check = False
    init.initialize(i.args)
    for path, mode in {"lock": 0o600, "releases": 0o710, "rpc": 0o750, "controller": 0o700,
                       "admission.json": 0o640, "state.json": 0o600, "current/pivot_app/main.py": 0o640}.items():
        assert stat.S_IMODE((i.root / path).stat().st_mode) == mode
    gate = read_admission(profile.gate, profile.controller_uid)
    assert gate.build_id == sample.COMMIT and gate.phase == "active"
    supervisor = ReleaseSupervisor(i.root, install_id=profile.installation, public_key=profile.raw_key,
                                   host_os="linux", arch="amd64", source=None, adapter=None, now=None,
                                   sharing_gid=profile.sharing_gid)
    state = supervisor.recover()
    assert state.current.build_id == sample.COMMIT and state.high_water == 1
    assert state.previous is state.operation is None
    unit = (i.root / "controller" / init.UNIT_NAME).read_text()
    args = f" --web-update {i.args.profile} {i.args.profile_sha256}\n"
    assert unit.count(args) == 2 and f" start{args}" in unit and f" ready{args}" in unit
    with pytest.raises(UpdateError):
        init.initialize(i.args)
    assert read_admission(profile.gate, profile.controller_uid) == gate
    monkeypatch.setattr(os, "geteuid", lambda: profile.app_uid)
    slot, fence, _ = managed.app_slot(profile, sample.INSTANCE)
    assert slot == (i.root / "current").resolve() and fence.claims_enabled


@pytest.mark.parametrize("problem", ["same-label-other-body", "another-protocol", "wrong-proof",
                                     "wrong-uid", "old-schema", "another-tree", "changed-feed",
                                     "tampered-signature", "bad-archive", "already-running", "changed-unit",
                                     "untouched-directory", "record-change", "unsafe-unit-argument"])
def test_bad_evidence_refuses_to_activate(installation, problem, monkeypatch):
    i = installation
    if problem == "same-label-other-body":
        i.publish(edit={"pivot_app/main.py": b"different but signed"})
    elif problem == "another-protocol":
        i.publish(changes={"worker_protocol": 3})
    elif problem == "wrong-uid":
        monkeypatch.setattr(init.os, "geteuid", lambda: i.profile.app_uid)
    elif problem == "old-schema":
        i.publish(changes={"schema": "0002"})
    elif problem == "another-tree":
        record = i.args.receipt / "installation.json"
        record.write_bytes(encode({**json.loads(record.read_bytes()), "tree": "d"*40}))
        seal = i.args.receipt / "runtime.seal"
        seal.write_bytes(encode({**json.loads(seal.read_bytes()), "installation_sha256": sha(record.read_bytes())}))
        approval = i.args.receipt / "approval.json"
        approval.write_bytes(encode({**json.loads(approval.read_bytes()), "runtime_sha256": sha(seal.read_bytes())}))
        i.args.approval_sha256 = sha(approval.read_bytes())
    elif problem == "changed-feed":
        prepare = init._prepare

        def replace_feed(*args):
            prepare(*args)
            i.publish(changes={"sequence": 2})
        monkeypatch.setattr(init, "_prepare", replace_feed)
    elif problem == "wrong-proof":
        i.args.approval_sha256 = "0" * 64
    elif problem == "tampered-signature":
        (i.args.receipt / "manifest.sig").write_bytes(b"x"*64)
    elif problem == "record-change":
        (i.args.receipt / "installation.json").write_bytes(b"{}")
    elif problem == "bad-archive":
        i.opener.responses[i.asset] = http(b"short")
    elif problem == "already-running":
        monkeypatch.setattr(init.SystemdHost, "_pid", lambda host: 1)
    elif problem == "changed-unit":
        pids = iter([None, 1])
        monkeypatch.setattr(init.SystemdHost, "_pid", lambda host: next(pids))
    elif problem == "untouched-directory":
        (i.root / "other").write_text("preserve this")
    elif problem == "unsafe-unit-argument":
        i.args.profile = Path("/unsafe/other\nExecStart=broken")
    original = list(i.root.iterdir())
    with pytest.raises((UpdateError, init.pivot.Blocked, init.InvalidSignature, cloud_service.local.Blocked)):
        init.initialize(i.args)
    assert list(i.root.iterdir()) == original


def test_failed_final_switch_leaves_no_admission(installation, monkeypatch):
    original = Path.rename

    def interrupt(path, target):
        if path.name == "admission.json":
            raise OSError("simulated failure before admission")
        return original(path, target)
    monkeypatch.setattr(Path, "rename", interrupt)
    with pytest.raises(OSError):
        init.initialize(installation.args)
    assert not installation.profile.gate.exists()
    with pytest.raises(UpdateError):
        init.initialize(installation.args)

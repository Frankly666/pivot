"""Native release integration: simulated HTTP, machine identities and gh; actual codec, controller and slots."""
from contextlib import contextmanager
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
import json
import os
import stat

import pytest

from deploy import cloud_service, initialize_github_update as init
from pivot_release_update import managed
from pivot_release_update.control import Inventory, Journal, ReleaseController
from pivot_release_update.fence import read_admission
from pivot_release_update.github_native import pivot
from pivot_release_update.manifest import UpdateError, canonical_json as encode
from pivot_release_update.supervisor import ReleaseSupervisor
from tests.install import test_source_intranet as sample
from tests.test_release_github_source import package, sha
from tests.test_release_update import Host
from tests.test_release_web_update import BIND, OTHER, terminal, wait_for


@pytest.fixture
def installation(tmp_path, monkeypatch):
    # Each fixture is a different synthetic repository with the same tag and
    # release ID. Keep immutable evidence reuse strictly inside one fixture.
    for cached in (pivot._proof_bytes, pivot._release_target):
        cached.cache_clear()
    sample_source = sample.SignedSnapshot()
    # Reuse synthetic application files; no Ed25519 signing or private keys in these cases.
    monkeypatch.setattr(sample_source, "run_openssl", lambda *a: None)
    monkeypatch.setattr(sample_source, "sign", lambda: None)
    sample_source.setUp()
    try:
        for name in pivot.STABLE_REQUIRED - pivot.SOURCE_REQUIRED:
            sample_source.put(name, b"synthetic file only")
        sample_source.put(sample.ENTRY, f"document.body.dataset.pivotBuild='{sample.COMMIT}'".encode())
        first = dict(sample_source.metadata(), channel="stable", expires_at=pivot.NATIVE_TIME)
        receipt = sample_source.dist
        (receipt / "manifest.json").write_bytes(encode(first))
        files = {k: (sample_source.app / k).read_bytes() for k in first["files"]}
        fixed = {k: h for k, h in first["files"].items() if k.split("/", 1)[0] not in init.SLOT_ROOTS
                 and not k.startswith(("frontend/dist/", "packaging/install/"))}
        foundation = {"v": 1, "base_sha256": sha(encode(fixed))}
        installation = {"mode": "intranet-http", "origin": sample.ORIGIN, "version": sample.VERSION,
                        "ingress_uid": sample.UID, "manifest_sha256": sha((receipt / "manifest.json").read_bytes()),
                        "build": sample.COMMIT, "tree": sample.TREE, "sequence": 1}
        runtime = encode({"bootstrap": first["bootstrap_sha256"], "installation_sha256": sha(encode(installation)),
                          "source": "/opt/pivot-python-3.12.16/bin/python3.12"})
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
                                  sample.ORIGIN, None, None, foundation["base_sha256"], None, descriptor,
                                  managed.NATIVE_SOURCE, tmp_path / "gh", "f"*64, tmp_path / "roots", "b"*64)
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
        api, blobs, requests, calls = {}, {}, [], []

        @contextmanager
        def stream(asset):
            calls.append(asset["name"])
            with BytesIO(blobs[asset["name"]]) as payload:
                yield payload

        def metadata(path):
            requests.append(path)
            return api[path]

        def attestation(policy, raw, proof, commit, tag):
            pivot.require(proof == b"fixture:" + sha(raw).encode() and json.loads(raw)["commit"] == commit
                          and json.loads(raw)["tag"] == tag, "untrusted test proof")
        monkeypatch.setattr(pivot, "_metadata", metadata)
        monkeypatch.setattr(pivot, "_asset_stream", stream)
        monkeypatch.setattr(pivot, "verify_attestation", attestation)

        def publish(*, edit=None, changes=None, version=sample.VERSION, commit=sample.COMMIT, seq=1):
            tag = "v" + version
            data = {**files, sample.ENTRY: f"document.body.dataset.pivotBuild='{commit}'".encode()}
            spec = dict(first, version=version, build_id=commit, sequence=seq,
                        files={k: sha(v) for k, v in data.items()}, file_sizes={k: len(v) for k, v in data.items()})
            source = package({"manifest.json": encode(spec), **{"files/" + k: data[k] for k in sorted(data)}})
            compat = dict(v=1, build_id=commit, apis=[], runners=[], renderers=[], builtins=[])
            notes = dict(v=1, build_id=commit, version=version, locale="zh-CN",
                         features=["测试"], improvements=[], fixes=[])
            overlay = {p: v for p, v in data.items() if p.split("/", 1)[0] in init.SLOT_ROOTS
                       or p.startswith("frontend/dist/")}
            overlay.update({init.COMPAT_PATH: encode(compat), init.RELEASE_BASIS: encode(foundation),
                            init.NOTES_PATH: encode(notes), **(edit or {})})
            payload = package(overlay)
            body = {k: spec[k] for k in ("v", "channel", "sequence", "version", "build_id", "published_at",
                                          "expires_at", "os")}
            body.update(arch="amd64", schema="0003", worker_protocol=2, updater_protocol=1,
                        archive_size=len(payload), archive_sha256=sha(payload),
                        files={k: sha(v) for k, v in overlay.items()})
            name = f"pivot-{version}-linux-amd64-source.tar"
            raw = encode(dict(v=1, source=pivot.NATIVE, repository=pivot.REPOSITORY, repository_id=pivot.REPOSITORY_ID,
                              tag=tag, commit=commit, tree=sample.TREE, version=version, sequence=seq,
                              source_name=name, source_size=len(source), source_sha256=sha(source),
                              manifest={**body, **(changes or {})}, compat=compat, foundation=foundation, notes=notes))
            base_url = f"https://github.com/{pivot.REPOSITORY}/releases/"
            blobs.clear()
            blobs.update({pivot.INDEX: raw, pivot.BUNDLE: b"fixture:" + sha(raw).encode(),
                          name: source, sha(payload) + ".tar": payload})
            api.clear()
            api[""] = dict(id=pivot.REPOSITORY_ID, full_name=pivot.REPOSITORY, visibility="public",
                           private=False, archived=False)
            api["/releases/latest"] = dict(
                id=seq, draft=False, immutable=True, prerelease=False, published_at=first["published_at"],
                tag_name=tag, html_url=base_url + "tag/" + tag,
                assets=[dict(name=k, size=len(v), digest="sha256:" + sha(v), state="uploaded",
                             browser_download_url=base_url + "download/" + tag + "/" + k) for k, v in blobs.items()])
            api["/git/ref/tags/" + tag] = dict(ref="refs/tags/" + tag, object=dict(type="tag", sha="d"*40))
            api["/git/tags/" + "d"*40] = dict(tag=tag, sha="d"*40, object=dict(type="commit", sha=commit))
            api["/git/commits/" + commit] = dict(sha=commit, tree=dict(sha=sample.TREE))
            return sha(payload) + ".tar"

        asset = publish()
        for name in (pivot.INDEX, pivot.BUNDLE):
            (receipt / name).write_bytes(blobs[name])
        yield SimpleNamespace(root=root, args=args, profile=profile, publish=publish, api=api, blobs=blobs,
                              first=first, asset=asset, requests=requests, calls=calls)
    finally:
        sample_source.doCleanups()
        for cached in (pivot._proof_bytes, pivot._release_target):
            cached.cache_clear()


def opts(i):
    return SimpleNamespace(version=sample.VERSION, build_commit=sample.COMMIT, build_tree=sample.TREE,
                           bootstrap_sha256=i.first["bootstrap_sha256"], github_stable=True)


def test_managed_unit_binds_sealed_base_interpreter(installation):
    i = installation
    source = json.loads((i.args.receipt / "runtime.seal").read_bytes())["source"]
    unit = init._receipt(i.profile, i.args, datetime.now(timezone.utc))[2].decode("ascii")
    assert source == "/opt/pivot-python-3.12.16/bin/python3.12"
    assert unit.count(f"={source} -I -B -S /usr/local/libexec/pivot2-v1/bootstrap.py") == 2
    assert "/usr/bin/python3" not in unit


def test_acquire_and_unpack(installation, tmp_path):
    i = installation
    assert pivot.acquire_stable(opts(i), tmp_path) == i.first
    assert (tmp_path / "app" / sample.ENTRY).is_file()
    assert i.asset not in i.calls


@pytest.mark.parametrize("problem", ["wrong-repo", "mutable", "another-tree", "unsigned-tag", "prerelease",
                                     "extra-file", "bad-source", "altered-proof", "wrong-commit", "draft",
                                     "bad-digest", "changed-url", "another-body", "other-host"])
def test_acquire_denies_untrusted(installation, problem, tmp_path):
    i = installation
    pub = i.api["/releases/latest"]
    args = opts(i)
    if problem == "wrong-repo":
        i.api[""]["id"] += 1
    elif problem == "mutable":
        pub["immutable"] = False
    elif problem == "unsigned-tag":
        i.api["/git/ref/tags/v" + sample.VERSION]["object"]["type"] = "commit"
    elif problem == "another-tree":
        i.api["/git/commits/" + sample.COMMIT]["tree"]["sha"] = "e"*40
    elif problem in {"prerelease", "draft"}:
        pub[problem] = True
    elif problem == "extra-file":
        pub["assets"].append(pub["assets"][0])
    elif problem == "bad-source":
        i.blobs[f"pivot-{sample.VERSION}-linux-amd64-source.tar"] = b"broken"
    elif problem == "altered-proof":
        i.blobs[pivot.BUNDLE] = b"another"
    elif problem == "wrong-commit":
        args.build_commit = "f"*40
    elif problem == "bad-digest":
        pub["assets"][1]["digest"] = "sha256:" + "2"*64
    elif problem == "changed-url":
        pub["assets"][0]["browser_download_url"] += "?redirect"
    elif problem == "another-body":
        i.publish(edit={"pivot_app/main.py": b"not in original"})
    elif problem == "other-host":
        pub["html_url"] = "https://invalid.example/"
    with pytest.raises(pivot.Blocked):
        pivot.acquire_stable(args, tmp_path)
    assert not (tmp_path / "app").exists()


def test_initialize_and_recover_authenticated_slot(installation, monkeypatch):
    i, profile = installation, installation.profile
    i.args.check = True
    init.initialize(i.args)
    assert not any(i.root.iterdir())
    assert i.calls == [pivot.INDEX, pivot.BUNDLE, i.asset]
    assert i.requests.count("/releases/latest") == 3  # approval, download and final admission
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
            i.publish(commit="c"*40, version="1.2.4", seq=2)
        monkeypatch.setattr(init, "_prepare", replace_feed)
    elif problem == "wrong-proof":
        i.args.approval_sha256 = "0" * 64
    elif problem == "tampered-signature":
        (i.args.receipt / pivot.BUNDLE).write_bytes(b"x"*64)
    elif problem == "record-change":
        (i.args.receipt / "installation.json").write_bytes(b"{}")
    elif problem == "bad-archive":
        i.blobs[i.asset] = b"short"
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
    with pytest.raises((UpdateError, init.pivot.Blocked, cloud_service.local.Blocked)):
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



@pytest.fixture
def web_switch(installation, monkeypatch):
    """An actual subprocess with synthetic health replies, not production systemd or a browser."""
    from tests import test_release_update as adapter

    i = installation
    init.initialize(i.args)
    monkeypatch.setattr(adapter, "CHILD", adapter.CHILD.replace("'pg-1'", "'0003'"))
    now = lambda: datetime.now(timezone.utc)
    source, host = managed.release_source(i.profile, now=now), Host()
    manager = ReleaseSupervisor(i.root, install_id=i.profile.installation, public_key=None, host_os="linux",
                                arch="amd64", source=source, adapter=host, now=now, sharing_gid=i.profile.sharing_gid)
    host.old_boot = host.restore(manager.status().current).boot_id
    lifecycle = []

    def before_writes(release, inventory):
        lifecycle.append("checked")
        if i.withdraw:
            i.api["/releases/latest"]["immutable"] = False

    def verify(manifest, payload, old):
        managed.check_web_slot(payload, manifest.release.build_id, dict(manifest.files))
        lifecycle.append("staged")

    ctrl = ReleaseController(
        supervisor=manager, source=source, key=None, platform=("linux", "amd64"), ready=lambda: True,
        inventory=lambda: Inventory(i.profile.base_digest, (), ()), validate_slot=verify,
        validate_boot=before_writes, journal=Journal(i.root / "controller" / "operation.json"), now=now)
    i.manager, i.ctrl, i.source, i.host, i.lifecycle = manager, ctrl, source, host, lifecycle
    i.withdraw, i.new = False, "c"*40
    i.calls.clear()
    i.requests.clear()
    try:
        yield i
    finally:
        wait_for(lambda: not ctrl.active)
        host.close()


@pytest.mark.parametrize("mode", ["success", "withdraw", "bad-assets", "start", "bad-payload", "withdraw-early"])
def test_owner_confirmation_refresh_and_single_writer(web_switch, mode):
    i = web_switch
    i.ctrl.refresh()
    assert i.ctrl.read()["state"] == "current"
    i.calls.clear()
    i.requests.clear()
    i.ctrl._next = 0
    i.ctrl.refresh()
    assert i.requests == ["/releases/latest"] and not i.calls
    asset = i.publish(version="1.2.4", seq=2, commit=i.new)
    i.ctrl._next = 0
    i.ctrl.refresh()
    assert i.ctrl.read()["state"] == "available" and i.calls == [pivot.INDEX, pivot.BUNDLE]
    nonce = i.ctrl.check(BIND)["confirmation"]
    with pytest.raises(UpdateError, match="unknown"):
        i.ctrl.confirm(nonce, OTHER)
    assert i.manager.status().current.build_id == sample.COMMIT
    if mode == "withdraw":
        i.withdraw = True
    elif mode == "withdraw-early":
        i.api["/releases/latest"]["immutable"] = False
    elif mode == "bad-payload":
        i.blobs[asset] = b"broken"
    elif mode in {"bad-assets", "start"}:
        i.host.failure = mode
    i.ctrl.confirm(nonce, BIND)
    expected = "installed" if mode == "success" else (
        "failed" if mode in {"withdraw-early", "bad-payload"} else "rolled_back")
    terminal(i, expected)
    state = i.manager.status()
    selected = i.new if mode == "success" else sample.COMMIT
    assert state.current.build_id == selected and i.host.read(state.current).writes_enabled
    assert (i.root / "current").resolve() == i.root / "releases" / selected
    assert (i.new in i.host.activated) == (mode == "success")
    if mode in {"success", "withdraw"}:
        assert i.lifecycle == ["staged", "checked"]
    if mode == "withdraw-early":
        assert asset not in i.calls
    else:
        assert i.calls.count(asset) == 1
    with pytest.raises(UpdateError, match="unknown"):
        i.ctrl.confirm(nonce, BIND)


def test_native_proof_cache_bound_to_observation(web_switch):
    from pivot_release_update.discovery import ReleaseDiscovery
    from threading import Thread

    i = web_switch
    now = lambda: datetime.now(timezone.utc)
    probe = ReleaseDiscovery(current=i.manager.status().current, source=i.source, public_key=None,
                             platform=("linux", "amd64"), high_water=1, ready=lambda: True, now=now)
    assert probe.read(()).state == "unchecked"
    raw, proof = i.source.read_manifest()
    assert probe.check((), signed=(raw, proof)).state == "current"
    assert probe.check((), signed=(raw, proof+b"x")).state == "unchecked"
    result = []
    t = Thread(target=lambda: result.append(probe.check((), signed=(raw, proof)).state))
    t.start()
    t.join(2)
    assert result == ["unchecked"]


def test_limit_defers_all_github_requests_without_an_alternate_source(web_switch, monkeypatch):
    calls = []

    def limited(path):
        calls.append(path)
        raise pivot.Throttled(SimpleNamespace(headers={"Retry-After": "600"}))
    monkeypatch.setattr(pivot, "_metadata", limited)
    for force in (False, True):
        with pytest.raises(UpdateError):
            web_switch.source.read_manifest(force=force)
    assert calls == ["/releases/latest"]


@contextmanager
def fake_admin(path, *, admin, maximum):
    assert admin
    with path.open("rb") as src:
        yield src.fileno(), {"sha256": sha(path.read_bytes()), "size": path.stat().st_size}


@pytest.mark.parametrize("managed", [False, True])
def test_offline_gh_is_pinned_and_bound(tmp_path, monkeypatch, managed):
    gh, roots = tmp_path / "gh", tmp_path / "roots"
    gh.write_bytes(b"gh fixture")
    roots.write_bytes(b"root fixture")
    policy = SimpleNamespace(gh=gh, gh_sha256=sha(gh.read_bytes()), trusted_root=roots,
                             trusted_root_sha256=sha(roots.read_bytes()))
    policy._managed_verifiers = managed

    def verifier_files(path, *, admin, maximum):
        assert admin is (not managed)
        assert path in (gh, roots)
        return fake_admin(path, admin=True, maximum=maximum)

    monkeypatch.setattr(pivot, "regular", verifier_files)
    raw, proof = b"index", b"fixture\n"
    ref = "refs/tags/v" + sample.VERSION
    cert = dict(issuer="https://token.actions.githubusercontent.com", runnerEnvironment="github-hosted",
                buildSignerDigest=sample.COMMIT, sourceRepositoryIdentifier=str(pivot.REPOSITORY_ID),
                sourceRepositoryURI="https://github.com/" + pivot.REPOSITORY, sourceRepositoryRef=ref,
                sourceRepositoryDigest=sample.COMMIT, buildSignerURI="https://github.com/" + pivot.WORKFLOW + "@" + ref)
    result = [dict(verificationResult=dict(
        signature=dict(certificate=cert), verifiedTimestamps=[{}],
        statement=dict(predicateType="https://slsa.dev/provenance/v1",
                       subject=[dict(name=pivot.INDEX, digest=dict(sha256=sha(raw)))])))]

    def invoke(argv, **kw):
        assert kw["executable"] == "/proc/self/fd/" + str(kw["pass_fds"][0])
        assert not ({"GH_TOKEN", "GITHUB_TOKEN", "HTTPS_PROXY"} & kw["env"].keys())
        assert argv[1:4] == ["attestation", "verify", pivot.INDEX] and "--deny-self-hosted-runners" in argv
        assert argv[argv.index("--signer-digest")+1] == argv[argv.index("--source-digest")+1] == sample.COMMIT
        assert argv[argv.index("--source-ref")+1] == ref
        assert argv[argv.index("--signer-workflow")+1] == pivot.WORKFLOW
        assert (kw["cwd"] / pivot.BUNDLE).read_bytes() == proof and (kw["cwd"] / pivot.INDEX).read_bytes() == raw
        assert (kw["cwd"] / "roots.jsonl").read_bytes() == roots.read_bytes()
        return SimpleNamespace(returncode=0, stdout=encode(result))
    monkeypatch.setattr(pivot.subprocess, "run", invoke)
    verify = lambda: pivot.verify_attestation(policy, raw, proof, sample.COMMIT, "v" + sample.VERSION)
    verify()
    for k in list(cert) + ["githubWorkflowTrigger"]:
        with monkeypatch.context() as change:
            change.setitem(cert, k, "unexpected")
            with pytest.raises(pivot.Blocked):
                verify()
    result.append(result[0])
    with pytest.raises(pivot.Blocked):
        verify()
    result.pop()
    for file in (gh, roots):
        content = file.read_bytes()
        file.write_bytes(b"unknown")
        with pytest.raises(pivot.Blocked):
            verify()
        file.write_bytes(content)


def test_profile_draft_is_local_and_single_mode(installation, monkeypatch, tmp_path):
    from deploy import prepare_github_update_profile as helper
    profile = installation.profile
    monkeypatch.setattr(pivot, "regular", fake_admin)
    profile.gh.write_bytes(b"gh fixture")
    profile.trusted_root.write_bytes(b"root fixture")
    host = {k: str(getattr(profile, k)) if isinstance(getattr(profile, k), Path) else getattr(profile, k)
            for k in managed.HOST_FIELDS}
    src, dest = tmp_path / "host", tmp_path / "v3"
    src.write_bytes(encode(host))
    args = ["--host", str(src), "--output", str(dest), "--github-immutable", "--gh", str(profile.gh),
            "--gh-sha256", sha(profile.gh.read_bytes()), "--trusted-root", str(profile.trusted_root),
            "--trusted-root-sha256", sha(profile.trusted_root.read_bytes())]
    with pytest.raises(SystemExit):
        helper.main([*args, "--public-key", "legacy"])
    assert not dest.exists() and helper.main(args) == 0
    saved = dest.read_bytes()
    parsed = managed._decode_profile(saved)
    assert parsed.source == pivot.NATIVE and parsed.raw_key is None
    assert helper.main(args) != 0 and dest.read_bytes() == saved
    for change in (dict(v=2), dict(raw_key="9"*64), dict(source=managed.GITHUB_SOURCE), dict(gh="../gh")):
        with pytest.raises(UpdateError):
            managed._decode_profile(encode({**json.loads(saved), **change}))

"""Maintainer release-flow contracts: no formal publish and no trust relaxation."""
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import tarfile
from types import SimpleNamespace
import zipfile

import pytest

from install import pivot as installer
from pivot_release_update import managed
from pivot_release_update.github_native import NativeSource, pivot as github_pivot
from pivot_release_update.manifest import UpdateError, canonical_json, native_source
from scripts import pivot_release_flow as flow


ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 18, tzinfo=timezone.utc)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def load_candidate_source():
    path = ROOT / "packaging/acceptance/candidate_source.py"
    spec = importlib.util.spec_from_file_location("pivot_candidate_source_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write_ustar(path, entries):
    with tarfile.open(path, "w", format=tarfile.USTAR_FORMAT) as archive:
        for name, data in entries:
            member = tarfile.TarInfo(name)
            member.mode, member.size = 0o644, len(data)
            archive.addfile(member, io.BytesIO(data))


def write_tar_member(path, entries, *, kind, linkname=""):
    with tarfile.open(path, "w", format=tarfile.USTAR_FORMAT) as archive:
        for name, data in entries:
            member = tarfile.TarInfo(name)
            member.mode, member.size = 0o644, len(data)
            if kind == "link" and name == "files/install/pivot.py":
                member.type, member.linkname, member.size = tarfile.SYMTYPE, linkname, 0
                archive.addfile(member)
            else:
                archive.addfile(member, io.BytesIO(data))


def tar_bytes(entries):
    payload = io.BytesIO()
    with tarfile.open(fileobj=payload, mode="w", format=tarfile.USTAR_FORMAT) as archive:
        for member, data in entries:
            archive.addfile(member, io.BytesIO(data) if data is not None else None)
    return payload.getvalue()


@contextmanager
def regular_from_disk(path, *, admin=False, maximum=128 * 1024 * 1024):
    del admin
    raw = Path(path).read_bytes()
    assert len(raw) <= maximum
    fd = os.open(path, os.O_RDONLY)
    try:
        yield fd, {"size": len(raw), "sha256": sha(raw)}
    finally:
        os.close(fd)


def test_extract_bootstrap_scans_the_complete_previous_source_tar(tmp_path):
    bootstrap = b"#!/usr/bin/env python3\nprint('bootstrap')\n"
    manifest = canonical_json({"v": 1, "bootstrap_sha256": sha(bootstrap)})
    source = tmp_path / "source.tar"
    write_ustar(source, [
        ("manifest.json", manifest),
        ("files/frontend/dist/index.html", b"page"),
        ("files/frontend/dist/assets/main.js", b"script"),
        ("files/install/pivot.py", bootstrap),
        ("files/wheelhouse/example.whl", b"wheel"),
    ])
    assert flow.extract_bootstrap(source) == bootstrap

    symlink = tmp_path / "symlink.tar"
    write_tar_member(symlink, [
        ("manifest.json", manifest),
        ("files/install/pivot.py", bootstrap),
    ], kind="link", linkname="/etc/passwd")
    with pytest.raises(RuntimeError, match="non-regular"):
        flow.extract_bootstrap(symlink)

    duplicate = tmp_path / "duplicate.tar"
    write_ustar(duplicate, [
        ("manifest.json", manifest),
        ("files/install/pivot.py", bootstrap),
        ("files/install/pivot.py", bootstrap),
    ])
    with pytest.raises(RuntimeError, match="duplicated"):
        flow.extract_bootstrap(duplicate)


def test_candidate_marker_is_required_and_candidate_never_uses_update_slot(tmp_path, monkeypatch):
    monkeypatch.setattr(installer.os, "geteuid", lambda: 0)
    candidate = tmp_path / "candidate"
    candidate.mkdir()
    args = SimpleNamespace(mode="intranet-http", github_candidate=str(candidate))

    @contextmanager
    def missing_regular(path, *, admin=False, maximum=128 * 1024 * 1024):
        del admin, maximum
        raise FileNotFoundError(path)
        yield

    monkeypatch.setattr(installer, "regular", missing_regular)
    monkeypatch.setattr(installer, "ACCEPTANCE_MARKER", tmp_path / "missing-marker")
    with pytest.raises(installer.Blocked, match="缺少隔离验收标记"):
        installer.check_candidate_acceptance(args)

    marker = tmp_path / "marker"
    marker.write_bytes(b"wrong\n")
    monkeypatch.setattr(installer, "ACCEPTANCE_MARKER", marker)
    monkeypatch.setattr(installer, "regular", regular_from_disk)
    with pytest.raises(installer.Blocked, match="内容不符"):
        installer.check_candidate_acceptance(args)

    monkeypatch.setattr(installer, "regular", regular_from_disk)
    marker.write_bytes(installer.ACCEPTANCE_MARKER_DATA)
    assert installer.uses_update_slot(SimpleNamespace(mode="intranet-http", github_stable=True))
    assert not installer.uses_update_slot(SimpleNamespace(
        mode="intranet-http", github_stable=False, github_candidate=str(candidate)))


def test_candidate_source_checks_all_four_artifacts_without_changing_formal_source(tmp_path, monkeypatch):
    module = load_candidate_source()
    commit, tree, version, tag = "a" * 40, "b" * 40, "0.1.9", "v0.1.9"
    source_bytes, archive_bytes = b"first-install", b"web-update"
    source_name = f"pivot-{version}-linux-amd64-source.tar"
    manifest = {
        "v": 1, "channel": "stable", "sequence": 2, "version": version, "build_id": commit,
        "published_at": "2026-12-17T00:00:00Z", "expires_at": "9999-12-31T23:59:59Z",
        "os": "linux", "arch": "amd64", "schema": "0003", "worker_protocol": 1,
        "updater_protocol": 1, "archive_size": len(archive_bytes),
        "archive_sha256": sha(archive_bytes),
        "files": {
            "pivot_app/main.py": "1" * 64,
            "frontend/dist/index.html": "2" * 64,
            "pivot_app/release_compat.json": "3" * 64,
            "pivot_app/release_base.json": "4" * 64,
            "pivot_app/release_notes.json": "5" * 64,
        },
    }
    document = {
        "tag": tag, "commit": commit, "tree": tree, "version": version, "sequence": 2,
        "source_name": source_name, "source_size": len(source_bytes),
        "source_sha256": sha(source_bytes), "manifest": manifest,
        "compat": {}, "foundation": {}, "notes": {},
    }
    raw, proof = canonical_json(document), b'{"fixture":true}\n'
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    (bundle / flow.INDEX).write_bytes(raw)
    (bundle / flow.BUNDLE).write_bytes(proof)
    (bundle / source_name).write_bytes(source_bytes)
    (bundle / (manifest["archive_sha256"] + ".tar")).write_bytes(archive_bytes)

    calls = {"verify": 0, "tag": 0}

    def verified_index(policy, raw_value, proof_value, *, expected=None):
        del policy
        calls["verify"] += 1
        if proof_value != proof:
            raise github_pivot.Blocked("bad proof")
        parsed = json.loads(raw_value)
        if expected is not None and (parsed["version"], parsed["commit"], parsed["tree"]) != expected:
            raise github_pivot.Blocked("wrong expected identity")
        return parsed

    def native_tag(doc):
        calls["tag"] += 1
        assert (doc["tag"], doc["commit"], doc["tree"]) == (tag, commit, tree)

    monkeypatch.setattr(module.pivot, "regular", regular_from_disk)
    monkeypatch.setattr(module.pivot, "verified_index", verified_index)
    monkeypatch.setattr(module.pivot, "native_tag", native_tag)
    monkeypatch.setattr(module, "OWNER_UID", os.geteuid())
    policy = SimpleNamespace(gh=Path("/gh"), gh_sha256="f" * 64,
                             trusted_root=Path("/roots"), trusted_root_sha256="e" * 64)
    source = module.CandidateSource(policy, bundle, tag=tag, commit=commit, tree=tree, now=lambda: NOW)
    assert source.read_manifest() == (raw, proof)
    assert source.read_manifest() == (raw, proof)
    assert calls["tag"] == 1
    manifest_value = source.authenticate(raw, proof, now=NOW)
    with source.open_archive(manifest_value) as stream:
        assert stream.read() == archive_bytes
    assert native_source(source, None) is True

    archive = bundle / (manifest["archive_sha256"] + ".tar")
    changed = bytearray(archive_bytes)
    changed[0] ^= 1
    archive.write_bytes(changed)
    with pytest.raises(UpdateError, match="does not match its proven index"):
        source.read_manifest(force=True)

    archive.write_bytes(archive_bytes)
    (bundle / "extra.txt").write_text("not part of the batch", encoding="ascii")
    with pytest.raises(UpdateError, match="exactly four artifacts"):
        source.read_manifest()

    profile = managed.Profile(
        installation="a" * 32, app_base=Path("/a"), release_root=Path("/b"),
        controller_uid=1, app_uid=2, sharing_gid=3, public_origin="http://pivot.test",
        stable_origin=None, raw_key=None, base_digest="f" * 64, ca_file=None,
        db_description=Path("/c"), source=managed.NATIVE_SOURCE, gh=Path("/gh"),
        gh_sha256="a" * 64, trusted_root=Path("/roots"), trusted_root_sha256="b" * 64,
    )
    assert type(managed.release_source(profile, now=lambda: NOW)) is NativeSource


def test_run_bundle_rejects_retried_actions_attempt(tmp_path, monkeypatch):
    run_id = 4242

    def api(gh, path, *, env, paginate=False, binary=False):
        del gh, path, env, paginate, binary
        return {
            "repository": {"id": flow.REPOSITORY_ID},
            "head_sha": "a" * 40,
            "event": "push",
            "path": flow.WORKFLOW,
            "status": "completed",
            "conclusion": "success",
            "head_branch": "v0.1.9",
            "run_attempt": 2,
            "run_number": 7,
        }

    monkeypatch.setattr(flow, "gh_api", api)
    with pytest.raises(RuntimeError, match="was retried"):
        flow.fetch_run_bundle("gh", {}, "0.1.9", "a" * 40, run_id, tmp_path / "bundle")


def test_availability_refuses_an_existing_draft_release(monkeypatch):
    monkeypatch.setattr(flow, "run", lambda *_args, **_kwargs: "")
    monkeypatch.setattr(flow, "github_releases", lambda *_args, **_kwargs: [
        {"tag_name": "", "draft": True},
    ])
    with pytest.raises(RuntimeError, match="draft Release"):
        flow.check_remote_availability(ROOT, "0.1.9", "a" * 40, "gh", {})


def test_availability_reads_paginated_workflow_run_objects(monkeypatch):
    monkeypatch.setattr(flow, "run", lambda *_args, **_kwargs: "")
    monkeypatch.setattr(flow, "github_releases", lambda *_args, **_kwargs: [])
    pages = [
        {"total_count": 2, "workflow_runs": [{"status": "completed"}]},
        {"total_count": 2, "workflow_runs": [{"status": "queued"}]},
    ]
    monkeypatch.setattr(flow, "gh_api", lambda *_args, **_kwargs: pages)
    with pytest.raises(RuntimeError, match="already active"):
        flow.check_remote_availability(ROOT, "0.1.9", "a" * 40, "gh", {})


@pytest.mark.parametrize("url", [
    "https://github.com/Frankly666/pivot-agent-console.git",
    "https://github.com/Frankly666/pivot-agent-console",
    "git@github.com:Frankly666/pivot-agent-console.git",
    "ssh://git@github.com/Frankly666/pivot-agent-console.git",
])
def test_git_origin_accepts_only_the_original_repository(url):
    assert flow.approved_git_origin(url)


@pytest.mark.parametrize("url", [
    "https://github.com/someone/pivot-agent-console.git",
    "https://token@github.com/Frankly666/pivot-agent-console.git",
    "https://github.com/Frankly666/pivot-agent-console.git?mirror=1",
    "file:///tmp/pivot-agent-console",
])
def test_git_origin_rejects_forks_credentials_and_other_transports(url):
    assert not flow.approved_git_origin(url)


def test_git_origin_checks_the_push_url(monkeypatch):
    def run(argv, **_kwargs):
        return ("git@github.com:Frankly666/pivot-agent-console.git\n"
                if "--push" not in argv else "git@github.com:fork/pivot-agent-console.git\n")

    monkeypatch.setattr(flow, "run", run)
    with pytest.raises(RuntimeError, match="fetch and push URLs"):
        flow.check_git_origin(ROOT)


def test_tag_protection_requires_owner_only_creation_and_immutable_tags(monkeypatch):
    owner = 124116295
    creation = {
        "id": 11, "target": "tag", "enforcement": "active",
        "conditions": {"ref_name": {"include": ["refs/tags/v*"], "exclude": []}},
        "bypass_actors": [{"actor_id": owner, "actor_type": "User", "bypass_mode": "always"}],
        "rules": [{"type": "creation"}],
    }
    immutable = {
        "id": 12, "target": "tag", "enforcement": "active",
        "conditions": {"ref_name": {"include": ["refs/tags/v*"], "exclude": []}},
        "bypass_actors": [],
        "rules": [{"type": "update"}, {"type": "deletion"}],
    }
    details = {11: creation, 12: immutable}

    def api(_gh, path, *, env, paginate=False, binary=False):
        del env, paginate, binary
        if "/rulesets?" in path:
            return [[{"id": 11, "target": "tag", "enforcement": "active"}],
                    [{"id": 12, "target": "tag", "enforcement": "active"}]]
        return details[int(path.rsplit("/", 1)[1])]

    monkeypatch.setattr(flow, "gh_api", api)
    assert flow.check_tag_protection("gh", {}, owner) == {
        "creation": [11], "immutable": [12], "owner_id": owner}

    details[11] = dict(creation, bypass_actors=creation["bypass_actors"] + [{
        "actor_id": 7, "actor_type": "Integration", "bypass_mode": "always"}])
    with pytest.raises(RuntimeError, match="repository owner only"):
        flow.check_tag_protection("gh", {}, owner)

    details[11] = creation
    details[12] = dict(immutable, bypass_actors=creation["bypass_actors"])
    with pytest.raises(RuntimeError, match="without bypass actors"):
        flow.check_tag_protection("gh", {}, owner)


def zip_bytes(entries):
    payload = io.BytesIO()
    with zipfile.ZipFile(payload, "w") as archive:
        for name, raw in entries.items():
            archive.writestr(name, raw)
    return payload.getvalue()


def test_run_bundle_accepts_first_attempt_and_builds_exact_four_files(tmp_path, monkeypatch):
    run_id, commit, version = 808, "a" * 40, "0.1.9"
    source_name = f"pivot-{version}-linux-amd64-source.tar"
    update_name = "b" * 64 + ".tar"
    artifacts = [
        {"id": 11, "name": f"pivot-payloads-{run_id}-1", "expired": False},
        {"id": 12, "name": f"pivot-index-{run_id}-1", "expired": False},
        {"id": 13, "name": f"pivot-proof-{run_id}-1", "expired": False},
    ]
    payloads = {
        11: zip_bytes({source_name: b"source", update_name: b"update"}),
        12: zip_bytes({flow.INDEX: b"{}"}),
        13: zip_bytes({flow.BUNDLE: b"{}\n"}),
    }

    def api(gh, path, *, env, paginate=False, binary=False):
        del gh, env, paginate, binary
        if path.endswith(f"/actions/runs/{run_id}"):
            return {
                "repository": {"id": flow.REPOSITORY_ID},
                "head_sha": commit, "event": "push", "path": flow.WORKFLOW,
                "status": "completed", "conclusion": "success",
                "head_branch": f"v{version}", "run_attempt": 1, "run_number": 12,
                "html_url": f"https://github.com/{flow.REPOSITORY}/actions/runs/{run_id}",
            }
        if path.endswith("/artifacts?per_page=100"):
            return {"artifacts": artifacts, "total_count": len(artifacts)}
        raise AssertionError(path)

    def download(gh, env, artifact_id, target):
        del gh, env
        target.write_bytes(payloads[artifact_id])

    monkeypatch.setattr(flow, "gh_api", api)
    monkeypatch.setattr(flow, "download_artifact", download)
    run = flow.fetch_run_bundle("gh", {}, version, commit, run_id, tmp_path / "bundle")
    assert run["attempt"] == 1 and run["number"] == 12
    assert {path.name for path in (tmp_path / "bundle").iterdir()} == {
        source_name, update_name, flow.INDEX, flow.BUNDLE}


def test_remote_request_carries_code_bundle_and_baseline_paths():
    root = "/var/lib/pivot2-acceptance/run-9-1-fresh"
    state = {"candidate": {
        "commit": "a" * 40, "tree": "b" * 40, "version": "0.1.9", "tag": "v0.1.9",
        "bootstrap_sha256": "c" * 64,
        "run": {"id": 9, "attempt": 1},
    }}
    baseline = {
        "version": "0.1.7", "commit": "d" * 40, "tree": "e" * 40,
        "bootstrap_sha256": "f" * 64,
    }
    request = flow.make_request(state, baseline, "fresh_install", root)
    assert request["task"] == "fresh"
    assert request["code"] == root
    assert request["bundle"] == root + "/bundle"
    assert request["baseline_bootstrap"] == root + "/baseline/bootstrap.py"


def upload_fixture(tmp_path):
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    for name, raw in (
        (flow.INDEX, b"{}"),
        (flow.BUNDLE, b"{}\n"),
        ("pivot-0.1.9-linux-amd64-source.tar", b"source"),
        ("c" * 64 + ".tar", b"update"),
    ):
        (bundle / name).write_bytes(raw)
    baseline = tmp_path / "baseline.py"
    baseline.write_bytes(b"baseline\n")
    return bundle, {"bootstrap": str(baseline)}, {"schema": "fixture", "version": "0.1.9"}


def test_upload_tree_rejects_links_and_path_escape(tmp_path, monkeypatch):
    bundle, baseline, request = upload_fixture(tmp_path)
    allowed = tarfile.TarInfo("install/pivot.py")
    allowed.mode, allowed.size = 0o644, 5
    link = tarfile.TarInfo("install/linked.py")
    link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
    escaped = tarfile.TarInfo("../outside")
    escaped.mode, escaped.size = 0o644, 4
    cases = (
        (tar_bytes([(allowed, b"file!"), (link, None)]), "unsupported entry"),
        (tar_bytes([(escaped, b"data")]), "unsafe path"),
    )
    for index, (raw, error) in enumerate(cases):
        monkeypatch.setattr(flow, "run", lambda *args, raw=raw, **kwargs: raw)
        archive = tmp_path / f"payload-{index}.tar"
        with pytest.raises(RuntimeError, match=error):
            flow.upload_tree(
                tmp_path / "repo", "a" * 40, bundle, baseline, request, archive)


def test_upload_tree_sanitizes_source_and_payload_modes(tmp_path, monkeypatch):
    bundle, baseline, request = upload_fixture(tmp_path)
    directory = tarfile.TarInfo("install")
    directory.type, directory.mode = tarfile.DIRTYPE, 0o4755
    executable = tarfile.TarInfo("install/pivot.py")
    executable.mode, executable.size = 0o6755, 5
    text = tarfile.TarInfo("README.md")
    text.mode, text.size = 0o666, 4
    raw = tar_bytes([
        (directory, None),
        (executable, b"file!"),
        (text, b"read"),
    ])
    monkeypatch.setattr(flow, "run", lambda *args, **kwargs: raw)
    archive = tmp_path / "payload.tar"
    flow.upload_tree(tmp_path / "repo", "a" * 40, bundle, baseline, request, archive)
    with tarfile.open(archive, "r:") as output:
        members = {member.name: member for member in output}
        assert all(member.isdir() or member.isfile() for member in members.values())
        assert members["install"].mode == 0o755
        assert members["install/pivot.py"].mode == 0o755
        assert members["README.md"].mode == 0o644
        assert members["bundle/" + flow.INDEX].mode == 0o600
        assert members["request.json"].mode == 0o600


def git_repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "install").mkdir()
    (repo / "install" / "pivot.py").write_bytes(b"bootstrap bytes\n")
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "test@example.com"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "install/pivot.py"], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "commit.gpgsign=false",
                    "commit", "-q", "-m", "fixture"], check=True)
    commit = subprocess.check_output(
        ["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
    tree = subprocess.check_output(
        ["git", "-C", str(repo), "rev-parse", "HEAD^{tree}"], text=True).strip()
    return repo, commit, tree


def seeded_resume_state(tmp_path):
    repo, commit, tree = git_repo(tmp_path)
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    state_path = state_dir / "state.json"
    version, tag, run_id = "0.1.9", "v0.1.9", 555
    run_dir = state_dir / f"run-{run_id}-{version}"
    bundle = run_dir / "bundle"
    bundle.mkdir(parents=True)
    for name, raw in (
        (flow.INDEX, b"{}"),
        (flow.BUNDLE, b"{}\n"),
        (f"pivot-{version}-linux-amd64-source.tar", b"source"),
        ("c" * 64 + ".tar", b"update"),
    ):
        (bundle / name).write_bytes(raw)
    baseline = run_dir / "baseline"
    baseline.mkdir()
    (baseline / "bootstrap.py").write_bytes(b"baseline bootstrap\n")
    artifacts = flow.bundle_summary(bundle)
    state = {
        "schema": flow.SCHEMA,
        "preflight": {
            "commit": commit, "tree": tree, "version": version, "tag": tag,
            "checks": {
                "repository_identity": "passed", "main_release_line": "passed",
                "previous_release_proof": "passed", "tag_and_release_available": "passed",
                "workflow_and_lock_pins": "passed", "tag_protection": "passed",
                "isolated_host": "passed",
            },
        },
        "candidate": {
            "evidence_kind": "real", "formal_release": False, "commit": commit, "tree": tree,
            "version": version, "tag": tag,
            "run": {"id": run_id, "attempt": 1, "number": 7,
                    "html_url": "https://github.com/example/actions/runs/555",
                    "artifacts": {"a": 1, "b": 2, "c": 3}},
            "bundle": str(bundle), "baseline": {
                "tag": "v0.1.7", "version": "0.1.7", "commit": "d" * 40, "tree": "e" * 40,
                "bootstrap": str(baseline / "bootstrap.py"),
                "bootstrap_sha256": sha((baseline / "bootstrap.py").read_bytes()),
            },
            "bootstrap_sha256": sha((repo / "install/pivot.py").read_bytes()),
            "artifacts": artifacts,
            "checks": {
                "artifact_proof": {"status": "passed", "detail": "fixture"},
                **{name: {"status": "pending", "attempts": []} for name in flow.TASKS},
            },
        },
        "release_ready": False,
    }
    flow.save_json(state_path, state)
    flow.save_json(flow.claim_path(state_path, run_id, version), {
        "run_id": run_id, "attempt": 1, "version": version, "commit": commit,
        "artifacts": artifacts,
    })
    return SimpleNamespace(
        state=state_path, version=version, commit=commit, run_id=run_id, resume=True,
        repo=repo, gh="gh", test_host="ssh isolated", reset_command="true",
    )


def test_accept_resume_is_local_only_and_does_not_fetch_github(tmp_path, monkeypatch):
    args = seeded_resume_state(tmp_path)

    def forbidden(*_args, **_kwargs):
        raise AssertionError("resume must not call GitHub")

    monkeypatch.setattr(flow, "github_env", forbidden)
    calls = []

    def execute_tasks(arguments, state, baseline, backend="real"):
        del baseline, backend
        calls.append(arguments.state)
        state["candidate"]["checks"]["fresh_install"]["status"] = "passed"
        return True

    monkeypatch.setattr(flow, "execute_tasks", execute_tasks)
    assert flow.accept(args) == 0
    assert calls == [args.state]
    final = flow.read_json(args.state)
    assert final["candidate"]["release_ready"] is True
    assert final["candidate"]["formal_release"] is False


def test_accept_refuses_a_second_batch_without_resume_before_github(tmp_path, monkeypatch):
    args = seeded_resume_state(tmp_path)
    args.resume = False

    def forbidden(*_args, **_kwargs):
        raise AssertionError("an existing batch must stop before GitHub access")

    monkeypatch.setattr(flow, "github_env", forbidden)
    with pytest.raises(RuntimeError, match="already has a candidate batch"):
        flow.accept(args)


def test_tag_refuses_when_isolated_host_was_not_checked(tmp_path, monkeypatch):
    args = SimpleNamespace(
        repo=tmp_path, version="0.1.9", commit="a" * 40, state=tmp_path / "state.json",
        test_host=None, reset_command=None, execute=False, confirm_tag=None,
    )
    monkeypatch.setattr(flow, "preflight", lambda _args: {
        "preflight": {"tag": "v0.1.9", "checks": {"isolated_host": "not_checked"}},
    })
    with pytest.raises(RuntimeError, match="isolated systemd host"):
        flow.tag_command(args)


def test_rehearsal_is_simulation_only_and_covers_success_failure_and_resume(tmp_path):
    output = tmp_path / "rehearsal"
    assert flow.rehearse(SimpleNamespace(output=output)) == 0
    summary = flow.read_json(output / "summary.json")
    assert summary["kind"] == "simulation-only"
    assert summary["formal_build"] is False
    assert summary["formal_release"] is False
    assert summary["real_host_tests"] is False
    assert summary["scenarios"] == {
        "failure": {
            "outcome": "blocked",
            "attempts": {"fresh_install": 1, "same_origin_update": 1,
                         "bad_candidate_isolation": 0},
        },
        "resume": {
            "outcome": "passed-after-resume",
            "attempts": {"fresh_install": 1, "same_origin_update": 2,
                         "bad_candidate_isolation": 1},
        },
        "success": {
            "outcome": "passed",
            "attempts": {"fresh_install": 1, "same_origin_update": 1,
                         "bad_candidate_isolation": 1},
        },
    }
    for name in ("success", "resume", "failure"):
        state = flow.read_json(output / f"{name}.json")
        assert state["candidate"]["evidence_kind"] == "simulation"
        assert state["candidate"]["formal_release"] is False
        assert state["candidate"]["checks"]["artifact_proof"]["status"] == "simulation-only"
    failure = flow.read_json(output / "failure.json")
    assert failure["candidate"]["stopped_at"] == "same_origin_update"
    assert failure["candidate"]["checks"]["bad_candidate_isolation"]["status"] == "pending"

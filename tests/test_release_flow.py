"""Maintainer release-flow contracts: no formal publish and no trust relaxation."""
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tarfile
import tempfile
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
INSTANCE = "c" * 64
FACTS = {"os": "Linux", "arch": "x86_64", "kernel": "6.1.0-test", "glibc": "2.28",
         "pid1": "systemd", "systemd": "252", "instance": INSTANCE}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def load_module(relative, name):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_candidate_source():
    return load_module("packaging/acceptance/candidate_source.py", "pivot_candidate_source_under_test")


def load_isolated_runner():
    return load_module("packaging/acceptance/isolated_runner.py", "pivot_isolated_runner_under_test")


def tar_bytes(entries):
    payload = io.BytesIO()
    with tarfile.open(fileobj=payload, mode="w", format=tarfile.USTAR_FORMAT) as archive:
        for member, data in entries:
            archive.addfile(member, io.BytesIO(data) if data is not None else None)
    return payload.getvalue()


def regular_tar_entry(name, data):
    member = tarfile.TarInfo(name)
    member.mode, member.size = 0o644, len(data)
    return member, data


def special_tar_entry(name, kind, *, linkname=""):
    member = tarfile.TarInfo(name)
    member.mode, member.type, member.linkname, member.size = 0o644, kind, linkname, 0
    return member, None


def write_tar(path, entries):
    Path(path).write_bytes(tar_bytes(entries))


def init_git_repo(path):
    path.mkdir()
    subprocess.run(["git", "-C", str(path), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(path), "config", "user.email", "test@example.com"], check=True)
    subprocess.run(["git", "-C", str(path), "config", "user.name", "Test"], check=True)
    return path


def commit_all(repo, message):
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "commit.gpgsign=false",
                    "commit", "-q", "-m", message], check=True)
    return subprocess.check_output(
        ["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()


def repo_with_previous_bootstrap(tmp_path, previous_bootstrap, current_bootstrap=b"current bootstrap\n"):
    repo = init_git_repo(tmp_path / "repo")
    (repo / "install").mkdir()
    (repo / "install" / "pivot.py").write_bytes(previous_bootstrap)
    (repo / "README.md").write_text("previous\n", encoding="ascii")
    previous_commit = commit_all(repo, "previous")
    (repo / "install" / "pivot.py").write_bytes(current_bootstrap)
    (repo / "README.md").write_text("current\n", encoding="ascii")
    current_commit = commit_all(repo, "current")
    return repo, previous_commit, current_commit


_DEFAULT = object()


def bootstrap_manifest(bootstrap, *, digest=_DEFAULT, size=_DEFAULT, drop=(), **overrides):
    document = {
        "v": 1, "purpose": "pivot-intranet-source-v1", "channel": "stable",
        "mode": "intranet-http", "version": "0.1.7", "sequence": 1,
        "bootstrap_sha256": sha(bootstrap) if digest is _DEFAULT else digest,
        "bootstrap_size": len(bootstrap) if size is _DEFAULT else size,
        "files": {"frontend/dist/index.html": sha(b"page")},
    }
    document.update(overrides)
    for key in drop:
        document.pop(key, None)
    return canonical_json(document)


def canonical_source_entries(manifest, extra=()):
    return [
        regular_tar_entry("manifest.json", manifest),
        regular_tar_entry("files/frontend/dist/index.html", b"page"),
        regular_tar_entry("files/frontend/dist/assets/main.js", b"script"),
        regular_tar_entry("files/wheelhouse/example.whl", b"wheel"),
        *extra,
    ]


def write_bootstrap_tar(path, manifest, extra=()):
    write_tar(path, canonical_source_entries(manifest, extra))


def forbid_run(monkeypatch):
    def forbidden(*_args, **_kwargs):
        raise AssertionError("git must not run before validation succeeds")

    monkeypatch.setattr(flow, "run", forbidden)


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


def test_extract_bootstrap_reads_previous_commit_not_current_head(tmp_path):
    previous_bootstrap = b"#!/usr/bin/env python3\nprint('previous')\n"
    current_bootstrap = b"#!/usr/bin/env python3\nprint('current')\n"
    repo, previous, current = repo_with_previous_bootstrap(
        tmp_path, previous_bootstrap, current_bootstrap)
    assert previous != current
    assert (repo / "install" / "pivot.py").read_bytes() == current_bootstrap

    manifest = bootstrap_manifest(
        previous_bootstrap,
        files={"frontend/dist/index.html": sha(b"page")})
    source = tmp_path / "pivot-0.1.7-linux-amd64-source.tar"
    write_bootstrap_tar(source, manifest)
    with tarfile.open(source, "r:") as archive:
        assert "files/install/pivot.py" not in archive.getnames()
    assert flow.extract_bootstrap(source, repo, previous) == previous_bootstrap


def test_extract_bootstrap_rejects_missing_duplicate_and_malformed_manifests(tmp_path, monkeypatch):
    forbid_run(monkeypatch)
    repo, previous = tmp_path / "unused", "a" * 40
    bootstrap = b"bootstrap bytes\n"
    valid = bootstrap_manifest(bootstrap)

    missing = tmp_path / "missing.tar"
    write_tar(missing, [regular_tar_entry("files/frontend/dist/index.html", b"page")])
    with pytest.raises(RuntimeError, match="missing its manifest"):
        flow.extract_bootstrap(missing, repo, previous)

    duplicate = tmp_path / "duplicate.tar"
    write_tar(duplicate, [
        regular_tar_entry("manifest.json", valid),
        regular_tar_entry("manifest.json", valid),
    ])
    with pytest.raises(RuntimeError, match="duplicated"):
        flow.extract_bootstrap(duplicate, repo, previous)

    oversized = tmp_path / "oversized-manifest.tar"
    write_tar(oversized, [regular_tar_entry("manifest.json", b" " * (flow.MIB + 1))])
    with pytest.raises(RuntimeError, match="manifest is too large"):
        flow.extract_bootstrap(oversized, repo, previous)

    truncated = tmp_path / "truncated-manifest.tar"
    member = tarfile.TarInfo("manifest.json")
    member.mode, member.size = 0o644, len(valid)
    truncated.write_bytes(member.tobuf(tarfile.USTAR_FORMAT) + valid[:10])
    with pytest.raises(RuntimeError, match="truncat"):
        flow.extract_bootstrap(truncated, repo, previous)

    invalid_json = tmp_path / "invalid-json.tar"
    write_tar(invalid_json, [regular_tar_entry("manifest.json", b"{not json")])
    with pytest.raises(RuntimeError, match="valid JSON"):
        flow.extract_bootstrap(invalid_json, repo, previous)

    for index, raw in enumerate((b"[]", b'"manifest"', b"null", b"123")):
        non_object = tmp_path / f"non-object-{index}.tar"
        write_tar(non_object, [regular_tar_entry("manifest.json", raw)])
        with pytest.raises(RuntimeError, match="JSON object"):
            flow.extract_bootstrap(non_object, repo, previous)


@pytest.mark.parametrize("manifest", [
    bootstrap_manifest(b"bootstrap", drop=("bootstrap_sha256",)),
    bootstrap_manifest(b"bootstrap", drop=("bootstrap_size",)),
    bootstrap_manifest(b"bootstrap", digest="A" * 64),
    bootstrap_manifest(b"bootstrap", digest="a" * 63),
    bootstrap_manifest(b"bootstrap", digest="a" * 65),
    bootstrap_manifest(b"bootstrap", digest="g" * 64),
    bootstrap_manifest(b"bootstrap", digest=123),
    bootstrap_manifest(b"bootstrap", digest=None),
    bootstrap_manifest(b"bootstrap", size=True),
    bootstrap_manifest(b"bootstrap", size=False),
    bootstrap_manifest(b"bootstrap", size="9"),
    bootstrap_manifest(b"bootstrap", size=0),
    bootstrap_manifest(b"bootstrap", size=-1),
    bootstrap_manifest(b"bootstrap", size=flow.MIB + 1),
    bootstrap_manifest(b"bootstrap", size=float(len(b"bootstrap"))),
    bootstrap_manifest(b"bootstrap", size=None),
])
def test_extract_bootstrap_rejects_invalid_manifest_fields(tmp_path, monkeypatch, manifest):
    forbid_run(monkeypatch)
    source = tmp_path / "source.tar"
    write_bootstrap_tar(source, manifest)
    with pytest.raises(RuntimeError, match="bootstrap_sha256|bootstrap_size"):
        flow.extract_bootstrap(source, tmp_path / "unused", "a" * 40)


@pytest.mark.parametrize("commit", ["A" * 40, "a" * 39, "a" * 41, "HEAD", "v0.1.7", "", None, 123])
def test_extract_bootstrap_requires_full_lowercase_previous_commit(tmp_path, monkeypatch, commit):
    forbid_run(monkeypatch)
    bootstrap = b"bootstrap\n"
    source = tmp_path / "source.tar"
    write_bootstrap_tar(source, bootstrap_manifest(bootstrap))
    with pytest.raises(RuntimeError, match="40-character SHA"):
        flow.extract_bootstrap(source, tmp_path / "unused", commit)


def test_extract_bootstrap_verifies_git_size_and_digest(tmp_path):
    bootstrap = b"#!/usr/bin/env python3\nprint('previous')\n"
    repo, previous, _ = repo_with_previous_bootstrap(tmp_path, bootstrap)
    wrong_size = tmp_path / "wrong-size.tar"
    write_bootstrap_tar(wrong_size, bootstrap_manifest(bootstrap, size=len(bootstrap) + 1))
    with pytest.raises(RuntimeError, match="size does not match"):
        flow.extract_bootstrap(wrong_size, repo, previous)
    wrong_digest = tmp_path / "wrong-digest.tar"
    write_bootstrap_tar(wrong_digest, bootstrap_manifest(bootstrap, digest=sha(b"other")))
    with pytest.raises(RuntimeError, match="digest does not match"):
        flow.extract_bootstrap(wrong_digest, repo, previous)


def test_extract_bootstrap_rechecks_blob_length_and_digest_after_read(tmp_path, monkeypatch):
    bootstrap = b"#!/usr/bin/env python3\nprint('previous')\n"
    repo, previous, _ = repo_with_previous_bootstrap(tmp_path, bootstrap)
    source = tmp_path / "source.tar"
    write_bootstrap_tar(source, bootstrap_manifest(bootstrap))
    seen = []

    def fake_run(argv, **kwargs):
        seen.append(([str(item) for item in argv], kwargs))
        if argv[3:5] == ["cat-file", "-s"]:
            return str(len(bootstrap))
        if argv[3:5] == ["cat-file", "blob"]:
            assert kwargs.get("binary") is True
            return fake_run.blob
        raise AssertionError(argv)

    monkeypatch.setattr(flow, "run", fake_run)
    fake_run.blob = bootstrap[:-1]
    with pytest.raises(RuntimeError, match="size does not match"):
        flow.extract_bootstrap(source, repo, previous)
    fake_run.blob = b"x" * len(bootstrap)
    with pytest.raises(RuntimeError, match="digest does not match"):
        flow.extract_bootstrap(source, repo, previous)
    assert [call[0][3:5] for call in seen] == [
        ["cat-file", "-s"], ["cat-file", "blob"], ["cat-file", "-s"], ["cat-file", "blob"]]


def test_extract_bootstrap_rejects_unsafe_entries_after_a_valid_manifest(tmp_path, monkeypatch):
    forbid_run(monkeypatch)
    bootstrap = b"bootstrap bytes\n"
    manifest = bootstrap_manifest(bootstrap)
    cases = (
        ("parent-path", [regular_tar_entry("files/../escape", b"x")], "unsafe path"),
        ("absolute-path", [regular_tar_entry("/manifest.json", b"x")], "unsafe path"),
        ("backslash-path", [regular_tar_entry("files\\escape", b"x")], "unsafe path"),
        ("symlink", [special_tar_entry("files/link", tarfile.SYMTYPE, linkname="/etc/passwd")],
         "non-regular"),
        ("hardlink", [special_tar_entry("files/hard", tarfile.LNKTYPE, linkname="manifest.json")],
         "non-regular"),
        ("directory", [special_tar_entry("files/dir", tarfile.DIRTYPE)], "non-regular"),
        ("fifo", [special_tar_entry("files/fifo", tarfile.FIFOTYPE)], "non-regular"),
    )
    for label, tail, pattern in cases:
        source = tmp_path / f"{label}.tar"
        write_bootstrap_tar(source, manifest, tail)
        with pytest.raises(RuntimeError, match=pattern):
            flow.extract_bootstrap(source, tmp_path / "unused", "a" * 40)


def test_extract_bootstrap_rejects_embedded_bootstrap_and_tar_bounds(tmp_path, monkeypatch):
    forbid_run(monkeypatch)
    bootstrap = b"bootstrap bytes\n"
    manifest = bootstrap_manifest(bootstrap)

    embedded = tmp_path / "embedded.tar"
    write_bootstrap_tar(
        embedded, manifest, [regular_tar_entry("files/install/pivot.py", bootstrap)])
    with pytest.raises(RuntimeError, match="embedded bootstrap"):
        flow.extract_bootstrap(embedded, tmp_path / "unused", "a" * 40)

    too_many = tmp_path / "too-many.tar"
    write_bootstrap_tar(too_many, manifest, [
        regular_tar_entry(f"files/empty-{index}.txt", b"") for index in range(8000)
    ])
    with pytest.raises(RuntimeError, match="too many members"):
        flow.extract_bootstrap(too_many, tmp_path / "unused", "a" * 40)

    oversized = tmp_path / "oversized-member.tar"
    member = tarfile.TarInfo("files/huge.bin")
    member.mode, member.size = 0o644, flow.SOURCE_LIMIT + 1
    oversized.write_bytes(member.tobuf(tarfile.USTAR_FORMAT))
    with pytest.raises(RuntimeError, match="member is too large"):
        flow.extract_bootstrap(oversized, tmp_path / "unused", "a" * 40)


def test_extract_bootstrap_missing_object_or_path_never_falls_back(tmp_path):
    head_bootstrap = b"current head bootstrap\n"
    repo, previous, _ = repo_with_previous_bootstrap(
        tmp_path, b"previous bootstrap\n", head_bootstrap)
    source = tmp_path / "source.tar"
    write_bootstrap_tar(source, bootstrap_manifest(head_bootstrap))
    with pytest.raises(RuntimeError, match="missing|unreadable"):
        flow.extract_bootstrap(source, repo, "f" * 40)

    missing_path = init_git_repo(tmp_path / "missing-path")
    (missing_path / "README.md").write_text("no bootstrap\n", encoding="ascii")
    commit_without_path = commit_all(missing_path, "without bootstrap")
    (missing_path / "install").mkdir()
    (missing_path / "install" / "pivot.py").write_bytes(head_bootstrap)
    commit_all(missing_path, "add bootstrap")
    with pytest.raises(RuntimeError, match="missing|unreadable"):
        flow.extract_bootstrap(source, missing_path, commit_without_path)


def test_extract_bootstrap_rejects_non_blob_previous_path(tmp_path):
    repo = init_git_repo(tmp_path / "tree-path")
    (repo / "install" / "pivot.py").mkdir(parents=True)
    (repo / "install" / "pivot.py" / "child.txt").write_text("not a blob\n", encoding="ascii")
    tree_commit = commit_all(repo, "tree at bootstrap path")
    tree_size = int(subprocess.check_output(
        ["git", "-C", str(repo), "cat-file", "-s", f"{tree_commit}:install/pivot.py"],
        text=True).strip())
    (repo / "install" / "pivot.py" / "child.txt").unlink()
    (repo / "install" / "pivot.py").rmdir()
    (repo / "install" / "pivot.py").write_bytes(b"head bootstrap\n")
    commit_all(repo, "file at bootstrap path")
    source = tmp_path / "source.tar"
    write_bootstrap_tar(source, bootstrap_manifest(b"tree", size=tree_size))
    with pytest.raises(RuntimeError, match="not a blob"):
        flow.extract_bootstrap(source, repo, tree_commit)


def test_extract_bootstrap_hardens_git_and_ignores_replace_refs(tmp_path, monkeypatch):
    previous_bootstrap = b"previous bootstrap\n"
    current_bootstrap = b"current bootstrap\n"
    repo, previous, current = repo_with_previous_bootstrap(
        tmp_path, previous_bootstrap, current_bootstrap)
    subprocess.run(["git", "-C", str(repo), "replace", previous, current], check=True)
    assert subprocess.check_output(
        ["git", "-C", str(repo), "cat-file", "blob", f"{previous}:install/pivot.py"]
    ) == current_bootstrap
    source = tmp_path / "source.tar"
    write_bootstrap_tar(source, bootstrap_manifest(previous_bootstrap))
    monkeypatch.setenv("GH_TOKEN", "gh-secret")
    monkeypatch.setenv("GITHUB_TOKEN", "github-secret")
    real_run = flow.run
    calls = []

    def spy(argv, **kwargs):
        calls.append(([str(item) for item in argv], dict(kwargs)))
        return real_run(argv, **kwargs)

    monkeypatch.setattr(flow, "run", spy)
    assert flow.extract_bootstrap(source, repo, previous) == previous_bootstrap
    assert [command[3:5] for command, _ in calls] == [["cat-file", "-s"], ["cat-file", "blob"]]
    for command, kwargs in calls:
        assert command[:3] == ["git", "-C", str(repo)]
        assert command[5] == f"{previous}:install/pivot.py"
        env = kwargs["env"]
        assert env["GIT_NO_REPLACE_OBJECTS"] == "1"
        assert env["GIT_NO_LAZY_FETCH"] == "1"
        assert env["GIT_ALLOW_PROTOCOL"] == "empty"
        assert "GH_TOKEN" not in env and "GITHUB_TOKEN" not in env


def previous_release_fixture(tmp_path, *, bootstrap=b"previous bootstrap\n",
                             current=b"current bootstrap\n"):
    repo, previous_commit, current_commit = repo_with_previous_bootstrap(
        tmp_path, bootstrap, current)
    tree = subprocess.check_output(
        ["git", "-C", str(repo), "rev-parse", f"{previous_commit}^{{tree}}"],
        text=True).strip()
    tag, version = "v0.1.7", "0.1.7"
    source_name = f"pivot-{version}-linux-amd64-source.tar"
    source = tmp_path / "artifacts" / source_name
    source.parent.mkdir(parents=True)
    write_bootstrap_tar(source, bootstrap_manifest(bootstrap))
    source_raw = source.read_bytes()
    index_raw = canonical_json({
        "v": 1, "source": installer.NATIVE, "version": version, "tag": tag,
        "commit": previous_commit, "tree": tree, "sequence": 1,
        "source_name": source_name, "source_sha256": sha(source_raw),
        "source_size": len(source_raw), "manifest": {"archive_sha256": "b" * 64},
    })
    proof_raw = b'{"fixture":true}\n'
    artifacts = {flow.INDEX: index_raw, flow.BUNDLE: proof_raw, source_name: source_raw}
    previous = {
        "id": 77, "tag": tag, "commit": previous_commit, "tree": tree, "sequence": 1,
        "index_sha256": sha(index_raw), "bundle_sha256": sha(proof_raw),
    }
    return repo, previous, artifacts, source_name, bootstrap, current_commit


def fake_release_download(artifacts, calls, git_calls, *, real_run=None):
    def fake_run(argv, **kwargs):
        command = [str(item) for item in argv]
        calls.append((command, dict(kwargs)))
        if command[0] == "gh":
            pattern = command[command.index("--pattern") + 1]
            directory = Path(command[command.index("--dir") + 1])
            (directory / pattern).write_bytes(artifacts[pattern])
            return ""
        git_calls.append((command, dict(kwargs)))
        if real_run is None:
            raise AssertionError("git must not run before artifact verification")
        return real_run(argv, **kwargs)

    return fake_run


def test_download_baseline_wires_previous_commit_and_writes_private_bootstrap(tmp_path, monkeypatch):
    repo, previous, artifacts, source_name, bootstrap, _ = previous_release_fixture(tmp_path)
    calls, git_calls = [], []
    monkeypatch.setattr(flow, "run", fake_release_download(artifacts, calls, git_calls))
    extracted = []

    def fake_extract(source_tar, repo_arg, commit):
        extracted.append((source_tar, repo_arg, commit))
        return bootstrap

    monkeypatch.setattr(flow, "extract_bootstrap", fake_extract)
    out = tmp_path / "baseline"
    result = flow.download_baseline("gh", {"GH_TOKEN": "token"}, repo, previous, out)
    assert extracted == [(out / source_name, repo, previous["commit"])]
    target = out / "bootstrap.py"
    assert target.read_bytes() == bootstrap
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    assert result == {
        "tag": "v0.1.7", "version": "0.1.7", "commit": previous["commit"],
        "tree": previous["tree"], "bootstrap": str(target), "bootstrap_sha256": sha(bootstrap),
    }
    assert git_calls == []
    assert [command[1:3] for command, _ in calls] == [["release", "download"]] * 3


def test_download_baseline_reads_exact_previous_commit_with_hardened_git(tmp_path, monkeypatch):
    repo, previous, artifacts, source_name, bootstrap, current = previous_release_fixture(tmp_path)
    calls, git_calls = [], []
    real_run = flow.run
    monkeypatch.setattr(flow, "run", fake_release_download(
        artifacts, calls, git_calls, real_run=real_run))
    monkeypatch.setenv("GH_TOKEN", "ambient-gh-token")
    monkeypatch.setenv("GITHUB_TOKEN", "ambient-github-token")
    out = tmp_path / "baseline"
    result = flow.download_baseline("gh", {"GH_TOKEN": "release-token"}, repo, previous, out)
    assert result["bootstrap_sha256"] == sha(bootstrap)
    target = out / "bootstrap.py"
    assert target.read_bytes() == bootstrap
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    assert (repo / "install" / "pivot.py").read_bytes() != bootstrap
    assert current != previous["commit"]
    assert [command[3:5] for command, _ in git_calls] == [["cat-file", "-s"], ["cat-file", "blob"]]
    for command, kwargs in git_calls:
        assert command[:3] == ["git", "-C", str(repo)]
        assert command[5] == f"{previous['commit']}:install/pivot.py"
        env = kwargs["env"]
        assert env["GIT_NO_REPLACE_OBJECTS"] == "1"
        assert env["GIT_NO_LAZY_FETCH"] == "1"
        assert env["GIT_ALLOW_PROTOCOL"] == "empty"
        assert "GH_TOKEN" not in env and "GITHUB_TOKEN" not in env
        assert "release-token" not in env.values()


@pytest.mark.parametrize("corruption", ["index_proof", "bundle_proof", "source_tar", "index_identity"])
def test_download_baseline_rejects_artifact_mismatches_before_git(tmp_path, monkeypatch, corruption):
    repo, previous, artifacts, source_name, _, _ = previous_release_fixture(tmp_path)
    previous, artifacts = dict(previous), dict(artifacts)
    if corruption == "index_proof":
        previous["index_sha256"] = "0" * 64
    elif corruption == "bundle_proof":
        previous["bundle_sha256"] = "0" * 64
    elif corruption == "source_tar":
        artifacts[source_name] += b"tampered"
    elif corruption == "index_identity":
        index = json.loads(artifacts[flow.INDEX])
        index["commit"] = "0" * 40
        artifacts[flow.INDEX] = canonical_json(index)
        previous["index_sha256"] = sha(artifacts[flow.INDEX])
    calls, git_calls = [], []
    monkeypatch.setattr(flow, "run", fake_release_download(artifacts, calls, git_calls))
    out = tmp_path / "baseline"
    with pytest.raises(RuntimeError, match="proof changed|verified index"):
        flow.download_baseline("gh", {"GH_TOKEN": "token"}, repo, previous, out)
    assert git_calls == []
    assert not (out / "bootstrap.py").exists()


def test_download_baseline_leaves_no_bootstrap_when_extraction_fails(tmp_path, monkeypatch):
    repo, previous, artifacts, source_name, _, _ = previous_release_fixture(tmp_path)
    calls, git_calls = [], []
    monkeypatch.setattr(flow, "run", fake_release_download(artifacts, calls, git_calls))
    out = tmp_path / "baseline"
    seen = []

    def failing_extract(source_tar, repo_arg, commit):
        seen.append((source_tar, repo_arg, commit, (out / "bootstrap.py").exists()))
        raise RuntimeError("previous bootstrap digest does not match")

    monkeypatch.setattr(flow, "extract_bootstrap", failing_extract)
    with pytest.raises(RuntimeError, match="digest"):
        flow.download_baseline("gh", {"GH_TOKEN": "token"}, repo, previous, out)
    assert seen == [(out / source_name, repo, previous["commit"], False)]
    assert not (out / "bootstrap.py").exists()


def test_candidate_marker_is_required_and_candidate_never_uses_update_slot(tmp_path, monkeypatch):
    monkeypatch.setattr(installer.os, "geteuid", lambda: 0)
    candidate = tmp_path / "candidate"
    candidate.mkdir()
    args = SimpleNamespace(mode="intranet-http", github_candidate=str(candidate), candidate_run_id=918)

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

    calls = {"verify": 0, "tag": 0, "run": 0}

    def verified_index(policy, raw_value, proof_value, *, expected=None, candidate=False, approved_run=None):
        del policy
        assert candidate is True and approved_run == 918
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

    def current_run(*_args, **_kwargs):
        calls["run"] += 1

    monkeypatch.setenv("PIVOT_ACCEPTANCE_RUN_ID", "918")
    monkeypatch.setattr(module.pivot, "regular", regular_from_disk)
    monkeypatch.setattr(module.pivot, "verified_index", verified_index)
    monkeypatch.setattr(module.pivot, "native_tag", native_tag)
    monkeypatch.setattr(module.pivot, "current_candidate_run", current_run)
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
    run_id, commit = 4242, "a" * 40
    run = {
        "id": run_id, "repository": {"id": flow.REPOSITORY_ID}, "head_sha": commit,
        "event": "push", "path": flow.WORKFLOW, "status": "completed", "conclusion": "success",
        "head_branch": "v0.1.9", "run_attempt": 2, "run_number": 7,
    }

    def api(gh, path, *, env, paginate=False, binary=False):
        del gh, env, paginate, binary
        if "runs?event=push" in path:
            return {"total_count": 1, "workflow_runs": [run]}
        if path.endswith(f"/actions/runs/{run_id}"):
            return run
        raise AssertionError(path)

    monkeypatch.setattr(flow, "gh_api", api)
    with pytest.raises((RuntimeError, installer.Blocked), match="首次成功构建|重跑"):
        flow.fetch_run_bundle("gh", {}, "0.1.9", commit, run_id, tmp_path / "bundle")


def test_run_bundle_rejects_two_first_attempt_runs_on_the_same_tag(tmp_path, monkeypatch):
    run_id, commit = 4242, "a" * 40
    first = {
        "id": run_id, "repository": {"id": flow.REPOSITORY_ID}, "head_sha": commit,
        "event": "push", "path": flow.WORKFLOW, "status": "completed", "conclusion": "success",
        "head_branch": "v0.1.9", "run_attempt": 1, "run_number": 7,
    }
    second = dict(first, id=run_id + 1, run_number=8)

    def api(gh, path, *, env, paginate=False, binary=False):
        del gh, env, paginate, binary
        if "runs?event=push" in path:
            return {"total_count": 2, "workflow_runs": [first, second]}
        raise AssertionError(path)

    monkeypatch.setattr(flow, "gh_api", api)
    with pytest.raises((RuntimeError, installer.Blocked), match="不唯一|批次"):
        flow.fetch_run_bundle("gh", {}, "0.1.9", commit, run_id, tmp_path / "bundle")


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


def test_verify_previous_lets_checker_create_its_directory(tmp_path, monkeypatch):
    target = tmp_path / "previous"
    seen = {}
    document = {"tag": "v0.1.7", "commit": "d" * 40, "tree": "e" * 40, "sequence": 1}

    def fake_run(argv, **_kwargs):
        seen["existed"] = target.exists()
        assert Path(argv[argv.index("--dir") + 1]) == target
        (target / flow.INDEX).write_bytes(json.dumps(document).encode("ascii"))
        (target / flow.BUNDLE).write_text("{}\n", encoding="ascii")
        return ""

    monkeypatch.setattr(flow, "run", fake_run)
    monkeypatch.setattr(flow, "gh_api", lambda *_args, **_kwargs: {
        "id": 77, "tag_name": "v0.1.7", "immutable": True, "draft": False, "prerelease": False})
    monkeypatch.setattr(flow.native, "verify_previous", lambda *a: None)
    monkeypatch.setattr(flow.native, "preflight_kind", lambda *a: "normal")
    previous = flow.verify_previous(ROOT, "0.1.9", "a" * 40, "gh", {}, target)
    assert seen["existed"] is True
    assert previous["id"] == 77 and previous["index_sha256"] == sha((target / flow.INDEX).read_bytes())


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
    for entry in artifacts:
        entry["digest"] = "sha256:" + sha(payloads[entry["id"]])
    run = {
        "id": run_id, "repository": {"id": flow.REPOSITORY_ID},
        "head_sha": commit, "event": "push", "path": flow.WORKFLOW,
        "status": "completed", "conclusion": "success",
        "head_branch": f"v{version}", "run_attempt": 1, "run_number": 12,
        "html_url": f"https://github.com/{flow.REPOSITORY}/actions/runs/{run_id}",
    }

    def api(gh, path, *, env, paginate=False, binary=False):
        del gh, env, paginate, binary
        if "runs?event=push" in path:
            return {"total_count": 1, "workflow_runs": [run]}
        if path.endswith(f"/actions/runs/{run_id}"):
            return run
        if path.endswith("/artifacts?per_page=100"):
            return {"artifacts": artifacts, "total_count": len(artifacts)}
        raise AssertionError(path)

    def download(gh, env, artifact_id, target):
        del gh, env
        target.write_bytes(payloads[artifact_id])

    monkeypatch.setattr(flow, "gh_api", api)
    monkeypatch.setattr(flow, "download_artifact", download)
    run = flow.fetch_run_bundle("gh", {}, version, commit, run_id, tmp_path / "bundle")
    assert run["attempt"] == 1 and run["run_number"] == 12 and "number" not in run
    assert {path.name for path in (tmp_path / "bundle").iterdir()} == {
        source_name, update_name, flow.INDEX, flow.BUNDLE}


def test_remote_request_carries_code_bundle_and_baseline_paths():
    root = "/var/lib/pivot2-acceptance/run-9-1-fresh"
    state = {"candidate": {
        "commit": "a" * 40, "tree": "b" * 40, "version": "0.1.9", "tag": "v0.1.9",
        "bootstrap_sha256": "c" * 64, "kind": flow.CANDIDATE_NORMAL,
        "run": {"id": 9, "attempt": 1},
    }}
    baseline = {
        "version": "0.1.7", "commit": "d" * 40, "tree": "e" * 40,
        "bootstrap_sha256": "f" * 64,
    }
    request = flow.make_request(state, baseline, "fresh_install", root)
    assert request["task"] == "fresh"
    assert request["kind"] == flow.CANDIDATE_NORMAL and request["run_id"] == 9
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
    return (bundle, {"bootstrap": str(baseline)},
            {"schema": "fixture", "version": "0.1.9", "kind": flow.CANDIDATE_NORMAL})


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


def test_cold_request_and_upload_use_exactly_three_files_without_baseline(tmp_path, monkeypatch):
    source = "pivot-0.1.9-linux-amd64-source.tar"
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    for name, raw in ((flow.INDEX, b"cold-index"), (flow.BUNDLE, b"cold-proof\n"), (source, b"source")):
        (bundle / name).write_bytes(raw)
    state = {"candidate": {
        "commit": "a" * 40, "tree": "b" * 40, "version": "0.1.9", "tag": "v0.1.9",
        "bootstrap_sha256": "c" * 64, "kind": flow.CANDIDATE_COLD,
        "run": {"id": 10, "attempt": 1},
    }}
    request = flow.make_request(state, None, "fresh_install", "/acceptance/run-10")
    assert request["kind"] == flow.CANDIDATE_COLD
    assert request["baseline_bootstrap"] is None and "baseline_version" not in request
    member = tarfile.TarInfo("install/pivot.py")
    member.mode, member.size = 0o644, 5
    raw = tar_bytes([(member, b"pivot")])
    monkeypatch.setattr(flow, "run", lambda *_args, **_kwargs: raw)
    archive = tmp_path / "cold.tar"
    flow.upload_tree(tmp_path / "repo", "a" * 40, bundle, None, request, archive)
    with tarfile.open(archive, "r:") as output:
        names = set(output.getnames())
    assert names == {"install/pivot.py", "request.json", "bundle/" + flow.INDEX,
                     "bundle/" + flow.BUNDLE, "bundle/" + source}


def test_update_baseline_request_and_upload_use_four_files_without_baseline(tmp_path, monkeypatch):
    source = "pivot-0.1.9-linux-amd64-source.tar"
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    bundle_names = (flow.INDEX, flow.BUNDLE, source, "d" * 64 + ".tar")
    for name in bundle_names:
        (bundle / name).write_bytes(b"fixture")
    state = {"candidate": {
        "commit": "a" * 40, "tree": "b" * 40, "version": "0.1.9", "tag": "v0.1.9",
        "bootstrap_sha256": "c" * 64, "kind": flow.CANDIDATE_UPDATE_BASELINE,
        "run": {"id": 10, "attempt": 1},
    }}
    request = flow.make_request(state, None, "fresh_install", "/acceptance/run-10")
    assert request["kind"] == flow.CANDIDATE_UPDATE_BASELINE
    assert request["task"] == "fresh"
    assert request["baseline_bootstrap"] is None and "baseline_version" not in request
    with pytest.raises(RuntimeError, match="only runs fresh install"):
        flow.make_request(state, None, "same_origin_update", "/acceptance/run-10")
    member = tarfile.TarInfo("install/pivot.py")
    member.mode, member.size = 0o644, 5
    raw = tar_bytes([(member, b"pivot")])
    monkeypatch.setattr(flow, "run", lambda *_args, **_kwargs: raw)
    archive = tmp_path / "update-baseline.tar"
    flow.upload_tree(tmp_path / "repo", "a" * 40, bundle, None, request, archive)
    with tarfile.open(archive, "r:") as output:
        names = set(output.getnames())
    assert names == {"install/pivot.py", "request.json",
                     *(f"bundle/{name}" for name in bundle_names)}


def git_repo(tmp_path, declaration=None):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "install").mkdir()
    (repo / "install" / "pivot.py").write_bytes(b"bootstrap bytes\n")
    if declaration:
        path = repo / "packaging/release" / declaration
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(declaration.encode("ascii") + b"\n")
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "test@example.com"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "commit.gpgsign=false",
                    "commit", "-q", "-m", "fixture"], check=True)
    commit = subprocess.check_output(
        ["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
    tree = subprocess.check_output(
        ["git", "-C", str(repo), "rev-parse", "HEAD^{tree}"], text=True).strip()
    return repo, commit, tree


PREVIOUS = {
    "id": 77, "tag": "v0.1.7", "commit": "d" * 40, "tree": "e" * 40,
    "index_sha256": "1" * 64, "bundle_sha256": "2" * 64, "sequence": 1,
}


def preflight_record(commit, tree, version="0.1.9", tag="v0.1.9"):
    return {
        "commit": commit, "tree": tree, "version": version, "tag": tag, "previous": dict(PREVIOUS),
        "checks": {name: "passed" for name in (
            "repository_identity", "main_release_line", "previous_release_proof",
            "tag_and_release_available", "workflow_and_lock_pins", "tag_protection",
            "isolated_host")},
        "host": {"ok": True, "instance": INSTANCE, "marker": "original", "host_facts": dict(FACTS)},
    }


def make_bundle(directory, version, commit, tree, kind):
    directory.mkdir(parents=True)
    source = f"pivot-{version}-linux-amd64-source.tar"
    (directory / flow.BUNDLE).write_bytes(b'{"fixture":true}\n')
    (directory / source).write_bytes(b"source")
    if kind in {flow.CANDIDATE_NORMAL, flow.CANDIDATE_UPDATE_BASELINE}:
        update = b"update"
        update_name = sha(update) + ".tar"
        (directory / update_name).write_bytes(update)
        document = {
            "v": 1, "source": installer.NATIVE, "version": version, "tag": "v" + version,
            "commit": commit, "tree": tree, "manifest": {"archive_sha256": sha(update)},
        }
    else:
        document = {
            "v": 1, "source": installer.COLD, "version": version, "tag": "v" + version,
            "commit": commit, "tree": tree,
        }
    (directory / flow.INDEX).write_bytes(json.dumps(document, sort_keys=True).encode("ascii"))


def passed_attempt(request_id, number=1, facts=None):
    return {"attempt": number, "at": "2026-12-18T00:00:00Z", "status": "passed",
            "request_id": request_id, "host_facts": dict(FACTS if facts is None else facts)}


def seeded_resume_state(tmp_path, *, kind=flow.CANDIDATE_NORMAL, passed=(), release_ready=False):
    declaration = kind if kind in {flow.CANDIDATE_COLD, flow.CANDIDATE_UPDATE_BASELINE} else None
    repo, commit, tree = git_repo(tmp_path, declaration=declaration)
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    state_path = state_dir / "state.json"
    version, tag, run_id = "0.1.9", "v0.1.9", 555
    run_dir = state_dir / f"run-{run_id}-{version}"
    make_bundle(run_dir / "bundle", version, commit, tree, kind)
    baseline = None
    if kind == flow.CANDIDATE_NORMAL:
        baseline_dir = run_dir / "baseline"
        baseline_dir.mkdir()
        bootstrap = baseline_dir / "bootstrap.py"
        bootstrap.write_bytes(b"baseline bootstrap\n")
        baseline = {
            "tag": "v0.1.7", "version": "0.1.7", "commit": "d" * 40, "tree": "e" * 40,
            "bootstrap": str(bootstrap), "bootstrap_sha256": sha(bootstrap.read_bytes()),
        }
    artifacts = flow.bundle_summary(run_dir / "bundle", kind, version)
    checks = {
        "artifact_proof": {"status": "passed", "detail": "fixture"},
        **{name: {"status": "pending", "attempts": []} for name in flow.TASKS},
    }
    if kind != flow.CANDIDATE_NORMAL:
        for name in flow.TASKS[1:]:
            checks[name] = {"status": "not_applicable", "attempts": []}
    for name in passed:
        checks[name] = {"status": "passed", "attempts": [
            passed_attempt(flow.request_id_for(commit, run_id, 1, name))]}
    state = {
        "schema": flow.SCHEMA, "preflight": preflight_record(commit, tree),
        "candidate": {
            "evidence_kind": "real", "formal_release": False, "commit": commit, "tree": tree,
            "version": version, "tag": tag, "kind": kind,
            "candidate_acceptance": "passed" if release_ready else "pending",
            "release_ready": release_ready,
            "run": {"id": run_id, "attempt": 1, "run_number": 7,
                    "html_url": "https://github.com/example/actions/runs/555",
                    "artifacts": {"a": 1, "b": 2, "c": 3}},
            "bundle": str(run_dir / "bundle"), "baseline": baseline,
            "bootstrap_sha256": sha((repo / "install/pivot.py").read_bytes()),
            "artifacts": artifacts, "artifact_verification": "fixture",
            "tag_verification": {"annotation": "f" * 40, "commit": commit, "tree": tree},
            "checks": checks,
        },
        "release_ready": release_ready,
    }
    flow.save_json(state_path, state)
    flow.save_json(flow.claim_path(state_path, run_id, version), {
        "run_id": run_id, "attempt": 1, "version": version, "tag": tag,
        "commit": commit, "tree": tree, "kind": kind, "artifacts": artifacts,
    })
    return SimpleNamespace(
        state=state_path, version=version, commit=commit, run_id=run_id, resume=True,
        repo=repo, gh="gh", test_host="ssh isolated", reset_command="true", remote_sudo=False,
    )


def seeded_preflight_state(tmp_path):
    repo, commit, tree = git_repo(tmp_path)
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    state_path = state_dir / "state.json"
    flow.save_json(state_path, {
        "schema": flow.SCHEMA, "preflight": preflight_record(commit, tree),
        "candidate": None, "release_ready": False,
    })
    return SimpleNamespace(
        state=state_path, version="0.1.9", commit=commit, run_id=555, resume=False,
        repo=repo, gh="gh", test_host="ssh isolated", reset_command="true", remote_sudo=False,
    )


def allow_resume(monkeypatch, calls=None, run_number=7):
    calls = [] if calls is None else calls

    def probe(_host, _sudo, *, expected_instance=None, require_fresh=False):
        del require_fresh
        calls.append(("probe", expected_instance))
        return {"instance": INSTANCE, "host_facts": dict(FACTS)}

    monkeypatch.setattr(flow, "probe_host", probe)
    monkeypatch.setattr(flow, "github_env", lambda _gh: {})
    monkeypatch.setattr(flow, "github_profile", lambda _gh, _env: {})
    monkeypatch.setattr(flow, "verify_latest_unchanged", lambda _gh, _env, previous: (
        calls.append(("latest", previous["id"])) or {"id": previous["id"]}))
    monkeypatch.setattr(flow, "candidate_run", lambda _gh, _env, _v, _c, run_id: (
        calls.append(("run", run_id)) or {"id": run_id, "run_attempt": 1, "run_number": run_number}))
    monkeypatch.setattr(flow, "verify_candidate_tag", lambda _gh, _env, tag, commit, tree: (
        calls.append(("tag", tag)) or {"annotation": "f" * 40, "commit": commit, "tree": tree}))
    return calls


def test_resume_revokes_green_and_keeps_binding_when_host_is_wrong(tmp_path, monkeypatch):
    args = seeded_resume_state(tmp_path, passed=flow.TASKS, release_ready=True)
    before = flow.read_json(args.state)["preflight"]["host"]

    def wrong_host(_host, _sudo, *, expected_instance=None, require_fresh=False):
        del require_fresh
        assert expected_instance == INSTANCE
        raise RuntimeError("host identity differs from the approved preflight host")

    monkeypatch.setattr(flow, "probe_host", wrong_host)
    monkeypatch.setattr(flow, "github_env", lambda *_args: (_ for _ in ()).throw(
        AssertionError("wrong host must stop before GitHub")))
    with pytest.raises(RuntimeError, match="identity differs"):
        flow.accept(args)
    after = flow.read_json(args.state)
    assert after["release_ready"] is False
    assert after["candidate"]["release_ready"] is False
    assert after["candidate"]["candidate_acceptance"] != "passed"
    assert after["preflight"]["host"] == before


def test_resume_rechecks_live_latest_run_tag_and_skips_proven_items(tmp_path, monkeypatch):
    args = seeded_resume_state(tmp_path, passed=flow.TASKS, release_ready=True)
    calls = allow_resume(monkeypatch)

    def live_run(_gh, _env, _version, _commit, run_id):
        assert flow.read_json(args.state)["release_ready"] is False
        calls.append(("run", run_id))
        return {"id": run_id, "run_attempt": 1, "run_number": 7}

    monkeypatch.setattr(flow, "candidate_run", live_run)
    monkeypatch.setattr(flow, "execute_remote_task", lambda *_args: (_ for _ in ()).throw(
        AssertionError("a proven item must not be rerun")))
    assert flow.accept(args) == 0
    final = flow.read_json(args.state)
    assert final["release_ready"] is True
    assert final["candidate"]["release_ready"] is True
    assert final["candidate"]["formal_release"] is False
    assert [len(final["candidate"]["checks"][task]["attempts"]) for task in flow.TASKS] == [1, 1, 1]
    assert calls == [("probe", INSTANCE), ("latest", 77), ("run", 555), ("tag", "v0.1.9"),
                     ("latest", 77), ("run", 555), ("tag", "v0.1.9")]


@pytest.mark.parametrize("failure", ["latest", "tag"])
def test_resume_stops_on_changed_latest_or_moved_tag_without_restoring_green(tmp_path, monkeypatch, failure):
    args = seeded_resume_state(tmp_path, passed=flow.TASKS, release_ready=True)
    allow_resume(monkeypatch)
    if failure == "latest":
        monkeypatch.setattr(flow, "verify_latest_unchanged", lambda *_args: (_ for _ in ()).throw(
            RuntimeError("immutable Latest identity changed since preflight")))
    else:
        monkeypatch.setattr(flow, "verify_candidate_tag", lambda *_args: (_ for _ in ()).throw(
            RuntimeError("candidate annotated tag does not point to the approved commit")))
    monkeypatch.setattr(flow, "execute_remote_task", lambda *_args: (_ for _ in ()).throw(
        AssertionError("must not execute after online verification failure")))
    with pytest.raises(RuntimeError, match="Latest|tag"):
        flow.accept(args)
    final = flow.read_json(args.state)
    assert final["release_ready"] is False
    assert final["candidate"]["release_ready"] is False
    assert final["candidate"]["candidate_acceptance"] != "passed"


@pytest.mark.parametrize("stage,change", [
    ("item", "latest"), ("final", "latest"), ("final", "run"), ("final", "tag"),
])
def test_accept_rechecks_live_approval_before_items_and_final_green(
        tmp_path, monkeypatch, stage, change):
    args = seeded_resume_state(
        tmp_path, passed=("fresh_install",) if stage == "item" else flow.TASKS,
        release_ready=stage == "final")
    allow_resume(monkeypatch)
    target = {"latest": "immutable Latest", "run": "Actions run", "tag": "candidate tag"}[change]
    counts = {}

    def changed(name, value):
        counts[name] = counts.get(name, 0) + 1
        if name == target and counts[name] == 2:
            if change == "latest":
                raise RuntimeError("immutable Latest identity changed since preflight")
            if change == "run":
                return {"id": value["id"], "run_attempt": 1, "run_number": 8}
            return dict(value, annotation="e" * 40)
        return value

    monkeypatch.setattr(flow, "verify_latest_unchanged", lambda _gh, _env, previous: changed(
        "immutable Latest", {"id": previous["id"]}))
    monkeypatch.setattr(flow, "candidate_run", lambda _gh, _env, _v, _c, run_id: changed(
        "Actions run", {"id": run_id, "run_attempt": 1, "run_number": 7}))
    monkeypatch.setattr(flow, "verify_candidate_tag", lambda _gh, _env, _tag, commit, tree: changed(
        "candidate tag", {"annotation": "f" * 40, "commit": commit, "tree": tree}))
    monkeypatch.setattr(flow, "execute_remote_task", lambda *_args: (_ for _ in ()).throw(
        AssertionError("changed approval must stop before executing an item")))
    with pytest.raises(RuntimeError, match="changed"):
        flow.accept(args)
    final = flow.read_json(args.state)
    assert final["release_ready"] is False and final["candidate"]["release_ready"] is False
    assert final["candidate"]["candidate_acceptance"] == "blocked"


@pytest.mark.parametrize("change", ["id", "index", "bundle"])
def test_latest_identity_or_digest_change_is_rejected(monkeypatch, change):
    assets = [
        {"name": flow.INDEX, "state": "uploaded", "size": 1, "digest": "sha256:" + "1" * 64},
        {"name": flow.BUNDLE, "state": "uploaded", "size": 1, "digest": "sha256:" + "2" * 64},
        {"name": "pivot-0.1.7-linux-amd64-source.tar", "state": "uploaded", "size": 1,
         "digest": "sha256:" + "3" * 64},
        {"name": "4" * 64 + ".tar", "state": "uploaded", "size": 1, "digest": "sha256:" + "4" * 64},
    ]
    latest = {"id": 77, "tag_name": "v0.1.7", "immutable": True, "draft": False, "prerelease": False,
              "assets": assets}
    if change == "id":
        latest["id"] = 78
    elif change == "index":
        assets[0]["digest"] = "sha256:" + "9" * 64
    else:
        assets[1]["digest"] = "sha256:" + "9" * 64
    monkeypatch.setattr(flow, "gh_api", lambda *_args, **_kwargs: latest)
    with pytest.raises(RuntimeError, match="identity changed|digest changed"):
        flow.verify_latest_unchanged("gh", {}, dict(PREVIOUS))


@pytest.mark.parametrize("case", [
    "empty_attempts", "last_failed", "missing_facts", "wrong_instance", "misplaced_receipt",
    "cold_n_a_attempt", "bundle_changed", "bad_run_id", "missing_run_number", "wrong_run_number",
    "missing_candidate",
])
def test_resume_rejects_corrupt_or_missing_local_evidence_without_restoring_green(
        tmp_path, monkeypatch, case):
    cold = case == "cold_n_a_attempt"
    args = seeded_resume_state(
        tmp_path, kind=flow.CANDIDATE_COLD if cold else flow.CANDIDATE_NORMAL,
        passed=("fresh_install",) if cold else flow.TASKS, release_ready=True)
    state = flow.read_json(args.state)
    checks = state["candidate"]["checks"] if isinstance(state.get("candidate"), dict) else {}

    def rid(task):
        run = state["candidate"]["run"]
        return flow.request_id_for(state["candidate"]["commit"], run["id"], run["attempt"], task)

    if case == "empty_attempts":
        checks["fresh_install"] = {"status": "passed", "attempts": []}
    elif case == "last_failed":
        checks["fresh_install"] = {"status": "passed", "attempts": [
            passed_attempt(rid("fresh_install")),
            {"attempt": 2, "at": "2026-12-18T00:00:01Z", "status": "failed",
             "request_id": rid("fresh_install")}]}
    elif case == "missing_facts":
        checks["fresh_install"] = {"status": "passed", "attempts": [
            {"attempt": 1, "at": "2026-12-18T00:00:00Z", "status": "passed",
             "request_id": rid("fresh_install")}]}
    elif case == "wrong_instance":
        checks["fresh_install"] = {"status": "passed", "attempts": [
            passed_attempt(rid("fresh_install"), facts=FACTS | {"instance": "d" * 64})]}
    elif case == "misplaced_receipt":
        checks["fresh_install"] = {"status": "passed", "attempts": [
            passed_attempt(rid("same_origin_update"))]}
    elif case == "cold_n_a_attempt":
        checks["same_origin_update"] = {"status": "not_applicable", "attempts": [
            passed_attempt(rid("same_origin_update"))]}
    elif case == "bundle_changed":
        bundle = Path(state["candidate"]["bundle"])
        target = next(path for path in bundle.iterdir() if path.name.endswith("source.tar"))
        target.write_bytes(target.read_bytes() + b"tampered")
    elif case == "bad_run_id":
        state["candidate"]["run"]["id"] = 999
    elif case == "missing_run_number":
        state["candidate"]["run"]["number"] = state["candidate"]["run"].pop("run_number")
    elif case == "wrong_run_number":
        state["candidate"]["run"]["run_number"] = 8
    elif case == "missing_candidate":
        state["candidate"] = None
    flow.save_json(args.state, state)
    allow_resume(monkeypatch)
    monkeypatch.setattr(flow, "execute_remote_task", lambda *_args: (_ for _ in ()).throw(
        AssertionError("corrupt evidence must not execute")))
    with pytest.raises(Exception):
        flow.accept(args)
    final = flow.read_json(args.state)
    assert final["release_ready"] is False
    if isinstance(final.get("candidate"), dict):
        assert final["candidate"]["release_ready"] is False
        assert final["candidate"]["candidate_acceptance"] != "passed"


def test_accept_refuses_a_second_batch_without_resume_before_host_or_github(tmp_path, monkeypatch):
    args = seeded_resume_state(tmp_path)
    args.resume = False
    forbidden = lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("must stop before remote or GitHub"))
    monkeypatch.setattr(flow, "probe_host", forbidden)
    monkeypatch.setattr(flow, "github_env", forbidden)
    with pytest.raises(RuntimeError, match="already has a candidate batch"):
        flow.accept(args)


def test_accept_wrong_host_leaves_initial_binding_unchanged(tmp_path, monkeypatch):
    args = seeded_preflight_state(tmp_path)
    before = args.state.read_bytes()
    monkeypatch.setattr(flow, "probe_host", lambda *_args, **_kwargs: (_ for _ in ()).throw(
        RuntimeError("host identity differs")))
    monkeypatch.setattr(flow, "github_env", lambda *_args: (_ for _ in ()).throw(
        AssertionError("wrong host must stop before GitHub")))
    with pytest.raises(RuntimeError, match="identity differs"):
        flow.accept(args)
    assert args.state.read_bytes() == before
    assert flow.read_json(args.state)["preflight"]["host"]["instance"] == INSTANCE


def test_tag_rechecks_bound_host_before_preflight_and_never_overwrites_binding(tmp_path, monkeypatch):
    args = seeded_preflight_state(tmp_path)
    before = args.state.read_bytes()
    args.execute, args.confirm_tag = False, None
    seen = []

    def wrong_host(_host, _sudo, *, expected_instance=None, require_fresh=False):
        del require_fresh
        seen.append(expected_instance)
        raise RuntimeError("host identity differs from the approved preflight host")

    monkeypatch.setattr(flow, "probe_host", wrong_host)
    monkeypatch.setattr(flow, "preflight", lambda *_args: (_ for _ in ()).throw(
        AssertionError("must not run or overwrite preflight after a mismatched host")))
    with pytest.raises(RuntimeError, match="identity differs"):
        flow.tag_command(args)
    assert seen == [INSTANCE]
    assert args.state.read_bytes() == before


def test_unknown_execution_blocks_further_commands_and_stays_unpublishable(tmp_path, monkeypatch):
    args = seeded_resume_state(tmp_path)
    allow_resume(monkeypatch)
    monkeypatch.setattr(flow, "execute_remote_task", lambda *_args: (_ for _ in ()).throw(
        RuntimeError("SSH connection lost after payload handoff")))
    assert flow.accept(args) == 2
    failed = flow.read_json(args.state)
    assert failed["release_ready"] is False
    assert failed["candidate"]["release_ready"] is False
    assert failed["candidate"]["execution"]["state"] == "unknown"
    for name in ("probe_host", "github_env", "execute_remote_task", "remote", "exchange_receiver"):
        monkeypatch.setattr(flow, name, lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("unknown outcome must not send more commands")))
    with pytest.raises(RuntimeError, match="active or unknown"):
        flow.accept(args)
    final = flow.read_json(args.state)
    assert final["release_ready"] is False
    assert final["candidate"]["release_ready"] is False


def remote_task_fixture(tmp_path):
    args = seeded_preflight_state(tmp_path)
    state = flow.read_json(args.state)
    state["candidate"] = {
        "commit": args.commit, "tree": state["preflight"]["tree"], "version": args.version,
        "tag": "v0.1.9", "bootstrap_sha256": "a" * 64, "kind": flow.CANDIDATE_COLD,
        "run": {"id": args.run_id, "attempt": 1, "run_number": 7}, "bundle": str(tmp_path / "bundle"),
    }
    return args, state


def test_execute_remote_task_checks_and_resets_in_one_connection(tmp_path, monkeypatch):
    args, state = remote_task_fixture(tmp_path)
    request_id = flow.request_id_for(args.commit, args.run_id, 1, "fresh_install")
    calls = []
    monkeypatch.setattr(flow, "upload_tree", lambda _r, _c, _b, _base, _req, archive: archive.write_bytes(b"tar"))
    monkeypatch.setattr(flow, "probe_host", lambda *_args, **_kwargs: (_ for _ in ()).throw(
        AssertionError("reset must not use a separate probe connection")))
    monkeypatch.setattr(flow, "run", lambda argv, **_kwargs: calls.append(argv) or "")
    monkeypatch.setattr(flow, "exchange_receiver", lambda *_args, **_kwargs: {"state": "completed", "result": {
        "status": "passed", "request_id": request_id, "host_facts": dict(FACTS)}})
    assert flow.execute_remote_task(args, state, None, "fresh_install")["status"] == "passed"
    assert len(calls) == 1
    command = calls[0][-1]
    assert command.endswith(f" reset {INSTANCE} true")
    assert "isolated_marker_problem" in command and "host identity differs" in command
    fake_identity = {"problems": [], "kernel": "test", "arch": "x86_64", "glibc": "2.28",
                     "pid1": "systemd", "systemd": "252", "instance": INSTANCE}
    base = flow.HOST_PROBE.replace("identity = host_identity()", f"identity = {fake_identity!r}")
    base = base.replace("if os.geteuid() != 0:", "if False:")
    for expected, marker in (("d" * 64, "None"), (INSTANCE, repr("isolated acceptance marker is absent"))):
        sentinel = tmp_path / f"reset-ran-{expected == INSTANCE}"
        script = base.replace("marker = isolated_marker_problem()", f"marker = {marker}")
        result = subprocess.run(
            [sys.executable, "-I", "-B", "-c", script, "reset", expected, f"touch {sentinel}"],
            capture_output=True, text=True, timeout=30)
        assert result.returncode != 0 and not sentinel.exists()


def test_remote_python_selector_skips_the_old_system_default(tmp_path):
    binaries = tmp_path / "bin"
    binaries.mkdir()
    modern = binaries / "python3.12"
    modern.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    modern.chmod(0o755)
    old = binaries / "python3"
    old.write_text("#!/bin/sh\nexit 1\n")
    old.chmod(0o755)
    boot = flow.PYTHON_BOOT.replace("/usr/bin", str(binaries))
    selected = subprocess.run(
        ["/bin/sh", "-c", boot, "pivot-test", "print('selected')"],
        capture_output=True, text=True, timeout=30)
    assert selected.returncode == 0 and selected.stdout.strip() == "selected"
    modern.unlink()
    missing = subprocess.run(
        ["/bin/sh", "-c", boot, "pivot-test", "print('must not run')"],
        capture_output=True, text=True, timeout=30)
    assert missing.returncode != 0 and "no Python 3.11 or newer" in missing.stderr


def test_execute_remote_task_rejects_misplaced_receipt(tmp_path, monkeypatch):
    args, state = remote_task_fixture(tmp_path)
    monkeypatch.setattr(flow, "upload_tree", lambda _r, _c, _b, _base, _req, archive: archive.write_bytes(b"tar"))
    monkeypatch.setattr(flow, "reset_host", lambda *_args: None)
    monkeypatch.setattr(flow, "exchange_receiver", lambda *_args, **_kwargs: {"state": "completed", "result": {
        "status": "passed", "request_id": "0" * 64, "host_facts": dict(FACTS)}})
    with pytest.raises(RuntimeError, match="receipt does not match"):
        flow.execute_remote_task(args, state, None, "fresh_install")


def test_github_metadata_uses_optional_token_only_for_api(monkeypatch):
    requests = []

    class Reply:
        class Headers(dict):
            def get_all(self, _name, default=None):
                return default or []

        headers = Headers()

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    class Connection:
        def __init__(self, host, **_kwargs):
            self.host = host

        def request(self, _method, _path, headers=None):
            requests.append((self.host, dict(headers or {})))

        def getresponse(self):
            return Reply()

        def close(self):
            pass

    monkeypatch.setenv("GH_TOKEN", "t" * 40)
    monkeypatch.setattr(installer.http.client, "HTTPSConnection", Connection)
    with installer._official("api.github.com", "/repos/example"):
        pass
    with installer._official(installer.CDN, "/asset"):
        pass
    assert requests[0][1]["Authorization"] == "Bearer " + "t" * 40
    assert "Authorization" not in requests[1][1]


def test_isolated_installer_does_not_pass_publisher_credentials(monkeypatch):
    runner = load_isolated_runner()
    calls = []
    request = {
        "origin": "http://pivot-acceptance.test:18080", "root": "/srv/pivot-acceptance/app",
        "port": 18771, "version": "0.1.10", "commit": "a" * 40, "tree": "b" * 40,
        "bootstrap_sha256": "c" * 64, "run_id": 555, "tag": "v0.1.10",
    }
    monkeypatch.setenv("GH_TOKEN", "t" * 40)
    monkeypatch.setattr(runner, "command", lambda _argv, **kwargs: calls.append(kwargs.get("environment")))
    runner.installer(request, "/tmp/bootstrap.py", "/tmp/candidate")
    assert calls == [None]


def test_cold_candidate_runs_only_fresh_and_is_never_publishable(tmp_path, monkeypatch):
    args = seeded_resume_state(tmp_path, kind=flow.CANDIDATE_COLD)
    allow_resume(monkeypatch)
    ran = []

    def execute(_args, _state, _baseline, task):
        ran.append(task)
        assert task == "fresh_install"
        return {"status": "passed", "detail": "cold fresh install", "host_facts": dict(FACTS),
                "request_id": flow.request_id_for(_state["candidate"]["commit"],
                                                  _state["candidate"]["run"]["id"], 1, task)}

    monkeypatch.setattr(flow, "execute_remote_task", execute)
    assert flow.accept(args) == 0
    final = flow.read_json(args.state)
    assert ran == ["fresh_install"]
    assert final["release_ready"] is False
    assert final["candidate"]["release_ready"] is False
    assert final["candidate"]["formal_release"] is False
    assert final["candidate"]["candidate_acceptance"] == "passed"
    assert final["candidate"]["checks"]["fresh_install"]["status"] == "passed"
    assert final["candidate"]["checks"]["fresh_install"]["attempts"][0]["request_id"] == flow.request_id_for(
        final["candidate"]["commit"], final["candidate"]["run"]["id"], 1, "fresh_install")
    for task in flow.TASKS[1:]:
        assert final["candidate"]["checks"][task] == {"status": "not_applicable", "attempts": []}


@pytest.mark.parametrize("kind", [
    flow.CANDIDATE_NORMAL, flow.CANDIDATE_COLD, flow.CANDIDATE_UPDATE_BASELINE])
def test_candidate_kind_uses_committed_declaration(tmp_path, kind):
    args = seeded_resume_state(tmp_path, kind=kind)
    candidate = flow.read_json(args.state)["candidate"]
    assert flow.candidate_kind(candidate["bundle"], candidate["version"], candidate["commit"],
                               candidate["tree"], args.repo) == kind


def test_update_baseline_candidate_runs_only_fresh_without_claiming_updater_verified(tmp_path, monkeypatch):
    args = seeded_resume_state(tmp_path, kind=flow.CANDIDATE_UPDATE_BASELINE)
    allow_resume(monkeypatch)
    ran = []

    def execute(_args, state, baseline, task):
        ran.append(task)
        assert task == "fresh_install" and baseline is None
        assert state["candidate"]["kind"] == flow.CANDIDATE_UPDATE_BASELINE
        return {"status": "passed", "detail": "update-baseline fresh install",
                "host_facts": dict(FACTS),
                "request_id": flow.request_id_for(state["candidate"]["commit"],
                                                  state["candidate"]["run"]["id"], 1, task)}

    monkeypatch.setattr(flow, "execute_remote_task", execute)
    assert flow.accept(args) == 0
    final = flow.read_json(args.state)
    assert ran == ["fresh_install"]
    assert final["candidate"]["kind"] == flow.CANDIDATE_UPDATE_BASELINE
    assert final["candidate"]["checks"]["fresh_install"]["status"] == "passed"
    for task in flow.TASKS[1:]:
        assert final["candidate"]["checks"][task] == {"status": "not_applicable", "attempts": []}
    assert final["candidate"]["candidate_acceptance"] == "passed"
    assert final["candidate"]["release_ready"] is True
    assert final["candidate"]["formal_release"] is False
    assert final["release_ready"] is True


def test_receiver_normalizes_update_baseline_only_for_existing_runner(tmp_path):
    sentinel = tmp_path / "runner-kind"
    facts = {name: value for name, value in FACTS.items() if name != "instance"}
    runner = (
        "import json, pathlib, sys\n"
        "arguments = sys.argv[1:]\n"
        "request = json.loads(pathlib.Path(arguments[arguments.index('--request') + 1]).read_text())\n"
        f"pathlib.Path({str(sentinel)!r}).write_text(request['kind'], encoding='ascii')\n"
        f"print(json.dumps({{'status':'passed','host_facts':{facts!r}}}))\n"
    )
    request = {"schema": "pivot-isolated-acceptance-v1", "kind": "update-baseline",
               "task": "fresh", "run_id": 555}
    entries = [
        ("request.json", json.dumps(request).encode("ascii")),
        ("install/pivot.py", b"pivot"),
        ("packaging/acceptance/isolated_runner.py", runner.encode("ascii")),
    ]
    raw = raw_tar(entries)
    archive = tmp_path / "payload.tar"
    archive.write_bytes(raw)
    base = tmp_path / "base"
    base.mkdir(mode=0o700)
    final = base / "run-555-1-fresh"
    config = {
        "base_dir": str(base), "final_root": str(final), "payload_size": len(raw),
        "payload_sha256": sha(raw), "member_limit": 100, "byte_limit": 10_000_000,
        "runner_timeout": 10, "run_id": 555, "task": "fresh",
    }
    wrapper = (
        "import json, sys\n"
        "ns = {'__name__': 'receiver_under_test'}\n"
        f"exec({flow.REMOTE_RECEIVER_CODE!r}, ns)\n"
        f"config = json.loads(sys.argv[1])\n"
        f"identity = {FACTS!r}\n"
        "print(json.dumps({'state':'ready','instance':identity['instance']}), flush=True)\n"
        "response = ns['receive_and_execute'](config, sys.stdin.buffer, identity)\n"
        "print(json.dumps(response), flush=True)\n"
        "raise SystemExit(0 if response['state'] in {'completed','rejected'} else 1)\n"
    )
    response = flow.exchange_receiver(
        [sys.executable, "-c", wrapper, json.dumps(config)], archive, INSTANCE)
    assert response["state"] == "completed"
    assert sentinel.read_text(encoding="ascii") == "normal"
    assert json.loads((final / "request.json").read_text())["kind"] == "update-baseline"
    assert not list(final.glob(".runner-request-*"))


def test_local_acceptance_lock_blocks_same_host_from_another_state(tmp_path, monkeypatch):
    args = seeded_resume_state(tmp_path)
    lock_dir = Path(tempfile.gettempdir()) / f"pivot-release-flow-{os.geteuid()}"
    lock_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = lock_dir / f"host-{INSTANCE}.lock"
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        monkeypatch.setattr(flow, "probe_host", lambda *_args: (_ for _ in ()).throw(
            AssertionError("lock must stop before commands")))
        with pytest.raises(RuntimeError, match="another acceptance process"):
            flow.accept(args)
    finally:
        os.close(fd)


def test_accept_reloads_state_after_lock_and_preserves_unknown_execution(tmp_path, monkeypatch):
    args = seeded_resume_state(tmp_path, passed=flow.TASKS, release_ready=True)
    real_lock = flow.acceptance_lock

    @contextmanager
    def racing_lock(path, instance):
        assert instance == INSTANCE
        disk = flow.read_json(path)
        disk["release_ready"] = False
        disk["candidate"]["release_ready"] = False
        disk["candidate"]["execution"] = {"task": "fresh_install", "attempt": 1, "state": "unknown"}
        flow.save_json(path, disk)
        with real_lock(path, instance):
            yield

    monkeypatch.setattr(flow, "acceptance_lock", racing_lock)
    monkeypatch.setattr(flow, "probe_host", lambda *_args, **_kwargs: (_ for _ in ()).throw(
        AssertionError("must stop on reloaded unknown execution before contacting the host")))
    with pytest.raises(RuntimeError, match="active or unknown"):
        flow.accept(args)
    final = flow.read_json(args.state)
    assert final["candidate"]["execution"]["state"] == "unknown"
    assert final["release_ready"] is False and final["candidate"]["release_ready"] is False


def test_exchange_receiver_sends_no_payload_before_ready(tmp_path):
    archive = tmp_path / "payload.tar"
    archive.write_bytes(b"payload-after-ready")
    script = (
        "import hashlib, json, select, sys\n"
        f"instance = {INSTANCE!r}\n"
        "if select.select([sys.stdin.buffer], [], [], 0.2)[0]:\n"
        " print(json.dumps({'state':'refused','error':'payload arrived before READY'}), flush=True)\n"
        " sys.exit(2)\n"
        "print(json.dumps({'state':'ready','instance':instance}), flush=True)\n"
        "data = sys.stdin.buffer.read()\n"
        "print(json.dumps({'state':'completed','result':{'status':'passed','size':len(data),"
        "'sha256':hashlib.sha256(data).hexdigest()}}), flush=True)\n"
    )
    response = flow.exchange_receiver([sys.executable, "-c", script], archive, INSTANCE)
    assert response["state"] == "completed"
    assert response["result"]["size"] == len(b"payload-after-ready")
    assert response["result"]["sha256"] == sha(b"payload-after-ready")


def raw_tar(entries):
    payload = io.BytesIO()
    with tarfile.open(fileobj=payload, mode="w", format=tarfile.USTAR_FORMAT) as archive:
        for name, raw in entries:
            member = tarfile.TarInfo(name)
            member.mode, member.size = 0o644, len(raw)
            archive.addfile(member, io.BytesIO(raw))
    return payload.getvalue()


@pytest.mark.parametrize("case", ["good", "token", "digest", "unsafe", "cleanup"])
def test_local_receiver_promotes_valid_payload_and_fails_closed(tmp_path, case):
    sentinel = tmp_path / "runner-ran"
    facts = {name: value for name, value in FACTS.items() if name != "instance"}
    runner = ("import json, pathlib\n"
              f"pathlib.Path({str(sentinel)!r}).write_text('ran', encoding='ascii')\n"
              f"print(json.dumps({{'status':'passed','host_facts':{facts!r}}}))\n")
    if case == "token":
        runner = (
            "import json, os, pathlib\n"
            "assert 'GH_TOKEN' not in os.environ and 'GITHUB_TOKEN' not in os.environ\n"
            f"pathlib.Path({str(sentinel)!r}).write_text('ran', encoding='ascii')\n"
            f"print(json.dumps({{'status':'passed','host_facts':{facts!r}}}))\n"
        )
    entries = [
        ("request.json", b'{"schema":"pivot-isolated-acceptance-v1"}'),
        ("install/pivot.py", b"pivot"),
        ("packaging/acceptance/isolated_runner.py", runner.encode("ascii")),
    ]
    if case == "unsafe":
        entries.insert(0, ("../escape", b"bad"))
    raw = raw_tar(entries)
    archive = tmp_path / "payload.tar"
    archive.write_bytes(raw)
    base = tmp_path / "base"
    base.mkdir(mode=0o700)
    final = base / "run-555-1-fresh"
    config = {
        "base_dir": str(base), "final_root": str(final), "payload_size": len(raw),
        "payload_sha256": ("0" * 64 if case in {"digest", "cleanup"} else sha(raw)),
        "member_limit": 100, "byte_limit": 10_000_000, "runner_python": sys.executable,
        "runner_timeout": 10, "run_id": 555, "task": "fresh",
    }
    cleanup = ("ns['remove_private'] = lambda paths: (_ for _ in ()).throw("
               "OSError('cleanup boom'))\n") if case == "cleanup" else ""
    wrapper = (
        "import json, sys\n"
        "ns = {'__name__': 'receiver_under_test'}\n"
        f"exec({flow.REMOTE_RECEIVER_CODE!r}, ns)\n"
        + cleanup
        + f"config = json.loads(sys.argv[1])\n"
        + f"identity = {FACTS!r}\n"
        + "print(json.dumps({'state':'ready','instance':identity['instance']}), flush=True)\n"
        + "response = ns['receive_and_execute'](config, sys.stdin.buffer, identity)\n"
        + "print(json.dumps(response), flush=True)\n"
        + "raise SystemExit(0 if response['state'] in {'completed','rejected'} else 1)\n"
    )
    response = flow.exchange_receiver(
        [sys.executable, "-c", wrapper, json.dumps(config)], archive, INSTANCE)
    if case in {"good", "token"}:
        assert response["state"] == "completed"
        assert response["result"]["status"] == "passed"
        assert response["result"]["host_facts"]["instance"] == INSTANCE
        assert final.is_dir() and (final / "request.json").is_file()
        assert sentinel.read_text(encoding="ascii") == "ran"
    else:
        assert response["state"] == ("unknown" if case == "cleanup" else "rejected")
        assert not final.exists() and not sentinel.exists()


def test_service_code_export_is_readable_by_non_root_service_user_but_private_tree_is_isolated(tmp_path):
    runner = load_isolated_runner()
    owner, group = os.geteuid(), os.getegid()
    private = tmp_path / "private"
    private.mkdir(mode=0o700)
    (private / "request.json").write_text("{}", encoding="ascii")
    (private / "bundle").mkdir()
    ingress = tmp_path / "ingress-code"
    runner.export_code(ROOT, ingress, ("packaging/acceptance/test_ingress.py",), group, owner=owner)
    files = [
        "packaging/acceptance/release_service.py", "packaging/acceptance/candidate_source.py",
        "pivot_cloud/__init__.py", "pivot_cloud/auth.py", "install/pivot.py",
    ] + [f"pivot_release_update/{path.name}"
         for path in sorted((ROOT / "pivot_release_update").iterdir()) if path.suffix == ".py"]
    updater = tmp_path / "updater-code"
    runner.export_code(ROOT, updater, files, group, owner=owner)
    for root in (ingress, updater):
        assert stat.S_IMODE(root.stat().st_mode) == 0o750
        for path in root.rglob("*"):
            assert stat.S_IMODE(path.stat().st_mode) == (0o750 if path.is_dir() else 0o440)
    assert stat.S_IMODE(private.stat().st_mode) == 0o700
    assert not list(updater.rglob("request.json")) and not list(updater.rglob("bundle"))
    subprocess.run([sys.executable, "-I", "-B", str(ingress / "packaging/acceptance/test_ingress.py"),
                    "--help"], check=True, capture_output=True, timeout=30)
    subprocess.run([sys.executable, "-I", "-B", str(updater / "packaging/acceptance/release_service.py"),
                    "--help"], check=True, capture_output=True, timeout=30)
    bundle = tmp_path / "cold-bundle"
    bundle.mkdir()
    request = {"version": "0.1.9", "kind": flow.CANDIDATE_COLD, "task": "fresh"}
    for name in (flow.INDEX, flow.BUNDLE, "pivot-0.1.9-linux-amd64-source.tar"):
        (bundle / name).write_bytes(b"x")
    names = runner.bundle_names(request, bundle)
    assert len(names) == 3
    copied = runner.copy_bundle(bundle, tmp_path / "copied-cold", names, group=group, owner=owner)
    assert {path.name for path in copied.iterdir()} == names


def test_isolated_runner_echoes_request_id_on_success_and_failure(tmp_path, monkeypatch, capsys):
    runner = load_isolated_runner()
    request_id = "a" * 64
    request_path = tmp_path / "request.json"
    request_path.write_text(json.dumps({"request_id": request_id}), encoding="ascii")
    monkeypatch.setattr(runner, "host_facts", lambda: dict(FACTS))
    monkeypatch.setattr(sys, "argv", ["isolated_runner.py", "--request", str(request_path)])
    monkeypatch.setattr(runner, "run", lambda _request: {"status": "passed", "detail": "ok"})
    assert runner.main() == 0
    success = json.loads(capsys.readouterr().out)
    assert success["request_id"] == request_id and success["status"] == "passed"
    monkeypatch.setattr(runner, "run", lambda _request: (_ for _ in ()).throw(RuntimeError("boom")))
    assert runner.main() == 1
    failed = json.loads(capsys.readouterr().out)
    assert failed["request_id"] == request_id and failed["status"] == "failed"


def test_cold_ingress_permissions_and_listen_port_wiring(tmp_path, monkeypatch):
    runner = load_isolated_runner()
    ingress = load_module("packaging/acceptance/test_ingress.py", "pivot_test_ingress_under_test")
    runtime, commands, chowns = tmp_path / "ingress-runtime", [], []
    monkeypatch.setattr(runner, "INGRESS_RUNTIME", runtime)
    monkeypatch.setattr(runner, "INGRESS_CODE", tmp_path / "ingress-code")
    monkeypatch.setattr(runner, "export_code", lambda *args, **kwargs: None)
    monkeypatch.setattr(runner, "command", lambda argv, **kwargs: commands.append([str(item) for item in argv]))
    monkeypatch.setattr(runner, "wait", lambda *args, **kwargs: None)
    monkeypatch.setattr(runner.pwd, "getpwnam", lambda _name: SimpleNamespace(pw_uid=1234, pw_gid=2345))
    monkeypatch.setattr(runner.os, "chown", lambda path, uid, gid: chowns.append((Path(path), uid, gid)))
    previous_umask = os.umask(0o077)
    try:
        credentials = runner.ingress_start(ROOT, {
            "ingress_port": 18771, "origin": "http://pivot-acceptance.test:18080"})
    finally:
        os.umask(previous_umask)
    auth = runtime / "auth"
    assert stat.S_IMODE(runtime.stat().st_mode) == 0o750
    assert stat.S_IMODE(auth.stat().st_mode) == 0o640
    assert (runtime, 0, 2345) in chowns and (auth, 0, 2345) in chowns
    assert credentials.startswith(b"owner:")
    unit = commands[0]
    assert unit[unit.index("--listen-port") + 1] == "18771"
    seen = []

    class Server:
        def __init__(self, address, handler):
            seen.append(address)

        def serve_forever(self):
            return None

    monkeypatch.setattr(ingress, "ThreadingHTTPServer", Server)
    monkeypatch.setattr(sys, "argv", [
        "test_ingress.py", "--listen-port", "18771", "--origin", "http://pivot-acceptance.test:18080",
        "--socket", str(tmp_path / "owner.sock"), "--auth-file", str(auth)])
    ingress.main()
    assert seen == [("127.0.0.1", 18771)]


def test_acceptance_updater_unit_explicitly_receives_validated_run_id(tmp_path, monkeypatch):
    runner = load_isolated_runner()
    update_root = tmp_path / "updater"
    (update_root / "rpc").mkdir(parents=True)
    profile = tmp_path / "profile.json"
    profile.write_bytes(b'{"profile":true}')
    accepted = tmp_path / "receipt" / "accepted"
    bundle = tmp_path / "bundle"
    make_bundle(bundle, "0.1.9", "a" * 40, "b" * 40, flow.CANDIDATE_NORMAL)
    request = {"run_id": 555, "tag": "v0.1.9", "commit": "a" * 40, "tree": "b" * 40,
               "version": "0.1.9", "kind": flow.CANDIDATE_NORMAL, "request_id": "9" * 64}
    commands = []
    monkeypatch.setattr(runner, "UPDATE_ROOT", update_root)
    monkeypatch.setattr(runner, "PROFILE", profile)
    monkeypatch.setattr(runner, "ACCEPTED_BUNDLE", accepted)
    monkeypatch.setattr(runner, "UPDATER_CODE", tmp_path / "updater-code")
    monkeypatch.setattr(runner.pwd, "getpwnam", lambda _name: SimpleNamespace(pw_uid=1999, pw_gid=2000))
    monkeypatch.setattr(runner.os, "chown", lambda *args: None)
    monkeypatch.setattr(runner, "export_code", lambda *args, **kwargs: None)
    monkeypatch.setattr(runner, "command", lambda argv, **kwargs: commands.append([str(item) for item in argv]))
    monkeypatch.setattr(runner, "wait", lambda *args, **kwargs: None)
    assert runner.install_acceptance_updater(ROOT, bundle, request) == accepted
    unit = next(argv for argv in commands if argv[0] == runner.SYSTEMD_RUN)
    assert "--setenv=PIVOT_ACCEPTANCE_RUN_ID=555" in unit
    assert f"--setenv=PIVOT_ACCEPTANCE_REQUEST_ID={'9' * 64}" in unit
    assert f"--setenv=PIVOT_ACCEPTANCE_EVIDENCE={runner.ACCEPTANCE_BAD_PACKAGE}" in unit
    assert unit[unit.index("--candidate") + 1] == str(accepted)
    assert unit[unit.index("--profile") + 1] == str(profile)
    assert unit[unit.index("--tag") + 1] == "v0.1.9"
    assert unit[unit.index("--commit") + 1] == "a" * 40 and unit[unit.index("--tree") + 1] == "b" * 40
    request["run_id"] = 0
    with pytest.raises(RuntimeError, match="invalid approved run id"):
        runner.install_acceptance_updater(ROOT, bundle, request)
    request["run_id"] = 555
    request["request_id"] = "not-a-request"
    with pytest.raises(RuntimeError, match="invalid acceptance request id"):
        runner.install_acceptance_updater(ROOT, bundle, request)


def test_bad_candidate_corrupts_accepted_copy_and_candidate_source_reads_it(tmp_path, monkeypatch):
    runner = load_isolated_runner()
    version, tag, commit, tree = "0.1.9", "v0.1.9", "a" * 40, "b" * 40
    source_name, source, update = f"pivot-{version}-linux-amd64-source.tar", b"source", b"update"
    document = {
        "v": 1, "source": installer.NATIVE, "version": version, "tag": tag,
        "commit": commit, "tree": tree, "source_name": source_name,
        "source_size": len(source), "source_sha256": sha(source),
        "manifest": {"archive_sha256": sha(update), "archive_size": len(update)},
    }
    proven = tmp_path / "proven"
    proven.mkdir()
    (proven / flow.INDEX).write_bytes(canonical_json(document))
    (proven / flow.BUNDLE).write_bytes(b'{"fixture":true}\n')
    (proven / source_name).write_bytes(source)
    (proven / (sha(update) + ".tar")).write_bytes(update)
    before = flow.bundle_summary(proven, flow.CANDIDATE_NORMAL, version)
    accepted = tmp_path / "accepted"
    evidence = tmp_path / "acceptance-bad-package.json"
    baseline_commit = "d" * 40
    request = {"version": version, "tag": tag, "commit": commit, "tree": tree,
               "kind": flow.CANDIDATE_NORMAL, "run_id": 555, "request_id": "9" * 64,
               "baseline_commit": baseline_commit, "ingress_port": 18771,
               "origin": "http://pivot-acceptance.test:18080"}
    seen = []
    module = load_candidate_source()
    monkeypatch.setenv("PIVOT_ACCEPTANCE_RUN_ID", "555")
    monkeypatch.setenv("PIVOT_ACCEPTANCE_REQUEST_ID", "9" * 64)
    monkeypatch.setenv("PIVOT_ACCEPTANCE_EVIDENCE", str(evidence))
    monkeypatch.setattr(module.pivot, "regular", regular_from_disk)
    monkeypatch.setattr(module.pivot, "verified_index", lambda *args, **kwargs: json.loads(canonical_json(document)))
    monkeypatch.setattr(module.pivot, "native_tag", lambda doc: None)
    monkeypatch.setattr(module.pivot, "current_candidate_run", lambda *args, **kwargs: None)
    monkeypatch.setattr(module, "OWNER_UID", os.geteuid())
    policy = SimpleNamespace(gh=Path("/gh"), gh_sha256="f" * 64,
                             trusted_root=Path("/roots"), trusted_root_sha256="e" * 64)

    def install(_code, source_bundle, req):
        assert Path(source_bundle) == proven
        return runner.copy_bundle(source_bundle, accepted, runner.bundle_names(req, source_bundle),
                                  group=os.getegid(), owner=os.geteuid())

    responses = iter([
        {"state": "available", "target": {"build_id": commit}},
        {"operation": {"phase": "failed"}, "current": {"build_id": baseline_commit}},
    ])

    def post(_port, _origin, _credentials, action, _payload):
        if action == "check":
            return {"confirmation": "c" * 16}
        update_path = next(path for path in accepted.iterdir()
                           if path.suffix == ".tar" and path.name != source_name)
        corrupted = update_path.read_bytes()
        seen.append(sha(corrupted))
        source = module.CandidateSource(policy, accepted, tag=tag, commit=commit, tree=tree, now=lambda: NOW)
        with pytest.raises(UpdateError, match="does not match its proven index"):
            source.read_manifest()
        return {}

    monkeypatch.setattr(runner.os, "chown", lambda *args: None)
    monkeypatch.setattr(runner, "UPDATE_ROOT", tmp_path)
    monkeypatch.setattr(runner, "ACCEPTANCE_BAD_PACKAGE", evidence)
    monkeypatch.setattr(runner, "baseline_and_marker", lambda *args: (b"owner:test", "marker", "checksum"))
    monkeypatch.setattr(runner, "install_acceptance_updater", install)
    monkeypatch.setattr(runner, "release_get", lambda *args: next(responses))
    monkeypatch.setattr(runner, "release_post", post)
    monkeypatch.setattr(runner, "marker_present", lambda *args: True)
    monkeypatch.setattr(runner, "restore_official_updater", lambda: None)
    monkeypatch.setattr(runner, "wait_page", lambda *args: True)
    monkeypatch.setattr(runner, "stop_unit", lambda *args: None)
    assert runner.update_task(request, ROOT, proven, "unused", corrupt=True)["status"] == "passed"
    assert flow.bundle_summary(proven, flow.CANDIDATE_NORMAL, version) == before
    update_path = next(path for path in accepted.iterdir()
                       if path.suffix == ".tar" and path.name != source_name)
    corrupted = update_path.read_bytes()
    assert sha(corrupted) != sha(update) and seen == [sha(corrupted)]
    recorded = json.loads(evidence.read_text())
    assert recorded["artifact"] == update_path.name
    assert recorded["expected_sha256"] == sha(update)
    assert recorded["observed_sha256"] == sha(corrupted)
    assert (recorded["run_id"], recorded["request_id"]) == (555, "9" * 64)


def test_bad_candidate_failure_without_package_read_does_not_pass(tmp_path, monkeypatch):
    runner = load_isolated_runner()
    version, tag, commit, tree = "0.1.9", "v0.1.9", "a" * 40, "b" * 40
    source_name = f"pivot-{version}-linux-amd64-source.tar"
    bundle = tmp_path / "bundle"
    make_bundle(bundle, version, commit, tree, flow.CANDIDATE_NORMAL)
    accepted = tmp_path / "accepted"
    request = {
        "version": version, "tag": tag, "commit": commit, "tree": tree,
        "kind": flow.CANDIDATE_NORMAL, "run_id": 555, "request_id": "9" * 64,
        "baseline_commit": "d" * 40, "ingress_port": 18771,
        "origin": "http://pivot-acceptance.test:18080",
    }

    def install(_code, source_bundle, req):
        return runner.copy_bundle(
            source_bundle, accepted, runner.bundle_names(req, source_bundle),
            group=os.getegid(), owner=os.geteuid())

    responses = iter([
        {"state": "available", "target": {"build_id": commit}},
        {"operation": {"phase": "failed"}, "current": {"build_id": request["baseline_commit"]}},
    ])
    monkeypatch.setattr(runner.os, "chown", lambda *args: None)
    monkeypatch.setattr(runner, "UPDATE_ROOT", tmp_path)
    monkeypatch.setattr(runner, "ACCEPTANCE_BAD_PACKAGE", tmp_path / "acceptance-bad-package.json")
    monkeypatch.setattr(runner, "baseline_and_marker", lambda *args: (b"owner:test", "marker", "checksum"))
    monkeypatch.setattr(runner, "install_acceptance_updater", install)
    monkeypatch.setattr(runner, "release_get", lambda *args: next(responses))
    monkeypatch.setattr(runner, "release_post", lambda *_args: (
        {"confirmation": "c" * 16} if _args[3] == "check" else {}))
    monkeypatch.setattr(runner, "marker_present", lambda *args: True)
    monkeypatch.setattr(runner, "restore_official_updater", lambda: None)
    monkeypatch.setattr(runner, "wait_page", lambda *args: True)
    monkeypatch.setattr(runner, "stop_unit", lambda *args: None)
    with pytest.raises(RuntimeError, match="failed before the updater read the package"):
        runner.update_task(request, ROOT, bundle, "unused", corrupt=True)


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


def release_flow_fixture(monkeypatch, repo, commit):
    """Stub GitHub and host edges while keeping real local git checks."""
    calls, commands = [], []

    def fake_run(argv, **kwargs):
        argv = [str(item) for item in argv]
        if argv and Path(argv[0]).name == "ssh":
            raise AssertionError("release flow must not run ssh")
        if argv[:1] == ["git"]:
            subcommand = argv[3:]
            if subcommand[:1] == ["fetch"]:
                return ""
            if subcommand == ["rev-parse", "origin/main"]:
                return commit + "\n"
            if subcommand[:1] == ["ls-remote"]:
                return ""
            if subcommand[:1] in (["tag"], ["push"]):
                commands.append(argv)
                return ""
        result = subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, timeout=kwargs.get("timeout", 60))
        if result.returncode:
            raise RuntimeError(result.stderr.decode("utf-8", "replace").strip())
        return result.stdout if kwargs.get("binary") else result.stdout.decode("utf-8", "replace")

    def github_profile(_gh, _env):
        calls.append("github_profile")
        return {"owner": {"id": 123}}

    def repository_controls(_repo, _commit, _gh, _env, _owner):
        calls.append("repository_controls")
        return {}, {}

    def remote_availability(_repo, _version, _commit, _gh, _env):
        calls.append("remote_availability")
        return "v" + _version

    def previous(_repo, _version, _commit, _gh, _env, _directory):
        calls.append("previous_release_proof")
        return dict(PREVIOUS)

    def probe(_host, _sudo, *, expected_instance=None, require_fresh=False):
        del require_fresh
        calls.append(("probe_host", expected_instance))
        return {"instance": INSTANCE, "host_facts": dict(FACTS), "ok": True, "uid": 0}

    monkeypatch.setattr(flow, "run", fake_run)
    monkeypatch.setattr(flow, "github_env", lambda _gh: {})
    monkeypatch.setattr(flow, "github_profile", github_profile)
    monkeypatch.setattr(flow, "check_repository_controls", repository_controls)
    monkeypatch.setattr(flow, "check_remote_availability", remote_availability)
    monkeypatch.setattr(flow, "verify_previous", previous)
    monkeypatch.setattr(flow, "probe_host", probe)
    for name in ("remote", "reset_host", "download_baseline"):
        monkeypatch.setattr(flow, name, lambda *_args, _name=name, **_kwargs: (
            (_ for _ in ()).throw(AssertionError("ordinary release flow must not call " + _name))))
    return calls, commands


def approved_origin_repo(tmp_path, declaration=None):
    repo, commit, tree = git_repo(tmp_path, declaration=declaration)
    subprocess.run(["git", "-C", str(repo), "remote", "add", "origin",
                    "git@github.com:Frankly666/pivot-agent-console.git"], check=True)
    return repo, commit, tree


def test_normal_preflight_and_tag_succeed_without_test_host(tmp_path, monkeypatch):
    repo, commit, tree = approved_origin_repo(tmp_path)
    state_path = tmp_path / "state" / "state.json"
    calls, commands = release_flow_fixture(monkeypatch, repo, commit)
    declaration_calls = []
    original_declaration = flow.candidate_declaration
    monkeypatch.setattr(flow, "candidate_declaration", lambda path, target: (
        declaration_calls.append((Path(path), target)) or original_declaration(path, target)))
    monkeypatch.setattr(flow, "ssh_argv", lambda *_args: (_ for _ in ()).throw(
        AssertionError("normal flow must not parse an SSH host")))
    args = SimpleNamespace(
        repo=repo, version="0.1.9", commit=commit, state=state_path, gh="gh",
        test_host=None, remote_sudo=False, execute=False, confirm_tag=None,
    )

    state = flow.preflight(args)
    record = state["preflight"]
    assert record["candidate_kind"] == flow.CANDIDATE_NORMAL
    assert record["checks"]["isolated_host"] == "not_required"
    assert record["host"] is None
    assert declaration_calls == [(repo.resolve(), commit)]
    assert set(calls) == {"github_profile", "repository_controls",
                          "remote_availability", "previous_release_proof"}

    args.execute, args.confirm_tag = True, "v0.1.9"
    flow.tag_command(args)
    assert set(calls) == {"github_profile", "repository_controls",
                          "remote_availability", "previous_release_proof"}
    assert commands == [
        ["git", "-C", str(repo), "tag", "-a", "v0.1.9", commit, "-m", flow.native.tag_message("v0.1.9", PREVIOUS)],
        ["git", "-C", str(repo), "push", "origin", "refs/tags/v0.1.9"],
    ]
    saved = flow.read_json(state_path)
    assert saved["preflight"]["candidate_kind"] == flow.CANDIDATE_NORMAL
    assert saved["preflight"]["checks"]["isolated_host"] == "not_required"
    assert "tagged_at" in saved["preflight"]


def test_normal_preflight_still_probes_when_test_host_is_explicit(tmp_path, monkeypatch):
    repo, commit, tree = approved_origin_repo(tmp_path)
    calls, commands = release_flow_fixture(monkeypatch, repo, commit)
    args = SimpleNamespace(
        repo=repo, version="0.1.9", commit=commit, state=tmp_path / "state.json", gh="gh",
        test_host="ssh isolated", remote_sudo=False, execute=False, confirm_tag=None,
    )
    state = flow.preflight(args)
    assert state["preflight"]["candidate_kind"] == flow.CANDIDATE_NORMAL
    assert state["preflight"]["checks"]["isolated_host"] == "passed"
    assert state["preflight"]["host"]["instance"] == INSTANCE
    assert ("probe_host", None) in calls
    assert commands == []


def test_normal_preflight_rejects_uncommitted_foundation_declaration(tmp_path, monkeypatch):
    repo, commit, tree = approved_origin_repo(tmp_path)
    declaration = repo / flow.FOUNDATION_ONLY_DECLARATION
    declaration.parent.mkdir(parents=True, exist_ok=True)
    declaration.write_text("foundation-only\n", encoding="ascii")
    calls, commands = release_flow_fixture(monkeypatch, repo, commit)
    args = SimpleNamespace(
        repo=repo, version="0.1.9", commit=commit, state=tmp_path / "state.json", gh="gh",
        test_host=None, remote_sudo=False, execute=False, confirm_tag=None,
    )
    with pytest.raises(RuntimeError, match="checkout must be clean"):
        flow.preflight(args)
    assert calls == [] and commands == []


@pytest.mark.parametrize("declaration", [
    flow.CANDIDATE_COLD, flow.CANDIDATE_UPDATE_BASELINE])
def test_high_risk_preflight_and_tag_reject_missing_test_host(tmp_path, monkeypatch, declaration):
    repo, commit, tree = approved_origin_repo(tmp_path, declaration=declaration)
    calls, commands = release_flow_fixture(monkeypatch, repo, commit)
    args = SimpleNamespace(
        repo=repo, version="0.1.9", commit=commit, state=tmp_path / "state" / "state.json",
        gh="gh", test_host=None, remote_sudo=False, execute=True, confirm_tag="v0.1.9",
    )
    with pytest.raises(RuntimeError, match="require an explicit --test-host"):
        flow.preflight(args)
    with pytest.raises(RuntimeError, match="require an explicit --test-host"):
        flow.tag_command(args)
    assert calls == [] and commands == []
    assert not args.state.exists()


@pytest.mark.parametrize("declaration", [
    flow.CANDIDATE_COLD, flow.CANDIDATE_UPDATE_BASELINE])
def test_high_risk_tag_with_test_host_records_passed(tmp_path, monkeypatch, declaration):
    repo, commit, tree = approved_origin_repo(tmp_path, declaration=declaration)
    calls, commands = release_flow_fixture(monkeypatch, repo, commit)
    args = SimpleNamespace(
        repo=repo, version="0.1.9", commit=commit, state=tmp_path / "state.json",
        gh="gh", test_host="ssh isolated", remote_sudo=False,
        execute=True, confirm_tag="v0.1.9",
    )
    flow.tag_command(args)
    saved = flow.read_json(args.state)
    assert saved["preflight"]["candidate_kind"] == declaration
    assert saved["preflight"]["checks"]["isolated_host"] == "passed"
    assert saved["preflight"]["host"]["instance"] == INSTANCE
    assert ("probe_host", None) in calls
    assert commands == [
        ["git", "-C", str(repo), "tag", "-a", "v0.1.9", commit, "-m", flow.native.tag_message("v0.1.9", PREVIOUS)],
        ["git", "-C", str(repo), "push", "origin", "refs/tags/v0.1.9"],
    ]


@pytest.mark.parametrize("resume", [False, True])
def test_normal_not_required_preflight_cannot_enter_old_accept(tmp_path, monkeypatch, resume):
    repo, commit, tree = approved_origin_repo(tmp_path)
    state_path = tmp_path / "state" / "state.json"
    release_flow_fixture(monkeypatch, repo, commit)
    flow.preflight(SimpleNamespace(
        repo=repo, version="0.1.9", commit=commit, state=state_path, gh="gh",
        test_host=None, remote_sudo=False, execute=False, confirm_tag=None,
    ))
    state = flow.read_json(state_path)
    assert state["preflight"]["checks"]["isolated_host"] == "not_required"
    with pytest.raises(RuntimeError, match="fresh successful preflight"):
        flow.validate_preflight(state, "0.1.9", commit)

    prohibited = lambda *_args, **_kwargs: (_ for _ in ()).throw(
        AssertionError("legacy accept must reject not_required before remote or GitHub"))
    monkeypatch.setattr(flow, "probe_host", prohibited)
    monkeypatch.setattr(flow, "ssh_argv", prohibited)
    monkeypatch.setattr(flow, "github_env", prohibited)
    before = state_path.read_bytes()
    args = SimpleNamespace(
        state=state_path, resume=resume, version="0.1.9", commit=commit,
        run_id=555, repo=repo, gh="gh", test_host="ssh isolated",
        reset_command="true", remote_sudo=False,
    )
    with pytest.raises(RuntimeError, match="fresh successful preflight"):
        flow.accept(args)
    after = flow.read_json(state_path)
    assert after["candidate"] is None
    if not resume:
        assert state_path.read_bytes() == before


def test_release_entry_uses_one_batch_and_no_host(monkeypatch, tmp_path):
    commit = "d" * 40
    tag = "v0.1.9"
    steps = []
    args = flow.build_parser().parse_args(["release", "0.1.9", "--repo", str(tmp_path), "--gh", sys.executable])
    monkeypatch.setattr(flow, "check_git_origin", lambda *_: None)
    monkeypatch.setattr(flow, "github_env", lambda *_: {})
    monkeypatch.setattr(flow, "run", lambda *_: commit)
    monkeypatch.setattr(flow, "require_checkout", lambda *_: "a" * 40)
    monkeypatch.setattr(flow, "candidate_declaration", lambda *_: "normal")

    def create(opts):
        assert opts.execute and opts.test_host is None and opts.confirm_tag == tag and opts.commit == commit
        steps.append("tag")

    def fetch(gh, env, version, sha, run_id, out):
        assert run_id == 315 and sha == commit and version == "0.1.9"
        steps.append("download")
        out.mkdir()

    def promote(repo, version, sha, run_id, source, gh, *, execute, confirm):
        assert source.is_dir() and repo == tmp_path.resolve() and run_id == 315
        assert execute and confirm == tag and sha == commit and version == "0.1.9"
        steps.append("publish")
        return "d" * 64, {}, True

    monkeypatch.setattr(flow, "tag_command", create)
    monkeypatch.setattr(flow, "wait_for_build", lambda *_: 315)
    monkeypatch.setattr(flow, "fetch_run_bundle", fetch)
    monkeypatch.setattr(flow.native, "promote", promote)
    args.function(args)
    assert steps == ["tag", "download", "publish"]


def test_wait_selects_only_successful_first_tag_run(monkeypatch):
    commit = "a" * 40
    run = dict(id=77, head_branch="v0.1.8", head_sha=commit, run_attempt=1,
               status="completed", conclusion="success", html_url="https://example.invalid")
    for invalid in ([run, run], [run | {"run_attempt": 2}], [run | {"conclusion": "failure"}]):
        monkeypatch.setattr(flow, "gh_api", lambda *a, **kw: {"workflow_runs": invalid})
        with pytest.raises(RuntimeError):
            flow.wait_for_build("gh", {}, "0.1.8", commit)
    monkeypatch.setattr(flow, "gh_api", lambda *a, **kw: {"workflow_runs": [run, run | {"head_branch": "main"}]})
    assert flow.wait_for_build("gh", {}, "0.1.8", commit) == 77

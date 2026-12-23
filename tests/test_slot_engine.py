"""End-to-end tests for the cross-platform atomic slot engine (CVM Linux + macOS)
and CVM owner_workbench full-workbench routing policy."""

from __future__ import annotations

import json
import os
import plistlib
from pathlib import Path

import pytest

from deploy.slot_engine import (
    SlotError,
    activate_slot,
    build_archive,
    install_slot,
    render_service_unit,
    rollback_slot,
    slot_status,
)
from pivot_cloud.routes import browser_route, workbench_route


def _seed_repo(root: Path, *, version_marker: str, extra_migration: tuple[str, str] | None = None) -> None:
    (root / "pivot_app").mkdir(parents=True, exist_ok=True)
    (root / "pivot_worker").mkdir(parents=True, exist_ok=True)
    (root / "frontend/dist").mkdir(parents=True, exist_ok=True)
    (root / "migrations/versions").mkdir(parents=True, exist_ok=True)
    (root / "pivot_app/main.py").write_text(f'VERSION = "{version_marker}"\n', encoding="utf-8")
    (root / "pivot_worker/__main__.py").write_text("pass\n", encoding="utf-8")
    (root / "frontend/dist/index.html").write_text(f"<html>{version_marker}</html>", encoding="utf-8")
    (root / "pyproject.toml").write_text('[project]\nname = "pivot2"\n', encoding="utf-8")
    (root / "migrations/versions/0001_initial_9_tables.py").write_text("# m1\n", encoding="utf-8")
    if extra_migration is not None:
        name, body = extra_migration
        (root / "migrations/versions" / name).write_text(body, encoding="utf-8")


def test_cross_platform_slot_lifecycle_upgrade_auto_rollback_and_manual_rollback(tmp_path: Path):
    repo_v1 = tmp_path / "repo_v1"
    repo_v2 = tmp_path / "repo_v2"
    out = tmp_path / "dist"
    base = tmp_path / "install_base"
    commit_v1 = "a" * 40
    commit_v2 = "b" * 40
    _seed_repo(repo_v1, version_marker="v1")
    _seed_repo(repo_v2, version_marker="v2")

    # 1) Build & install v1, then activate v1.
    arc1, _m1, meta1 = build_archive(repo_v1, out, version="2.0.1", commit_sha=commit_v1)
    slot1 = install_slot(base, arc1, meta1)
    assert (slot1 / "production-release.json").is_file()
    activate_slot(base, commit_v1, health_url="http://127.0.0.1:8441/api/health", health_probe=lambda _u: True)
    st1 = slot_status(base)
    assert st1["current"] == commit_v1
    assert st1["installed"] == [commit_v1]

    # 2) Build & install v2, test auto-rollback when post-activation health check fails.
    arc2, _m2, meta2 = build_archive(repo_v2, out, version="2.0.2", commit_sha=commit_v2)
    install_slot(base, arc2, meta2)
    with pytest.raises(SlotError, match="health_check_failed"):
        activate_slot(base, commit_v2, health_url="http://127.0.0.1:8441/api/health", health_probe=lambda _u: False)
    assert os.readlink(base / "current") == f"releases/{commit_v1}"

    # 3) Activate v2 cleanly when healthy, then verify atomic manual rollback back to v1.
    activate_slot(base, commit_v2, health_url="http://127.0.0.1:8441/api/health", health_probe=lambda _u: True)
    assert os.readlink(base / "current") == f"releases/{commit_v2}"

    rb = rollback_slot(base)
    assert rb["build_id"] == commit_v1
    assert os.readlink(base / "current") == f"releases/{commit_v1}"
    assert slot_status(base)["current"] == commit_v1


def test_slot_engine_rejects_unapproved_migration_and_tampered_checksum(tmp_path: Path):
    repo_v1 = tmp_path / "repo_v1"
    repo_bad = tmp_path / "repo_bad"
    out = tmp_path / "dist"
    base = tmp_path / "install_base"
    commit_v1 = "1" * 40
    commit_bad = "2" * 40
    _seed_repo(repo_v1, version_marker="v1")
    _seed_repo(repo_bad, version_marker="v2", extra_migration=("0099_rogue.py", "# unapproved"))

    arc1, _m1, meta1 = build_archive(repo_v1, out, version="2.0.1", commit_sha=commit_v1)
    install_slot(base, arc1, meta1)
    activate_slot(base, commit_v1)

    arc_bad, _mb, meta_bad = build_archive(repo_bad, out, version="2.0.2", commit_sha=commit_bad)
    with pytest.raises(SlotError, match="migration_incompatible"):
        install_slot(base, arc_bad, meta_bad)

    tampered = {**meta1, "build_id": "3" * 40, "commit_sha": "3" * 40, "artifact_sha256": "0" * 64}
    with pytest.raises(SlotError, match="archive_checksum"):
        install_slot(base, arc1, tampered)


def test_render_service_units_for_cvm_linux_and_macos(tmp_path: Path):
    name_linux, content_linux = render_service_unit(tmp_path, target_platform="linux", port=9001)
    assert name_linux == "pivot2.service"
    assert "[Service]" in content_linux
    assert f"WorkingDirectory={tmp_path.resolve() / 'current'}" in content_linux
    assert "--port 9001" in content_linux

    name_mac, content_mac = render_service_unit(tmp_path, target_platform="darwin", port=9002)
    assert name_mac == "com.pivot.workbench.plist"
    parsed = plistlib.loads(content_mac.encode("utf-8"))
    assert parsed["Label"] == "com.pivot.workbench"
    assert parsed["WorkingDirectory"] == str(tmp_path.resolve() / "current")
    assert "9002" in parsed["ProgramArguments"]


def test_cvm_owner_workbench_routes_extend_without_weakening_default_cloud_boundary():
    workbench_only = (
        ("GET", "/api/v1/user/host/plugins"),
        ("POST", "/api/v1/user/tasks/tsk_1/actions/retry"),
        ("POST", "/api/v1/user/tasks/tsk_1/followup"),
        ("POST", "/api/v1/user/gates/gt_1/resolve"),
        ("POST", "/api/v1/user/daily/11111111-1111-4111-8111-111111111111/proposals/p1/reconcile"),
    )
    for method, path in workbench_only:
        assert not browser_route(method, path), f"restricted cloud must keep {method} {path} blocked"
        assert workbench_route(method, path), f"owner_workbench mode must expose {method} {path}"
    # Admin & worker namespaces remain strictly blocked even in workbench mode.
    assert not workbench_route("POST", "/api/v1/admin/join-codes")
    assert not workbench_route("POST", "/api/v1/worker/claim")
    assert json.loads(json.dumps(slot_status(Path("."))))["supervisor"] in {"systemd", "launchd"}


def test_plan_remote_cvm_deploy_quotes_safely_and_rejects_bad_targets(tmp_path: Path):
    from deploy.slot_engine import plan_remote_deploy

    cmds = plan_remote_deploy(
        "ubuntu@cvm.example.com",
        "/srv/pivot2",
        tmp_path / "pivot-2.0.tar",
        tmp_path / "pivot-2.0.manifest.json",
        build_id="c" * 40,
        health_url="http://127.0.0.1:8441/api/health",
    )
    assert len(cmds) == 3
    assert cmds[0][:2] == ["ssh", "ubuntu@cvm.example.com"]
    assert cmds[1][0] == "scp"
    assert "deploy.slot_engine install" in cmds[2][2]
    assert "deploy.slot_engine activate" in cmds[2][2]
    assert "--health-url" in cmds[2][2]

    with pytest.raises(SlotError, match="invalid_ssh_target"):
        plan_remote_deploy("-oProxyCommand=evil", "/srv/pivot2", tmp_path / "a.tar", tmp_path / "m.json", build_id="c" * 40)

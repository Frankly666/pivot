"""SA-20: POST /api/v1/user/executor-local-setup — Magpie CLI stub + local worker."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from pivot_app import AppSettings, create_app
from pivot_app import onboarding

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def cli(database: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    settings = replace(AppSettings.from_env(root_dir=ROOT, database_url=database), use_fake_router=True)
    state = tmp_path / "worker"
    state.mkdir()
    monkeypatch.setattr(onboarding, "LOCAL_WORKER_STATE", state)

    def fake_run(cmd, check=False, capture_output=True, text=True, timeout=120):  # noqa: ANN001
        cp = MagicMock()
        cp.returncode = 0
        cp.stdout = f"bound {' '.join(str(c) for c in cmd[1:])}"
        cp.stderr = ""
        return cp

    monkeypatch.setattr(onboarding.subprocess, "run", fake_run)
    monkeypatch.setattr(onboarding.shutil, "which", lambda _: "/usr/bin/magpie")
    with TestClient(create_app(settings)) as c:
        yield c, state


def test_local_setup_binds_magpie_and_enrolls_without_join_code(cli):
    client, state = cli
    r = client.post(
        "/api/v1/user/executor-local-setup",
        json={"classes": ["claude-code"], "also_enroll_worker": True},
        headers={"X-Command-Id": "cmd_setup_1"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True
    assert body["classes"] == ["claude-code"]
    assert body["models"]["claude-code"] == "workbuddy/hy4std"
    assert body.get("command") in (None, "")
    assert "join_code" not in body
    assert body["steps"][0]["cmd"] == "magpie claude workbuddy/hy4std"
    assert body["steps"][0]["ok"] is True
    assert 'executors = ["claude-code"]' in (state / "pivot2.toml").read_text(encoding="utf-8")
    assert (state / "enrollment.json").is_file()


def test_local_setup_merges_classes(cli):
    client, state = cli
    assert client.post(
        "/api/v1/user/executor-local-setup",
        json={"classes": ["claude-code"]},
        headers={"X-Command-Id": "cmd_a"},
    ).json()["ok"] is True
    assert client.post(
        "/api/v1/user/executor-local-setup",
        json={"classes": ["codex"]},
        headers={"X-Command-Id": "cmd_b"},
    ).json()["ok"] is True
    assert 'executors = ["claude-code", "codex"]' in (state / "pivot2.toml").read_text(encoding="utf-8")


def test_local_setup_unknown_class_422(cli):
    client, _ = cli
    r = client.post(
        "/api/v1/user/executor-local-setup",
        json={"classes": ["other"]},
        headers={"X-Command-Id": "cmd_x"},
    )
    assert r.status_code == 422
    assert "unknown executor class" in r.json()["detail"] or "工具类" in r.json()["detail"]
    assert r.json()["detail"] != "Not Found"


def test_local_setup_requires_command_id(cli):
    client, _ = cli
    r = client.post("/api/v1/user/executor-local-setup", json={"classes": ["pi"]})
    assert r.status_code == 422
    assert "X-Command-Id" in r.json()["detail"]


def test_local_setup_magpie_failure_returns_fallback_command(cli, monkeypatch: pytest.MonkeyPatch):
    client, _ = cli

    def boom(*_a, **_k):  # noqa: ANN001
        cp = MagicMock()
        cp.returncode = 1
        cp.stdout = ""
        cp.stderr = "gateway down"
        return cp

    monkeypatch.setattr(onboarding.subprocess, "run", boom)
    r = client.post(
        "/api/v1/user/executor-local-setup",
        json={"classes": ["pi"], "also_enroll_worker": False},
        headers={"X-Command-Id": "cmd_fail"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is False
    assert "Magpie 绑定失败" in (body["error"] or "")
    assert body["command"] and "magpie pi" in body["command"]
    assert "jc_" not in body["command"]  # no fake join code in fallback


def test_local_setup_cursor_binds_magpie_agent_and_enrolls(cli, monkeypatch: pytest.MonkeyPatch):
    client, state = cli
    calls: list[list[str]] = []
    def spy(cmd, check=False, capture_output=True, text=True, timeout=120):  # noqa: ANN001
        calls.append([str(c) for c in cmd])
        cp = MagicMock()
        cp.returncode = 0
        cp.stdout = "ok"
        cp.stderr = ""
        return cp
    monkeypatch.setattr(onboarding.subprocess, "run", spy)
    r = client.post(
        "/api/v1/user/executor-local-setup",
        json={"classes": ["cursor"], "also_enroll_worker": True},
        headers={"X-Command-Id": "cmd_cursor"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True and body["classes"] == ["cursor"]
    assert calls[0][1:] == ["cursor", "workbuddy/hy4std"]
    assert 'executors = ["cursor"]' in (state / "pivot2.toml").read_text(encoding="utf-8")
    assert client.put("/api/v1/user/executor-profiles/cursor", json=onboarding.default_profile(), headers={"X-Command-Id": "cmd_profile_cursor"}).status_code == 200


def test_catalog_excludes_competitor_product_names():
    """The public executor catalog is KNOWN_CLASSES only; no competitor product ids."""
    from pathlib import Path as _Path
    text = (_Path(ROOT) / "frontend" / "src" / "features" / "settings" / "executorCatalog.ts").read_text(encoding="utf-8")
    for banned in ("t3", "aionui", "orca", "workbuddy"):
        assert f"id: '{banned}'" not in text
    assert set(onboarding.KNOWN_CLASSES) <= {"claude-code", "codex", "pi", "cursor"}
    assert onboarding.MAGPIE_AGENTS["cursor"] == "cursor"
    assert onboarding.CLASS_LABELS["cursor"] == "Cursor CLI"
    assert onboarding.CLASS_VERSION_CHECKS["cursor"] == "cursor-agent --version"
    assert onboarding.validate_classes(list(onboarding.KNOWN_CLASSES)) == list(onboarding.KNOWN_CLASSES)
    with pytest.raises(ValueError):
        onboarding.validate_classes(["t3"])
    with pytest.raises(ValueError):
        onboarding.validate_classes(["aionui"])
    assert "magpie cursor workbuddy/hy4std" in onboarding.render_local_command("http://127.0.0.1:8441", "jc_x", ["cursor"])
    assert "cursor-agent --version" in onboarding.render_remote_prompt("http://127.0.0.1:8441", "jc_x", ["cursor"])


def test_join_code_remote_path_still_works(cli):
    client, _ = cli
    r = client.post("/api/v1/user/join-codes", json={"classes": ["codex"]})
    assert r.status_code == 200
    body = r.json()
    assert "magpie codex workbuddy/hy4std" in body["command"]
    assert body["prompt"]
    assert "Not Found" not in body["prompt"]


def test_friendly_model_label_hides_vendor():
    assert onboarding.friendly_model_label("workbuddy/hy4std") == "混元4 标准"
    assert onboarding.friendly_model_label("workbuddy/hy4flash") == "混元4 快速"
    assert "workbuddy" not in onboarding.friendly_model_label("workbuddy/other")
    assert onboarding.friendly_model_label("acme/secret-model") == "自定义模型"


def test_openapi_includes_executor_local_setup(cli):
    client, _ = cli
    paths: dict[str, Any] = client.app.openapi()["paths"]
    assert "/api/v1/user/executor-local-setup" in paths
    assert "post" in paths["/api/v1/user/executor-local-setup"]
    assert "/api/v1/user/executor-profiles/{executor_class}/apply-local" not in paths
    assert len(paths) <= 54

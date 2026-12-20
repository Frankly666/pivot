"""W-1 slice: class presets, user join-codes, bootstrap/package, Magpie wiring."""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import tarfile
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from pivot_app import AppSettings, create_app
from pivot_app import onboarding

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def cli(database: str):
    settings = replace(AppSettings.from_env(root_dir=ROOT, database_url=database), use_fake_router=True)
    with TestClient(create_app(settings)) as c:
        yield c


def _assert_no_forbidden(text: str) -> None:
    for bad in ("devcloud", "franklynxu", "qqvip", "T3", "Orca", "Stop"):
        assert bad not in text, f"forbidden product copy: {bad}"


def test_case01_defaults_seeded_for_known_classes(cli: TestClient):
    r = cli.get("/api/v1/user/executor-profiles")
    assert r.status_code == 200
    body = r.json()
    assert body["known_classes"] == list(onboarding.KNOWN_CLASSES)
    assert "cursor" in body["known_classes"]  # SA-24 first wave
    assert set(body["profiles"]) == set(body["known_classes"])
    for cls, p in body["profiles"].items():
        assert p["model"] == "workbuddy/hy4std"
        assert p["fallback_model"] == "workbuddy/hy4flash"
        assert p["allowed_access"] == ["readonly"]
        assert p["max_concurrent"] == 1 and p["timeout_s"] == 900
        assert p["effort"] == "low" and p["heartbeat_interval_s"] == 5
        assert p["enabled"] is True, cls


def test_case02_put_toggles_enabled_and_model(cli: TestClient):
    p = cli.get("/api/v1/user/executor-profiles").json()["profiles"]["codex"]
    p = {k: v for k, v in p.items() if k != "updated_at"}
    r = cli.put("/api/v1/user/executor-profiles/codex", json={**p, "enabled": False, "model": "workbuddy/hy4flash"}, headers={"X-Command-Id": "cmd_w1_2"})
    assert r.status_code == 200
    assert r.json()["enabled"] is False and r.json()["model"] == "workbuddy/hy4flash"
    assert "updated_at" in r.json()
    again = cli.get("/api/v1/user/executor-profiles").json()["profiles"]["codex"]
    assert again["enabled"] is False and again["model"] == "workbuddy/hy4flash"
    assert cli.put("/api/v1/user/executor-profiles/codex", json=p, headers={"X-Command-Id": ""}).status_code == 422
    assert cli.put("/api/v1/user/executor-profiles/codex", json={**p, "max_concurrent": 0}, headers={"X-Command-Id": "c"}).status_code == 422
    assert cli.put("/api/v1/user/executor-profiles/codex", json={**p, "updated_at": "x"}, headers={"X-Command-Id": "c"}).status_code == 422


def test_case03_join_code_command_and_prompt_wire_magpie(cli: TestClient):
    r = cli.post("/api/v1/user/join-codes", json={"classes": ["claude-code", "pi"], "note": "remote laptop"})
    assert r.status_code == 200
    body = r.json()
    assert body["uses"] == 1 and body["ttl_s"] == 1800 and body["classes"] == ["claude-code", "pi"]
    assert body["join_code"].startswith("jc_") and body["code_id"].startswith("jcd_")
    assert body["package_sha256"] == onboarding.package_sha256()
    assert "magpie claude workbuddy/hy4std" in body["command"]
    assert "magpie pi workbuddy/hy4std" in body["command"]
    assert "magpie codex" not in body["command"]
    assert "--executors claude-code,pi" in body["command"]
    assert "/api/v1/user/worker-bootstrap.sh" in body["command"]
    assert body["command"].count("--join-code") == 1
    assert "magpie ls" in body["prompt"] and "magpie webdav follow on" in body["prompt"]
    assert "magpie finalize" not in body["prompt"]  # not a real magpie subcommand
    assert "pi --version" in body["prompt"] and "codex --version" not in body["prompt"]
    assert body["join_code"] in body["prompt"] and "/api/v1/user/worker-bootstrap.sh" in body["prompt"]
    assert body["join_code"] in body["command"]
    _assert_no_forbidden((body["command"] + body["prompt"]).replace(body["join_code"], "<code>"))
    # Default body issues all three known classes.
    assert cli.post("/api/v1/user/join-codes", json={}).json()["classes"] == list(onboarding.KNOWN_CLASSES)


def test_case04_list_hides_raw_code_and_delete_revokes(cli: TestClient):
    created = cli.post("/api/v1/user/join-codes", json={"classes": ["codex"]}).json()
    rows = cli.get("/api/v1/user/join-codes").json()
    row = next(x for x in rows if x["code_id"] == created["code_id"])
    assert row["classes"] == ["codex"] and row["remaining"] == 1 and row["note"] == ""
    assert row["created_at"] and row["expires_at"]
    assert created["join_code"] not in str(rows) and "join_code" not in row
    assert cli.delete(f"/api/v1/user/join-codes/{created['code_id']}").json() == {"code_id": created["code_id"], "revoked": True}
    assert cli.delete(f"/api/v1/user/join-codes/{created['code_id']}").status_code == 404
    assert next(x for x in cli.get("/api/v1/user/join-codes").json() if x["code_id"] == created["code_id"])["remaining"] == 0
    assert cli.post("/api/v1/worker/enroll", json={"join_code": created["join_code"], "name": "revoked"}).status_code == 401


def test_case05_bootstrap_and_package_sha_match(cli: TestClient):
    script = cli.get("/api/v1/user/worker-bootstrap.sh")
    assert script.status_code == 200 and script.headers["content-type"].startswith("text/plain")
    assert f'PKG_SHA256="{onboarding.package_sha256()}"' in script.text
    assert "/api/v1/user/worker-package" in script.text and "python3 -m pivot_worker setup" in script.text
    assert "setsid nohup" in script.text and "systemctl --user" in script.text
    assert "~/.config/pivot2/worker" not in script.text  # uses $HOME, not a literal tilde
    pkg = cli.get("/api/v1/user/worker-package")
    assert pkg.status_code == 200 and pkg.headers["content-type"].startswith("application/gzip")
    assert pkg.headers["X-Pivot-Sha256"] == hashlib.sha256(pkg.content).hexdigest() == onboarding.package_sha256()
    assert "curl" in script.text and "tar -xzf" in script.text
    with tarfile.open(fileobj=io.BytesIO(gzip.decompress(pkg.content))) as tf:
        names = tf.getnames()
    assert "pivot_worker/cli.py" in names and "pivot_worker/__main__.py" in names
    assert "pivot_worker/config.py" in names and "pivot_worker/protocol.py" in names
    assert cli.get("/api/v1/user/worker-package").content == pkg.content  # deterministic


def test_case06_enroll_still_works_with_user_code_admin_path_unchanged(cli: TestClient):
    settings = cli.app.state.settings
    code = cli.post("/api/v1/user/join-codes", json={}).json()["join_code"]
    r = cli.post("/api/v1/worker/enroll", json={"join_code": code, "name": "slice-worker", "labels": {"os": "linux"}, "capacity": 2})
    assert r.status_code == 200
    assert r.json()["worker_id"].startswith("wrk_") and r.json()["secret"]
    assert cli.post("/api/v1/worker/enroll", json={"join_code": code, "name": "again"}).status_code == 401
    admin = cli.post("/api/v1/admin/join-codes", json={"ttl_s": 300, "uses": 1}, headers={"X-Admin-Token": settings.admin_token})
    assert admin.status_code == 200
    assert cli.post("/api/v1/worker/enroll", json={"join_code": admin.json()["join_code"], "name": "admin-path"}).status_code == 200


def test_case07_unknown_class_rejected_and_cap_enforced(cli: TestClient):
    p = cli.get("/api/v1/user/executor-profiles").json()["profiles"]["pi"]
    p.pop("updated_at", None)
    assert cli.put("/api/v1/user/executor-profiles/other", json=p, headers={"X-Command-Id": "c"}).status_code == 404
    assert cli.post("/api/v1/user/join-codes", json={"classes": ["claude-code", "bogus"]}).status_code == 422
    assert cli.post("/api/v1/user/join-codes", json={"classes": []}).status_code == 422
    assert cli.post("/api/v1/user/join-codes", json={"ttl_s": 99}).status_code == 422
    for i in range(5):
        assert cli.post("/api/v1/user/join-codes", json={"note": f"n{i}"}).status_code == 200
    cap = cli.post("/api/v1/user/join-codes", json={})
    assert cap.status_code == 409
    first = cli.get("/api/v1/user/join-codes").json()[0]["code_id"]
    assert cli.delete(f"/api/v1/user/join-codes/{first}").status_code == 200
    assert cli.post("/api/v1/user/join-codes", json={}).status_code == 200


def test_case08_renderers_pure_and_setup_writes_toml(tmp_path: Path):
    cmd = onboarding.render_local_command("http://127.0.0.1:8441/", "jc_test", ["claude-code", "codex", "pi"])
    assert cmd.count("magpie ") == 3 and cmd.count(" && ") == 3
    assert "--server http://127.0.0.1:8441 --join-code jc_test" in cmd
    prompt = onboarding.render_remote_prompt("http://127.0.0.1:8441", "jc_test", ["pi"])
    _assert_no_forbidden(cmd + prompt)
    assert "pi --version" in prompt and "magpie ls" in prompt
    with pytest.raises(ValueError):
        onboarding.validate_server("http://bad host/")
    with pytest.raises(ValueError):
        onboarding.validate_classes(["claude-code", "codex", "pi", "cursor", "unknown"])
    from pivot_worker.cli import main

    state = tmp_path / "worker"
    assert main(["setup", "--server", "http://127.0.0.1:8441", "--executors", "claude-code,codex,pi", "--state-dir", str(state)]) == 0
    toml = (state / "pivot2.toml").read_text(encoding="utf-8")
    assert 'executors = ["claude-code", "codex", "pi"]' in toml and "readonly_only = true" in toml
    assert (state / "pivot2.toml").stat().st_mode & 0o777 == 0o600
    assert main(["setup", "--server", "http://127.0.0.1:8441", "--executors", "pi", "--state-dir", str(state)]) == 0
    assert 'executors = ["pi"]' in (state / "pivot2.toml").read_text(encoding="utf-8")


def test_case09_openapi_contract_covers_new_routes(cli: TestClient):
    spec: dict[str, Any] = cli.app.openapi()
    paths = spec["paths"]
    for path in ("/api/v1/user/executor-profiles", "/api/v1/user/executor-profiles/{executor_class}",
                 "/api/v1/user/executor-local-setup",
                 "/api/v1/user/join-codes", "/api/v1/user/join-codes/{code_id}",
                 "/api/v1/user/worker-bootstrap.sh", "/api/v1/user/worker-package"):
        assert path in paths
        for method, op in paths[path].items():
            if method in {"get", "put", "post", "delete"}:
                assert "content" in op["responses"]["200"]
    published = set(json.loads((ROOT / "docs/contracts/openapi.json").read_text(encoding="utf-8"))["paths"])
    assert published <= set(paths)
    assert set(paths) - published == {
        "/api/health", "/api/v1/admin/channels", "/api/v1/admin/join-codes",
        "/api/v1/admin/plugins/reload", "/api/v1/admin/workers/{worker_id}/revoke",
        "/api/v1/worker/artifacts/{sha256}", "/api/v1/worker/attachments/{handle}",
        "/api/v1/worker/claim", "/api/v1/worker/enroll", "/api/v1/worker/events",
        "/api/v1/worker/plugins/{name}/{sha256}.tar", "/api/v1/worker/terminals/sync",
    }

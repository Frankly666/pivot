"""Integrated installation safety without modifying an existing Magpie."""
from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location("pivot2_integrated_install", Path(__file__).resolve().parents[1] / "deploy/install.py")
assert SPEC and SPEC.loader
sys.modules[SPEC.name] = installer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(installer)


def test_pinned_release_has_integrity_metadata():
    assert installer.LOCK["version"] == "0.1.5565"
    asset = installer.LOCK["assets"]["linux-x86_64"]
    assert asset["url"].startswith("https://usemagpie.ai/files/v0.1.5565/")
    assert len(asset["sha256"]) == 64 and int(asset["sha256"], 16) >= 0


def test_secret_creation_is_idempotent_and_private(tmp_path: Path):
    path = tmp_path / "web.key"
    first = installer.write_secret(path)
    assert first and path.stat().st_mode & 0o777 == 0o600
    assert installer.write_secret(path) == first


def test_refuses_ambiguous_ports(tmp_path: Path):
    if installer.http_status(3525, "/") == 0:
        pytest.skip("requires the isolated official Magpie fixture")
    with pytest.raises(installer.InstallBlocked):
        installer.discover(tmp_path / "absent", 3525, 3530)


def test_real_existing_magpie_discovery_is_readonly():
    if installer.http_status(3425, "/") != 401:
        pytest.skip("requires the explicitly provisioned existing Magpie")
    result = installer.discover(Path("/root/.local/bin/magpie"), 3425, 3430)
    assert result and not result.owned and result.pid == 9233


def test_pid_identity_uses_real_current_process(tmp_path: Path):
    pid = os.getpid()
    home = str(Path.home())
    (tmp_path / "api.pid").write_text(json.dumps({"pid": pid, "owned": True, "identity": ["python"]}))
    assert installer.read_pid(tmp_path, "api") == pid
    (tmp_path / "api.pid").write_text(json.dumps({"pid": pid, "owned": True, "identity": [home + "/not-in-command"]}))
    assert installer.read_pid(tmp_path, "api") is None


def test_nginx_native_pid_is_separate_from_control_metadata(tmp_path: Path):
    target = tmp_path / "nginx.conf"
    installer.render(installer.ROOT / "deploy/integrated.local.conf", target, {"ROOT": tmp_path, "RUNTIME": tmp_path, "HTTP_PORT": 3655, "API_PORT": 8452, "WEB_PORT": 3530})
    assert f"pid {tmp_path}/nginx-native.pid;" in target.read_text()
    assert f"pid {tmp_path}/nginx.pid;" not in target.read_text()


def test_owned_record_cannot_kill_unrelated_pid(tmp_path: Path):
    (tmp_path / "api.pid").write_text(json.dumps({"pid": 99999999, "owned": False, "identity": []}))
    assert installer.read_pid(tmp_path, "api") is None
    installer.stop(tmp_path, "api")


def test_env_file_is_read_without_serializing_secrets_to_arguments(tmp_path: Path):
    home = tmp_path / "home"
    env_file = tmp_path / "service.env"
    env_file.write_text("MAGPIE_ADDR=127.0.0.1:3425\nMAGPIE_WEB_KEY=synthetic-only\n")
    result = installer.service_env(home, {"_env_file": str(env_file)})
    assert result["MAGPIE_ADDR"] == "127.0.0.1:3425"
    assert result["HOME"] == str(home)
    assert "_env_file" not in result


def test_renders_distinct_pivot2_and_magpie_routes(tmp_path: Path):
    target = tmp_path / "nginx.conf"
    installer.render(installer.ROOT / "deploy/integrated.local.conf", target, {"ROOT": tmp_path, "RUNTIME": tmp_path, "HTTP_PORT": 3655, "API_PORT": 8452, "WEB_PORT": 3530})
    text = target.read_text()
    assert "location ^~ /pivot2/api/" in text and "proxy_pass http://127.0.0.1:8452/api/;" in text
    assert "location ^~ /magpie/" in text and "proxy_pass http://127.0.0.1:3530/;" in text
    assert "frame-src 'self'" in text and "frame-ancestors 'self'" in text
    assert "3425" not in text and "/pivot/" not in text

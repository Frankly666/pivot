"""Regression checks for the local-only launcher and private development origin."""

import os
import secrets
import socket
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from pivot_app import AppSettings
from scripts import dev, dev_stack
from scripts.dev_server import Login, _load_or_create_dev_secrets, owner_app


def test_local_magpie_env_reuses_and_registers_private_key(monkeypatch, tmp_path):
    calls, registered = [], set()
    monkeypatch.setattr(dev.shutil, "which", lambda name: "/usr/local/bin/magpie" if name == "magpie" else None)
    monkeypatch.setattr(dev, "_magpie_status", lambda *_a, **_kw: {"running": True, "version": "0.1.6897"})
    monkeypatch.setattr(dev, "_magpie_probe", lambda _p=3425, tok="": (200, ["workbuddy/hy4std"]) if (not tok or tok in registered) else (401, []))
    monkeypatch.setattr(dev, "_register_magpie_key", lambda _b, tok: (calls.append(tok), registered.add(tok), True)[2])
    first = dev.local_magpie_env(tmp_path)
    assert (first["PIVOT_MAGPIE_URL"], first["PIVOT_ROUTER_MODEL"]) == ("http://127.0.0.1:3425", "workbuddy/hy4std")
    key_file = tmp_path / "magpie-gateway.key"
    assert (key_file.stat().st_mode & 0o777) == 0o600 and len(calls) == 1
    assert dev.local_magpie_env(tmp_path)["PIVOT_MAGPIE_TOKEN"] == first["PIVOT_MAGPIE_TOKEN"] and len(calls) == 1
    sym = tmp_path / "sym.key"
    sym.symlink_to(key_file)
    assert dev._read_private_key(sym) == ""
    monkeypatch.setattr(dev, "_magpie_probe", lambda *_a, **_kw: (0, []))
    assert dev.local_magpie_env(tmp_path) == {}


def test_isolation(monkeypatch):
    for key in ("BASE_URL", "PIVOT_DATABASE_URL", "PGHOST", "PIVOT_MAGPIE_TOKEN", "PIVOT_MAGPIE_WEB",
                "PIVOT_ADMIN_TOKEN", "HTTP_PROXY", "VITE_PIVOT_API_BASE", "ANTHROPIC_API_KEY"):
        monkeypatch.setenv(key, "untrusted")
    env = dev.isolated_env()
    assert "untrusted" not in env.values()
    assert env["PIVOT_API_BASE"] == dev.API
    assert env["PIVOT_LOCAL_DEV"] == "1"
    for key in ("PIVOT_ARTIFACTS_DIR", "PIVOT_ATTACHMENTS_DIR"):
        assert Path(env[key]).parent == dev.RUN


def test_foreign_listener_and_forged_process_record_are_never_stopped(monkeypatch, tmp_path):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        assert not dev.available(sock.getsockname()[1])
    monkeypatch.setattr(dev_stack, "RUN", tmp_path)
    monkeypatch.setattr(dev_stack, "STATE", tmp_path / "state")
    process = subprocess.Popen([sys.executable, "-c", "import time;time.sleep(20)"], start_new_session=True)
    try:
        record = dev_stack.identity(process.pid)
        assert not dev_stack.owned({**record, "born": 0})
        dev_stack.stop({"api": record})
        assert process.poll() is None
    finally:
        process.terminate()
        process.wait(timeout=5)


def test_symlink_is_rejected_before_dependency_install(monkeypatch, tmp_path):
    target = tmp_path / "target"
    target.mkdir()
    link = tmp_path / "node_modules"
    link.symlink_to(target)
    monkeypatch.setattr(dev, "ROOT", tmp_path)
    monkeypatch.setattr(dev, "MODULES", link)
    monkeypatch.setattr(sys, "argv", ["pivot", "dev"])
    previous = os.umask(0o077)
    try:
        with pytest.raises(SystemExit, match="symlink"):
            dev.main()
    finally:
        os.umask(previous)
    assert not list(target.iterdir())


def test_ticket_expiry_and_single_use():
    login = Login()
    login.ticket = secrets.token_urlsafe(32)
    assert not login.redeem(login.ticket.encode())
    login.until = float("inf")
    assert not login.redeem(b"invalid")
    assert login.redeem(login.ticket.encode())
    assert not login.redeem(login.ticket.encode())


def test_dev_secrets_persist_privately_and_reject_symlinks(tmp_path):
    path = tmp_path / "dev-session.json"
    first = _load_or_create_dev_secrets(path)
    assert all(len(val) >= 32 for val in first)
    assert (path.stat().st_mode & 0o777) == 0o600
    assert _load_or_create_dev_secrets(path) == first
    link = tmp_path / "link.json"
    link.symlink_to(path)
    with pytest.raises(RuntimeError, match="symlink"):
        _load_or_create_dev_secrets(link)


def test_owner_api_checks_cookie_host_origin_and_worker_auth(database):
    cfg = replace(AppSettings.from_env(database_url=database), terminal_cookie=secrets.token_urlsafe(32),
                  port=4174, model_gateway_url="http://127.0.0.1:1")
    login = Login()
    login.ticket = secrets.token_urlsafe(32)
    login.until = float("inf")
    path = "/api/v1/user/navigation"
    # TestClient talks after Vite has removed the /pivot2 prefix.
    with TestClient(owner_app(cfg, login), base_url=dev.ORIGIN) as client:
        assert client.get("/api/health").status_code == 200
        assert client.get(path).status_code == 403
        assert client.get("/api/v1/user/tasks").status_code == 403
        assert client.post("/api/v1/worker/claim", json={"free_slots": 1, "labels": {}}).status_code in {401, 403}
        ticket = login.ticket
        def sign_in(**headers):
            return client.post("/api/dev/login", content=ticket, headers=headers)
        assert sign_in().status_code == 403
        assert sign_in(origin="http://localhost:4174").status_code == 403
        response = sign_in(origin=dev.ORIGIN)
        assert response.status_code == 204
        assert client.cookies["pivot_owner"] == cfg.terminal_cookie
        assert "HttpOnly" in response.headers["set-cookie"]
        assert sign_in(origin=dev.ORIGIN).status_code == 403
        client.headers["cookie"] = "pivot_owner=" + cfg.terminal_cookie
        assert client.get(path).status_code == 200
        for headers in [{"host": "127.0.0.1:8441"}, {"x-forwarded-for": "127.0.0.1"},
                        {"origin": "https://example.test"}, {"sec-fetch-site": "cross-site"}]:
            assert client.get(path, headers=headers).status_code == 403
        body = {"revision": 0, "order": ["work"]}
        assert client.put(path, json=body).status_code == 403
        assert client.put(path, json=body, headers={"origin": dev.ORIGIN}).status_code == 200

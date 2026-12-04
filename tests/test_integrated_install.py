"""Integrated installation safety without modifying an existing Magpie."""
from __future__ import annotations

import argparse
import builtins
import importlib.util
import json
import os
import sys
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from symtable import symtable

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


class GatewayHandler(BaseHTTPRequestHandler):
    """Isolated stand-in for an existing Magpie gateway; only /v1/models matters."""
    token = ""

    def do_GET(self):
        authorized = not self.token or self.headers.get("Authorization") == f"Bearer {self.token}"
        self.send_response(200 if self.path == "/v1/models" and authorized else 401)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *_args):
        pass


def _instance(port: int, owned: bool = False) -> "installer.Instance":
    return installer.Instance("/nonexistent/magpie", "0.1.5565", 0, port, port + 1, owned)


@contextmanager
def gateway(token: str = ""):
    """Serve an isolated gateway that requires `token` (anonymous when empty)."""
    GatewayHandler.token = token
    server = ThreadingHTTPServer(("127.0.0.1", 0), GatewayHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_port
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
        GatewayHandler.token = ""


def _args(runtime: Path, **overrides) -> argparse.Namespace:
    values = {"model_token_file": None, "api_port": 8442}
    values.update(overrides)
    return argparse.Namespace(**values)


def _env(runtime: Path) -> dict[str, str]:
    return dict(line.split("=", 1) for line in (runtime / "pivot2.env").read_text().splitlines() if "=" in line)


def test_credential_file_must_be_private_regular_file(tmp_path: Path):
    good = tmp_path / "good.key"
    good.write_text("synthetic-token")
    good.chmod(0o600)
    assert installer.private_file(good)
    loose = tmp_path / "loose.key"
    loose.write_text("synthetic-token")
    loose.chmod(0o644)
    link = tmp_path / "link.key"
    link.symlink_to(good)
    fifo = tmp_path / "fifo.key"
    os.mkfifo(fifo)
    for bad in (loose, link, fifo, tmp_path, tmp_path / "missing.key"):
        assert not installer.private_file(bad)
    with pytest.raises(installer.InstallBlocked):
        installer.write_secret(loose)
    with pytest.raises(installer.InstallBlocked):
        installer.write_secret(link)


def test_model_token_file_is_preferred_and_must_be_private(tmp_path: Path):
    token_file = tmp_path / "pivot2-gateway-token"
    token_file.write_text("synthetic-explicit-token\n")
    token_file.chmod(0o600)
    instance = _instance(9)
    assert installer.gateway_token(_args(tmp_path, model_token_file=token_file), tmp_path, instance) == "synthetic-explicit-token"
    token_file.chmod(0o644)
    with pytest.raises(installer.InstallBlocked):
        installer.gateway_token(_args(tmp_path, model_token_file=token_file), tmp_path, instance)
    link = tmp_path / "token-link"
    link.symlink_to(token_file)
    with pytest.raises(installer.InstallBlocked):
        installer.gateway_token(_args(tmp_path, model_token_file=link), tmp_path, instance)


def test_owned_install_uses_its_own_gateway_key(tmp_path: Path):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    assert installer.write_secret(runtime / "magpie-gateway.key")
    values = installer.service_values(_args(runtime), tmp_path / "home", runtime, _instance(3525, owned=True))
    assert values["PIVOT_MAGPIE_TOKEN"] == (runtime / "magpie-gateway.key").read_text().strip()
    assert values["PIVOT_MODEL_CONSOLE_KEY_FILE"] == str(runtime / "magpie-web.key")
    assert values["PIVOT_MODEL_CONSOLE_BACKEND"] == "http://127.0.0.1:3526"


def test_reused_magpie_uses_anonymous_catalog_without_touching_it(tmp_path: Path):
    with gateway() as port:
        assert installer.gateway_token(_args(tmp_path), tmp_path, _instance(port)) == ""
        assert not (tmp_path / "magpie-gateway.key").exists()


def test_reused_magpie_reuses_a_verified_private_key(tmp_path: Path):
    with gateway("synthetic-dedicated-key") as port:
        key = tmp_path / "magpie-gateway.key"
        key.write_text("synthetic-dedicated-key\n")
        key.chmod(0o600)
        assert installer.gateway_token(_args(tmp_path), tmp_path, _instance(port)) == "synthetic-dedicated-key"


def test_reused_magpie_never_trusts_an_unverified_key(tmp_path: Path):
    """A private key that the gateway rejects is never returned; re-registration must succeed."""
    refusing = tmp_path / "refusing-magpie"
    refusing.write_text("#!/bin/sh\nexit 1\n")
    refusing.chmod(0o700)
    with gateway("synthetic-dedicated-key") as port:
        key = tmp_path / "magpie-gateway.key"
        key.write_text("synthetic-stale-key\n")
        key.chmod(0o600)
        instance = installer.Instance(str(refusing), "0.1.5565", 0, port, port + 1, False)
        with pytest.raises(installer.InstallBlocked):
            installer.gateway_token(_args(tmp_path), tmp_path, instance)


def test_reused_magpie_key_file_is_never_read_through_a_symlink(tmp_path: Path):
    with gateway("synthetic-outside-key") as port:
        outside = tmp_path / "outside.key"
        outside.write_text("synthetic-outside-key\n")
        outside.chmod(0o600)
        (tmp_path / "magpie-gateway.key").symlink_to(outside)
        with pytest.raises(installer.InstallBlocked):
            installer.gateway_token(_args(tmp_path), tmp_path, _instance(port))
        assert outside.read_text().strip() == "synthetic-outside-key"


def test_reused_console_key_file_requires_private_regular_file(tmp_path: Path):
    home = tmp_path / "home"
    config = home / ".config/dsh-stack"
    config.mkdir(parents=True)
    key = config / "magpie-web.key"
    key.write_text("synthetic-web-key\n")
    key.chmod(0o600)
    instance = _instance(3425)
    assert installer.console_key_file(home, tmp_path, instance) == str(key)
    key.chmod(0o644)
    assert installer.console_key_file(home, tmp_path, instance) == ""
    key.chmod(0o600)
    assert installer.console_key_file(home, tmp_path, instance) == str(key)
    outside = tmp_path / "outside-web.key"
    outside.write_text("synthetic-web-key\n")
    outside.chmod(0o600)
    key.unlink()
    key.symlink_to(outside)
    assert installer.console_key_file(home, tmp_path, instance) == ""
    key.unlink()
    assert installer.console_key_file(home, tmp_path, instance) == ""


def test_admin_token_is_random_private_and_idempotent(tmp_path: Path):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    installer.write_secret(runtime / "magpie-gateway.key")
    first = installer.admin_token(runtime)
    second = installer.admin_token(runtime)
    assert len(first) >= 32 and first != second and first != "test-admin-token"
    installer.write_env(runtime, {"PIVOT_ADMIN_TOKEN": first})
    env_path = runtime / "pivot2.env"
    assert env_path.stat().st_mode & 0o777 == 0o600
    assert installer.admin_token(runtime) == first
    values = installer.service_values(_args(runtime), tmp_path / "home", runtime, _instance(3525, owned=True))
    assert values["PIVOT_ADMIN_TOKEN"] == first


def test_admin_token_replaces_the_development_default(tmp_path: Path):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    env_path = runtime / "pivot2.env"
    env_path.write_text("PIVOT_ADMIN_TOKEN=test-admin-token\n")
    env_path.chmod(0o600)
    replaced = installer.admin_token(runtime)
    assert replaced != "test-admin-token" and len(replaced) >= 32
    env_path.write_text("PIVOT_ADMIN_TOKEN=test-admin-token\nPIVOT_PORT=8442\n")
    assert installer.admin_token(runtime) not in {"test-admin-token", replaced}
    env_path.chmod(0o644)
    with pytest.raises(installer.InstallBlocked):
        installer.admin_token(runtime)


def test_installer_is_free_of_undefined_names():
    """No function may reference a module-level name that does not exist (the old F821 crash)."""
    source = (installer.ROOT / "deploy/install.py").read_text()
    compile(source, "deploy/install.py", "exec")
    table = symtable(source, "deploy/install.py", "exec")
    module_names = set(table.get_identifiers()) | set(dir(builtins))
    undefined: list[tuple[str, str]] = []

    def scan(scope) -> None:
        for child in scope.get_children():
            if child.get_type() == "function":
                undefined.extend((child.get_name(), s.get_name()) for s in child.get_symbols() if s.is_global() and not s.is_assigned() and s.get_name() not in module_names)
            scan(child)

    scan(table)
    assert undefined == []
    assert source.count("def gateway_token(") == 1 and source.count("def admin_token(") == 1
    assert '"PIVOT_MAGPIE_TOKEN": gateway_token(args, runtime, instance)' in source
    assert '"PIVOT_ADMIN_TOKEN": admin_token(runtime)' in source
    assert "write_secret(runtime / \"magpie-web.key\")" in source

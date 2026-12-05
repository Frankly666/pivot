"""W-2 · `setup`, `doctor` and the bootstrap script (ADR-0005 §2).

All offline: a fake control plane (no network), a real nohup daemon on a throwaway HOME, a fake gateway
served by a local socket. No model is called, no 8441, no real enrollment.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import tarfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Iterator

import pytest

from pivot_worker import doctor as doctor_mod
from pivot_worker import onboard
from pivot_worker.config import DEFAULT_GATEWAY_URL, WorkerConfig

ROOT = Path(__file__).resolve().parents[1]


class _FakeControlPlane:
    """Answers /api/health, /api/v1/worker/enroll, a signed artifact read and the W-1 profile route."""

    def __init__(self, *, profile: bool = True, reject_credential: bool = False) -> None:
        self.profile, self.reject_credential = profile, reject_credential
        self.enrolled: list[dict[str, Any]] = []
        self.worker_id, self.secret = "wrk_fake", "fake-secret"
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a: Any) -> None:  # silence
                pass

            def _send(self, code: int, body: bytes = b"{}", ctype: str = "application/json") -> None:
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                if self.path == "/api/health":
                    self._send(200, b'{"ok":true,"contract":"pivot2"}')
                elif self.path.startswith("/api/v1/worker/profile"):
                    if not outer.profile:
                        self._send(404, b'{"detail":"not found"}')
                    elif outer.reject_credential:
                        self._send(401, b'{"detail":"unknown or revoked worker"}')
                    else:
                        self._send(200, json.dumps({"model": "workbuddy/profile-model", "fallback_model": "workbuddy/profile-fallback",
                                                    "allowed_access": ["readonly"], "timeout_s": 900}).encode())
                elif self.path.startswith("/api/v1/worker/artifacts/"):
                    self._send(401 if outer.reject_credential else 404, b'{"detail":"artifact not found"}')
                else:
                    self._send(404)

            def do_POST(self) -> None:
                if self.path == "/api/v1/worker/enroll":
                    body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                    outer.enrolled.append(body)
                    self._send(200, json.dumps({"worker_id": outer.worker_id, "secret": outer.secret, "name": body.get("name")}).encode())
                else:
                    self._send(404)

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


class _FakeGateway:
    """`GET /v1/models` only - a read-only catalogue; no model is ever called."""

    def __init__(self, ids: list[str]) -> None:
        body = json.dumps({"object": "list", "data": [{"id": i} for i in ids], "has_more": False}).encode()

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a: Any) -> None:
                pass

            def do_GET(self) -> None:
                if self.path == "/v1/models":
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture()
def plane() -> Iterator[_FakeControlPlane]:
    p = _FakeControlPlane()
    yield p
    p.close()


def _wait(pred: Any, timeout_s: float = 8.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if pred():
            return True
        time.sleep(0.05)
    return bool(pred())


def _mode(path: Path) -> int:
    return path.stat().st_mode & 0o777


# ------------------------------------------------------------------ 5 · setup
def test_setup_writes_private_config_and_credential_and_starts_one_daemon(tmp_path: Path, plane: _FakeControlPlane):
    home = tmp_path / "home"
    try:
        report = onboard.setup(server=plane.url, join_code="jc_once", name="w2-test", executors=("claude-code",), home=home)
        assert report["worker_id"] == plane.worker_id and report["enrolled_now"] is True
        assert _mode(home) == 0o700 and _mode(home / "pivot2.toml") == 0o600 and _mode(home / "gateway-token") == 0o600
        cred = home / "state" / "enrollment.json"
        assert _mode(cred) == 0o600 and json.loads(cred.read_text(encoding="utf-8"))["secret"] == plane.secret
        assert plane.enrolled and plane.enrolled[0]["join_code"] == "jc_once"
        assert report["allowed_access"] == ["readonly"]  # a new machine only takes readonly work
        assert _wait(lambda: onboard.daemon_alive(home)), (home / "worker.log").read_text(encoding="utf-8")[-500:]
        pid = int((home / "worker.pid").read_text(encoding="utf-8").strip())
        assert pid > 1
    finally:
        onboard.stop_daemon(home)


def test_running_setup_twice_changes_nothing(tmp_path: Path, plane: _FakeControlPlane):
    home = tmp_path / "home"
    try:
        first = onboard.setup(server=plane.url, join_code="jc_once", name="w2-test", executors=("claude-code",), home=home)
        toml, cred = (home / "pivot2.toml").read_bytes(), (home / "state" / "enrollment.json").read_bytes()
        pid1 = (home / "worker.pid").read_text(encoding="utf-8").strip()
        second = onboard.setup(server=plane.url, join_code="jc_once", name="w2-test", executors=("claude-code",), home=home)
        assert second["worker_id"] == first["worker_id"] and second["enrolled_now"] is False
        assert len(plane.enrolled) == 1, "the single-use join code was spent twice"
        assert (home / "pivot2.toml").read_bytes() == toml and (home / "state" / "enrollment.json").read_bytes() == cred
        assert (home / "worker.pid").read_text(encoding="utf-8").strip() != pid1  # the old daemon was replaced, not doubled
        assert _wait(lambda: onboard.daemon_alive(home))
    finally:
        onboard.stop_daemon(home)


def test_setup_never_prints_the_secret(tmp_path: Path, plane: _FakeControlPlane, capsys: pytest.CaptureFixture[str]):
    home = tmp_path / "home"
    try:
        onboard.setup(server=plane.url, join_code="jc_once", name="w2-test", executors=("claude-code",), home=home, start=False)
        out = capsys.readouterr().out
        assert plane.secret not in out and "jc_once" not in out
    finally:
        onboard.stop_daemon(home)


def test_a_credential_the_control_plane_rejects_is_re_enrolled(tmp_path: Path):
    plane = _FakeControlPlane(reject_credential=True)
    home = tmp_path / "home"
    try:
        (home / "state").mkdir(parents=True)
        (home / "state" / "enrollment.json").write_text(json.dumps({"server_url": plane.url, "worker_id": "wrk_old", "secret": "gone"}), encoding="utf-8")
        report = onboard.setup(server=plane.url, join_code="jc_new", name="w2-test", executors=("claude-code",), home=home, start=False)
        assert report["enrolled_now"] is True and len(plane.enrolled) == 1
    finally:
        plane.close()


def test_without_systemd_the_daemon_is_nohup_with_a_pid_file(tmp_path: Path):
    assert not onboard.has_systemd_user(), "this machine is expected to have no systemd --user (ADR §0)"
    home = tmp_path / "home"
    (home / "state").mkdir(parents=True)
    (home / "state" / "enrollment.json").write_text(json.dumps({"server_url": "http://127.0.0.1:1", "worker_id": "w", "secret": "s"}), encoding="utf-8")
    config = onboard.write_config(home, server="http://127.0.0.1:1", name="n", executors=("claude-code",), gateway_url=DEFAULT_GATEWAY_URL, allowed_access=("readonly",))
    try:
        assert onboard.install_daemon(home, config) == "nohup + pid file"
        assert (home / "worker.pid").is_file()
        assert _wait(lambda: "claim failed" in (home / "worker.log").read_text(encoding="utf-8"))  # a real daemon process is polling
        assert onboard.daemon_alive(home)
    finally:
        onboard.stop_daemon(home)
    assert not onboard.daemon_alive(home)


# ------------------------------------------------------------------ 6 · doctor
def _doctor_cfg(tmp_path: Path, plane: _FakeControlPlane, gateway: str, **kw: Any) -> WorkerConfig:
    """A machine prepared the way `setup` leaves it, minus the daemon: the real TOML and the real 0600 credential."""
    home = tmp_path / "home"
    state = home / "state"
    state.mkdir(parents=True, exist_ok=True)
    cred = state / "enrollment.json"
    cred.write_text(json.dumps({"server_url": plane.url, "worker_id": plane.worker_id, "secret": plane.secret}), encoding="utf-8")
    cred.chmod(0o600)
    return WorkerConfig(plane.url, plane.worker_id, plane.secret, "w2", {"os": "linux"}, state_dir=state, gateway_url=gateway, **kw)


def _setup_home(tmp_path: Path, plane: _FakeControlPlane, gateway: str) -> tuple[Path, WorkerConfig]:
    """The real path: `setup` writes the config, enrolls and starts the daemon; the config is then read back."""
    home = tmp_path / "home"
    onboard.setup(server=plane.url, join_code="jc_doctor", name="w2-doctor", executors=("claude-code",), gateway_url=gateway, home=home)
    return home, WorkerConfig.from_env_and_toml(home / "pivot2.toml").with_enrollment()


def test_doctor_checks_every_item_and_says_so_in_plain_words(tmp_path: Path, plane: _FakeControlPlane):
    gateway = _FakeGateway(["workbuddy/profile-model", "workbuddy/profile-fallback", "workbuddy/kimi-k3.1-pro"])
    home = tmp_path / "home"
    try:
        home, cfg = _setup_home(tmp_path, plane, gateway.url)
        checks = doctor_mod.run_doctor(cfg, home=home)
        by = {c["name"]: c for c in checks}
        assert [c["ok"] for c in checks] == [True] * len(checks), [(c["name"], c["detail"]) for c in checks if not c["ok"]]
        for name in ("python", "state_dir", "cli:claude-code", "gateway", "profile_models", "control_plane", "credential", "daemon", "child_env"):
            assert name in by, name
        assert by["profile_models"]["models"] == ["workbuddy/profile-fallback", "workbuddy/profile-model"]  # sorted
        assert by["credential"]["status"] == 404  # the control plane answered a signed read instead of 401/403
    finally:
        onboard.stop_daemon(home)
        gateway.close()


def test_doctor_lists_the_closest_ids_when_a_profile_model_is_missing(tmp_path: Path, plane: _FakeControlPlane):
    gateway = _FakeGateway(["workbuddy/kimi-k3.1-pro", "workbuddy/minimax-m4"])
    try:
        checks = doctor_mod.run_doctor(_doctor_cfg(tmp_path, plane, gateway.url), home=tmp_path / "home")
        item = next(c for c in checks if c["name"] == "profile_models")
        assert item["ok"] is False and item["missing"] == ["workbuddy/profile-model", "workbuddy/profile-fallback"]
        assert "workbuddy/kimi-k3.1-pro" in item["detail"] and "最相近" in item["detail"]
    finally:
        gateway.close()


def test_doctor_fails_on_an_unreachable_gateway_and_a_rejected_credential(tmp_path: Path):
    plane = _FakeControlPlane(reject_credential=True)
    try:
        cfg = _doctor_cfg(tmp_path, plane, "http://127.0.0.1:1")
        code, text = doctor_mod.doctor_report(cfg, home=tmp_path / "home")
        assert code == 1
        failed = [ln for ln in text.splitlines() if ln.startswith("失败")]
        assert any("gateway" in ln for ln in failed) and any("credential" in ln for ln in failed), text
    finally:
        plane.close()


def test_doctor_json_is_machine_readable_and_reports_the_same_verdict(tmp_path: Path, plane: _FakeControlPlane):
    gateway = _FakeGateway(["workbuddy/profile-model", "workbuddy/profile-fallback"])
    try:
        cfg = _doctor_cfg(tmp_path, plane, gateway.url)
        code, text = doctor_mod.doctor_report(cfg, home=tmp_path / "home", as_json=True)
        data = json.loads(text)
        assert code == 1 and data["ok"] is False and isinstance(data["checks"], list)
        assert [c["name"] for c in data["checks"] if not c["ok"]] == ["daemon"]  # the only thing missing is a running daemon
        env_item = next(c for c in data["checks"] if c["name"] == "child_env")
        saved = dict(os.environ)
        os.environ.update({"PIVOT_ADMIN_TOKEN": "x", "PATH": "/usr/bin:/bin"})
        try:
            item = next(c for c in doctor_mod.run_doctor(cfg, home=tmp_path / "home") if c["name"] == "child_env")
        finally:
            os.environ.clear()
            os.environ.update(saved)
        assert "PIVOT_ADMIN_TOKEN" in item["stripped"] and "PATH" in item["inherited"]
        assert plane.secret not in text and plane.worker_id in text
    finally:
        gateway.close()


def test_doctor_treats_an_old_control_plane_without_the_profile_route_as_no_profile(tmp_path: Path):
    plane = _FakeControlPlane(profile=False)
    gateway = _FakeGateway(["workbuddy/kimi-k3.1-pro"])
    try:
        cfg = _doctor_cfg(tmp_path, plane, gateway.url, readonly_model="workbuddy/kimi-k3.1-pro")
        checks = doctor_mod.run_doctor(cfg, home=tmp_path / "home")
        item = next(c for c in checks if c["name"] == "profile_models")
        assert item["ok"] is True and item["models"] == ["workbuddy/kimi-k3.1-pro"]  # falls back to the machine's TOML
    finally:
        plane.close()
        gateway.close()


def test_doctor_never_prints_an_environment_value(tmp_path: Path, plane: _FakeControlPlane):
    gateway = _FakeGateway(["workbuddy/profile-model", "workbuddy/profile-fallback"])
    try:
        cfg = _doctor_cfg(tmp_path, plane, gateway.url)
        code, text = doctor_mod.doctor_report(cfg, home=tmp_path / "home", as_json=True)
        assert plane.secret not in text and "fake-secret" not in text
        env_item = next(c for c in json.loads(text)["checks"] if c["name"] == "child_env")
        assert all("=" not in name for name in env_item["inherited"] + env_item["stripped"])
    finally:
        gateway.close()


# ------------------------------------------------------------------ 7 · bootstrap
def _package(tmp_path: Path) -> tuple[Path, str]:
    """A deterministic tar.gz of pivot_worker, the way the control plane would build it."""
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w:gz") as tf:
        for f in sorted((ROOT / "pivot_worker").rglob("*")):
            if f.is_file() and "__pycache__" not in f.parts:
                ti = tarfile.TarInfo(name=f.relative_to(ROOT).as_posix())
                ti.size, ti.mtime, ti.mode = f.stat().st_size, 0, 0o755 if f.suffix == ".sh" else 0o644
                tf.addfile(ti, io.BytesIO(f.read_bytes()))
    pkg = tmp_path / "pivot-worker.tar.gz"
    pkg.write_bytes(raw.getvalue())
    return pkg, hashlib.sha256(raw.getvalue()).hexdigest()


def _run_bootstrap(tmp_path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    script = ROOT / "pivot_worker" / "bootstrap.sh"
    return subprocess.run(["bash", str(script), *args], capture_output=True, text=True, timeout=120, env={**os.environ, "HOME": str(tmp_path / "fakehome")})


def test_bootstrap_downloads_verifies_sets_up_and_runs_doctor(tmp_path: Path, plane: _FakeControlPlane):
    pkg, sha = _package(tmp_path)
    gateway = _FakeGateway(["workbuddy/profile-model", "workbuddy/profile-fallback"])
    home = tmp_path / "home"
    try:
        p = _run_bootstrap(tmp_path, "--server", plane.url, "--join-code", "jc_boot", "--package", str(pkg), "--sha256", sha,
                           "--home", str(home), "--gateway-url", gateway.url, "--name", "w2-boot")
        log = p.stdout + p.stderr
        assert p.returncode == 0, log
        assert "sha256 ok" in p.stdout and plane.worker_id in p.stdout
        assert (home / "bin" / "pivot_worker" / "__main__.py").is_file() and (home / "pivot2.toml").is_file()
        assert "doctor" in p.stdout and "失败" not in p.stdout, log
        assert plane.secret not in log and "jc_boot" not in log
    finally:
        onboard.stop_daemon(home)
        gateway.close()


def test_bootstrap_refuses_a_package_whose_checksum_does_not_match(tmp_path: Path, plane: _FakeControlPlane):
    pkg, sha = _package(tmp_path)
    home = tmp_path / "home"
    p = _run_bootstrap(tmp_path, "--server", plane.url, "--join-code", "jc_boot", "--package", str(pkg), "--sha256", "0" * 64, "--home", str(home))
    assert p.returncode != 0 and "sha256 mismatch" in p.stderr and "expected " + "0" * 64 in p.stderr
    assert plane.enrolled == [] and not (home / "pivot2.toml").exists()  # nothing ran before the checksum passed


def test_bootstrap_will_not_run_without_a_checksum(tmp_path: Path, plane: _FakeControlPlane):
    pkg, _ = _package(tmp_path)
    p = _run_bootstrap(tmp_path, "--server", plane.url, "--join-code", "jc_boot", "--package", str(pkg), "--home", str(tmp_path / "home"))
    assert p.returncode != 0 and "--sha256 is required" in p.stderr and plane.enrolled == []


def test_an_unrendered_script_never_downloads_anything(tmp_path: Path, plane: _FakeControlPlane):
    p = _run_bootstrap(tmp_path, "--server", plane.url, "--join-code", "jc_boot", "--home", str(tmp_path / "home"))
    assert p.returncode != 0 and "PKG_SHA256 is unset" in p.stderr and plane.enrolled == []

"""Start only the explicitly selected, owner-managed control-host Worker."""

from __future__ import annotations

import json
import os
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from threading import Lock
from urllib.parse import urlsplit

from datetime import timedelta

from fastapi import HTTPException, Request

from pivot_app import onboarding
from pivot_app.api.coding_projects import private_web
from pivot_ledger import LedgerError
from pivot_ledger import schema as S
from pivot_ledger.placement import executor_available
from pivot_ledger.types import utcnow
from pivot_worker.executors import managed_cli_version


def require_control_host(request: Request, settings) -> None:
    # Do not infer the target from browser location, Host or a reverse proxy.
    # private_web also rejects forwarded headers and verifies the owner cookie.
    if (settings is None or len(settings.terminal_cookie) < 32 or request.client is None
            or request.client.host not in {"127.0.0.1", "::1"}
            or request.url.scheme != "http"
            or request.headers.get("host") not in {f"localhost:{settings.port}", f"127.0.0.1:{settings.port}"}):
        raise HTTPException(403, "请在控制服务所在机器打开受信任的主人工作台。")
    private_web(request, settings)


def target_gateway(raw: str) -> str:
    parsed = urlsplit(raw)
    if (parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "::1"}
            or parsed.port is None or parsed.username or parsed.password or parsed.query
            or parsed.fragment or parsed.path not in {"", "/"}):
        raise ValueError("not a same-host gateway")
    return raw.rstrip("/")


def _trusted_binary(candidate: str) -> str:
    if not Path(candidate).is_absolute():
        raise OSError("relative executable")
    binary = Path(candidate).resolve(strict=True)
    if not binary.is_file() or not os.access(binary, os.X_OK):
        raise OSError("not an executable file")
    for path in (binary, *binary.parents):
        metadata = path.stat()
        if metadata.st_uid not in {0, os.getuid()} or metadata.st_mode & 0o022:
            raise OSError("writable by another user")
    return str(binary)


def _worker_env(home: Path, token: str) -> dict[str, str]:
    # No user HOME, Git settings, SSH credentials or control-plane environment.
    return {"HOME": str(home), "XDG_CONFIG_HOME": str(home / "config"),
            "XDG_DATA_HOME": str(home / "data"), "XDG_CACHE_HOME": str(home / "cache"),
            "PATH": os.defpath, "LANG": "C.UTF-8", "PIVOT_MAGPIE_TOKEN": token}


def _private_directory(path: Path) -> None:
    if path.is_symlink():
        raise OSError("unexpected link")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o077:
        raise OSError("unexpected directory owner or mode")


def _private_read(path: Path) -> str | None:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    with os.fdopen(fd) as file:
        props = os.fstat(file.fileno())
        if not stat.S_ISREG(props.st_mode) or props.st_uid != os.getuid() or props.st_mode & 0o077:
            raise OSError("unexpected file owner or mode")
        return file.read(8192)


def _private_write(path: Path, text: str) -> None:
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".setup-")
    try:
        with os.fdopen(fd, "w") as file:
            file.write(text)
            file.flush()
            os.fsync(file.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


class LocalWorkerSetup:
    def __init__(self) -> None:
        self._request = Lock()
        self._process: subprocess.Popen | None = None
        self._worker_id: str | None = None
        self._started_at = None

    @staticmethod
    def result(stage: str, *, model: str = "", worker_id: str | None = None, error: str | None = None,
               observation_since: str | None = None):
        return {"ok": stage in {"waiting_for_worker", "online_unverified"}, "stage": stage,
                "classes": ["claude-code"], "models": {"claude-code": model} if model else {},
                "steps": [], "error": error, "worker_id": worker_id, "observation_since": observation_since}

    def apply(self, ledger, settings, catalog, model: str, enroll):
        if not self._request.acquire(blocking=False):
            return self.result("configuring")
        try:
            return self._apply(ledger, settings, catalog, model, enroll)
        except LedgerError:
            return self.result("failed", error="ENROLLMENT_DENIED")
        except (OSError, ValueError):
            return self.result("failed", error="LOCAL_CONFIG_CONFLICT")
        finally:
            self._request.release()

    def _apply(self, ledger, settings, catalog, model, enroll):
        if sys.platform not in {"darwin", "linux"} or os.geteuid() == 0:
            return self.result("failed", error="UNSUPPORTED_HOST")
        binary = shutil.which("claude")
        if not binary:
            return self.result("failed", error="CLI_MISSING")
        try:
            gateway = target_gateway(settings.model_gateway_url)
        except ValueError:
            return self.result("failed", error="GATEWAY_NOT_LOCAL")
        if not settings.model_api_key:
            return self.result("failed", error="GATEWAY_AUTH_REQUIRED")
        try:
            binary = _trusted_binary(binary)
        except (OSError, RuntimeError):
            return self.result("failed", error="CLI_UNUSABLE")
        current = catalog.refresh()
        if current.state != "verified" or model not in {entry.id for entry in current.models}:
            return self.result("failed", error="MODEL_NOT_AVAILABLE")

        legacy = onboarding.LOCAL_WORKER_STATE
        # Never assume ownership of an older/manual Worker.
        if legacy.is_symlink() or any((legacy / part).exists() or (legacy / part).is_symlink()
                                      for part in ("enrollment.json", "pivot2.toml")):
            return self.result("failed", error="LOCAL_CONFIG_CONFLICT")
        directory = legacy.with_name("managed-worker")
        if directory != directory.resolve():
            return self.result("failed", error="LOCAL_CONFIG_CONFLICT")
        _private_directory(directory)
        home = directory / "home"
        _private_directory(home)
        environment = _worker_env(home, settings.model_api_key)
        try:
            probe = subprocess.run([binary, "--version"],
                                   env={key: value for key, value in environment.items() if key != "PIVOT_MAGPIE_TOKEN"},
                                   cwd=home,
                                   stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                   timeout=3, check=False)
        except (OSError, subprocess.SubprocessError, UnicodeError):
            return self.result("failed", error="CLI_UNUSABLE")
        if probe.returncode or managed_cli_version(probe.stdout) == "unavailable":
            return self.result("failed", error="CLI_UNUSABLE")

        server = f"http://127.0.0.1:{settings.port}"
        config = directory / "pivot2.toml"
        expected = "\n".join((
            f"server_url = {json.dumps(server)}", 'name = "worker-local"',
            f"state_dir = {json.dumps(str(directory))}", 'executors = ["claude-code"]',
            "readonly_only = true", "capacity = 1", "heartbeat_interval_s = 5.0",
            f"managed_claude_bin = {json.dumps(binary)}",
            f"managed_gateway_url = {json.dumps(gateway)}",
            "",
        ))
        identity = directory / "enrollment.json"

        import fcntl
        lock_path = directory / "worker.lock"
        with os.fdopen(os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600), "r+") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                if (self._process is None or self._process.poll() is not None
                        or self._worker_id is None or _private_read(config) != expected):
                    return self.result("failed", error="MANAGED_WORKER_BUSY")
                return self._worker_status(ledger, model, self._worker_id)

            if _private_read(config) not in (None, expected):
                return self.result("failed", error="LOCAL_CONFIG_CONFLICT")
            existing = _private_read(identity)
            if existing is not None:
                data = json.loads(existing)
                if not isinstance(data, dict) or data.get("server_url") != server:
                    return self.result("failed", error="LOCAL_CONFIG_CONFLICT")
                wid, secret = data.get("worker_id"), data.get("secret")
                if (not isinstance(wid, str) or not isinstance(secret, str)
                        or not secrets.compare_digest(ledger.verify_worker_secret(wid) or "", secret)
                        or not secret):
                    return self.result("failed", error="ENROLLMENT_DENIED")
            else:
                wid, secret = enroll(ledger, ["claude-code"])
                try:
                    _private_write(identity, json.dumps({"server_url": server, "worker_id": wid, "secret": secret}))
                except OSError:
                    ledger.revoke_worker(wid)
                    raise
            if _private_read(config) is None:
                _private_write(config, expected)
            try:
                started = utcnow()
                # The child keeps this fd: multiple API processes or an incomplete
                # shutdown cannot start a second process using the same identity.
                self._process = subprocess.Popen(
                    [sys.executable, "-m", "pivot_worker", "run", "--config", str(config)],
                    cwd=settings.root_dir, env=environment, stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    close_fds=True, pass_fds=(lock.fileno(),), start_new_session=True,
                )
            except OSError:
                return self.result("failed", error="WORKER_START_FAILED", model=model, worker_id=wid)
            self._worker_id = wid
            self._started_at = started
            return self.result("waiting_for_worker", model=model, worker_id=wid, observation_since=started.isoformat())

    def _worker_status(self, ledger, model, wid):
        if self._started_at is None:
            return self.result("failed", error="MANAGED_WORKER_BUSY")
        with ledger.readonly() as db:
            row = db.get(S.Worker, wid)
            if row is None or row.revoked or row.paused:
                return self.result("failed", error="ENROLLMENT_DENIED", model=model, worker_id=wid)
            info = row.labels or {}
            fresh = (row.last_seen_at > self._started_at and utcnow() - row.last_seen_at < timedelta(seconds=90)
                     and info.get("coordinator_v1") is True and info.get("readonly_only") is True
                     and executor_available(info.get("executor:claude-code")))
        return self.result("online_unverified" if fresh else "waiting_for_worker", model=model, worker_id=wid,
                           observation_since=self._started_at.isoformat())

    def close(self):
        with self._request:
            process = self._process
            if process is None or process.poll() is not None:
                return
            process.terminate()
            try:
                process.wait(timeout=4)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()

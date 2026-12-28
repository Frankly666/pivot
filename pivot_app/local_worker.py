from __future__ import annotations
import json
import os
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import stat
import tomllib
import time
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit
from fastapi import HTTPException, Request
from pivot_app.api.coding_projects import private_web
from threading import Lock
from pivot_app import onboarding
from pivot_app.executor_catalog import DEFAULT_EXECUTORS
from pivot_ledger import LedgerError
from pivot_ledger import schema as S
from pivot_ledger.placement import executor_available
from pivot_ledger.types import utcnow
from pivot_worker.executors import cursor_authenticated, managed_version_for
SUPPORTED_LOCAL_CLASSES: tuple[str, ...] = DEFAULT_EXECUTORS.local_ids()

def _worker_env(home: Path, token: str, extra_bins: dict[str, str] | None = None) -> dict[str, str]:
    parts = [os.defpath]
    for candidate in (extra_bins or {}).values():
        parent = str(Path(candidate).parent)
        if parent and parent not in parts: parts.insert(0, parent)
    return {"HOME": str(home), "XDG_CONFIG_HOME": str(home / "config"), "XDG_DATA_HOME": str(home / "data"),
        "XDG_CACHE_HOME": str(home / "cache"), "PATH": os.pathsep.join(parts), "LANG": "C.UTF-8", "PIVOT_MAGPIE_TOKEN": token}
def _parse_managed_config(raw: str | None, server: str, directory: Path, gateway: str) -> tuple[list[str], dict[str, str]] | None:
    if raw is None: return [], {}
    try: data = tomllib.loads(raw)
    except ValueError: return None
    allowed = {"server_url", "name", "state_dir", "executors", "readonly_only", "capacity",
        "heartbeat_interval_s", "managed_claude_bin", "managed_gateway_url", "managed_bins"}
    valid = (isinstance(data, dict) and not set(data) - allowed and data.get("server_url") == server
        and data.get("name") == "worker-local" and data.get("state_dir") == str(directory)
        and data.get("readonly_only") is True and data.get("managed_gateway_url") == gateway)
    if not valid: return None
    executors = data.get("executors")
    if not isinstance(executors, list) or not all(
        isinstance(c, str) and c in SUPPORTED_LOCAL_CLASSES for c in executors): return None
    bins_raw = data.get("managed_bins") or {}
    if not isinstance(bins_raw, dict) or not all(
        isinstance(k, str) and k in SUPPORTED_LOCAL_CLASSES and isinstance(v, str)
        for k, v in bins_raw.items()): return None
    bins = dict(bins_raw)
    if isinstance(data.get("managed_claude_bin"), str) and data["managed_claude_bin"]: bins.setdefault("claude-code", data["managed_claude_bin"])
    return list(executors), bins
def _render_managed_config(server: str, directory: Path, gateway: str, executors: list[str], bins: dict[str, str]) -> str:
    ordered = [c for c in SUPPORTED_LOCAL_CLASSES if c in executors]
    lines = [f"server_url = {json.dumps(server)}", 'name = "worker-local"',
        f"state_dir = {json.dumps(str(directory))}", f"executors = {json.dumps(ordered)}",
        "readonly_only = true", "capacity = 1", "heartbeat_interval_s = 5.0"]
    if "claude-code" in bins: lines.append(f"managed_claude_bin = {json.dumps(bins['claude-code'])}")
    lines.append(f"managed_gateway_url = {json.dumps(gateway)}")
    extra = {k: bins[k] for k in ordered if k != "claude-code" and k in bins}
    if extra:
        lines.extend(["", "[managed_bins]"])
        lines.extend(f"{key} = {json.dumps(value)}" for key, value in extra.items())
    return "\n".join(lines) + "\n"
def require_control_host(request: Request, settings) -> None:
    valid = (settings is not None and len(settings.terminal_cookie) >= 32 and request.client is not None
        and request.client.host in {"127.0.0.1", "::1"} and request.url.scheme == "http"
        and request.headers.get("host") in {f"localhost:{settings.port}", f"127.0.0.1:{settings.port}"})
    if not valid: raise HTTPException(403, "请在控制服务所在机器打开受信任的主人工作台。")
    private_web(request, settings)
def target_gateway(raw: str) -> str:
    parsed = urlsplit(raw)
    valid = (parsed.scheme == "http" and parsed.hostname in {"127.0.0.1", "::1"} and parsed.port is not None
        and not parsed.username and not parsed.password and not parsed.query and not parsed.fragment
        and parsed.path in {"", "/"})
    if not valid: raise ValueError("not a same-host gateway")
    return raw.rstrip("/")
def _private_directory(path: Path) -> None:
    if path.is_symlink(): raise OSError("unexpected link")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o077: raise OSError("unexpected directory owner or mode")
def _private_read(path: Path) -> str | None:
    try: fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError: return None
    with os.fdopen(fd) as file:
        props = os.fstat(file.fileno())
        if not stat.S_ISREG(props.st_mode) or props.st_uid != os.getuid() or props.st_mode & 0o077: raise OSError("unexpected file owner or mode")
        return file.read(8192)
def _private_write(path: Path, text: str) -> None:
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".setup-")
    try:
        with os.fdopen(fd, "w") as file:
            file.write(text)
            file.flush()
            os.fsync(file.fileno())
        os.replace(name, path)
    finally: Path(name).unlink(missing_ok=True)

_CLI_BINARIES = DEFAULT_EXECUTORS.cli_binaries()
_INSTALL_SCRIPTS = DEFAULT_EXECUTORS.install_scripts()
_NPM_PACKAGES = DEFAULT_EXECUTORS.npm_packages()
def _find_cli(executor_class: str) -> str | None:
    cmd = _CLI_BINARIES[executor_class]
    found = shutil.which(cmd)
    candidate = Path.home() / ".local" / "bin" / cmd
    return found or (str(candidate) if getattr(shutil, "__name__", "") == "shutil" and candidate.is_file()
                     and os.access(candidate, os.X_OK) else None)
def _install_cli(executor_class: str) -> dict[str, object]:
    pkg = _NPM_PACKAGES.get(executor_class)
    if pkg:
        npm = shutil.which("npm")
        if not npm:
            return {"cmd": f"npm install -g {pkg}", "ok": False, "stderr_excerpt": "未找到 npm"}
        try:
            proc = subprocess.run([npm, "install", "-g", pkg], capture_output=True, text=True, timeout=180, check=False)
            text = (proc.stderr or proc.stdout or "").strip()[:300]
            return {"cmd": f"npm install -g {pkg}", "ok": proc.returncode == 0, "stderr_excerpt": text}
        except (OSError, subprocess.SubprocessError) as exc:
            return {"cmd": f"npm install -g {pkg}", "ok": False, "stderr_excerpt": f"{type(exc).__name__}: {exc}"[:300]}
    spec = _INSTALL_SCRIPTS.get(executor_class)
    if spec is None:
        return {"cmd": executor_class, "ok": False, "stderr_excerpt": "不支持自动安装"}
    url, interpreter = spec
    shell_bin, curl_bin = shutil.which(interpreter), shutil.which("curl")
    if not shell_bin or not curl_bin:
        return {"cmd": f"install {executor_class}", "ok": False, "stderr_excerpt": f"缺少 curl 或 {interpreter}"}
    fd, path = tempfile.mkstemp(prefix=f"pivot-install-{executor_class}-", suffix=".sh")
    os.close(fd)
    try:
        dl = subprocess.run([curl_bin, "-fsSL", "--proto", "=https", "-o", path, url], capture_output=True, text=True, timeout=60, check=False)
        if dl.returncode:
            return {"cmd": f"curl -fsSL {url}", "ok": False, "stderr_excerpt": (dl.stderr or "").strip()[:300]}
        proc = subprocess.run([shell_bin, path], capture_output=True, text=True, timeout=180, check=False)
        text = (proc.stderr or proc.stdout or "").strip()[:300]
        return {"cmd": f"{interpreter} {url}", "ok": proc.returncode == 0, "stderr_excerpt": text}
    except (OSError, subprocess.SubprocessError) as exc:
        return {"cmd": f"install {executor_class}", "ok": False, "stderr_excerpt": f"{type(exc).__name__}: {exc}"[:300]}
    finally:
        Path(path).unlink(missing_ok=True)
def _find_managed_worker_pid(config: Path) -> int | None:
    try:
        proc = subprocess.run(["ps", "-axo", "pid=,args="], capture_output=True, text=True, timeout=3, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    target = str(config)
    if proc.returncode:
        return None
    return next((int(parts[0]) for line in (proc.stdout or "").splitlines()
                 if len(parts := line.strip().split(None, 1)) == 2 and parts[0].isdigit()
                 and int(parts[0]) != os.getpid() and "-m pivot_worker run --config " in parts[1]
                 and target in parts[1]), None)
def _stop_managed_worker_pid(pid: int) -> None:
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        time.sleep(0.08)
    try:
        os.kill(pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
def _trusted_binary(candidate: str) -> str:
    if not Path(candidate).is_absolute():
        raise OSError("relative executable")
    binary = Path(candidate).resolve(strict=True)
    if not binary.is_file() or not os.access(binary, os.X_OK) or any(
        (m := path.stat()).st_uid not in {0, os.getuid()} or m.st_mode & 0o022
        for path in (binary, *binary.parents)
    ):
        raise OSError(
            "not an executable file" if not binary.is_file() or not os.access(binary, os.X_OK)
            else "writable by another user"
        )
    return str(binary)
class LocalWorkerSetup:
    def __init__(self) -> None:
        self._request, self._process = Lock(), None
        self._worker_id, self._started_at = None, None
    @staticmethod
    def result(stage: str, *, model: str = "", worker_id: str | None = None, error: str | None = None,
               observation_since: str | None = None, classes: list[str] | None = None,
               models: dict[str, str] | None = None, steps: list[dict[str, object]] | None = None):
        chosen = list(classes or ["claude-code"])
        return {"ok": stage in {"waiting_for_worker", "online_unverified"}, "stage": stage,
                "classes": chosen, "models": dict(models) if models is not None else ({chosen[0]: model} if model else {}),
                "steps": list(steps or []), "error": error, "worker_id": worker_id, "observation_since": observation_since}
    def apply(self, ledger, settings, catalog, model: str, enroll, *, classes: list[str] | None = None,
              models: dict[str, str] | None = None, install_if_missing: bool = False):
        if not self._request.acquire(blocking=False):
            return self.result("configuring", classes=classes)
        try:
            return self._apply(ledger, settings, catalog, model, enroll, classes=classes, models=models, install_if_missing=install_if_missing)
        except LedgerError:
            return self.result("failed", classes=classes, error="ENROLLMENT_DENIED")
        except (OSError, ValueError):
            return self.result("failed", classes=classes, error="LOCAL_CONFIG_CONFLICT")
        finally:
            self._request.release()
    def _resolve_requested_bins(self, requested, steps, *, install_if_missing):
        resolved = {}
        for cls in requested:
            binary = _find_cli(cls)
            if not binary and install_if_missing:
                step = _install_cli(cls)
                steps.append(step)
                binary = _find_cli(cls) if step.get("ok") else None
            if not binary:
                return None, self.result("failed", classes=requested, steps=steps, error="CLI_MISSING" if not install_if_missing else "CLI_INSTALL_FAILED")
            try:
                resolved[cls] = _trusted_binary(binary)
            except (OSError, RuntimeError):
                return None, self.result("failed", classes=requested, steps=steps, error="CLI_UNUSABLE")
        return resolved, None
    def _probe_bins(self, binaries, environment, home, requested, steps):
        env = {k: v for k, v in environment.items() if k != "PIVOT_MAGPIE_TOKEN"}
        for cls, binary in binaries.items():
            try:
                probe = subprocess.run(
                    [binary, "--version"], env=env, cwd=home, stdin=subprocess.DEVNULL,
                    capture_output=True, text=True, timeout=5, check=False,
                )
            except (OSError, subprocess.SubprocessError, UnicodeError):
                return self.result("failed", classes=requested, steps=steps, error="CLI_UNUSABLE")
            if probe.returncode or managed_version_for(cls, probe.stdout) == "unavailable":
                return self.result("failed", classes=requested, steps=steps, error="CLI_UNUSABLE")
        return None
    def _acquire_worker_lock(self, lock, config, existing, expected, ledger, model, requested, model_map, steps):
        import fcntl
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return None
        except BlockingIOError:
            live = self._process is not None and self._process.poll() is None
            if existing == expected and live and self._worker_id:
                return self._worker_status(ledger, model, self._worker_id, requested, model_map)
            pid = self._process.pid if live else _find_managed_worker_pid(config)
            if pid is None:
                return self.result("failed", classes=requested, steps=steps, error="MANAGED_WORKER_BUSY")
            if live:
                self._process.terminate()
                try:
                    self._process.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    self._process.kill()
                    self._process.wait()
            else:
                _stop_managed_worker_pid(pid)
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return self.result("failed", classes=requested, steps=steps, error="MANAGED_WORKER_BUSY")
            return None
    def _ensure_identity(self, identity, server, ledger, enroll, merged, requested, steps):
        existing = _private_read(identity)
        if existing is not None:
            data = json.loads(existing)
            if not isinstance(data, dict) or data.get("server_url") != server:
                return None, self.result("failed", classes=requested, steps=steps, error="LOCAL_CONFIG_CONFLICT")
            wid, secret = data.get("worker_id"), data.get("secret")
            valid = isinstance(wid, str) and isinstance(secret, str) and secret and secrets.compare_digest(ledger.verify_worker_secret(wid) or "", secret)
            if valid:
                return wid, None
            return None, self.result("failed", classes=requested, steps=steps, error="ENROLLMENT_DENIED")
        wid, secret = enroll(ledger, merged)
        try:
            _private_write(identity, json.dumps({"server_url": server, "worker_id": wid, "secret": secret}))
        except OSError:
            ledger.revoke_worker(wid)
            raise
        return wid, None
    def _launch_managed(self, config, expected, environment, lock, settings, wid, requested, model_map, steps):
        if _private_read(config) != expected:
            _private_write(config, expected)
        try:
            started = utcnow()
            self._process = subprocess.Popen(
                [sys.executable, "-m", "pivot_worker", "run", "--config", str(config)],
                cwd=settings.root_dir, env=environment, stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True,
                pass_fds=(lock.fileno(),), start_new_session=True,
            )
        except OSError:
            return self.result("failed", classes=requested, models=model_map, steps=steps, error="WORKER_START_FAILED", worker_id=wid)
        self._worker_id, self._started_at = wid, started
        return self.result("waiting_for_worker", classes=requested, models=model_map, steps=steps, worker_id=wid, observation_since=started.isoformat())
    def _apply(self, ledger, settings, catalog, model, enroll, *, classes=None, models=None, install_if_missing=False):
        requested = list(dict.fromkeys(classes or ["claude-code"]))
        model_map = dict(models) if models is not None else {cls: model for cls in requested}
        steps = []
        invalid = sys.platform not in {"darwin", "linux"} or os.geteuid() == 0 or not requested or any(cls not in SUPPORTED_LOCAL_CLASSES for cls in requested)
        if invalid:
            return self.result("failed", classes=requested, steps=steps, error="UNSUPPORTED_HOST")
        needs_magpie = any(cls != "cursor" for cls in requested)
        try:
            gateway = target_gateway(settings.model_gateway_url)
        except ValueError:
            return self.result("failed", classes=requested, steps=steps, error="GATEWAY_NOT_LOCAL")
        if needs_magpie and not settings.model_api_key:
            return self.result("failed", classes=requested, steps=steps, error="GATEWAY_AUTH_REQUIRED")
        binaries, failure = self._resolve_requested_bins(requested, steps, install_if_missing=install_if_missing)
        if failure or binaries is None:
            return failure
        if needs_magpie:
            current = catalog.refresh()
            verified = {entry.id for entry in current.models} if current.state == "verified" else set()
            if any(cls != "cursor" and model_map.get(cls, model) not in verified for cls in requested):
                return self.result("failed", classes=requested, steps=steps, error="MODEL_NOT_AVAILABLE")
        if "cursor" in requested and not cursor_authenticated(binaries["cursor"]):
            return self.result("failed", classes=requested, steps=steps, error="CURSOR_AUTH_REQUIRED")
        legacy = onboarding.LOCAL_WORKER_STATE
        if legacy.is_symlink() or any((legacy / p).exists() or (legacy / p).is_symlink() for p in ("enrollment.json", "pivot2.toml")):
            return self.result("failed", classes=requested, steps=steps, error="LOCAL_CONFIG_CONFLICT")
        directory = legacy.with_name("managed-worker")
        if directory != directory.resolve():
            return self.result("failed", classes=requested, steps=steps, error="LOCAL_CONFIG_CONFLICT")
        _private_directory(directory)
        home = directory / "home"
        _private_directory(home)
        if failure := self._probe_bins(binaries, _worker_env(home, settings.model_api_key, binaries), home, requested, steps):
            return failure
        server, config = f"http://127.0.0.1:{settings.port}", directory / "pivot2.toml"
        existing = _private_read(config)
        parsed = _parse_managed_config(existing, server, directory, gateway)
        if parsed is None:
            return self.result("failed", classes=requested, steps=steps, error="LOCAL_CONFIG_CONFLICT")
        merged = [c for c in SUPPORTED_LOCAL_CLASSES if c in set(parsed[0]) | set(requested)]
        bins = {**parsed[1], **binaries}
        expected = _render_managed_config(server, directory, gateway, merged, bins)
        environment = _worker_env(home, settings.model_api_key, bins)
        with os.fdopen(os.open(directory / "worker.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600), "r+") as lock:
            if early := self._acquire_worker_lock(lock, config, existing, expected, ledger, model, requested, model_map, steps):
                return early
            wid, failure = self._ensure_identity(directory / "enrollment.json", server, ledger, enroll, merged, requested, steps)
            return failure if failure or wid is None else self._launch_managed(config, expected, environment, lock, settings, wid, requested, model_map, steps)
    def _worker_status(self, ledger, model, wid, classes=None, models=None):
        requested = list(classes or ["claude-code"])
        model_map = dict(models) if models is not None else {cls: model for cls in requested}
        if self._started_at is None:
            return self.result("failed", classes=requested, error="MANAGED_WORKER_BUSY")
        with ledger.readonly() as db:
            row = db.get(S.Worker, wid)
            if row is None or row.revoked or row.paused:
                return self.result("failed", classes=requested, models=model_map, error="ENROLLMENT_DENIED", worker_id=wid)
            info = row.labels or {}
            fresh = row.last_seen_at > self._started_at and utcnow() - row.last_seen_at < timedelta(seconds=90)
            fresh = fresh and info.get("coordinator_v1") is True and info.get("readonly_only") is True
            fresh = fresh and all(executor_available(info.get(f"executor:{cls}")) for cls in requested)
        stage = "online_unverified" if fresh else "waiting_for_worker"
        return self.result(stage, classes=requested, models=model_map, worker_id=wid, observation_since=self._started_at.isoformat())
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

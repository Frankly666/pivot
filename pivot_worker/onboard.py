"""`pivot_worker setup`: one join code turns a bare machine into an enrolled, running Worker (ADR-0005 §2.4).

Everything is idempotent: running it twice leaves the same config, the same credential and one daemon.
The control plane side (join codes, profile) belongs to W-1; an old control plane is detected and handled.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from pivot_worker.config import DEFAULT_GATEWAY_URL
from pivot_worker.protocol import WorkerHttpClient

CONFIG_HOME = Path("~/.config/pivot2/worker")
PYTHON_MIN = (3, 11, 4)


def config_dir() -> Path:
    return CONFIG_HOME.expanduser()


def _private_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    path.chmod(0o700)
    return path


def _private_file(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")
    path.chmod(0o600)


def _toml_text(server: str, name: str, executors: tuple[str, ...], state_dir: Path, gateway_url: str, token_file: Path, allowed_access: tuple[str, ...]) -> str:
    def q(v: str) -> str:
        return '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'
    lines = [
        f"server_url = {q(server)}", f"name = {q(name)}", f"state_dir = {q(str(state_dir))}",
        f"gateway_url = {q(gateway_url)}", f"gateway_token_file = {q(str(token_file))}",
        f"executors = [{', '.join(q(e) for e in executors)}]",
        f"allowed_access = [{', '.join(q(a) for a in allowed_access)}]",
        "heartbeat_interval_s = 5",
    ]
    return "\n".join(lines) + "\n"


def write_config(home: Path, *, server: str, name: str, executors: tuple[str, ...], gateway_url: str, allowed_access: tuple[str, ...]) -> Path:
    """`pivot2.toml` (0600) next to the 0600 gateway token file; re-running rewrites the same bytes."""
    state_dir = _private_dir(home / "state")
    token_file = home / "gateway-token"
    if not token_file.exists():
        _private_file(token_file, "")
    path = home / "pivot2.toml"
    _private_file(path, _toml_text(server=server, name=name, executors=executors, state_dir=state_dir,
                                   gateway_url=gateway_url, token_file=token_file, allowed_access=allowed_access))
    return path


def has_systemd_user() -> bool:
    """`systemd --user` is usable only when the system is booted with systemd and the user manager answers."""
    if not Path("/run/systemd/system").is_dir() or shutil.which("systemctl") is None:
        return False
    try:
        return subprocess.run(["systemctl", "--user", "is-system-running"], capture_output=True, text=True, timeout=3, check=False).returncode in (0, 1)
    except (OSError, subprocess.SubprocessError):
        return False


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except (ProcessLookupError, PermissionError):
        return False
    return True


def _kill_group(pid: int) -> None:
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(pid, sig)
        except (ProcessLookupError, PermissionError):
            return
        for _ in range(30):
            if not _pid_alive(pid):
                return
            time.sleep(0.05)


def _worker_env() -> dict[str, str]:
    """The daemon runs from wherever the package was unpacked, not from the shell that ran `setup`."""
    pkg_parent = str(Path(__file__).resolve().parents[1])
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(p for p in (pkg_parent, env.get("PYTHONPATH", "")) if p)
    return env


def _worker_cmd(config: Path) -> list[str]:
    return [sys.executable, "-m", "pivot_worker", "run", "--config", str(config)]


def _start_systemd(home: Path, config: Path) -> str:
    unit_dir = _private_dir(home / "systemd")
    unit = unit_dir / "pivot-worker.service"
    exec_start = " ".join(_worker_cmd(config))
    _private_file(unit, f"[Unit]\nDescription=Pivot2 Worker\n\n[Service]\nExecStart={exec_start}\nRestart=on-failure\n\n[Install]\nWantedBy=default.target\n")
    env = _worker_env()
    env["XDG_RUNTIME_DIR"] = os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    subprocess.run(["systemctl", "--user", "link", str(unit)], env=env, capture_output=True, timeout=10, check=False)
    subprocess.run(["systemctl", "--user", "daemon-reload"], env=env, capture_output=True, timeout=10, check=False)
    r = subprocess.run(["systemctl", "--user", "restart", "pivot-worker.service"], env=env, capture_output=True, text=True, timeout=20, check=False)
    if r.returncode != 0:
        raise RuntimeError(f"systemd --user restart failed: {r.stderr.strip()[:200]}")
    return "systemd --user"


def _start_nohup(home: Path, config: Path) -> str:
    pid_file, log_file = home / "worker.pid", home / "worker.log"
    if pid_file.is_file():
        try:
            _kill_group(int(pid_file.read_text(encoding="utf-8").strip()))
        except ValueError:
            pass
    with log_file.open("a", encoding="utf-8") as log:
        proc = subprocess.Popen(_worker_cmd(config), stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True, env=_worker_env())
    _private_file(pid_file, f"{proc.pid}\n")
    return "nohup + pid file"


def install_daemon(home: Path, config: Path) -> str:
    """One daemon, however this machine can run one; an existing one is replaced, never duplicated."""
    return _start_systemd(home, config) if has_systemd_user() else _start_nohup(home, config)


def daemon_alive(home: Path) -> bool:
    pid_file = home / "worker.pid"
    if pid_file.is_file():
        try:
            return _pid_alive(int(pid_file.read_text(encoding="utf-8").strip()))
        except ValueError:
            return False
    if has_systemd_user():
        return subprocess.run(["systemctl", "--user", "is-active", "--quiet", "pivot-worker.service"], capture_output=True, timeout=5, check=False).returncode == 0
    return False


def stop_daemon(home: Path) -> None:
    """Used by tests and by a re-run: nothing this setup started is left behind."""
    pid_file = home / "worker.pid"
    if pid_file.is_file():
        try:
            _kill_group(int(pid_file.read_text(encoding="utf-8").strip()))
        except ValueError:
            pass
        pid_file.unlink(missing_ok=True)


def enroll(home: Path, *, server: str, join_code: str, name: str, labels: dict[str, Any], capacity: int) -> tuple[str, str]:
    """Exchange the one-time join code for this machine's credential (0600); never printed."""
    client = WorkerHttpClient(server)
    wid, secret = client.enroll(join_code, name, labels, capacity)
    _private_file(home / "state" / "enrollment.json", json.dumps({"server_url": server, "worker_id": wid, "secret": secret}) + "\n")
    return wid, secret


def already_enrolled(home: Path, server: str) -> str:
    """The worker id an earlier run registered, unless the control plane now rejects its credential.

    An unreachable control plane keeps the existing credential: re-enrolling could not succeed either, and a
    join code is single-use, so a second `setup` must not spend one.
    """
    cred = home / "state" / "enrollment.json"
    if not cred.is_file():
        return ""
    data = json.loads(cred.read_text(encoding="utf-8"))
    wid, secret = str(data.get("worker_id") or ""), str(data.get("secret") or "")
    if not (wid and secret):
        return ""
    try:
        status = WorkerHttpClient(server, wid, secret).credential_status()
    except Exception:  # noqa: BLE001 - unreachable: keep what we have, `doctor` reports it
        return wid
    return "" if status in (401, 403) else wid


def setup(*, server: str, join_code: str, name: str, executors: tuple[str, ...], gateway_url: str = DEFAULT_GATEWAY_URL,
          allowed_access: tuple[str, ...] = ("readonly",), home: Path | None = None, start: bool = True) -> dict[str, Any]:
    """Write config, enroll if needed, start the daemon. Returns a report with no secret in it."""
    if sys.version_info < PYTHON_MIN:
        raise RuntimeError(f"python >= {'.'.join(map(str, PYTHON_MIN))} required")
    home = _private_dir(home or config_dir())
    config = write_config(home, server=server, name=name, executors=executors, gateway_url=gateway_url, allowed_access=allowed_access)
    wid = already_enrolled(home, server)
    enrolled = bool(wid)
    if not wid:
        wid, _ = enroll(home, server=server, join_code=join_code, name=name, labels={"os": "linux", "git": "1"}, capacity=1)
    daemon = install_daemon(home, config) if start else "not started"
    return {"worker_id": wid, "enrolled_now": not enrolled, "config": str(config), "state_dir": str(home / "state"), "daemon": daemon,
            "executors": list(executors), "allowed_access": list(allowed_access), "gateway_url": gateway_url}

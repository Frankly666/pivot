#!/usr/bin/env python3
"""Publish the checked-out Pivot2 tree to the single live production slot.

This is the local production entry point used by the CVM. It builds once, stages
an immutable slot, switches one symlink, restarts the existing service and
performs real HTTP and Worker checks. Any failed check switches the symlink back
and restarts the previous slot before returning a failure.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import shlex
import signal
import subprocess
import sys
import tempfile
import time
from urllib.request import Request, urlopen
from urllib.error import HTTPError


ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / ".artifacts" / "production"
SLOTS = RUN / "releases"
CURRENT = RUN / "current"
LOCK = RUN / "release.lock"
SERVER_PID = ROOT / ".artifacts" / "local-stack" / "8441.pid"
WORKER_PID = ROOT / ".artifacts" / "local-stack" / "worker.pid"
PORT = int(os.environ.get("PIVOT_PORT", "8441"))
BASE = f"http://127.0.0.1:{PORT}"


def run(command: list[str], *, cwd: Path = ROOT, env: dict[str, str] | None = None,
        timeout: int = 1800) -> str:
    result = subprocess.run(command, cwd=cwd, env=env, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            timeout=timeout, check=False)
    if result.returncode:
        raise RuntimeError(f"command failed ({result.returncode}): {' '.join(command)}\n{result.stdout[-4000:]}")
    return result.stdout


def read_pid(path: Path) -> int | None:
    try:
        pid = int(path.read_text().strip())
    except (FileNotFoundError, ValueError):
        return None
    try:
        os.kill(pid, 0)
    except OSError:
        return None
    return pid


def stop_group(path: Path) -> None:
    pid = read_pid(path)
    if pid is None:
        path.unlink(missing_ok=True)
        return
    try:
        os.killpg(pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if read_pid(path) is None:
            path.unlink(missing_ok=True)
            return
        time.sleep(.2)
    try:
        os.killpg(pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    path.unlink(missing_ok=True)


def capture_environment(pid_path: Path) -> dict[str, str]:
    pid = read_pid(pid_path)
    env = os.environ.copy()
    if pid is not None:
        try:
            raw = Path(f"/proc/{pid}/environ").read_bytes().split(b"\0")
        except OSError as exc:
            raise RuntimeError("cannot read the current service environment") from exc
        for item in raw:
            if b"=" not in item:
                continue
            key, value = item.split(b"=", 1)
            key = key.decode("utf-8", "ignore")
            if key.startswith("PIVOT_") or key in {"PATH", "HOME", "XDG_RUNTIME_DIR"}:
                env[key] = value.decode("utf-8", "surrogateescape")
    # The resident stack keeps the approved model credentials in a 0600 env
    # file. Read it as assignments instead of sourcing arbitrary shell code.
    candidates = []
    configured = os.environ.get("PIVOT_PRODUCTION_ENV_FILE")
    if configured:
        candidates.append(Path(configured).expanduser())
    candidates.extend((Path.home() / ".config/pivot2/local-stack.env",
                       ROOT / ".artifacts/production/environment"))
    configured_values: dict[str, str] = {}
    for path in candidates:
        try:
            if not path.is_file() or path.stat().st_mode & 0o077:
                continue
            for line in path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, raw = line.split("=", 1)
                if key.startswith("PIVOT_"):
                    try:
                        value = shlex.split(raw, comments=False)[0] if raw else ""
                        configured_values[key] = value
                        if key not in env:
                            env[key] = value
                    except ValueError:
                        continue
        except OSError:
            continue

    # The production CVM's approved database is the local pgdata_dev socket.
    # Never fall back to a developer TCP default when that socket exists.
    pgdata = ROOT / ".artifacts/pgdata_dev"
    if pgdata.joinpath("postmaster.pid").is_file() and not os.environ.get("PIVOT_PRODUCTION_DATABASE_URL"):
        env["PIVOT_DATABASE_URL"] = (
            "postgresql+psycopg://postgres:@/pivot2_dev?host=" + str(pgdata)
        )
    elif os.environ.get("PIVOT_PRODUCTION_DATABASE_URL"):
        env["PIVOT_DATABASE_URL"] = os.environ["PIVOT_PRODUCTION_DATABASE_URL"]
    # The production profile may intentionally select the already-running
    # official Magpie pair while the previous process still points at a test
    # pair. These are endpoints, not credentials, and are kept in the
    # administrator-owned 0600 env file.
    for key in ("PIVOT_MAGPIE_URL", "PIVOT_MODEL_CONSOLE_BACKEND",
                "PIVOT_MODEL_CONSOLE_MODE", "PIVOT_MODEL_CONSOLE_URL"):
        if configured_values.get(key):
            env[key] = configured_values[key]
    return env


def wait_http(path: str, expected: int = 200, timeout: int = 45) -> bytes:
    deadline = time.monotonic() + timeout
    last = "unreachable"
    while time.monotonic() < deadline:
        try:
            with urlopen(Request(BASE + path, headers={"Accept": "application/json"}), timeout=3) as response:
                body = response.read(2 * 1024 * 1024)
                if response.status == expected:
                    return body
                last = f"HTTP {response.status}"
        except Exception as exc:  # network transitions during restart are expected
            last = type(exc).__name__
        time.sleep(.4)
    raise RuntimeError(f"{path} did not return {expected}: {last}")


def real_checks() -> dict[str, object]:
    health = json.loads(wait_http("/api/health"))
    if health.get("ok") is not True or health.get("contract") != "pivot2":
        raise RuntimeError(f"health contract failed: {health}")
    identity = json.loads((CURRENT.resolve() / "production-release.json").read_text())
    for field in ("version", "build_id", "commit_sha"):
        if health.get(field) != identity.get(field):
            raise RuntimeError(f"health release identity mismatch for {field}")
    snapshot = json.loads(wait_http("/api/v1/user/snapshot"))
    workers = json.loads(wait_http("/api/v1/user/workers"))
    now = time.time()
    online = [row for row in workers if not row.get("revoked") and not row.get("paused")
              and row.get("last_seen_at") and now - _timestamp(row["last_seen_at"]) <= 120]
    if not online:
        raise RuntimeError("no real Worker heartbeat is visible after restart")
    routes = {}
    for name in ("navigation", "schedules", "capabilities", "daily"):
        try:
            with urlopen(BASE + "/api/v1/user/" + name, timeout=5) as response:
                routes[name] = response.status
        except HTTPError as exc:
            routes[name] = exc.code
        except Exception as exc:
            routes[name] = type(exc).__name__
    # navigation and schedules are owner-protected by design. Their direct
    # unauthenticated response proves the route exists and the auth boundary
    # is active. capabilities and daily are readable public projections.
    expected = {"navigation": {200, 403}, "schedules": {200, 403},
                "capabilities": {200}, "daily": {200}}
    if any(routes[name] not in expected[name] for name in routes):
        raise RuntimeError(f"real UI route check failed: {routes}")
    return {"health": health, "snapshot_session": snapshot.get("session_id"),
            "workers": len(workers), "online_workers": len(online), "routes": routes}


def _timestamp(value: str) -> float:
    from datetime import datetime
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


def stage(source: Path, destination: Path) -> None:
    destination.mkdir(parents=True)
    run(["rsync", "-a", "--delete", "--exclude=.git", "--exclude=.venv",
         "--exclude=node_modules", "--exclude=.artifacts", f"{source}/", f"{destination}/"], timeout=600)


def _make_web_readable(slot: Path) -> None:
    """Grant the shared Nginx reader traversal without making source writable."""
    for directory in (slot, slot / "frontend", slot / "frontend/dist", slot / "frontend/dist/assets"):
        if directory.exists():
            directory.chmod(0o755)
    dist = slot / "frontend/dist"
    if dist.is_dir():
        for path in dist.rglob("*"):
            if path.is_dir():
                path.chmod(0o755)
            elif path.is_file():
                path.chmod(0o644)


def atomic_link(target: Path) -> None:
    temporary = RUN / f".current-{os.getpid()}"
    temporary.unlink(missing_ok=True)
    temporary.symlink_to(target)
    os.replace(temporary, CURRENT)


def start(slot: Path, env: dict[str, str]) -> None:
    RUN.mkdir(mode=0o700, parents=True, exist_ok=True)
    log = RUN / "production.log"
    with log.open("ab") as stream:
        server = subprocess.Popen(
            [str(ROOT / ".venv/bin/python"), "-u", "-m", "pivot_app.main"],
            cwd=slot, env={**env, "PYTHONPATH": str(slot)}, stdout=stream, stderr=subprocess.STDOUT,
            start_new_session=True)
    SERVER_PID.parent.mkdir(parents=True, exist_ok=True)
    SERVER_PID.write_text(str(server.pid) + "\n")
    wait_http("/api/health")
    worker_cfg = ROOT / ".artifacts/m1/worker-8441/pivot2.toml"
    with log.open("ab") as stream:
        worker = subprocess.Popen(
            [str(ROOT / ".venv/bin/python"), "-u", "-m", "pivot_worker", "run", "--config", str(worker_cfg)],
            cwd=slot, env={**env, "PYTHONPATH": str(slot)}, stdout=stream, stderr=subprocess.STDOUT,
            start_new_session=True)
    WORKER_PID.write_text(str(worker.pid) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-tests", action="store_true", help="only for a previously recorded gate")
    args = parser.parse_args()
    RUN.mkdir(mode=0o700, parents=True, exist_ok=True)
    SLOTS.mkdir(mode=0o700, parents=True, exist_ok=True)
    with LOCK.open("a+") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        if run(["git", "status", "--porcelain", "--untracked-files=no"]).strip():
            raise RuntimeError("worktree is dirty")
        commit = run(["git", "rev-parse", "HEAD"]).strip()
        env = capture_environment(SERVER_PID)
        previous = CURRENT.resolve() if CURRENT.is_symlink() else None
        if previous is None:
            previous = SLOTS / ("baseline-" + commit[:12])
            if not previous.exists():
                stage(ROOT, previous)
            atomic_link(previous)
        if not args.skip_tests:
            run(["npm", "--prefix", "frontend", "run", "typecheck"], timeout=600)
            run(["npm", "--prefix", "frontend", "test", "--", "--run"], timeout=1800)
            run(["npm", "--prefix", "frontend", "run", "build"], timeout=900)
        version = "2.0." + time.strftime("%Y%m%d%H%M", time.gmtime())
        with tempfile.TemporaryDirectory(prefix="pivot-release-", dir=str(SLOTS)) as temporary:
            candidate = Path(temporary) / commit
            stage(ROOT, candidate)
            digest = hashlib.sha256((candidate / "frontend/dist/index.html").read_bytes()).hexdigest()
            metadata = {"version": version, "build_id": commit, "commit_sha": commit,
                        "artifact_sha256": digest,
                        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                        "channel": "production"}
            (candidate / "production-release.json").write_text(json.dumps(metadata, sort_keys=True) + "\n")
            _make_web_readable(candidate)
            final = SLOTS / commit
            if final.exists():
                raise RuntimeError(f"immutable build already exists: {commit}")
            os.replace(candidate, final)
        stop_group(WORKER_PID)
        stop_group(SERVER_PID)
        try:
            atomic_link(final)
            start(final, env)
            evidence = real_checks()
        except Exception:
            stop_group(WORKER_PID)
            stop_group(SERVER_PID)
            if previous is not None:
                atomic_link(previous)
                start(previous, env)
            raise
        (RUN / "status.json").write_text(json.dumps({**metadata, **evidence}, sort_keys=True) + "\n")
        print(json.dumps({**metadata, **evidence}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"production release stopped: {exc}", file=sys.stderr)
        raise SystemExit(2)

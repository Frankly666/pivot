"""Own only processes launched from this worktree. Never signal a port or an unverified PID."""

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import psutil

from scripts.dev import API, HOST, LOG, ORIGIN, PY, ROOT, RUN, WEB, available, healthy, isolated_env, login

STATE = RUN / "processes.json"


def identity(pid):
    process = psutil.Process(pid)
    return {"pid": pid, "born": process.create_time(), "cwd": process.cwd()}


def owned(record, *, group=None):
    try:
        pid = record["pid"]
        if (record["cwd"] not in {str(ROOT), str(WEB)} or os.getpgid(pid) != (group or pid)
                or record != identity(pid)):
            return None
        process = psutil.Process(pid)
        args = process.cmdline()[1:]
        if group:
            return process if args[-1:] == ["--multiprocessing-fork"] else None
        if (args == ["-m", "scripts.dev_server", "--dev"]
                or args[:4] == ["-m", "pivot_worker", "run", "--config"]
                or args[:1] == ["node_modules/vite/bin/vite.js"]):
            return process
    except (psutil.Error, ProcessLookupError):
        pass
    return None


def save(path, record):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(record))
    tmp.replace(path)


def spawn(state, name, command, cwd):
    env = isolated_env() if name == "vite" else None
    with LOG.open("ab") as output:
        process = subprocess.Popen(command, cwd=cwd, env=env, start_new_session=True, stdin=subprocess.DEVNULL,
                                   stdout=output, stderr=subprocess.STDOUT)
    try:
        state[name] = identity(process.pid)
        save(STATE, state)
    except BaseException:
        process.terminate()
        raise


def terminate(process):
    if process:
        try:
            process.terminate()
            process.wait(12)
        except psutil.NoSuchProcess:
            pass
        except psutil.TimeoutExpired:
            raise SystemExit(f"Service still shutting down. Check {LOG.relative_to(ROOT)}")


def stop(state):
    for record in reversed(state.values()):
        terminate(owned(record))
    # An uncatchable reloader crash can leave both the serving child and
    # pgserver's reference-count entry alive. Only reap this exact instance.
    child = RUN / "asgi.json"
    if "api" in state:
        pid = state["api"]["pid"]
        if child.exists():
            terminate(owned(json.loads(child.read_text()), group=pid))
        data = RUN / "pg"
        handles = data / ".handle_pids.json"
        if (not psutil.pid_exists(pid) and handles.exists()
                and json.loads(handles.read_text()) == [pid]):
            from pgserver import pg_ctl

            marker = data / "postmaster.pid"
            if marker.exists():
                pg = psutil.Process(int(marker.read_text().splitlines()[0]))
                if pg.name() != "postgres" or pg.cmdline()[1:3] != ["-D", str(data)]:
                    raise SystemExit("Unrecognized PostgreSQL instance. Refusing to stop it")
                pg_ctl(["-w", "stop"], pgdata=data)
            handles.unlink()
    STATE.unlink(missing_ok=True)
    print("Stopped local stack. Data retained in .artifacts/dev")


def start(state, worker):
    for port in (8441, 4174):
        if not available(port):
            raise SystemExit(f"{HOST}:{port} already occupied. No unrelated service was stopped")
    (RUN / "login.sock").unlink(missing_ok=True)
    try:
        spawn(state, "api", [PY, "-m", "scripts.dev_server", "--dev"], ROOT)
        spawn(state, "vite", ["node", "node_modules/vite/bin/vite.js", "--host", HOST,
                              "--port", "4174", "--strictPort"], WEB)
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline and all(map(owned, state.values())):
            if (RUN / "login.sock").is_socket() and healthy():
                if worker:
                    spawn(state, "worker", [PY, "-m", "pivot_worker", "run", "--config", worker], ROOT)
                return
            time.sleep(.15)
        raise SystemExit(f"Startup failed. Check {LOG.relative_to(ROOT)}")
    except BaseException:
        stop(state)
        raise


def database_status():
    from pgserver.utils import PostmasterInfo
    import psycopg

    data = RUN / "pg"
    try:
        info = PostmasterInfo.read_from_pgdata(data)
        if not info or info.pgdata != data or not info.socket_dir or info.hostname:
            return False
        with psycopg.connect(info.get_uri(database="pivot2_dev"), connect_timeout=2) as conn:
            revision, = conn.execute("SELECT version_num FROM alembic_version").fetchone()
            count, = conn.execute(
                "SELECT count(*) FROM workers WHERE NOT revoked AND NOT paused "
                "AND last_seen_at > now() - interval '90 seconds'"
            ).fetchone()
        print(f"PostgreSQL ready, migration {revision}, active Worker heartbeats in 90s: {count}")
        return True
    except (OSError, psycopg.Error, ValueError, TypeError):
        return False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["status", "dev", "login", "stop"])
    parser.add_argument("--open", action="store_true", dest="open_browser")
    parser.add_argument("--models", action="store_true", help="use approved local Magpie environment")
    parser.add_argument("--worker", type=Path, help="existing enrolled read-only local Worker config")
    args = parser.parse_args()
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    if args.action == "stop":
        stop(state)
        return 0
    running = False
    deadline = time.monotonic() + 4
    while state and all(map(owned, state.values())):
        if healthy():
            running = True
            break
        if time.monotonic() >= deadline:
            break
        time.sleep(.15)
    if args.action == "status":
        print("API via Vite:", "healthy" if running else "not running",
              "Worker:", "process running" if "worker" in state and owned(state["worker"]) else "off")
        if running:
            if database_status():
                return 0
            print("Local database unavailable. Inspect .artifacts/dev/stack.log")
            return 1
        return int(bool(state) or not available(8441) or not available(4174))
    if args.action == "login" and not running:
        raise SystemExit("Start ./pivot dev first")
    if args.models:
        from pivot_app.local_worker import target_gateway
        try:
            target_gateway(os.environ["PIVOT_MAGPIE_URL"])
        except ValueError:
            raise SystemExit("Use only an approved loopback gateway") from None
    if args.worker:
        from pivot_worker.cli import _with_enrollment
        from pivot_worker.config import WorkerConfig
        cfg = _with_enrollment(WorkerConfig.from_env_and_toml(args.worker))
        if (not args.worker.is_file() or cfg.server_url != API or not cfg.readonly_only
                or not cfg.worker_id or not cfg.secret):
            raise SystemExit("Expected an enrolled read-only Worker for the local API")
    if not running:
        if state:
            stop(state)
        start({}, args.worker)
    elif args.worker or args.models:
        raise SystemExit("Run ./pivot stop before changing Worker or model settings")
    print(f"{ORIGIN}/pivot2/ ready. Use ./pivot login to sign in")
    if args.open_browser or args.action == "login":
        login()
    return 0


if __name__ == "__main__":
    sys.exit(main())

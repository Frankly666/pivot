"""CLI entry for pivot-worker (enroll / run / setup / doctor)."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from pivot_worker import doctor as doctor_mod
from pivot_worker import onboard
from pivot_worker.config import DEFAULT_GATEWAY_URL, WorkerConfig
from pivot_worker.host import WorkerHost
from pivot_worker.procguard import install_signal_kill
from pivot_worker.protocol import WorkerHttpClient


def _enroll(server: str, join_code: str, name: str, state_dir: Path | None) -> int:
    cli = WorkerHttpClient(server)
    wid, sec = cli.enroll(join_code, name, {"os": "linux"}, 2)
    # The secret goes to a 0600 file, never to stdout or the process arguments.
    target = (state_dir or Path(".pivot-worker")).resolve()
    target.mkdir(parents=True, exist_ok=True)
    target.chmod(0o700)
    path = target / "enrollment.json"
    path.write_text(json.dumps({"server_url": server, "worker_id": wid, "secret": sec}) + "\n", encoding="utf-8")
    path.chmod(0o600)
    print(f"enrolled worker_id={wid} credential_file={path}")
    return 0


def _run(config: Path | None, once: bool) -> int:
    cfg = WorkerConfig.from_env_and_toml(config).with_enrollment()
    if not cfg.worker_id or not cfg.secret:
        print("worker not enrolled: run `python -m pivot_worker enroll` first", file=sys.stderr)
        return 2
    host = WorkerHost(cfg)
    print(f"worker {cfg.name} ({cfg.worker_id}) -> {cfg.server_url} readonly_only={cfg.readonly_only} executors={sorted(host.executors)}", flush=True)
    # A previous Worker may have been killed without a chance to clean up; reap only what is provably its own.
    for r in host.reap_orphans():
        print(f"orphan job={r['job_id']} pgid={r['pgid']} -> {r['outcome']}", flush=True)
    if once:
        try:
            host.run_once(wait_s=0)
        finally:
            host.kill_children()
        return 0
    # A SIGTERM / SIGINT must take every executor process group down with it, then leave.
    restore = install_signal_kill(host.children, log=lambda line: print(line, flush=True))
    try:
        while True:
            try:
                worked = host.run_once(wait_s=20)
            except Exception as exc:  # noqa: BLE001 - an unreachable control plane must not kill the resident Worker
                print(f"claim failed: {type(exc).__name__}", flush=True)
                worked = False
            if not worked:
                time.sleep(1.0)
    except SystemExit:
        pass
    finally:
        host.kill_children()
        restore()
    return 0


def _setup(args: argparse.Namespace) -> int:
    report = onboard.setup(
        server=args.server.rstrip("/"), join_code=args.join_code, name=args.name,
        executors=tuple(e.strip() for e in args.executors.split(",") if e.strip()),
        gateway_url=args.gateway_url.rstrip("/"), allowed_access=tuple(a.strip() for a in args.allowed_access.split(",") if a.strip()),
        home=Path(args.home).expanduser() if args.home else None, start=not args.no_start,
    )
    print(f"worker_id={report['worker_id']} enrolled_now={report['enrolled_now']} daemon={report['daemon']}")
    print(f"config={report['config']} executors={','.join(report['executors'])} allowed_access={','.join(report['allowed_access'])}")
    return 0


def _doctor(args: argparse.Namespace) -> int:
    home = Path(args.home).expanduser() if args.home else onboard.config_dir()
    cfg = WorkerConfig.from_env_and_toml(Path(args.config) if args.config else home / "pivot2.toml").with_enrollment()
    code, text = doctor_mod.doctor_report(cfg, home=home, as_json=args.json)
    print(text)
    return code


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pivot-worker")
    sub = parser.add_subparsers(dest="cmd")
    en = sub.add_parser("enroll")
    en.add_argument("--server", default="http://127.0.0.1:8441")
    en.add_argument("--join-code", required=True)
    en.add_argument("--name", default="worker-local")
    en.add_argument("--state-dir", type=Path, default=None)
    run_p = sub.add_parser("run")
    run_p.add_argument("--config", type=Path, default=None)
    run_p.add_argument("--once", action="store_true")
    st = sub.add_parser("setup")
    st.add_argument("--server", default="http://127.0.0.1:8441")
    st.add_argument("--join-code", required=True)
    st.add_argument("--name", default="worker-local")
    st.add_argument("--executors", default="claude-code")
    st.add_argument("--gateway-url", default=DEFAULT_GATEWAY_URL)
    st.add_argument("--allowed-access", default="readonly")
    st.add_argument("--home", default="")
    st.add_argument("--no-start", action="store_true")
    dr = sub.add_parser("doctor")
    dr.add_argument("--config", default="")
    dr.add_argument("--home", default="")
    dr.add_argument("--json", action="store_true")
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])

    if args.cmd == "enroll":
        return _enroll(args.server, args.join_code, args.name, args.state_dir)
    if args.cmd == "run":
        return _run(args.config, args.once)
    if args.cmd == "setup":
        return _setup(args)
    if args.cmd == "doctor":
        return _doctor(args)
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

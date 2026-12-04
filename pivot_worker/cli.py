"""CLI entry for pivot-worker (enroll / run)."""

from __future__ import annotations

import argparse
import signal
import sys
import time
from pathlib import Path

from pivot_worker.config import WorkerConfig
from pivot_worker.host import WorkerHost
from pivot_worker.protocol import WorkerHttpClient


def _enroll(server: str, join_code: str, name: str, state_dir: Path | None) -> int:
    cli = WorkerHttpClient(server)
    wid, sec = cli.enroll(join_code, name, {"os": "linux"}, 2)
    # The secret goes to a 0600 file, never to stdout or the process arguments.
    target = (state_dir or Path(".pivot-worker")).resolve()
    target.mkdir(parents=True, exist_ok=True)
    target.chmod(0o700)
    path = target / "enrollment.json"
    path.write_text(f'{{"server_url": "{server}", "worker_id": "{wid}", "secret": "{sec}"}}\n', encoding="utf-8")
    path.chmod(0o600)
    print(f"enrolled worker_id={wid} credential_file={path}")
    return 0


def _run(config: Path | None, once: bool) -> int:
    cfg = WorkerConfig.from_env_and_toml(config)
    if not cfg.worker_id or not cfg.secret:
        print("worker not enrolled: run `pivot-worker enroll` first or set worker_id/secret", file=sys.stderr)
        return 2
    host = WorkerHost(cfg)
    print(f"worker {cfg.name} ({cfg.worker_id}) -> {cfg.server_url} readonly_only={cfg.readonly_only} executors={sorted(host.executors)}", flush=True)
    if once:
        host.run_once(wait_s=0)
        return 0
    running = True

    def _stop(_signum: int, _frame: object) -> None:
        nonlocal running
        running = False

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    while running:
        try:
            worked = host.run_once(wait_s=20)
        except Exception as exc:  # noqa: BLE001 - an unreachable control plane must not kill the resident Worker
            print(f"claim failed: {type(exc).__name__}", flush=True)
            worked = False
        if not worked:
            time.sleep(1.0)
    return 0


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
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])

    if args.cmd == "enroll":
        return _enroll(args.server, args.join_code, args.name, args.state_dir)
    if args.cmd == "run":
        return _run(args.config, args.once)
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

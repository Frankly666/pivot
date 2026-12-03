"""CLI entry for pivot-worker (enroll / run)."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from pivot_worker.config import WorkerConfig
from pivot_worker.host import WorkerHost
from pivot_worker.protocol import WorkerHttpClient


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pivot-worker")
    sub = parser.add_subparsers(dest="cmd")
    en = sub.add_parser("enroll")
    en.add_argument("--server", default="http://127.0.0.1:8441")
    en.add_argument("--join-code", required=True)
    en.add_argument("--name", default="worker-local")
    run_p = sub.add_parser("run")
    run_p.add_argument("--config", type=Path, default=None)
    run_p.add_argument("--once", action="store_true")
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])

    if args.cmd == "enroll":
        cli = WorkerHttpClient(args.server)
        wid, sec = cli.enroll(args.join_code, args.name, {"os": "linux"}, 2)
        print(f"enrolled worker_id={wid} secret={sec}")
        return 0
    if args.cmd == "run":
        cfg = WorkerConfig.from_env_and_toml(args.config)
        host = WorkerHost(cfg)
        if args.once:
            host.run_once(wait_s=0)
            return 0
        while True:
            worked = host.run_once(wait_s=20)
            if not worked:
                time.sleep(1.0)
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

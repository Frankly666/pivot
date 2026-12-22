"""30-minute real-PG stability loop: repeated claim/ingest/expire/project with invariants."""
from __future__ import annotations

import argparse
import json
import sys
import time
import traceback
from datetime import timedelta
from pathlib import Path

import pgserver
import psycopg
from alembic import command
from alembic.config import Config
from sqlalchemy import func, select

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from pivot_ledger import Ledger, TaskSpec, WorkerEventKind, WorkerEventV2, schema as S
from pivot_ledger.types import utcnow


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--minutes", type=float, default=31)
    parser.add_argument("--pgdata", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    server = pgserver.get_server(Path(args.pgdata), cleanup_mode="delete")
    admin = server.get_uri()
    with psycopg.connect(admin, autocommit=True) as conn:
        conn.execute('DROP DATABASE IF EXISTS "qa_stability" WITH (FORCE)')
        conn.execute('CREATE DATABASE "qa_stability"')
    dsn = server.get_uri(database="qa_stability").replace("postgresql://", "postgresql+psycopg://", 1)
    cfg = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", dsn)
    command.upgrade(cfg, "head")
    ledger = Ledger(dsn, pool_size=8)
    worker = ledger.enroll(ledger.create_join_code(ttl_s=36000, uses=10), "stable",
                           {"os": "linux", "git": "1", "executor:claude-code": "1",
                            "coordinator_v1": True}, 4).worker_id
    deadline = time.monotonic() + args.minutes * 60
    cycles, errors, samples = 0, [], []
    try:
        while time.monotonic() < deadline:
            start = time.perf_counter()
            try:
                key = f"st_{cycles:08d}"
                ledger.create_task(key, TaskSpec("稳定", "合成目标", "research", access="readonly"))
                claim = ledger.claim_job(worker, 1)
                if claim.job_id:
                    ev = WorkerEventV2(event_id="evt_" + key, job_id=claim.job_id,
                                       fencing_token=claim.envelope["fencing_token"],
                                       kind=WorkerEventKind.COMPLETED, occurred_at=utcnow(),
                                       summary="已完成合成核对", detail={"headline": "已完成合成核对",
                                                                    "points": ["实测"], "risks": [],
                                                                    "changed_files": 1},
                                       lease_token=claim.lease_token)
                    ledger.ingest_event(worker, ev)
                ledger.expire()
                ledger.project("user:primary")
                with ledger.readonly() as db:
                    leased = db.scalar(select(func.count()).select_from(S.Job).where(S.Job.state == "leased"))
                    stuck = db.scalar(select(func.count()).select_from(S.Task).where(S.Task.state == "working"))
                    assert leased == 0, ("leased", leased)
                    assert stuck == 0, ("stuck", stuck)
                cycles += 1
                samples.append((time.perf_counter() - start) * 1000)
                if cycles % 200 == 0:
                    print(json.dumps({"cycles": cycles, "elapsed_s": round(time.monotonic() - (deadline - args.minutes * 60), 1),
                                      "p50_ms": sorted(samples[-200:])[100]}), flush=True)
            except Exception:
                errors.append(traceback.format_exc()[-600:])
                if len(errors) > 5:
                    break
            time.sleep(0.05)
    finally:
        with ledger.readonly() as db:
            rows = {"tasks": db.scalar(select(func.count()).select_from(S.Task)),
                    "jobs": db.scalar(select(func.count()).select_from(S.Job)),
                    "events": db.scalar(select(func.count()).select_from(S.Event)),
                    "leased": db.scalar(select(func.count()).select_from(S.Job).where(S.Job.state == "leased")),
                    "stuck": db.scalar(select(func.count()).select_from(S.Task).where(S.Task.state == "working"))}
        result = {"minutes_requested": args.minutes, "elapsed_seconds": round(args.minutes * 60 - max(0, deadline - time.monotonic()), 2),
                  "cycles": cycles, "errors": errors, "rows": rows,
                  "p50_ms": sorted(samples)[len(samples) // 2] if samples else None,
                  "p95_ms": sorted(samples)[int(len(samples) * .95)] if samples else None,
                  "p99_ms": sorted(samples)[min(len(samples) - 1, int(len(samples) * .99))] if samples else None,
                  "throughput_cycles_per_s": round(cycles / max(1, args.minutes * 60 - max(0, deadline - time.monotonic())), 3)}
        Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
        print(json.dumps(result, ensure_ascii=False), flush=True)
        ledger.dispose()
        server.cleanup()


if __name__ == "__main__":
    main()

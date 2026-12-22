"""Isolated claim latency probe with SQL timing (real PG), A/B identical seed."""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from sqlalchemy import event

from tests.qa_kernel.perf_harness import counter, make_database, seed
from pivot_ledger import Ledger
import pgserver


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--messages", type=int, default=10000)
    ap.add_argument("--tasks", type=int, default=1000)
    ap.add_argument("--repeat", type=int, default=30)
    ap.add_argument("--pgdata", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    server = pgserver.get_server(Path(args.pgdata), cleanup_mode="delete")
    dsn = make_database(server, "qa_claim")
    ledger = Ledger(dsn, pool_size=8)
    sql = counter(ledger)
    worker = seed(ledger, args.messages, args.tasks)
    samples, sqls = [], []
    for i in range(args.repeat):
        before = sql["n"]
        start = time.perf_counter()
        result = ledger.claim_job(worker, 1)
        samples.append((time.perf_counter() - start) * 1000)
        sqls.append(sql["n"] - before)
        if not result.job_id:
            print("no job at", i, flush=True)
            break
    samples.sort()
    out = {"scale": {"messages": args.messages, "tasks": args.tasks}, "repeat": len(samples),
           "p50_ms": round(samples[len(samples) // 2], 3),
           "p95_ms": round(samples[min(len(samples) - 1, int(len(samples) * .95))], 3),
           "p99_ms": round(samples[min(len(samples) - 1, int(len(samples) * .99))], 3),
           "mean_ms": round(statistics.mean(samples), 3), "sql_per_op": round(statistics.mean(sqls), 2),
           "raw_ms": [round(x, 3) for x in samples]}
    Path(args.out).write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps(out), flush=True)
    ledger.dispose()
    server.cleanup()


if __name__ == "__main__":
    main()

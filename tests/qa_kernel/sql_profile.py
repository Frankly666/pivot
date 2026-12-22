"""Per-statement timing for one claim_job on real PG (diagnostic, not a benchmark)."""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from sqlalchemy import event

import pgserver
from pivot_ledger import Ledger
from tests.qa_kernel.perf_harness import make_database, seed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tasks", type=int, default=1000)
    ap.add_argument("--pgdata", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    server = pgserver.get_server(Path(args.pgdata), cleanup_mode="delete")
    dsn = make_database(server, "qa_sqlprofile")
    ledger = Ledger(dsn, pool_size=8)
    worker = seed(ledger, 10000, args.tasks)
    rows = []

    def before(conn, cursor, statement, parameters, context, executemany):
        rows.append([statement[:180].replace("\n", " "), time.perf_counter()])

    def after(conn, cursor, statement, parameters, context, executemany):
        rows[-1].append((time.perf_counter() - rows[-1][1]) * 1000)

    event.listen(ledger._engine, "before_cursor_execute", before)
    event.listen(ledger._engine, "after_cursor_execute", after)
    ledger.claim_job(worker, 1)
    Path(args.out).write_text(json.dumps([{"sql": r[0], "ms": round(r[2], 3)} for r in rows if len(r) > 2],
                                        ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(sorted([(round(r[2], 2), r[0][:100]) for r in rows if len(r) > 2], reverse=True)[:6],
                     ensure_ascii=False), flush=True)
    ledger.dispose()
    server.cleanup()


if __name__ == "__main__":
    main()

"""Real-PostgreSQL A/B performance harness. Generates only synthetic data."""
from __future__ import annotations

import argparse
import gc
import json
import os
import statistics
import sys
import time
from datetime import timedelta
from pathlib import Path

import pgserver
import psycopg
from alembic import command
from alembic.config import Config
from sqlalchemy import event, func, select, text

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from pivot_ledger import Ledger, TaskSpec, schema as S
from pivot_ledger.types import utcnow


def make_database(server, name):
    admin = server.get_uri()
    with psycopg.connect(admin, autocommit=True) as conn:
        conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        conn.execute(f'CREATE DATABASE "{name}"')
    dsn = server.get_uri(database=name).replace("postgresql://", "postgresql+psycopg://", 1)
    cfg = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", dsn)
    command.upgrade(cfg, "head")
    return dsn


def seed(ledger, messages, tasks):
    worker = ledger.enroll(ledger.create_join_code(ttl_s=36000, uses=10), "perf",
                           {"os": "linux", "git": "1", "executor:claude-code": "1",
                            "coordinator_v1": True}, 1000).worker_id
    with ledger._tx() as db:
        now = utcnow()
        db.add(S.Session(session_id="user:primary", channel="web", created_at=now, updated_at=now))
        for i in range(messages):
            db.add(S.Message(id=f"msg_{i:09d}", session_id="user:primary", channel="web",
                             client_message_id=f"cli_{i:09d}", role="user", text="合成消息",
                             status="done", created_at=now - timedelta(seconds=messages - i)))
        db.flush()
        for i in range(tasks):
            db.add(S.Task(id=f"tsk_{i:09d}", session_id="user:primary", state="queued",
                          plugin="research", access="readonly", priority=i % 4, goal="合成目标",
                          iteration=1, artifacts=[], created_at=now, updated_at=now))
        db.flush()
        for i in range(tasks):
            db.add(S.Job(id=f"job_{i:09d}", task_id=f"tsk_{i:09d}", iteration=1, state="pending",
                         envelope={"goal": "合成目标", "executor": "claude-code"}, requires=[],
                         idempotency_key=f"perf:{i}", slot_key=f"perf:{i}",
                         available_at=now, created_at=now, updated_at=now))
    return worker


def counter(ledger):
    seen = {"n": 0}

    def on_sql(conn, cursor, statement, parameters, context, executemany):
        seen["n"] += 1

    event.listen(ledger._engine, "before_cursor_execute", on_sql)
    return seen


def measure(fn, repeat, counter):
    samples, sql_counts = [], []
    for _ in range(repeat):
        before = counter["n"]
        start = time.perf_counter()
        fn()
        samples.append((time.perf_counter() - start) * 1000)
        sql_counts.append(counter["n"] - before)
    samples.sort()
    return {"n": repeat, "p50_ms": round(samples[len(samples) // 2], 4),
            "p95_ms": round(samples[min(len(samples) - 1, int(len(samples) * .95))], 4),
            "p99_ms": round(samples[min(len(samples) - 1, int(len(samples) * .99))], 4),
            "mean_ms": round(statistics.mean(samples), 4),
            "throughput_ops": round(1000 / statistics.mean(samples), 3),
            "sql_per_op": round(statistics.mean(sql_counts), 2)}


def resource():
    import resource as res
    usage = res.getrusage(res.RUSAGE_SELF)
    return {"max_rss_kb": usage.ru_maxrss, "utime_s": round(usage.ru_utime, 3),
            "stime_s": round(usage.ru_stime, 3)}


def run(scale, repeat, pgdata, out):
    server = pgserver.get_server(pgdata, cleanup_mode="delete")
    dsn = make_database(server, "qa_perf")
    ledger = Ledger(dsn, pool_size=8)
    sql = counter(ledger)
    started = time.perf_counter()
    worker = seed(ledger, scale["messages"], scale["tasks"])
    seed_s = round(time.perf_counter() - started, 3)
    paths = {
        "accept_message": lambda: ledger.accept_message("user:primary", "perf_" + str(time.perf_counter_ns()),
                                                        "合成消息", channel="web"),
        "snapshot": lambda: ledger.readonly().__enter__() and None,
        "claim_job": lambda: ledger.claim_job(worker, 1),
        "project": lambda: ledger.project("user:primary", current_text="合成"),
        "expire": lambda: ledger.expire(),
    }
    from pivot_ledger.views import snapshot

    def do_snapshot():
        with ledger.readonly() as db:
            snapshot(db, "user:primary")

    paths["snapshot"] = do_snapshot
    results = {"scale": scale, "repeat": repeat, "seed_seconds": seed_s, "paths": {}}
    for name, fn in paths.items():
        try:
            results["paths"][name] = measure(fn, repeat, sql)
        except Exception as exc:
            results["paths"][name] = {"error": f"{type(exc).__name__}: {exc}"}
    with ledger.readonly() as db:
        results["rows"] = {"messages": db.scalar(select(func.count()).select_from(S.Message)),
                           "tasks": db.scalar(select(func.count()).select_from(S.Task)),
                           "jobs": db.scalar(select(func.count()).select_from(S.Job)),
                           "leased": db.scalar(select(func.count()).select_from(S.Job).where(S.Job.state == "leased"))}
    results["resource"] = resource()
    ledger.dispose()
    server.cleanup()
    Path(out).write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(results, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--messages", type=int, required=True)
    parser.add_argument("--tasks", type=int, required=True)
    parser.add_argument("--repeat", type=int, default=30)
    parser.add_argument("--pgdata", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    run({"messages": args.messages, "tasks": args.tasks}, args.repeat, Path(args.pgdata), args.out)

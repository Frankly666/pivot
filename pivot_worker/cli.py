"""CLI entry for pivot-worker (enroll / run)."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import tomllib
import uuid
from pathlib import Path

from pivot_worker.config import WorkerConfig, runtime_labels
from pivot_worker.host import WorkerHost
from pivot_worker.procguard import install_signal_kill
from pivot_worker.protocol import WorkerHttpClient


def _enroll(server: str, join_code: str, name: str, state_dir: Path | None) -> int:
    labels = runtime_labels()
    if labels["os"] == "unsupported":
        print("Worker requires macOS or Linux.", file=sys.stderr)
        return 2
    cli = WorkerHttpClient(server)
    wid, sec = cli.enroll(join_code, name, labels, 2)
    # The secret goes to a 0600 file, never to stdout or the process arguments.
    target = (state_dir or Path(".pivot-worker")).resolve()
    target.mkdir(parents=True, exist_ok=True)
    target.chmod(0o700)
    path = target / "enrollment.json"
    path.write_text(json.dumps({"server_url": server, "worker_id": wid, "secret": sec}) + "\n", encoding="utf-8")
    path.chmod(0o600)
    print(f"enrolled worker_id={wid} credential_file={path}")
    return 0


def _managed_target(target: Path, server: str, config: str, known: set[str]) -> bool:
    """Only replace our own generated configuration and never repoint a different identity."""
    path, identity = target / "pivot2.toml", target / "enrollment.json"
    if path.is_symlink() or identity.is_symlink():
        return False
    try:
        if identity.exists():
            data = json.loads(identity.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or data.get("server_url") != server:
                return False
            if not all(isinstance(data.get(k), str) and data[k] for k in ("worker_id", "secret")):
                return False
        if not path.exists():
            return True
        old = tomllib.loads(path.read_text(encoding="utf-8"))
        classes = old.get("executors")
        return (isinstance(classes, list) and all(c in known for c in classes)
                and old == {**tomllib.loads(config), "executors": classes})
    except (OSError, ValueError, TypeError):
        return False


def _setup(server: str, join_code: str, executors: list[str], state_dir: Path) -> int:
    """Idempotent state dir + enrollment + TOML with the requested executor classes."""
    target = state_dir.resolve()
    path = target / "pivot2.toml"
    if runtime_labels()["os"] == "unsupported":
        print("Worker requires macOS or Linux.", file=sys.stderr)
        return 2
    # Kept in sync with pivot_app.onboarding.KNOWN_CLASSES; worker package must not import pivot_app.
    known = {"claude-code", "codex", "pi", "cursor"}
    classes = [c for c in executors if c in known] or ["claude-code"]
    lines = [
        f'server_url = {json.dumps(server, ensure_ascii=False)}',
        f'name = "worker-local"',
        f'state_dir = {json.dumps(str(target), ensure_ascii=False)}',
        'gateway_url = "http://127.0.0.1:3425"',
        "executors = [" + ", ".join(f'"{c}"' for c in classes) + "]",
        "heartbeat_interval_s = 5.0",
        'readonly_only = true',
        "",
    ]
    config = "\n".join(lines)
    if state_dir.is_symlink() or not _managed_target(target, server, config, known):
        print("Review the existing Worker configuration and enrollment before setup.", file=sys.stderr)
        return 2
    target.mkdir(parents=True, exist_ok=True)
    target.chmod(0o700)
    if not (target / "enrollment.json").is_file() and join_code:
        rc = _enroll(server, join_code, f"worker-{uuid.uuid4().hex[:6]}", target)
        if rc != 0:
            return rc
    path.write_text(config, encoding="utf-8")
    path.chmod(0o600)
    print(f"setup done state_dir={target} executors={','.join(classes)}")
    return 0


def _with_enrollment(cfg: WorkerConfig) -> WorkerConfig:
    """Fill in the credential written by `enroll`, so the secret never has to be copied into a TOML or an argument."""
    if cfg.worker_id and cfg.secret:
        return cfg
    path = cfg.state_dir / "enrollment.json"
    if not path.is_file():
        return cfg
    from dataclasses import replace

    data = json.loads(path.read_text(encoding="utf-8"))
    return replace(cfg, worker_id=str(data.get("worker_id") or ""), secret=str(data.get("secret") or ""), server_url=str(data.get("server_url") or cfg.server_url))


def _run(config: Path | None, once: bool) -> int:
    cfg = _with_enrollment(WorkerConfig.from_env_and_toml(config))
    if cfg.labels["os"] == "unsupported":
        print("Worker requires macOS or Linux.", file=sys.stderr)
        return 2
    if not cfg.worker_id or not cfg.secret:
        print("worker not enrolled: run `python -m pivot_worker enroll` first", file=sys.stderr)
        return 2
    if cfg.managed_gateway_url and (not cfg.readonly_only or not (cfg.managed_claude_bin or cfg.managed_bins)
                                    or not os.environ.get("PIVOT_MAGPIE_TOKEN")):
        print("invalid managed Worker configuration", file=sys.stderr)
        return 2
    host = WorkerHost(cfg)
    print(f"worker {cfg.name} ({cfg.worker_id}) -> {cfg.server_url} os={cfg.labels['os']} readonly_only={cfg.readonly_only} executors={sorted(host.executors)}", flush=True)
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
                worked = host.run_once(wait_s=5)
            except Exception as exc:  # noqa: BLE001 - an unreachable control plane must not kill the resident Worker
                print(f"claim failed: {type(exc).__name__}", flush=True)
                worked = False
            if not worked:
                time.sleep(0.5)
    except SystemExit:
        pass
    finally:
        host.kill_children()
        restore()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pivot-worker")
    sub = parser.add_subparsers(dest="cmd")
    en = sub.add_parser("enroll")
    en.add_argument("--server", default="http://127.0.0.1:8441")
    en.add_argument("--join-code", required=True)
    en.add_argument("--name", default="worker-local")
    en.add_argument("--state-dir", type=Path, default=None)
    su = sub.add_parser("setup")
    su.add_argument("--server", default="http://127.0.0.1:8441")
    su.add_argument("--join-code", default="")
    su.add_argument("--executors", default="claude-code")
    su.add_argument("--state-dir", type=Path, default=Path.home() / ".config" / "pivot2" / "worker")
    run_p = sub.add_parser("run")
    run_p.add_argument("--config", type=Path, default=None)
    run_p.add_argument("--once", action="store_true")
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])

    if args.cmd == "enroll":
        return _enroll(args.server, args.join_code, args.name, args.state_dir)
    if args.cmd == "setup":
        return _setup(args.server, args.join_code, [c.strip() for c in args.executors.split(",") if c.strip()], args.state_dir)
    if args.cmd == "run":
        return _run(args.config, args.once)
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

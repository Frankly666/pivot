"""M1-D Worker stability: a Job's executor never outlives its Worker, and a refusal says what is needed.

Everything here is offline: real child processes (sleep / grandchild) through FakeExecutor or the real
host, no model, no network. The three deaths are `SIGKILL` of the Worker, `SIGTERM` of the Worker and a
crash that leaves a group behind for the next start to reap.
"""

from __future__ import annotations

import hashlib
import json
import os
import signal
import subprocess
import sys
import threading
import time
from contextlib import suppress
from pathlib import Path
from typing import Any, Callable

from pivot_worker import FakeExecutor, WorkerConfig, WorkerHost
from pivot_worker import procguard as pg
from pivot_worker.procguard import ChildRecordStore, JobChild

ROOT = Path(__file__).resolve().parents[1]
# An executor that starts a grandchild of its own, reports progress and then never exits on its own.
_CHILD = (
    "import subprocess, sys, time\n"
    "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(600)'])\n"
    "print('{\"kind\":\"progress\",\"summary\":\"working\"}', flush=True)\n"
    "time.sleep(600)\n"
)
# A minimal Worker process: the real host, the real process guard, a recording client and FakeExecutor.
_HOST = r'''
import json, sys, threading, time
from pathlib import Path
from pivot_worker import FakeExecutor, WorkerConfig, WorkerHost
from pivot_worker.procguard import install_signal_kill
class _Client:
    def send_event(self, event, *, lease_token):
        if event["kind"] == "progress": print(json.dumps({"ready": True}), flush=True)
        return {"status": "accepted", "cancel": False, "commands": []}
    def ensure_plugin_cached(self, *a): return None
host = WorkerHost(WorkerConfig("http://x", "w", "s", "probe", {"os": "linux"}, state_dir=Path(sys.argv[1])), client=_Client(),
                   executors={"probe": FakeExecutor("probe", mode="script", script=sys.argv[2], sleep_s=600)})
install_signal_kill(host.children, log=lambda m: print(json.dumps({"log": m}), flush=True))
job = {"job_id": "job_drill", "task_id": "t", "fencing_token": 1, "lease_token": "l", "access": "readonly", "goal": "g", "plugin": {}, "executor": "probe"}
threading.Thread(target=host.execute_job, args=(job,), daemon=True).start()
time.sleep(600)
'''


def _wait_until(pred: Callable[[], bool], timeout_s: float) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if pred():
            return True
        time.sleep(0.02)
    return pred()


def _cmdline(pid: int) -> str:
    try:
        return Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\x00", b" ").decode("utf-8", "ignore")
    except OSError:
        return ""


def _guardian_pids() -> set[int]:
    if sys.platform == "darwin":
        rows = subprocess.check_output(["/bin/ps", "-ww", "-U", str(os.getuid()),
                                        "-o", "pid=,command="], text=True, errors="replace")
        return {int(line.split()[0]) for line in rows.splitlines() if "guardian_main" in line}
    return {int(p) for p in os.listdir("/proc") if p.isdigit() and "guardian_main" in _cmdline(int(p))}


def _wait_for_record_pgid(host: WorkerHost) -> int:
    """The pgid of the Job just run, read before the host removes the record."""
    for _ in range(100):
        recs = host.child_records.records()
        if recs:
            return int(recs[0]["pgid"])
        time.sleep(0.02)
    raise AssertionError("no child record was written")


def _job(**extra: Any) -> dict[str, Any]:
    return {"job_id": "job_drill", "task_id": "tsk_drill", "fencing_token": 1, "lease_token": "lse_x", "access": "readonly",
            "goal": "g", "plugin": {}, "executor": "probe", **extra}


def _live_group(tmp_path: Path, tag: str, cwd: Path | None = None) -> subprocess.Popen[bytes]:
    """A live process in its own group whose command line is unique to this test run."""
    proc = subprocess.Popen([sys.executable, "-c", f"import time; time.sleep(600)  # {tmp_path.name}-{tag}"],
                            cwd=str(cwd or tmp_path), start_new_session=True)
    assert _wait_until(lambda: pg.group_alive(proc.pid), 5.0)
    return proc


def _stop(*procs: subprocess.Popen[bytes]) -> None:
    for proc in procs:
        if proc.poll() is not None:
            continue
        with suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)
        with suppress(subprocess.TimeoutExpired):
            proc.wait(timeout=5)


def _leftover_record(store: ChildRecordStore, child: JobChild) -> None:
    """Write a record exactly as a Worker that has since died would have: its pid is gone, not reused."""
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    owner_start = pg._starttime(dead.pid)
    dead.wait(timeout=5)
    rec = {"job_id": child.job_id, "pgid": child.pgid, "marker": child.marker, "workspace": os.path.realpath(child.workspace),
           "owner_pid": dead.pid, "owner_start": owner_start}
    store.dir.mkdir(parents=True, exist_ok=True)
    (store.dir / f"{child.job_id}.json").write_text(json.dumps(rec), encoding="utf-8")


def _host_in_process(tmp_path: Path, script: str, **cfg_kw: Any) -> tuple[WorkerHost, list[dict[str, Any]], dict[str, Any]]:
    events: list[dict[str, Any]] = []

    class _Client:
        def send_event(self, event: dict[str, Any], *, lease_token: str) -> dict[str, Any]:
            events.append(event)
            return {"status": "accepted", "cancel": False, "commands": []}

        def upload_artifact(self, data: bytes, *, job_id: str, lease_token: str, kind: str, title: str) -> dict[str, Any]:
            digest = hashlib.sha256(data).hexdigest()
            return {"kind": kind, "uri": "/x", "sha256": digest, "title": title, "size": len(data)}

        def ensure_plugin_cached(self, *a: Any) -> None:
            return None

    cfg = WorkerConfig("http://x", "w", "s", "probe", {"os": "linux"}, state_dir=tmp_path / "state", **cfg_kw)
    host = WorkerHost(cfg, client=_Client(), executors={"probe": FakeExecutor("probe", mode="script", script=script, sleep_s=600)})
    return host, events, _job()


# ------------------------------------------------------------------ 1 · SIGKILL / SIGTERM of the Worker process
def _run_drill(tmp_path: Path, death: str) -> tuple[dict[str, Any], list[int]]:
    state = tmp_path / f"state_{death}"
    rec_path = state / "children" / "job_drill.json"
    worker = subprocess.Popen([sys.executable, "-u", "-c", _HOST, str(state), _CHILD], stdout=subprocess.PIPE, text=True,
                              env=dict(os.environ, PYTHONPATH=str(ROOT)))
    pgid = 0
    try:
        assert json.loads(worker.stdout.readline())["ready"], "executor never started"
        pgid = int(json.loads(rec_path.read_text(encoding="utf-8"))["pgid"])
        assert _wait_until(lambda: len(pg.group_members(pgid)) >= 2, 5.0), "grandchild never started"
        before = pg.group_members(pgid)
        started = time.monotonic()
        os.kill(worker.pid, signal.SIGKILL if death == "kill" else signal.SIGTERM)
        worker.wait(timeout=10)
        gone = _wait_until(lambda: not pg.group_alive(pgid), 3.0)
        return {"gone_within_3s": gone, "gone_after_s": round(time.monotonic() - started, 3), "record_left": rec_path.is_file()}, before
    finally:
        if worker.poll() is None:
            worker.kill()
            worker.wait(timeout=5)
        if pgid:  # whatever is left of this drill started from this test's own state directory
            pg.kill_group_if_ours(JobChild("job_drill", pgid, "python", str(state / "scratch" / "job_drill")))


def test_sigkilled_worker_takes_the_executor_and_its_descendants_within_3s(tmp_path: Path):
    facts, before = _run_drill(tmp_path, "kill")
    assert len(before) >= 2, before  # the executor and the grandchild it started itself
    assert facts["gone_within_3s"] and facts["gone_after_s"] <= 3.0, facts
    # the record survives the crash: it is what lets the next Worker find a group PDEATHSIG missed
    assert facts["record_left"] is True


def test_sigtermed_worker_ends_the_whole_process_group(tmp_path: Path):
    facts, before = _run_drill(tmp_path, "term")
    assert len(before) >= 2, before
    assert facts["gone_within_3s"] and facts["gone_after_s"] <= 3.0, facts
    assert facts["record_left"] is False  # a Worker that stops in an orderly way leaves nothing to reap


def test_pdeathsig_is_linux_only_and_kills_a_child_when_its_parent_is_sigkilled(tmp_path: Path):
    if not sys.platform.startswith("linux"):
        assert pg.parent_death_preexec() is None
        return
    parent = subprocess.Popen(
        [sys.executable, "-c",
         "import sys, time; from pivot_worker.procguard import spawn_contained\n"
         f"p = spawn_contained([sys.executable, '-c', 'import time; time.sleep(600)'], cwd={str(tmp_path)!r}, env={{'PATH': '/usr/bin:/bin'}})\n"
         "print(p.pid, flush=True); time.sleep(600)"],
        stdout=subprocess.PIPE, text=True, env=dict(os.environ, PYTHONPATH=str(ROOT)),
    )
    try:
        child = int(parent.stdout.readline())
        os.kill(parent.pid, signal.SIGKILL)
        parent.wait(timeout=10)
        assert _wait_until(lambda: not Path(f"/proc/{child}").exists() or (pg._stat_fields(child) or ["Z"])[0] == "Z", 3.0)
    finally:
        if parent.poll() is None:
            parent.kill()
        with suppress(ProcessLookupError):
            os.kill(child, signal.SIGKILL)


# ------------------------------------------------------------------ 2 · a finished Job leaves nothing behind
def test_finished_job_kills_the_group_its_guardian_and_removes_its_record(tmp_path: Path):
    # The executor never exits on its own: only the host's own end-of-Job cleanup can end it.
    script = (
        "import subprocess, sys, time\n"
        "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(600)'])\n"
        "print('{\"kind\":\"completed\",\"summary\":\"已核查 1 个文件，结论：正常\"}', flush=True)\n"
        "time.sleep(600)\n"
    )
    guardians_before = _guardian_pids()
    host, events, job = _host_in_process(tmp_path, script)
    threading.Thread(target=host.execute_job, args=(job,), daemon=True).start()
    pgid = _wait_for_record_pgid(host)
    assert _wait_until(lambda: len(pg.group_members(pgid)) >= 2, 5.0), "grandchild never started"
    assert _wait_until(lambda: bool(events) and events[-1]["kind"] in {"transient_error", "terminal_failure"}, 30.0), events
    # the executor only stops when the host kills it, so its exit code is negative and the receipt is not trusted
    assert "退出码 -" in events[-1]["summary"], events[-1]
    assert _wait_until(lambda: not pg.group_alive(pgid), 5.0), "the host left the executor group running"
    assert _wait_until(lambda: host.child_records.records() == [] and len(host.children) == 0, 5.0)
    assert _wait_until(lambda: not (_guardian_pids() - guardians_before), 10.0), "a guardian outlived its Job"


def test_registry_kill_all_never_touches_a_group_that_is_no_longer_that_job(tmp_path: Path):
    stranger = _live_group(tmp_path, "stranger")
    try:
        child = JobChild("job_x", stranger.pid, "definitely-not-a-marker", str(tmp_path / "scratch" / "job_x"))
        reg = pg.ChildGroupRegistry()
        reg.add(child)
        reg.kill_all()
        assert pg.group_alive(stranger.pid), "an unrelated process group was killed"
        assert pg.kill_group_if_ours(child) is False
        assert pg.kill_group_if_ours(JobChild("job_y", os.getpgrp(), "python", str(tmp_path))) is False  # never my own group
    finally:
        _stop(stranger)


# ------------------------------------------------------------------ 3 · a crash leftover is reaped, an unrelated process is not
def test_next_start_kills_the_leftover_executor_group_of_a_crashed_worker(tmp_path: Path):
    ws = tmp_path / "scratch" / "job_left"
    ws.mkdir(parents=True)
    leftover = _live_group(tmp_path, "leftover", cwd=ws)
    try:
        store = ChildRecordStore(tmp_path)
        _leftover_record(store, JobChild("job_left", leftover.pid, "python", str(ws)))
        assert pg.reap_orphans(store) == [{"job_id": "job_left", "pgid": leftover.pid, "outcome": "killed"}]
        assert _wait_until(lambda: not pg.group_alive(leftover.pid), 3.0)
        assert store.records() == []  # a reaped record is not kept to be re-checked forever
    finally:
        _stop(leftover)


def test_leftover_cleanup_never_kills_an_unrelated_process(tmp_path: Path):
    stranger = _live_group(tmp_path, "stranger")
    same_python = _live_group(tmp_path, "other")
    try:
        store = ChildRecordStore(tmp_path)
        # (a) the recorded group id now belongs to an unrelated process in another directory
        _leftover_record(store, JobChild("job_a", stranger.pid, "python", str(tmp_path / "scratch" / "job_a")))
        # (b) the workspace is right, but the process is not the executor that was recorded
        _leftover_record(store, JobChild("job_b", same_python.pid, "claude", str(tmp_path)))
        # (c) a group that no longer exists at all
        _leftover_record(store, JobChild("job_c", 4_000_000, "python", str(tmp_path / "scratch" / "job_c")))
        # (d) garbage on disk
        (tmp_path / "children" / "job_d.json").write_text("{not json", encoding="utf-8")
        outcomes = {r["job_id"]: r["outcome"] for r in pg.reap_orphans(store)}
        assert outcomes == {"job_a": "skipped", "job_b": "skipped", "job_c": "gone"}
        assert pg.group_alive(stranger.pid) and pg.group_alive(same_python.pid), "an unrelated process was killed"
        assert sorted(p.name for p in (tmp_path / "children").iterdir()) == ["job_a.json", "job_b.json"]
    finally:
        _stop(stranger, same_python)


def test_a_record_of_a_running_worker_is_not_an_orphan(tmp_path: Path):
    ws = tmp_path / "scratch" / "job_live"
    ws.mkdir(parents=True)
    live = _live_group(tmp_path, "live", cwd=ws)
    try:
        store = ChildRecordStore(tmp_path)
        store.write(JobChild("job_live", live.pid, "python", str(ws)))  # owner = this test process, still running
        assert pg.reap_orphans(store) == [{"job_id": "job_live", "pgid": live.pid, "outcome": "owned"}]
        assert pg.group_alive(live.pid) and len(store.records()) == 1
    finally:
        _stop(live)


def test_a_store_that_never_saw_a_job_creates_no_directory(tmp_path: Path):
    store = ChildRecordStore(tmp_path / "state")
    assert store.records() == []
    assert not (tmp_path / "state" / "children").exists()


# ------------------------------------------------------------------ 4 · refusal wording
def test_readonly_worker_refusal_names_the_permission_the_task_needs(tmp_path: Path):
    host, events, _ = _host_in_process(tmp_path, "pass", readonly_only=True)
    ack = host.execute_job(_job(access="worktree", job_id="job_refuse"))
    assert ack["status"] == "accepted"
    assert [e["kind"] for e in events] == ["terminal_failure"]
    ev = events[0]
    need = "本机 Worker 只接只读任务，该任务需要 worktree 权限的 Worker"
    assert need in ev["summary"] and ev["detail"]["headline"] == need
    assert "access=worktree" in ev["summary"]
    assert ev["detail"]["risks"] == ["worker_readonly_only"]
    assert not (tmp_path / "state" / "children").exists()  # a refused Job starts nothing

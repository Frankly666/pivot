"""Child-process containment: a Job's executor never outlives the Worker that started it (M1-D).

Four layers, each covering a death the others cannot see:

1. `PR_SET_PDEATHSIG` in the child (Linux, via ctypes) - a `SIGKILL`ed Worker takes its child with it.
2. A group guardian per Job - the Worker holds the write end of a pipe; the guardian blocks on the read
   end and, on EOF (the Worker died in any way, including `SIGKILL`), kills the Job's whole process
   group. This is what removes the executor's own descendants, which layer 1 cannot reach.
3. A live group registry - the Worker itself kills the whole process group on exit and on `SIGTERM`.
4. One record per Job under the Worker's own state directory - the next Worker start reaps what a crash
   left behind, after checking that the recorded group still is that Job's executor.

Every group kill is preceded by the same identity check, so a recycled process-group id or an unrelated
process is never touched: some live member's cmdline must carry the recorded executable marker, and the
recorded Job workspace must appear in a member's cmdline or as a member's working directory. A record
whose owning Worker is still running is left to that Worker.
"""

from __future__ import annotations

import ctypes
import json
import os
import signal
import subprocess
import sys
import time
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

PR_SET_PDEATHSIG = 1
RECORD_DIRNAME = "children"
_KILL_GRACE_S = 5.0
_POLL_S = 0.05
_GUARDIAN_ENTRY = "from pivot_worker.procguard import guardian_main; guardian_main()"


def parent_death_preexec() -> Callable[[], None] | None:
    """`preexec_fn` that asks the kernel to SIGKILL this child when its parent (the Worker) dies.

    libc is opened in the parent so the forked child does nothing but one `prctl` call; the parent pid
    is captured here too, so a Worker that died between fork and prctl is detected instead of ignored.
    """
    if not sys.platform.startswith("linux"):
        return None
    libc = ctypes.CDLL("libc.so.6", use_errno=True)
    parent_pid = os.getpid()

    def _set() -> None:  # runs in the forked child, before exec
        if os.getppid() != parent_pid:
            os._exit(1)
        libc.prctl(PR_SET_PDEATHSIG, signal.SIGKILL, 0, 0, 0)

    return _set


def spawn_contained(cmd: list[str], *, cwd: str, env: dict[str, str], stdin=None) -> subprocess.Popen[str]:
    """Start `cmd` in its own process group (so `pgid == pid`) and tie it to this process's lifetime."""
    return subprocess.Popen(
        cmd, cwd=cwd, env=env, stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        start_new_session=True, preexec_fn=parent_death_preexec(),
    )


def spawn_terminal_contained(cmd: list[str], *, cwd: str, env: dict[str, str], slave_fd: int) -> subprocess.Popen[bytes]:
    """Same four containment layers as a Job executor, but stdin/stdout/stderr go to a PTY."""
    return subprocess.Popen(
        cmd, cwd=cwd, env=env, stdin=slave_fd, stdout=slave_fd, stderr=slave_fd,
        start_new_session=True, preexec_fn=parent_death_preexec(),
    )


def _stat_fields(pid: int) -> list[str] | None:
    try:
        return Path(f"/proc/{pid}/stat").read_text(encoding="utf-8").rsplit(")", 1)[1].split()
    except (OSError, IndexError):
        return None


def _starttime(pid: int) -> int | None:
    if sys.platform == "darwin":
        from pivot_worker.darwin_process import starttime
        return starttime(pid)
    fields = _stat_fields(pid)
    return int(fields[19]) if fields and len(fields) > 19 else None


def _is_running(pid: int, starttime: Any) -> bool:
    """True only if `pid` is this very process incarnation (same start time) and not a zombie."""
    if sys.platform == "darwin":
        return starttime is not None and _starttime(pid) == starttime
    fields = _stat_fields(pid)
    return bool(fields) and fields[0] != "Z" and starttime is not None and _starttime(pid) == starttime


def group_members(pgid: int) -> list[int]:
    """Live (non-zombie) pids whose process group is `pgid`; empty where /proc is unavailable."""
    if sys.platform == "darwin":
        from pivot_worker.darwin_process import members as darwin_members
        return darwin_members(pgid)
    members: list[int] = []
    if not Path("/proc").is_dir():
        return members
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        fields = _stat_fields(int(entry.name))
        if fields and fields[0] != "Z" and int(fields[2]) == pgid:
            members.append(int(entry.name))
    return members


def group_alive(pgid: int) -> bool:
    """True while any non-zombie member of the group exists."""
    if sys.platform == "darwin" or Path("/proc").is_dir():
        return bool(group_members(pgid))
    try:
        os.killpg(pgid, 0)
    except (ProcessLookupError, PermissionError):
        return False
    return True


def kill_group(pgid: int, *, grace_s: float = _KILL_GRACE_S) -> None:
    """SIGTERM then SIGKILL a whole process group; a group that is already gone is not an error.

    Only call this after an identity check (`kill_group_if_ours` / the reaper), or for a group this
    process has just verified it owns.
    """
    if pgid <= 1 or pgid == os.getpgrp():
        return
    try:
        os.killpg(pgid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        return
    deadline = time.monotonic() + grace_s
    while time.monotonic() < deadline:
        if not group_alive(pgid):
            return
        time.sleep(_POLL_S)
    with suppress(ProcessLookupError, PermissionError):
        os.killpg(pgid, signal.SIGKILL)


def group_evidence(pgid: int) -> tuple[str, set[str]]:
    """`(joined cmdlines of the group, realpath working directories of its members)`."""
    if sys.platform == "darwin":
        from pivot_worker.darwin_process import evidence
        return evidence(pgid)
    cmdline, cwds = "", set()
    for pid in group_members(pgid):
        try:
            cmdline += " " + Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\x00", b" ").decode("utf-8", "ignore")
            cwds.add(os.path.realpath(f"/proc/{pid}/cwd"))
        except OSError:
            continue
    return cmdline, cwds


def _is_our_executor(marker: str, workspace: str, cmdline: str, cwds: set[str]) -> bool:
    if marker not in cmdline:
        return False
    if workspace in cmdline:
        return True
    return any(cwd == workspace or cwd.startswith(workspace + os.sep) for cwd in cwds)


@dataclass
class JobChild:
    """One Job's executor process group, plus the guardian that outlives a Worker crash to kill it."""

    job_id: str
    pgid: int
    marker: str
    workspace: str
    guardian: subprocess.Popen[bytes] | None = None
    pipe_w: int | None = None


def kill_group_if_ours(child: JobChild) -> bool:
    """Kill the child's process group, but only while it still is this Job's executor."""
    if not isinstance(child.pgid, int) or child.pgid <= 1 or child.pgid == os.getpgrp():
        return False
    cmdline, cwds = group_evidence(child.pgid)
    if not _is_our_executor(child.marker, os.path.realpath(child.workspace), cmdline, cwds):
        return False
    kill_group(child.pgid)
    return True


def start_guardian(child: JobChild) -> bool:
    """Spawn the group guardian; its stdin is a pipe only the Worker keeps open.

    Returns False when no guardian could be started (the other three layers still hold).
    """
    read_end, write_end = os.pipe()
    env = dict(os.environ)
    pkg_parent = str(Path(__file__).resolve().parents[1])
    env["PYTHONPATH"] = os.pathsep.join(p for p in (pkg_parent, env.get("PYTHONPATH", "")) if p)
    try:
        child.guardian = subprocess.Popen(
            [sys.executable, "-c", _GUARDIAN_ENTRY], stdin=read_end, env=env,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
        )
    except OSError:
        os.close(write_end)
        return False
    finally:
        os.close(read_end)
    child.pipe_w = write_end
    header = json.dumps({"pgid": child.pgid, "marker": child.marker, "workspace": os.path.realpath(child.workspace)})
    with suppress(OSError):
        os.write(write_end, header.encode() + b"\n")
    return True


def stop_guardian(child: JobChild) -> None:
    """Normal end of a Job: closing the pipe is the guardian's cue to stop watching."""
    if child.pipe_w is not None:
        with suppress(OSError):
            os.close(child.pipe_w)
        child.pipe_w = None
    proc, child.guardian = child.guardian, None
    if proc is None:
        return
    try:
        proc.wait(timeout=_KILL_GRACE_S)
    except subprocess.TimeoutExpired:
        proc.kill()
        with suppress(subprocess.TimeoutExpired):
            proc.wait(timeout=_KILL_GRACE_S)


def guardian_main() -> None:
    """Guardian entry: read the group identity, block until the Worker is gone, then kill what is ours."""
    header = sys.stdin.readline()
    if not header:
        return
    rec = json.loads(header)
    while sys.stdin.readline():  # EOF means the Worker process no longer exists
        pass
    cmdline, cwds = group_evidence(int(rec["pgid"]))
    if _is_our_executor(str(rec["marker"]), str(rec["workspace"]), cmdline, cwds):
        kill_group(int(rec["pgid"]))


class ChildGroupRegistry:
    """The executor process groups this Worker is responsible for; `kill_all` is its last act.

    `on_release` runs for every child inside `kill_all`, before the process may leave: the Worker uses it to
    delete that Job's record, so an orderly stop never leaves a record behind for the next start to reap.
    """

    def __init__(self, on_release: Callable[[JobChild], None] | None = None) -> None:
        self._children: dict[int, JobChild] = {}
        self._on_release = on_release

    def add(self, child: JobChild) -> None:
        self._children[child.pgid] = child

    def get(self, pgid: Any) -> JobChild | None:
        return self._children.get(pgid) if isinstance(pgid, int) else None

    def discard(self, pgid: Any) -> None:
        if isinstance(pgid, int):
            self._children.pop(pgid, None)

    def __len__(self) -> int:
        return len(self._children)

    def kill_all(self) -> None:
        for child in list(self._children.values()):
            kill_group_if_ours(child)
            stop_guardian(child)
            if self._on_release is not None:
                self._on_release(child)
        self._children.clear()


class ChildRecordStore:
    """One JSON record per running child under `<state_dir>/children/`, so a later Worker can find it.

    Nothing is created until the first write: a Worker that never starts a Job leaves no directory.
    """

    def __init__(self, state_dir: Path) -> None:
        self.dir = Path(state_dir) / RECORD_DIRNAME

    def _path(self, job_id: str) -> Path:
        safe = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in str(job_id))[:64]
        return self.dir / f"{safe}.json"

    def write(self, child: JobChild) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        rec = {
            "job_id": child.job_id, "pgid": child.pgid, "marker": child.marker, "workspace": os.path.realpath(child.workspace),
            "owner_pid": os.getpid(), "owner_start": _starttime(os.getpid()),
        }
        tmp = self._path(child.job_id).with_suffix(".tmp")
        tmp.write_text(json.dumps(rec), encoding="utf-8")
        tmp.replace(self._path(child.job_id))

    def remove(self, job_id: str) -> None:
        self._path(job_id).unlink(missing_ok=True)

    def records(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        if not self.dir.is_dir():
            return out
        for path in sorted(self.dir.glob("*.json")):
            try:
                rec = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                rec = None
            valid = isinstance(rec, dict) and isinstance(rec.get("pgid"), int) and rec.get("workspace") and rec.get("marker")
            if valid:
                out.append(rec)
            else:
                path.unlink(missing_ok=True)  # an unreadable record is garbage, never a licence to kill
        return out


def reap_orphans(store: ChildRecordStore, *, log: Callable[[str], None] | None = None) -> list[dict[str, Any]]:
    """Kill the process groups a previous Worker left behind, if they still are that Job's executor.

    One result per record: `killed` (was ours, now gone), `gone` (nothing left to kill), `owned` (the
    Worker that started it is still running, so it is not an orphan) or `skipped` (alive but not
    recognisably that Job's executor, so it is left alone and re-checked next start).
    """
    results: list[dict[str, Any]] = []
    for rec in store.records():
        pgid = int(rec["pgid"])
        cmdline, cwds = group_evidence(pgid)
        if _is_running(int(rec.get("owner_pid") or 0), rec.get("owner_start")):
            outcome = "owned"
        elif not cmdline:
            outcome = "gone"
        elif _is_our_executor(str(rec["marker"]), str(rec["workspace"]), cmdline, cwds):
            kill_group(pgid)
            outcome = "killed"
        else:
            outcome = "skipped"
        if outcome in {"killed", "gone"}:
            store.remove(str(rec["job_id"]))
        if log:
            log(f"orphan job={rec['job_id']} pgid={pgid} -> {outcome}")
        results.append({"job_id": rec["job_id"], "pgid": pgid, "outcome": outcome})
    return results


def install_signal_kill(registry: ChildGroupRegistry, *, log: Callable[[str], None] | None = None) -> Callable[[], None]:
    """Make SIGTERM / SIGINT kill every live child group and release its record before the process leaves.

    The handler does all of it synchronously, so nothing depends on a job thread that may never run again.
    Returns a function that restores the previous handlers; the Worker calls it once it has stopped.
    """
    previous = {sig: signal.getsignal(sig) for sig in (signal.SIGTERM, signal.SIGINT)}
    busy = False

    def _handler(signum: int, _frame: object) -> None:
        nonlocal busy
        if busy:  # a second signal during the kill must not restart it
            return
        busy = True
        if log:
            log(f"signal {signum}: killing {len(registry)} child group(s)")
        registry.kill_all()
        raise SystemExit(128 + signum)

    for sig in previous:
        signal.signal(sig, _handler)

    def _restore() -> None:
        for sig, old in previous.items():
            signal.signal(sig, old if old is not None else signal.SIG_DFL)

    return _restore

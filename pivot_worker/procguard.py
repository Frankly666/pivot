from __future__ import annotations
import calendar, ctypes, json, os, signal, subprocess, sys, time
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
PR_SET_PDEATHSIG, RECORD_DIRNAME, _KILL_GRACE_S, _POLL_S = 1, "children", 5.0, 0.05
_GUARDIAN_ENTRY = "from pivot_worker.procguard import guardian_main\nguardian_main()"
def _darwin_read(*args: str) -> str:
    try:
        return subprocess.run(args, capture_output=True, text=True, errors="replace", timeout=2, env={"LC_ALL":"C", "TZ":"UTC"}).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""
def _darwin_starttime(pid: int) -> int | None:
    fields = _darwin_read("/bin/ps", "-p", str(pid), "-o", "stat=,lstart=").split()
    if fields and not fields[0].startswith("Z"):
        with suppress(ValueError):
            return calendar.timegm(time.strptime(" ".join(fields[1:]), "%a %b %d %H:%M:%S %Y")) * 1_000_000
    return None
def _darwin_members(group: int) -> list[int]:
    rows = (_darwin_read("/bin/ps", "-U", str(os.getuid()), "-o", "pid=,pgid=,stat=").splitlines())
    return [int(c[0]) for row in rows if len(c := row.split()) == 3 and c[1] == str(group) and not c[2].startswith("Z")]
def _darwin_evidence(group: int) -> tuple[str, set[str]]:
    commands, cwds = [], set()
    for pid in _darwin_members(group):
        with suppress(OSError):
            stamp = _darwin_starttime(pid)
            command = _darwin_read("/bin/ps", "-ww", "-p", str(pid), "-o", "command=")
            paths = _darwin_read("/usr/sbin/lsof", "-nP", "-a", "-p", str(pid), "-d", "cwd", "-Fn")
            if stamp and _darwin_starttime(pid) == stamp and os.getpgid(pid) == group:
                commands.append(command)
                cwds.update(os.path.realpath(s[1:]) for s in paths.splitlines() if s.startswith("n/"))
    return " ".join(commands), cwds
def parent_death_preexec() -> Callable[[], None] | None:
    if not sys.platform.startswith("linux"): return None
    libc, parent_pid = ctypes.CDLL("libc.so.6", use_errno=True), os.getpid()
    def _set() -> None:
        if os.getppid() != parent_pid: os._exit(1)
        libc.prctl(PR_SET_PDEATHSIG, signal.SIGKILL, 0, 0, 0)
    return _set
def spawn_contained(cmd: list[str], *, cwd: str, env: dict[str, str], stdin=None) -> subprocess.Popen[str]:
    return subprocess.Popen( cmd, cwd=cwd, env=env, stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True,
        preexec_fn=parent_death_preexec(), )
def spawn_terminal_contained(cmd: list[str], *, cwd: str, env: dict[str, str], slave_fd: int) -> subprocess.Popen[bytes]:
    return subprocess.Popen( cmd, cwd=cwd, env=env, stdin=slave_fd, stdout=slave_fd, stderr=slave_fd, start_new_session=True, preexec_fn=parent_death_preexec(),
    )
def _stat_fields(pid: int) -> list[str] | None:
    try: return Path(f"/proc/{pid}/stat").read_text(encoding="utf-8").rsplit(")", 1)[1].split()
    except (OSError, IndexError): return None
def _starttime(pid: int) -> int | None:
    if sys.platform == "darwin": return _darwin_starttime(pid)
    fields = _stat_fields(pid)
    return int(fields[19]) if fields and len(fields) > 19 else None
def _is_running(pid: int, starttime: Any) -> bool:
    fields = _stat_fields(pid)
    if sys.platform == "darwin":
        return starttime is not None and _starttime(pid) == starttime
    return bool(fields) and fields[0] != "Z" and starttime is not None and _starttime(pid) == starttime
def group_members(pgid: int) -> list[int]:
    if sys.platform == "darwin": return _darwin_members(pgid)
    if not Path("/proc").is_dir(): return []
    return [ int(e.name) for e in Path("/proc").iterdir() if e.name.isdigit() and (f := _stat_fields(int(e.name))) and f[0] != "Z" and int(f[2]) == pgid ]
def group_alive(pgid: int) -> bool:
    if sys.platform == "darwin" or Path("/proc").is_dir(): return bool(group_members(pgid))
    try: os.killpg(pgid, 0)
    except (ProcessLookupError, PermissionError): return False
    return True
def kill_group(pgid: int, *, grace_s: float = _KILL_GRACE_S) -> None:
    if pgid <= 1 or pgid == os.getpgrp(): return
    try: os.killpg(pgid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError): return
    deadline = time.monotonic() + grace_s
    while time.monotonic() < deadline:
        if not group_alive(pgid): return
        time.sleep(_POLL_S)
    with suppress(ProcessLookupError, PermissionError): os.killpg(pgid, signal.SIGKILL)
def group_evidence(pgid: int) -> tuple[str, set[str]]:
    if sys.platform == "darwin": return _darwin_evidence(pgid)
    cmdline, cwds = "", set()
    for pid in group_members(pgid):
        try:
            cmdline += " " + Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\x00", b" ").decode("utf-8", "ignore")
            cwds.add(os.path.realpath(f"/proc/{pid}/cwd"))
        except OSError: continue
    return cmdline, cwds
def _is_our_executor(marker: str, workspace: str, cmdline: str, cwds: set[str]) -> bool:
    return marker in cmdline and (workspace in cmdline or any(c == workspace or c.startswith(workspace + os.sep) for c in cwds))
@dataclass
class JobChild:
    job_id: str
    pgid: int
    marker: str
    workspace: str
    guardian: subprocess.Popen[bytes] | None = None
    pipe_w: int | None = None
def kill_group_if_ours(child: JobChild) -> bool:
    if not isinstance(child.pgid, int) or child.pgid <= 1 or child.pgid == os.getpgrp(): return False
    cmdline, cwds = group_evidence(child.pgid)
    if not _is_our_executor(child.marker, os.path.realpath(child.workspace), cmdline, cwds): return False
    kill_group(child.pgid)
    return True
def start_guardian(child: JobChild) -> bool:
    read_end, write_end = os.pipe()
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(p for p in (str(Path(__file__).resolve().parents[1]), env.get("PYTHONPATH", "")) if p)
    try:
        child.guardian = subprocess.Popen( [sys.executable, "-c", _GUARDIAN_ENTRY], stdin=read_end, env=env,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True, )
    except OSError:
        os.close(write_end)
        return False
    finally: os.close(read_end)
    child.pipe_w = write_end
    header = json.dumps({"pgid":child.pgid, "marker":child.marker, "workspace":os.path.realpath(child.workspace)})
    with suppress(OSError): os.write(write_end, header.encode() + b"\n")
    return True
def stop_guardian(child: JobChild) -> None:
    if child.pipe_w is not None:
        with suppress(OSError): os.close(child.pipe_w)
        child.pipe_w = None
    proc, child.guardian = child.guardian, None
    if proc is None: return
    try: proc.wait(timeout=_KILL_GRACE_S)
    except subprocess.TimeoutExpired:
        proc.kill()
        with suppress(subprocess.TimeoutExpired): proc.wait(timeout=_KILL_GRACE_S)
def guardian_main() -> None:
    header = sys.stdin.readline()
    if not header: return
    rec = json.loads(header)
    while sys.stdin.readline(): pass
    cmdline, cwds = group_evidence(int(rec["pgid"]))
    if _is_our_executor(str(rec["marker"]), str(rec["workspace"]), cmdline, cwds): kill_group(int(rec["pgid"]))
class ChildGroupRegistry:
    def __init__(self, on_release: Callable[[JobChild], None] | None = None) -> None:
        self._children, self._on_release = {}, on_release
    def kill_all(self) -> None:
        for child in list(self._children.values()):
            kill_group_if_ours(child)
            stop_guardian(child)
            if self._on_release is not None: self._on_release(child)
        self._children.clear()
    add = lambda self, child: self._children.__setitem__(child.pgid, child)
    get = lambda self, pgid: self._children.get(pgid) if isinstance(pgid, int) else None
    discard = lambda self, pgid: isinstance(pgid, int) and self._children.pop(pgid, None)
    __len__ = lambda self: len(self._children)
class ChildRecordStore:
    def __init__(self, state_dir: Path) -> None:
        self.dir = Path(state_dir) / RECORD_DIRNAME
    def _path(self, job_id: str) -> Path:
        safe = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in str(job_id))[:64]
        return self.dir / f"{safe}.json"
    def write(self, child: JobChild) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        rec = { "job_id": child.job_id, "pgid": child.pgid, "marker": child.marker, "workspace": os.path.realpath(child.workspace), "owner_pid": os.getpid(),
            "owner_start": _starttime(os.getpid()), }
        tmp = self._path(child.job_id).with_suffix(".tmp")
        tmp.write_text(json.dumps(rec), encoding="utf-8")
        tmp.replace(self._path(child.job_id))
    def records(self) -> list[dict[str, Any]]:
        if not self.dir.is_dir(): return []
        out = []
        for path in sorted(self.dir.glob("*.json")):
            try: rec = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError): rec = None
            valid = isinstance(rec, dict) and isinstance(rec.get("pgid"), int) and rec.get("workspace") and rec.get("marker")
            if valid: out.append(rec)
            else: path.unlink(missing_ok=True)
        return out
    remove = lambda self, job_id: self._path(job_id).unlink(missing_ok=True)
def reap_orphans(store: ChildRecordStore, *, log: Callable[[str], None] | None = None) -> list[dict[str, Any]]:
    results = []
    for rec in store.records():
        pgid = int(rec["pgid"])
        cmdline, cwds = group_evidence(pgid)
        if _is_running(int(rec.get("owner_pid") or 0), rec.get("owner_start")): outcome = "owned"
        elif not cmdline: outcome = "gone"
        elif _is_our_executor(str(rec["marker"]), str(rec["workspace"]), cmdline, cwds):
            kill_group(pgid)
            outcome = "killed"
        else: outcome = "skipped"
        if outcome in {"killed", "gone"}: store.remove(str(rec["job_id"]))
        if log: log(f"orphan job={rec['job_id']} pgid={pgid} -> {outcome}")
        results.append({"job_id":rec["job_id"], "pgid":pgid, "outcome":outcome})
    return results
def install_signal_kill(registry: ChildGroupRegistry, *, log: Callable[[str], None] | None = None) -> Callable[[], None]:
    previous, busy = {sig:signal.getsignal(sig) for sig in (signal.SIGTERM, signal.SIGINT)}, False
    def _handler(signum: int, _frame: object) -> None:
        nonlocal busy
        if busy: return
        busy = True
        if log: log(f"signal={signum} stopping child groups")
        registry.kill_all()
        old = previous[signum]
        if callable(old): old(signum, _frame)
        elif old == signal.SIG_DFL: raise SystemExit(128 + signum)
    for sig in previous: signal.signal(sig, _handler)
    def restore() -> None:
        for sig, handler in previous.items(): signal.signal(sig, handler)
    return restore

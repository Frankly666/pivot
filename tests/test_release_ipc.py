"""Use real file locks, but never create or connect a Unix socket."""
import errno
import os
from pathlib import Path
import selectors
import signal
import socket
import stat
import subprocess
import sys
import types

import pytest

from pivot_release_update import ipc
from pivot_release_update.manifest import UpdateError, canonical_json

pytestmark = pytest.mark.skipif(os.geteuid() == 0, reason="controller must have a non-root UID")


def info(**overrides):
    return types.SimpleNamespace(**({
        "st_dev": 0, "st_ino": 72, "st_ctime_ns": 817, "st_mode": stat.S_IFSOCK | 0o600,
        "st_uid": os.geteuid(), "st_gid": os.getegid(), "st_nlink": 1,
    } | overrides))


class RPC:
    def __init__(self, path):
        self.path = path
        self.entry = None
        self.error = OSError(errno.ECONNREFUSED, "no listener")
        self.replace_on_probe = None
        self.probes = self.removals = 0
        self.sync = []

    def __getattr__(self, attr):
        return getattr(os, attr)

    def stat(self, pathname, *, dir_fd, follow_symlinks):
        if pathname != self.path.name:
            return os.stat(pathname, dir_fd=dir_fd, follow_symlinks=follow_symlinks)
        assert not follow_symlinks and os.fstat(dir_fd).st_ino == self.path.parent.stat().st_ino
        if self.entry is None:
            raise FileNotFoundError(pathname)
        return self.entry

    def unlink(self, pathname, *, dir_fd):
        assert pathname == self.path.name and os.fstat(dir_fd).st_ino == self.path.parent.stat().st_ino
        self.removals += 1
        self.entry = None

    def fsync(self, fd):
        self.sync.append(fd)
        os.fsync(fd)

    def connect(self, path):
        assert path == str(self.path)
        self.probes += 1
        if self.replace_on_probe is not None:
            self.entry = self.replace_on_probe
        if self.error is not None:
            raise self.error

    def socket(self, family, kind):
        assert (family, kind) == (socket.AF_UNIX, socket.SOCK_STREAM)
        case = self

        class Probe:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                pass

            def settimeout(self, timeout):
                assert 0 < timeout <= 1

            connect = staticmethod(case.connect)

        return Probe()

    def listener(self, entry=None, listening=True):
        self.entry = entry or info(st_dev=self.path.parent.stat().st_dev)

        def option(level, name):
            assert (level, name) == (socket.SOL_SOCKET, socket.SO_ACCEPTCONN)
            return listening

        return types.SimpleNamespace(_path=self.path, _bound=ipc._identity(self.entry),
                                     socket=types.SimpleNamespace(getsockopt=option))


@pytest.fixture
def rpc(monkeypatch, tmp_path):
    tmp_path.chmod(0o700)
    case = RPC(tmp_path / "release.sock")
    monkeypatch.setattr(ipc, "os", case)
    monkeypatch.setattr(ipc, "socket", types.SimpleNamespace(
        socket=case.socket, AF_UNIX=socket.AF_UNIX, SOCK_STREAM=socket.SOCK_STREAM,
        SOL_SOCKET=socket.SOL_SOCKET, SO_ACCEPTCONN=socket.SO_ACCEPTCONN))
    return case


def close_lease(lease):
    # Production intentionally keeps these descriptors until process exit.
    os.close(lease._lock)
    os.close(lease._directory)


@pytest.fixture
def lease(rpc):
    current = ipc.ControllerLease(rpc.path, uid=os.geteuid(), sharing_gid=None)
    try:
        yield current
    finally:
        close_lease(current)


def test_successor_reclaims_known_stale_listener_and_can_record(rpc):
    lockpath = rpc.path.parent / ipc._LOCK_NAME
    first = ipc.ControllerLease(rpc.path, uid=os.geteuid(), sharing_gid=None)
    try:
        first.prepare_endpoint()
        assert (rpc.probes, rpc.removals) == (0, 0)
        first.record_listener(rpc.listener())
        assert rpc.sync == [first._lock, first._directory]
        stamp = canonical_json([rpc.entry.st_dev, rpc.entry.st_ino, rpc.entry.st_ctime_ns,
                                rpc.entry.st_mode, rpc.entry.st_uid, rpc.entry.st_gid])
        assert lockpath.read_bytes() == stamp
        inode = lockpath.stat().st_ino
    finally:
        close_lease(first)
    second = ipc.ControllerLease(rpc.path, uid=os.geteuid(), sharing_gid=None)
    try:
        second.prepare_endpoint()
        assert (rpc.probes, rpc.removals, rpc.entry) == (1, 1, None)
        second.record_listener(rpc.listener(info(st_dev=rpc.path.parent.stat().st_dev, st_ino=73)))
        assert inode == lockpath.stat().st_ino
        assert lockpath.read_bytes() != stamp
    finally:
        close_lease(second)


def test_displaced_lock_inode_does_not_authorize_cleanup(rpc, lease):
    lease.record_listener(rpc.listener())
    guard = rpc.path.parent / ipc._LOCK_NAME
    guard.rename(rpc.path.parent / "displaced-guard")
    guard.touch(mode=0o600)
    with pytest.raises(UpdateError, match="lock not protected"):
        lease.prepare_endpoint()
    assert (rpc.probes, rpc.removals) == (0, 0)


def test_short_identity_write_cannot_authorize_recovery(rpc, lease, monkeypatch):
    monkeypatch.setattr(rpc, "pwrite", lambda fd, value, offset: os.pwrite(fd, value[:-1], offset))
    with pytest.raises(UpdateError, match="identity incomplete"):
        lease.record_listener(rpc.listener())
    with pytest.raises(UpdateError, match="identity not proven"):
        lease.prepare_endpoint()
    assert (rpc.probes, rpc.removals, rpc.sync) == (0, 0, [])


@pytest.mark.parametrize("outcome", [
    None,
    TimeoutError(),
    OSError(errno.EACCES, "connect permission uncertain"),
    OSError(errno.ENOENT, "changed path"),
    OSError(errno.EAGAIN, "listen queue not conclusive"),
    OSError(errno.EPROTOTYPE, "type not conclusive"),
])
def test_live_or_uncertain_socket_is_preserved(rpc, lease, outcome):
    lease.record_listener(rpc.listener())
    before = rpc.entry
    rpc.error = outcome
    with pytest.raises(UpdateError):
        lease.prepare_endpoint()
    assert rpc.probes == 1 and rpc.removals == 0 and rpc.entry is before


@pytest.mark.parametrize("alter", [
    {"st_ino": 99}, {"st_ctime_ns": 99}, {"st_nlink": 2}, {"st_mode": stat.S_IFREG | 0o600},
    {"st_mode": stat.S_IFLNK | 0o777}, {"st_mode": stat.S_IFSOCK | 0o700},
    {"st_uid": -1}, {"st_dev": -1},
])
def test_displaced_or_unprotected_entry_is_preserved(rpc, lease, alter):
    lease.record_listener(rpc.listener())
    rpc.replace_on_probe = info(**({"st_dev": rpc.path.parent.stat().st_dev} | alter))
    with pytest.raises(UpdateError):
        lease.prepare_endpoint()
    assert rpc.probes == 1 and rpc.removals == 0 and rpc.entry is rpc.replace_on_probe


@pytest.mark.parametrize("raw", [b"", b"[]", b"[null]", b"0" * 257, b"[1,2"])
def test_legacy_or_incomplete_stamp_does_not_grant_cleanup(rpc, lease, raw):
    rpc.listener()
    os.pwrite(lease._lock, raw, 0)
    with pytest.raises(UpdateError, match="identity not proven"):
        lease.prepare_endpoint()
    assert (rpc.probes, rpc.removals) == (0, 0)


def test_record_only_after_listen_and_only_for_own_socket(rpc, lease):
    with pytest.raises(UpdateError, match="identity not proven"):
        lease.record_listener(rpc.listener(listening=False))
    wrong = rpc.listener()
    wrong._bound = (-1, -1, -1, -1)
    with pytest.raises(UpdateError, match="identity not proven"):
        lease.record_listener(wrong)
    assert os.pread(lease._lock, 256, 0) == b""
    assert rpc.sync == []


def test_shared_socket_needs_original_restricted_mode_and_group(rpc):
    rpc.path.parent.chmod(0o750)
    gid = os.getegid()
    lease = ipc.ControllerLease(rpc.path, uid=os.geteuid(), sharing_gid=gid)
    try:
        kwargs = {"st_dev": rpc.path.parent.stat().st_dev, "st_mode": stat.S_IFSOCK | 0o660}
        with pytest.raises(UpdateError, match="not protected"):
            lease.record_listener(rpc.listener(info(**kwargs, st_gid=gid + 1)))
        lease.record_listener(rpc.listener(info(**kwargs)))
        lease.prepare_endpoint()
        assert rpc.removals == 1
    finally:
        close_lease(lease)


@pytest.mark.parametrize("bad", ["symlink", "directory", "hardlink", "mode", "directory_mode", "wrong_controller_uid"])
def test_bad_guard_or_directory_does_not_touch_endpoint(tmp_path, bad, monkeypatch):
    parent = tmp_path / "rpc"
    parent.mkdir(mode=0o700)
    guard, keep = parent / ipc._LOCK_NAME, tmp_path / "keep"
    keep.touch(mode=0o600)
    if bad == "symlink":
        guard.symlink_to(keep)
    elif bad == "directory":
        guard.mkdir(mode=0o700)
    elif bad == "hardlink":
        os.link(keep, guard)
    elif bad == "mode":
        guard.touch()
        guard.chmod(0o644)
    elif bad == "directory_mode":
        parent.chmod(0o770)
    uid = os.geteuid() + int(bad == "wrong_controller_uid")

    def never(*_):
        pytest.fail("invalid guard reached socket code")

    monkeypatch.setattr(ipc, "socket", types.SimpleNamespace(socket=never))
    with pytest.raises(UpdateError):
        ipc.ControllerLease(parent / "release.sock", uid=uid, sharing_gid=None)
    assert keep.read_bytes() == b""


@pytest.mark.parametrize("match_identity", [True, False])
def test_server_close_only_removes_its_own_socket(match_identity):
    bound = info()
    current = info(st_dev=bound.st_dev if match_identity else bound.st_dev + 1)
    removed = []
    endpoint = object.__new__(ipc.ControlServer)
    endpoint.socket = types.SimpleNamespace(close=lambda: None)
    endpoint._bound = ipc._identity(bound)
    endpoint._path = types.SimpleNamespace(lstat=lambda: current, unlink=lambda: removed.append(True))
    endpoint.server_close()
    assert bool(removed) == match_identity


_CHILD = r'''
import os
from pathlib import Path
import signal
import subprocess
import sys
from threading import Thread
from pivot_release_update.ipc import ControllerLease
from pivot_release_update.manifest import UpdateError

mode, target = sys.argv[1:3]
try:
    lease = ControllerLease(Path(target), uid=os.geteuid(), sharing_gid=None)
except UpdateError as exc:
    if mode == "probe" and "already owns" in str(exc):
        print("busy", flush=True)
        sys.exit(0)
    raise
if mode == "probe":
    print("claimed", flush=True)
    sys.exit(0)
assert not os.get_inheritable(lease._lock) and not os.get_inheritable(lease._directory)
check = """
import os
import sys
for i in range(1, len(sys.argv), 3):
    fd, dev, ino = map(int, sys.argv[i:i+3])
    try:
        st = os.fstat(fd)
    except OSError:
        continue
    assert (st.st_dev, st.st_ino) != (dev, ino)
"""
argv = [sys.executable, "-B", "-c", check]
for fd in (lease._lock, lease._directory):
    st = os.fstat(fd)
    argv += [str(fd), str(st.st_dev), str(st.st_ino)]
subprocess.run(argv, check=True, close_fds=False)
if mode == "linger":
    # main/listener returns, but the non-daemon updater still holds work.
    Thread(target=lambda: sys.stdin.readline(), daemon=False).start()
    print("listener closed", flush=True)
elif mode == "signal":
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    print("ready", flush=True)
    signal.pause()
'''


def run_probe(path):
    result = subprocess.run([sys.executable, "-B", "-c", _CHILD, "probe", str(path)],
                            check=True, capture_output=True, text=True, timeout=8)
    return result.stdout.strip()


def read_ready(process):
    with selectors.DefaultSelector() as readers:
        readers.register(process.stdout, selectors.EVENT_READ)
        assert readers.select(timeout=8), "isolated controller child did not become ready"
        return process.stdout.readline().strip()


@pytest.mark.parametrize("mode,shutdown,ready", [
    ("signal", "terminate", "ready"), ("signal", "kill", "ready"), ("linger", "drain", "listener closed"),
])
def test_process_owns_same_lock_until_it_really_exits(tmp_path, mode, shutdown, ready):
    tmp_path.chmod(0o700)
    path = tmp_path / "release.sock"
    child = subprocess.Popen([sys.executable, "-B", "-c", _CHILD, mode, str(path)],
                             stdout=subprocess.PIPE, stdin=subprocess.PIPE, text=True)
    try:
        assert read_ready(child) == ready
        assert run_probe(path) == "busy"
        guard = (tmp_path / ipc._LOCK_NAME).stat().st_ino
        assert child.poll() is None
        if shutdown == "drain":
            child.stdin.write("\n")
            child.stdin.flush()
        else:
            getattr(child, shutdown)()
        expected = 0 if shutdown != "kill" else -signal.SIGKILL
        assert child.wait(timeout=8) == expected
        assert run_probe(path) == "claimed"
        assert (tmp_path / ipc._LOCK_NAME).stat().st_ino == guard
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=8)
        child.stdin.close()
        child.stdout.close()


@pytest.mark.parametrize("blocked", [False, True])
def test_service_checks_lease_before_recover_and_records_after_listen(monkeypatch, tmp_path, blocked):
    from datetime import timezone
    from deploy import release_service

    steps = []

    class Lease:
        def __init__(self, *_args, **_kw):
            steps.append("lease")

        def prepare_endpoint(self):
            steps.append("preflight")
            if blocked:
                raise UpdateError("unknown socket")

        def record_listener(self, endpoint):
            assert endpoint.listening
            steps.append("record")

    class Server:
        def __init__(self, *_args, **_kw):
            self.listening = True
            steps.append("listen")

        def __enter__(self):
            return self

        def __exit__(self, *_):
            steps.append("close")

        def serve_forever(self):
            steps.append("serve")

    profile = types.SimpleNamespace(ctl=tmp_path / "release.sock", controller_uid=os.geteuid(),
                                    sharing_gid=os.getegid(), app_uid=os.geteuid()+1, stable_origin="",
                                    ca_file=None, release_root=tmp_path, installation="synthetic", raw_key=b"")
    host = types.SimpleNamespace(**dict.fromkeys(["ready", "inventory", "validate_slot", "validate_boot"]))
    controller = types.SimpleNamespace(recover=lambda: steps.append("recover"), poll=None)
    source, supervisor = object(), object()
    clock = None

    def release_source(approved, *, now):
        nonlocal clock
        assert approved is profile and callable(now) and now().tzinfo is timezone.utc
        clock = now
        steps.append("source")
        return source

    def make_supervisor(*_args, **kwargs):
        assert kwargs["source"] is source and kwargs["now"] is clock
        steps.append("supervisor")
        return supervisor

    def make_controller(**kwargs):
        assert kwargs["supervisor"] is supervisor and kwargs["source"] is source and kwargs["now"] is clock
        steps.append("controller")
        return controller

    patches = {
        "Path": lambda arg: types.SimpleNamespace(is_dir=lambda: True) if arg == "/run/systemd/system" else Path(arg),
        "os": types.SimpleNamespace(umask=lambda _: None),
        "signal": types.SimpleNamespace(signal=lambda *_: None, SIGTERM=signal.SIGTERM, SIGINT=signal.SIGINT),
        "approved_profile": lambda *_: profile, "SystemdHost": lambda _: host,
        "release_source": release_source, "ReleaseSupervisor": make_supervisor,
        "ReleaseController": make_controller, "Journal": lambda _: None,
        "Thread": lambda **_kw: types.SimpleNamespace(start=lambda: steps.append("poll")),
        "ControllerLease": Lease, "ControlServer": Server,
    }
    for name, mock in patches.items():
        monkeypatch.setattr(release_service, name, mock)
    monkeypatch.setattr(sys, "argv", ["release_service", "--profile", str(tmp_path / "profile"), "--profile-sha256", "unused"])
    if blocked:
        with pytest.raises(UpdateError, match="unknown socket"):
            release_service.main()
        assert steps == ["source", "lease", "preflight"]
    else:
        release_service.main()
        assert steps == ["source", "lease", "preflight", "supervisor", "controller",
                         "recover", "listen", "record", "poll", "serve", "close"]

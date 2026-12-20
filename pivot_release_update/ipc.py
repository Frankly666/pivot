"""Fixed, bounded release-control RPC over an administrator-protected Unix socket."""
import errno
import fcntl
import json
import os
import re
import socket
import stat
import struct
from socketserver import StreamRequestHandler, ThreadingUnixStreamServer
from threading import BoundedSemaphore

from .manifest import UpdateError, canonical_json, strict_object

MAX_REQUEST, MAX_REPLY = 1024, 128 * 1024
IDENTIFIER = re.compile(r"[A-Za-z0-9_-]{16,100}")


def _uid(sock):
    if sock.family != socket.AF_UNIX:
        raise UpdateError("local Unix peer required")
    pid, uid, _ = struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
    if pid <= 0 or uid <= 0:
        raise UpdateError("unexpected release-control peer")
    return uid


def _args(value):
    if not isinstance(value, dict) or set(value) != {"action", "binding", "token"}:
        raise UpdateError("unexpected release-control request")
    action, binding, token = (value[k] for k in ("action", "binding", "token"))
    if (not isinstance(action, str) or action not in ("read", "check", "refresh", "confirm", "cancel")
            or not isinstance(binding, str) or not isinstance(token, str)
            or (not IDENTIFIER.fullmatch(binding) if action in ("check", "confirm", "cancel") else binding != "")
            or (not IDENTIFIER.fullmatch(token) if action in ("confirm", "cancel") else token != "")):
        raise UpdateError("invalid release-control action")
    return action, binding, token


def _directory(path, uid):
    parent = path.parent
    if (not path.is_absolute() or parent.resolve(strict=True) != parent or parent.stat().st_uid != uid
            or stat.S_IMODE(parent.stat().st_mode) not in (0o700, 0o750) or uid <= 0):
        raise UpdateError("release-control directory not protected")


_LOCK_NAME = ".release-controller.lock"
_MAX_STAMP = 256


def _identity(info):
    return info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode), info.st_uid


def _stamp(info):
    return canonical_json([info.st_dev, info.st_ino, info.st_ctime_ns,
                           info.st_mode, info.st_uid, info.st_gid])


class ControllerLease:
    """Only the service process closes this lease (on exit, not on listener close).

    The protected directory has one cooperating writer. This is not a security
    boundary against code already running as the controller UID.
    """

    def __init__(self, path, *, uid, sharing_gid):
        if uid != os.geteuid() or uid <= 0:
            raise UpdateError("release controller needs its separate restricted UID")
        self.path, self.uid, self.sharing_gid = path, uid, sharing_gid
        directory = lock = None
        try:
            _directory(path, uid)
            directory = self._directory = os.open(
                path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
            self._checked_directory()
            lock = self._lock = os.open(
                _LOCK_NAME, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK,
                0o600, dir_fd=directory)
            self._check()
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise UpdateError("release controller already owns this instance") from error
            self._check()
        except BaseException as error:
            for fd in (lock, directory):
                if fd is not None:
                    os.close(fd)
            if isinstance(error, OSError):
                raise UpdateError("release-controller lock unavailable") from error
            raise

    def _checked_directory(self):
        parent = os.fstat(self._directory)
        named_parent = self.path.parent.lstat()
        if (not stat.S_ISDIR(parent.st_mode) or parent.st_uid != self.uid
                or stat.S_IMODE(parent.st_mode) not in (0o700, 0o750)
                or parent.st_mode != named_parent.st_mode or _identity(parent) != _identity(named_parent)):
            raise UpdateError("release-control directory changed or not protected")
        return parent

    def _check(self):
        parent = self._checked_directory()
        lock = os.fstat(self._lock)
        named_lock = os.stat(_LOCK_NAME, dir_fd=self._directory, follow_symlinks=False)
        if (not stat.S_ISREG(lock.st_mode) or lock.st_uid != self.uid
                or stat.S_IMODE(lock.st_mode) != 0o600 or lock.st_nlink != 1
                or lock.st_dev != parent.st_dev or _identity(lock) != _identity(named_lock)):
            raise UpdateError("release-controller lock not protected")

    def _socket_info(self):
        info = os.stat(self.path.name, dir_fd=self._directory, follow_symlinks=False)
        mode = 0o600 if self.sharing_gid is None else 0o660
        if (not stat.S_ISSOCK(info.st_mode) or info.st_uid != self.uid or info.st_nlink != 1
                or info.st_dev != os.fstat(self._directory).st_dev or stat.S_IMODE(info.st_mode) != mode
                or self.sharing_gid is not None and info.st_gid != self.sharing_gid):
            raise UpdateError("release-control socket not protected")
        return info

    def prepare_endpoint(self):
        """Handle only sockets previously published by a holder of this lease."""
        try:
            self._check()
            try:
                before = _stamp(self._socket_info())
            except FileNotFoundError:
                return
            if os.pread(self._lock, _MAX_STAMP + 1, 0) != before:
                # No automatic cleanup of legacy sockets or incomplete startup.
                raise UpdateError("previous release-control socket identity not proven")
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
                probe.settimeout(0.25)
                try:
                    probe.connect(str(self.path))
                except OSError as error:
                    if error.errno != errno.ECONNREFUSED:
                        raise
                else:
                    raise UpdateError("release-control socket is still listening")
            self._check()
            if _stamp(self._socket_info()) != before:
                raise UpdateError("previous release-control socket changed")
            os.unlink(self.path.name, dir_fd=self._directory)
        except OSError as error:
            raise UpdateError("release-control socket unavailable") from error

    def record_listener(self, server):
        """Record an exact socket identity only after bind, permissions and listen."""
        try:
            self._check()
            info = self._socket_info()
            if (server._path != self.path or server._bound != _identity(info)
                    or not server.socket.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN)):
                raise UpdateError("release-control listener identity not proven")
            stamp = _stamp(info)
            if len(stamp) > _MAX_STAMP:
                raise UpdateError("release-control socket identity too long")
            # Never replace the lock inode. If interrupted, the next holder
            # accepts only a complete, byte-for-byte canonical identity match.
            os.ftruncate(self._lock, 0)
            if os.pwrite(self._lock, stamp, 0) != len(stamp):
                raise UpdateError("release-control socket identity incomplete")
            os.fsync(self._lock)
            os.fsync(self._directory)
        except OSError as error:
            raise UpdateError("release-control listener identity unavailable") from error


class UnixReleaseClient:
    def __init__(self, path, uid):
        _directory(path, uid)
        self.path, self.uid = path, uid

    def _send(self, action, binding="", token=""):
        packet = {"action": action, "binding": binding, "token": token}
        _args(packet)
        try:
            info = self.path.lstat()
            if not stat.S_ISSOCK(info.st_mode) or info.st_uid != self.uid \
                    or stat.S_IMODE(info.st_mode) not in (0o600, 0o660):
                raise UpdateError("release-control socket not protected")
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                client.settimeout(3)
                client.connect(str(self.path))
                if _uid(client) != self.uid:
                    raise UpdateError("release-control peer UID mismatch")
                client.sendall(canonical_json(packet) + b"\n")
                with client.makefile("rb") as stream:
                    raw = stream.readline(MAX_REPLY + 1)
            if not raw.endswith(b"\n") or len(raw) > MAX_REPLY:
                raise UpdateError("invalid release-control response")
            result = json.loads(raw, object_pairs_hook=strict_object)
            if not isinstance(result, dict) or set(result) != {"status"} or not isinstance(result["status"], dict):
                raise UpdateError("release-control request refused")
            return result["status"]
        except (OSError, ValueError, UnicodeError, RecursionError) as error:
            raise UpdateError("release-control unavailable") from error

    def read(self):
        return self._send("read")

    def check(self, binding):
        return self._send("check", binding)

    def refresh(self):
        """Wake the official updater and force one signed feed check."""
        return self._send("refresh")

    def confirm(self, token, binding):
        return self._send("confirm", binding, token)

    def cancel(self, token, binding):
        return self._send("cancel", binding, token)


class ControlServer(ThreadingUnixStreamServer):
    daemon_threads = True

    def __init__(self, path, *, client_uid, controller, sharing_gid=None):
        _directory(path, os.geteuid())
        if client_uid <= 0 or path.exists() or path.is_symlink():
            raise UpdateError("release-control endpoint unavailable")
        self._path, self.client_uid, self.controller = path, client_uid, controller
        self._slots = BoundedSemaphore(6)
        super().__init__(str(path), _Handle, bind_and_activate=False)
        try:
            self.server_bind()
            info = path.lstat()
            if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.geteuid():
                raise UpdateError("release-control bind identity not proven")
            self._bound = _identity(info)
            if sharing_gid is not None:
                os.chown(path, -1, sharing_gid)
            path.chmod(0o660 if sharing_gid is not None else 0o600)
            self.server_activate()
        except BaseException:
            self.server_close()
            raise

    def verify_request(self, sock, address):
        try:
            return _uid(sock) == self.client_uid
        except (OSError, UpdateError):
            return False

    def server_close(self):
        super().server_close()
        if hasattr(self, "_bound"):
            try:
                if _identity(self._path.lstat()) == self._bound:
                    self._path.unlink()
            except FileNotFoundError:
                pass

    def process_request(self, sock, address):
        if not self._slots.acquire(blocking=False):
            self.shutdown_request(sock)
            return
        try:
            super().process_request(sock, address)
        except BaseException:
            self._slots.release()
            raise

    def process_request_thread(self, sock, address):
        try:
            super().process_request_thread(sock, address)
        finally:
            self._slots.release()


class _Handle(StreamRequestHandler):
    timeout = 3

    def handle(self):
        try:
            raw = self.rfile.readline(MAX_REQUEST + 1)
            if not raw.endswith(b"\n") or len(raw) > MAX_REQUEST:
                raise UpdateError("invalid release-control request length")
            action, binding, token = _args(json.loads(raw, object_pairs_hook=strict_object))
            controller = self.server.controller
            if action == "read":
                status = controller.read()
            elif action == "refresh":
                status = controller.refresh_now()
            elif action == "check":
                status = controller.check(binding)
            elif action == "confirm":
                status = controller.confirm(token, binding)
            else:
                status = controller.cancel(token)
            reply = canonical_json({"status": status})
            if len(reply) >= MAX_REPLY:
                raise UpdateError("invalid release-control response length")
        except (OSError, ValueError, UpdateError, UnicodeError, RecursionError):
            reply = b'{"error":"release_control_refused"}'
        try:
            self.wfile.write(reply + b"\n")
        except OSError:
            pass

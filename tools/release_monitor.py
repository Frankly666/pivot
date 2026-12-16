"""Read-only release discovery for a single managed Pivot web process.

Only the trusted service launcher constructs this object. It supplies the
independently pinned key and the receipt it committed *after* activation.
There is no auto-configuration from a checkout, environment or HTTP input.
"""

import hashlib
import os
import stat
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from . import stage_release as source

INTERVAL = 300


def _receipt(path):
    with open(path, "rb", opener=lambda p, flags: os.open(p, flags | os.O_NOFOLLOW | os.O_NONBLOCK)) as file:
        info = os.fstat(file.fileno())
        source.require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                       and not info.st_mode & 0o077 and info.st_nlink == 1,
                       "Invalid installed release receipt")
        return file.read(source.MAX_FEED + 1)


class ReleaseMonitor:
    def __init__(self, *, active_directory, public_key, feed_sha256, build_id):
        self._directory = Path(active_directory)
        self._key = public_key
        self._digest = feed_sha256
        self._build = build_id
        self._state = ("disabled", None, 0, 0)
        self._lock = threading.Lock()

    def _bind(self, main_file):
        active = source.private_root(self._directory)
        main = active / "payload" / "pivot_app" / "main.py"
        source.require(active.is_absolute() and self._directory.is_absolute()
                       and active.name.startswith("inactive-") and main == Path(main_file).absolute()
                       and main.resolve(strict=True) == main and main.is_file(), "Not the active payload")
        receipt = _receipt(active / "feed.json")
        source.require(hashlib.sha256(receipt).hexdigest() == self._digest,
                       "Installed receipt differs from the launcher's activation record")
        # The installed receipt may be older than its distribution window.
        # Fresh validity is mandatory for every remote discovery, not for the old installation.
        release = source._authenticate(receipt, self._key)
        source.require(release["build_id"] == self._build
                       and hashlib.sha256(main.read_bytes()).hexdigest() == release["files"]["pivot_app/main.py"],
                       "Running entry point differs from the activated build")
        return release

    def _read(self, installed):
        _, target, newer = source.discover(
            self._key, installed["version"], installed["sequence"], installed["build_id"])
        if newer:
            source.release_asset(target)
        else:
            source.require(installed["archive_sha256"] == target["archive_sha256"],
                           "Same identity but different payload")
        source.valid_now(target)
        expiry = datetime.fromisoformat(target["expires_at"]).timestamp()
        return "available" if newer else "current", target["version"], expiry, time.monotonic() + INTERVAL

    def snapshot(self):
        with self._lock:
            status, version, expiry, deadline = self._state
        if deadline and (time.monotonic() >= deadline or time.time() >= expiry):
            return {"state": "unavailable"}
        if not version:
            return {"state": status}
        return {"state": status, "version": version}

    @contextmanager
    def running(self, main_file):
        """One serial background poller per service process; never block ASGI on network I/O."""
        try:
            installed = self._bind(main_file)
        except (OSError, ValueError, ImportError, RecursionError, TypeError):
            yield
            return

        stop = threading.Event()

        def poll():
            while not stop.is_set():
                try:
                    result = self._read(installed)
                except Exception:
                    # API failures and redirects may contain private URL parameters.
                    result = ("unavailable", None, 0, 0)
                with self._lock:
                    if stop.is_set():
                        return
                    self._state = result
                stop.wait(INTERVAL)

        with self._lock:
            self._state = ("checking", None, time.time() + INTERVAL, time.monotonic() + INTERVAL)
        worker = threading.Thread(target=poll, name="pivot-release-check", daemon=True)
        worker.start()
        try:
            yield
        finally:
            stop.set()
            with self._lock:
                self._state = ("disabled", None, 0, 0)

"""Named Linux systemd adapter for the independently administered update controller."""
from contextlib import contextmanager
from dataclasses import asdict
import hashlib
import http.client
import json
import os
from pathlib import Path
import socket
import stat
import subprocess
from tempfile import NamedTemporaryFile
from time import monotonic, sleep
from urllib.parse import urlsplit

import psycopg

from .control import Inventory
from .discovery import PluginContract
from .fence import Admission, FENCE_ID, fence_key, read_admission
from .ipc import _uid
from .managed import UNIT_NAME, check_web_slot
from .manifest import UpdateError, canonical_json
from .supervisor import Health, _sync_dir

SYSTEMCTL = "/usr/bin/systemctl"
ENV = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "SYSTEMD_PAGER": "cat"}


class _Socket(http.client.HTTPConnection):
    def __init__(self, profile):
        super().__init__(urlsplit(profile.public_origin).netloc, timeout=2)
        self.profile = profile

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(2)
        self.sock.connect(str(self.profile.owner_socket))
        if _uid(self.sock) != self.profile.app_uid:
            self.close()
            raise UpdateError("untrusted release readiness peer")


class SystemdHost:
    """Only this exact unit is ever queried, stopped or started. No shell or sudo."""

    def __init__(self, profile):
        self.profile = profile
        self.key = fence_key(profile.installation)
        if os.geteuid() != profile.controller_uid or os.geteuid() == 0:
            raise UpdateError("release controller needs its separate restricted UID")
        file = profile.db_description
        info = file.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_nlink != 1 or not 0 < info.st_size <= 8192
                or file.parent.resolve() != file.parent or file.parent.stat().st_uid != os.geteuid()
                or file.parent.stat().st_mode & 0o022):
            raise UpdateError("invalid release controller database descriptor")
        data = json.loads(file.read_bytes())
        url = urlsplit(data["dsn"])
        if (url.scheme != "postgresql" or url.hostname != "127.0.0.1" or url.port in (None, 5432, 8441)
                or not url.username or url.query or url.fragment
                or data["data_directory"] != str(profile.app_base / "state" / "postgres")):
            raise UpdateError("controller database is not the selected instance")
        self._dsn, self._data = data["dsn"], data["data_directory"]

    def _unit(self, action):
        commands = {
            "show": ["show", "--property=MainPID,ActiveState", UNIT_NAME],
            "start": ["start", UNIT_NAME],
            "stop": ["stop", UNIT_NAME],
        }
        try:
            result = subprocess.run([SYSTEMCTL, "--no-ask-password", *commands[action]], env=ENV,
                                    capture_output=True, check=True, timeout=110)
            return result.stdout.decode()
        except (OSError, subprocess.SubprocessError, UnicodeError) as error:
            raise UpdateError("approved service action was not acknowledged") from error

    def _pid(self):
        facts = dict(line.split("=", 1) for line in self._unit("show").splitlines())
        pid = int(facts["MainPID"])
        if pid == 0 and facts["ActiveState"] in {"inactive", "failed"}:
            return None
        if pid > 0 and facts["ActiveState"] in {"active", "activating"}:
            return pid
        raise UpdateError("cannot prove service state")

    def _report(self, *, inventory=False):
        pid = self._pid()
        if pid is None:
            return None
        conn = _Socket(self.profile)
        try:
            path = "/api/health" + ("?view=release-inventory" if inventory else "")
            conn.request("GET", path, headers={"Accept-Encoding": "identity", "Connection": "close"})
            reply = conn.getresponse()
            raw = reply.read(128 * 1024 + 1)
            if reply.status != 200 or len(raw) > 128 * 1024:
                raise UpdateError("release readiness unavailable")
            result = json.loads(raw)
            if result["pid"] != pid or result["instance"] != self.profile.installation:
                raise UpdateError("release readiness identity mismatch")
            return result
        except (OSError, ValueError, KeyError, http.client.HTTPException) as error:
            raise UpdateError("release readiness unavailable") from error
        finally:
            conn.close()

    @staticmethod
    def _health(result, release):
        if result is None:
            return None
        if result["build_id"] != release.build_id:
            return None  # actual PID exists with a proven different build
        keys = ("build_id", "boot_id", "schema", "assets_ok", "database_ok", "writes_enabled")
        return Health(**{key: result[key] for key in keys})

    def read(self, release):
        return self._health(self._report(), release)

    def _matching_admission(self, build, boot, version, schema):
        gate = read_admission(self.profile.gate, self.profile.controller_uid)
        if ((gate.install_id, gate.build_id, gate.boot_id, gate.version, gate.schema) !=
                (self.profile.installation, build, boot, version, schema)
                or os.readlink(self.profile.release_root / "current") != f"releases/{build}"):
            raise UpdateError("service does not own the selected release admission")
        return gate

    @contextmanager
    def _db(self):
        with psycopg.connect(self._dsn, autocommit=True, connect_timeout=2,
                             options="-c default_transaction_read_only=on -c statement_timeout=2000") as conn:
            if conn.execute("SHOW data_directory").fetchone()[0] != self._data:
                raise UpdateError("wrong PostgreSQL data directory")
            yield conn

    def ready(self):
        if not Path("/run/systemd/system").is_dir():
            return False
        try:
            proc = self._report()
            if (not proc or not proc["writes_enabled"] or not proc["assets_ok"]
                    or not proc["database_ok"] or proc["accepts_new_work"] is not True):
                return False
            if self._matching_admission(proc["build_id"], proc["boot_id"], proc["version"], proc["schema"]).phase != "active":
                return False
            with self._db() as db:
                return db.execute("SELECT version_num FROM alembic_version").fetchone()[0] == proc["schema"]
        except (OSError, UpdateError, psycopg.Error):
            return False

    def inventory(self):
        current = self._report(inventory=True)
        if current is None or current.get("inventory_ok") is not True:
            raise UpdateError("active release inventory unavailable")
        return Inventory(self.profile.base_digest,
                         tuple(PluginContract(**{**row, "followups": tuple(row["followups"])})
                               for row in current["plugins"]), tuple(tuple(row) for row in current["pins"]))

    def _admit(self, build, boot, phase, version, schema):
        record = asdict(Admission(self.profile.installation, build, boot, phase, version, schema))
        path = self.profile.gate
        with NamedTemporaryFile(dir=path.parent, prefix=".admission-", delete=False) as out:
            tmp = Path(out.name)
            try:
                os.fchown(out.fileno(), -1, self.profile.sharing_gid)
                os.fchmod(out.fileno(), 0o640)
                out.write(canonical_json(record))
                out.flush()
                os.fsync(out.fileno())
                os.replace(tmp, path)
                _sync_dir(path.parent)
            finally:
                tmp.unlink(missing_ok=True)

    def quiesce(self, release):
        health = self.read(release)
        if health is None or not health.writes_enabled:
            raise UpdateError("cannot identify original writer")
        self._admit(release.build_id, health.boot_id, "draining", release.version, release.schema)
        try:
            deadline = monotonic() + 50
            with self._db() as db:
                while monotonic() < deadline:
                    acquired = db.execute("SELECT pg_try_advisory_lock(%s,%s)", (FENCE_ID, self.key)).fetchone()[0]
                    if acquired:
                        busy = db.execute("""SELECT EXISTS(SELECT 1 FROM jobs WHERE state='leased') OR EXISTS(
                            SELECT 1 FROM messages WHERE status='processing' AND role IN ('user','wake'))""").fetchone()[0]
                        if not busy and db.execute("SELECT to_regclass('feedback_inbox')").fetchone()[0] is not None:
                            busy = db.execute("SELECT EXISTS (SELECT 1 FROM feedback_inbox WHERE lease IS NOT NULL)").fetchone()[0]
                        if not busy:
                            # Gate is made durable before dropping the temporary DB lock.
                            # Transactions queued before the change recheck the gate after taking their lock.
                            self._admit(release.build_id, health.boot_id, "frozen", release.version, release.schema)
                            return
                        db.execute("SELECT pg_advisory_unlock(%s,%s)", (FENCE_ID, self.key))
                    sleep(.25)
            raise UpdateError("active work has not drained")
        except Exception:
            self._admit(release.build_id, health.boot_id, "active", release.version, release.schema)
            raise

    def stop_maintenance(self, release):
        # Only prepared recovery can use this call. A child can fail readiness
        # entirely; the protected gate and named unit still prove safe shutdown.
        gate = read_admission(self.profile.gate, self.profile.controller_uid)
        if (gate.install_id, gate.build_id, gate.phase) != (
                self.profile.installation, release.build_id, "maintenance"):
            raise UpdateError("cannot prove the unresponsive service never admitted writes")
        self.stop(release)

    def stop(self, release):
        if self._pid() is None:
            return
        gate = read_admission(self.profile.gate, self.profile.controller_uid)
        if gate.build_id != release.build_id or gate.phase not in {"frozen", "maintenance"}:
            raise UpdateError("refusing to stop a service that may still write")
        self._unit("stop")
        if self._pid() is not None:
            raise UpdateError("selected service not stopped")

    def _wait(self, release, boot, writing):
        end = monotonic() + 40
        while monotonic() < end:
            try:
                proof = self._report()
                result = self._health(proof, release)
                expected = "active" if writing else "maintenance"
                if (result and result.boot_id == boot and result.writes_enabled is writing
                        and result.assets_ok and result.database_ok and result.schema == release.schema
                        and proof["accepts_new_work"] is writing
                        and self._matching_admission(release.build_id, boot, release.version, release.schema).phase == expected):
                    return result
            except UpdateError:
                pass
            sleep(.3)
        raise UpdateError("named service readiness not established")

    def start_maintenance(self, release):
        if self._pid() is not None:
            raise UpdateError("previous service still present")
        from secrets import token_hex
        boot = token_hex(16)
        self._admit(release.build_id, boot, "maintenance", release.version, release.schema)
        self._unit("start")
        return self._wait(release, boot, False)

    def activate(self, release, boot_id):
        initial = self.read(release)
        if initial is None or initial.boot_id != boot_id:
            raise UpdateError("cannot confirm intended candidate process")
        gate = self._matching_admission(release.build_id, boot_id, release.version, release.schema)
        if gate.phase != "active":
            self._admit(release.build_id, boot_id, "active", release.version, release.schema)
        self._wait(release, boot_id, True)

    def restore(self, release):
        pid = self._pid()
        status = self.read(release)
        if status is None:
            if pid is not None:
                raise UpdateError("cannot prove the unrecognized process is absent")
            status = self.start_maintenance(release)
            pid = self._pid()
        if pid is None or pid != self._pid():
            raise UpdateError("expected returning process changed during recovery")
        gate = self._matching_admission(release.build_id, status.boot_id, release.version, release.schema)
        if not status.writes_enabled or gate.phase != "active":
            # Draining writes can finish previous work; they don't reopen intake.
            self.activate(release, status.boot_id)
        result = self._wait(release, status.boot_id, True)
        if pid != self._pid():
            raise UpdateError("new work restoration was not acknowledged by the expected process")
        return result

    def validate_slot(self, manifest, payload, old):
        if self.inventory() != old:
            raise UpdateError("runtime inventory changed")
        check_web_slot(payload, manifest.release.build_id, dict(manifest.files))

    def validate_boot(self, release, old):
        health = self.read(release)
        if health is None or health.writes_enabled or self.inventory() != old:
            raise UpdateError("candidate has not retained exact existing plugin archives")

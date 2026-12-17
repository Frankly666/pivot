from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from pivot_release_update.artifact import HttpsSource
from pivot_release_update.manifest import Release, UpdateError, authenticate, canonical_json
from pivot_release_update.supervisor import Health, ReleaseSupervisor, State


CHILD = """
import json, os, sys, uuid
state = {
    'schema': 'pg-1', 'build_id': sys.argv[1], 'boot_id': uuid.uuid4().hex,
    'database_ok': True, 'assets_ok': sys.argv[2] != 'bad-assets', 'writes_enabled': False
}
if sys.argv[2] == 'stale-boot':
    state['boot_id'] = sys.argv[3]
for line in sys.stdin:
    action = line.rstrip()
    if action == 'activate':
        state['writes_enabled'] = True
    if action == 'quiesce':
        state['writes_enabled'] = False
    if action == 'exit':
        break
    print(json.dumps(state), flush=True)
"""

FILES = {
    "frontend/dist/index.html": b"<main>v1.1.0</main>",
    "pivot_app/main.py": b"# candidate payload\n",
}


class Crash(BaseException):
    pass


def sha(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def package(entries: list[tuple[str, bytes, bytes]] | None = None) -> bytes:
    data = BytesIO()
    if entries is None:
        entries = [(name, body, tarfile.REGTYPE) for name, body in FILES.items()]
    with tarfile.open(fileobj=data, mode="w", format=tarfile.USTAR_FORMAT) as archive:
        for name, body, kind in entries:
            entry = tarfile.TarInfo(name)
            entry.type, entry.size = kind, len(body)
            archive.addfile(entry, BytesIO(body))
    return data.getvalue()


class FixtureSource:
    def __init__(self) -> None:
        self.calls = 0
        self.data = package()
        self.during_download = None

    @contextmanager
    def open_archive(self, _manifest):
        self.calls += 1
        if self.during_download:
            self.during_download()
        yield BytesIO(self.data)


class Host:
    def __init__(self) -> None:
        self.children: dict[str, subprocess.Popen[str]] = {}
        self.started: list[str] = []
        self.activated: list[str] = []
        self.state: dict[str, Health] = {}
        self.failure = ""
        self.old_boot = ""

    def read(self, release: Release) -> Health | None:
        child = self.children.get(release.build_id)
        if child is None or child.poll() is not None:
            return None
        return self.message(release, "read")

    def quiesce(self, release: Release) -> None:
        if self.failure == "busy":
            raise UpdateError("active task not drained")
        self.message(release, "quiesce")

    def start_maintenance(self, release: Release) -> Health:
        if self.failure == "start":
            raise UpdateError("synthetic startup failure")
        self.started.append(release.build_id)
        self.children[release.build_id] = subprocess.Popen(
            [sys.executable, "-B", "-u", "-c", CHILD, release.build_id, self.failure, self.old_boot],
            close_fds=True, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            env={"LANG": "C"},
        )
        result = self.message(release, "read")
        if self.failure == "crash-maintenance":
            raise Crash("crash before activation intent")
        return result

    def activate(self, release: Release, boot_id: str) -> None:
        current = self.read(release)
        assert current is not None and current.boot_id == boot_id
        assert not any(
            state.writes_enabled for name, state in self.state.items() if name != release.build_id
        ), "dual write ownership"
        self.activated.append(release.build_id)
        self.message(release, "activate")
        if self.failure == "crash-active":
            raise Crash("crash after admitting writes but before storing the result")

    def restore(self, release: Release) -> Health:
        self.failure = ""
        running = self.read(release) or self.start_maintenance(release)
        if not running.writes_enabled:
            self.activate(release, running.boot_id)
        restored = self.read(release)
        assert restored is not None
        return restored

    def stop(self, release: Release) -> None:
        if self.failure == "refuse-stop" and release.build_id == "baseline":
            return
        self.close_child(release.build_id)

    def close_child(self, build_id: str) -> None:
        child = self.children.pop(build_id, None)
        self.state.pop(build_id, None)
        if child is None:
            return
        child.terminate()
        try:
            child.wait(timeout=3)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait(timeout=3)
        for pipe in (child.stdin, child.stdout):
            if pipe:
                pipe.close()

    def close(self) -> None:
        for build_id in list(self.children):
            self.close_child(build_id)

    def message(self, release: Release, action: str) -> Health:
        child = self.children[release.build_id]
        assert child.stdin is not None and child.stdout is not None
        child.stdin.write(action + "\n")
        child.stdin.flush()
        result = Health(**json.loads(child.stdout.readline()))
        self.state[release.build_id] = result
        return result


class ReleaseTests(unittest.TestCase):
    def setUp(self) -> None:
        clean = TemporaryDirectory()
        self.addCleanup(clean.cleanup)
        home = Path(clean.name).resolve()
        self.root = home / "managed"
        self.root.mkdir(mode=0o700)
        (self.root / "releases").mkdir(mode=0o700)
        (self.root / "releases/baseline").mkdir(mode=0o700)
        (self.root / "current").symlink_to("releases/baseline")
        (self.root / "lock").touch(mode=0o600)
        self.user = {}
        for name in ("pivot-config", "magpie-session", "worker-identity", "user-plugin", "task-db"):
            path = home / name
            path.write_text(f"{name}-unchanged")
            self.user[path] = path.read_bytes()
        self.old = Release("1.0.0", "baseline", 1, "pg-1", 2)
        initial = State("test-install", self.old, None, 1, None)
        state = self.root / "state.json"
        state.write_bytes(canonical_json(asdict(initial)))
        state.chmod(0o600)
        self.key = Ed25519PrivateKey.generate()
        self.now = datetime(2026, 12, 15, tzinfo=timezone.utc)
        self.source = FixtureSource()
        self.host = Host()
        self.addCleanup(self.host.close)
        self.host.old_boot = self.host.restore(self.old).boot_id
        self.manager = self.supervisor()

    def supervisor(self, install_id: str = "test-install", key: bytes | None = None) -> ReleaseSupervisor:
        return ReleaseSupervisor(
            self.root, install_id=install_id, public_key=key or self.key.public_key().public_bytes_raw(),
            host_os="linux", arch="amd64", source=self.source, adapter=self.host, now=lambda: self.now,
        )

    def manifest(self, **overrides):
        fields = {
            "v": 1, "channel": "stable", "sequence": 2, "version": "1.1.0", "build_id": "candidate",
            "published_at": "2026-12-14T00:00:00Z", "expires_at": "2026-12-21T00:00:00Z",
            "os": "linux", "arch": "amd64", "updater_protocol": 1, "schema": "pg-1",
            "worker_protocol": 2, "archive_size": len(self.source.data), "archive_sha256": sha(self.source.data),
            "files": {path: sha(data) for path, data in FILES.items()},
        }
        fields.update(overrides)
        raw = canonical_json(fields)
        return raw, self.key.sign(raw)

    def apply(self, op="run-1", **overrides):
        return self.manager.apply(*self.manifest(**overrides), operation_id=op)

    def assert_user_untouched(self):
        self.assertEqual({p: p.read_bytes() for p in self.user}, self.user)

    def assert_baseline(self):
        self.assertEqual(os.readlink(self.root / "current"), "releases/baseline")
        self.assertEqual(self.host.read(self.old).writes_enabled, True)
        self.assert_user_untouched()

    def test_authentication_precedes_source_and_any_write(self):
        raw, signature = self.manifest()
        before = (self.root / "state.json").read_bytes()
        with self.assertRaisesRegex(UpdateError, "signature"):
            self.manager.apply(raw + b" ", signature, operation_id="check")
        with self.assertRaisesRegex(UpdateError, "length"):
            self.manager.apply(raw, b"", operation_id="check")
        with self.assertRaisesRegex(UpdateError, "signature"):
            self.supervisor(key=b"x" * 32).apply(raw, signature, operation_id="other-key")
        self.assertEqual(self.source.calls, 0)
        self.assertEqual((self.root / "state.json").read_bytes(), before)
        self.assert_baseline()

    def test_signed_duplicate_keys_and_noncanonical_or_unknown_fields_are_refused(self):
        raw, _ = self.manifest()
        for invalid in (b'{"version":"1.4.0",' + raw[1:], raw + b" ", self.manifest(extra=True)[0]):
            with self.subTest(invalid=invalid[-5:]), self.assertRaises(UpdateError):
                authenticate(invalid, self.key.sign(invalid), self.key.public_key().public_bytes_raw(), now=self.now)

    def test_stale_future_wrong_platform_protocol_and_downgrade_do_not_fetch(self):
        for change in (
            {"expires_at": "2026-12-15T00:00:00Z"}, {"published_at": "2026-12-16T00:00:00Z"},
            {"os": "win32"}, {"arch": "arm64"}, {"updater_protocol": 2}, {"worker_protocol": 3},
            {"schema": "pg-2"}, {"channel": "daily"}, {"sequence": 1}, {"sequence": True},
            {"version": "0.9.0"}, {"version": "1.0.0"}, {"version": "1.0.0-dev"},
        ):
            with self.subTest(change=change), self.assertRaises(UpdateError):
                self.apply(**change)
        self.assertEqual(self.source.calls, 0)
        self.assert_baseline()

    def test_unmanaged_identity_and_stale_lock_never_fetch(self):
        with self.assertRaisesRegex(UpdateError, "identity"):
            self.supervisor("different-install").apply(*self.manifest(), operation_id="run-1")
        (self.root / "lock").chmod(0o644)
        with self.assertRaisesRegex(UpdateError, "permissions"):
            self.apply()
        self.assertEqual(self.source.calls, 0)
        self.assert_baseline()

    def test_bad_archive_hash_or_file_hash_never_disturbs_current(self):
        for change in ({"archive_sha256": "0" * 64}, {"archive_size": 1}, {
            "files": {"frontend/dist/index.html": "1" * 64, "pivot_app/main.py": sha(FILES["pivot_app/main.py"])}
        }):
            with self.subTest(change=change), self.assertRaises(UpdateError):
                self.apply(**change)
        self.assertIsNone(self.manager.status().operation)
        self.assert_baseline()

    def test_block_unsupported_tar_metadata_and_unsigned_paths(self):
        permitted = [(name, body, tarfile.REGTYPE) for name, body in FILES.items()]
        for extra in (
            ("frontend/dist/index.html", b"duplicate", tarfile.REGTYPE),
            ("frontend/dist/link", b"", tarfile.SYMTYPE),
            ("frontend/dist/link", b"", tarfile.LNKTYPE),
            ("frontend/dist/empty", b"", tarfile.DIRTYPE),
            ("../user-plugin", b"outside", tarfile.REGTYPE),
            ("frontend/dist/no-signature.js", b"undeclared", tarfile.REGTYPE),
        ):
            self.source.data = package(permitted + [extra])
            with self.subTest(extra=extra[0]), self.assertRaises(UpdateError):
                self.apply()
        self.assertFalse((self.root / "releases/candidate").exists())
        self.assert_baseline()

    def test_verified_switch_and_retry_use_real_candidate_process_once(self):
        result = self.apply()
        self.assertEqual(result.operation.phase, "installed")
        new = self.host.read(result.current)
        self.assertTrue(new.writes_enabled)
        self.assertEqual(new.build_id, "candidate")
        self.assertNotEqual(new.boot_id, self.host.old_boot)
        self.assertFalse(self.host.read(self.old))
        self.assertEqual((self.root / "current/frontend/dist/index.html").read_bytes(), FILES["frontend/dist/index.html"])
        self.assertEqual(self.apply(), result)
        self.assertEqual(self.source.calls, 1)
        self.assertEqual(self.host.activated.count("candidate"), 1)
        with self.assertRaisesRegex(UpdateError, "different release"):
            self.apply(version="2.0.0")
        self.assert_user_untouched()

    def test_unhealthy_candidate_rolls_back_without_releasing_its_writes(self):
        self.host.failure = "bad-assets"
        result = self.apply()
        self.assertEqual(result.operation.phase, "rolled_back")
        self.assertNotIn("candidate", self.host.activated)
        self.assertEqual(self.apply(), result)
        with self.assertRaisesRegex(UpdateError, "high-water"):
            self.apply(op="duplicate-release")
        self.assert_baseline()

    def test_launch_failure_rolls_back(self):
        self.host.failure = "start"
        result = self.apply()
        self.assertEqual(result.operation.phase, "rolled_back")
        self.assert_baseline()

    def test_stale_boot_id_rolls_back(self):
        self.host.failure = "stale-boot"
        result = self.apply()
        self.assertEqual(result.operation.phase, "rolled_back")
        self.assertNotIn("candidate", self.host.activated)
        self.assert_baseline()

    def test_crash_before_activation_rolls_back(self):
        self.host.failure = "crash-maintenance"
        with self.assertRaises(Crash):
            self.apply()
        stopped_at = self.manager.status().operation
        self.assertEqual(stopped_at.phase, "prepared")
        self.assertFalse(self.host.read(stopped_at.target).writes_enabled)
        self.assertEqual(self.supervisor().recover().operation.phase, "rolled_back")
        self.assert_baseline()

    def test_crash_after_write_activation_only_recovers_candidate(self):
        self.host.failure = "crash-active"
        with self.assertRaises(Crash):
            self.apply()
        pending = self.manager.status().operation
        self.assertEqual(pending.phase, "activating")
        self.assertTrue(self.host.read(pending.target).writes_enabled)
        self.assertEqual(self.supervisor().recover().operation.phase, "installed")
        self.assertIsNone(self.host.read(self.old))
        self.assertEqual(self.host.activated.count("candidate"), 1)
        self.assert_user_untouched()

    def test_uncertain_active_version_does_not_restart_previous(self):
        self.host.failure = "crash-active"
        with self.assertRaises(Crash):
            self.apply()
        self.host.stop(self.manager.status().operation.target)
        with self.assertRaisesRegex(UpdateError, "activation still unconfirmed"):
            self.supervisor().recover()
        self.assertIsNone(self.host.read(self.old))
        self.assertEqual(self.host.started.count("baseline"), 1)
        self.assert_user_untouched()

    def test_release_origin_is_https_only_and_refuses_redirects(self):
        from pivot_release_update.artifact import _NoRedirect

        for origin in (
            "http://release.test", "https://user@release.test", "https://release.test/path",
            "https://release.test?injected=1", "https://release.test#bad",
        ):
            with self.subTest(origin=origin), self.assertRaises(UpdateError):
                HttpsSource(origin)
        HttpsSource("https://release.test")
        with self.assertRaisesRegex(UpdateError, "redirect"):
            _NoRedirect().redirect_request(None, None, 302, "", {}, "https://other.test/")

    def test_crash_between_durable_admission_and_publishing_build_recovers(self):
        with patch("pivot_release_update.supervisor.os.rename", side_effect=Crash("power loss")):
            with self.assertRaises(Crash):
                self.apply()
        self.assertEqual(self.manager.status().operation.phase, "prepared")
        self.assertEqual(self.manager.status().high_water, 2)
        self.assertFalse((self.root / "releases/candidate").exists())
        self.assertEqual(self.supervisor().recover().operation.phase, "rolled_back")
        self.assert_baseline()

    def test_recovery_gate_does_not_start_candidate_if_old_service_still_owns_process(self):
        for problem in ("busy", "refuse-stop"):
            with self.subTest(problem=problem):
                self.host.failure = problem
                sequence = self.manager.status().high_water + 1
                result = self.apply(
                    op=f"try-{problem}", sequence=sequence,
                    version=f"1.{sequence}.0", build_id=f"build-{problem}",
                )
                self.assertEqual(result.operation.phase, "rolled_back")
                self.assertNotIn(f"build-{problem}", self.host.started)
                self.assert_baseline()

    def test_duplicate_click_while_lock_is_held_does_not_fetch_twice(self):
        def concurrent():
            with self.assertRaisesRegex(UpdateError, "already running"):
                self.apply()
        self.source.during_download = concurrent
        self.assertEqual(self.apply().operation.phase, "installed")
        self.assertEqual(self.source.calls, 1)


if __name__ == "__main__":
    unittest.main()

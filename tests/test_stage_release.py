"""Signed stable staging tests. Network responses are synthetic; signatures are real."""

import base64
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import tarfile
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from email.message import Message
from pathlib import Path
from unittest.mock import AsyncMock, patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from tools import stage_release as app


def canonical(doc):
    return json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()


def b64(raw):
    return base64.b64encode(raw).decode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


class Response(io.BytesIO):
    def __init__(self, raw, status=200, **headers):
        super().__init__(raw)
        self.status = status
        self.headers = Message()
        self.headers["Content-Length"] = str(len(raw))
        for name, value in headers.items():
            self.headers[name] = value


class StagingFixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.old = self.root / "existing"
        self.old.write_bytes(b"untouched")
        self.key = Ed25519PrivateKey.generate()
        self.pin = self.key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        self.files = {"pivot_app/main.py": b"# test\n", "frontend/dist/index.html": os.urandom(73000)}
        self.sidecars = {}
        for field, (name, _) in app.SIDECARS.items():
            self.files[name] = canonical({"name": name})
            self.sidecars[field] = b64(self.files[name])
        now = datetime.now(timezone.utc)
        self.m = {
            "v": 1, "channel": "stable", "os": "linux", "arch": "amd64", "version": "1.10.0",
            "schema": "s1", "build_id": "a" * 40, "sequence": 7, "worker_protocol": 1,
            "updater_protocol": 1, "files": {n: sha(data) for n, data in self.files.items()},
            "published_at": (now - timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "expires_at": (now + timedelta(hours=5)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        self.host = "https://github.com/" + app.REPO
        self.repo = {"full_name": app.REPO, "id": app.REPO_ID, "archived": False,
                     "private": False, "visibility": "public"}
        self.release = {"tag_name": "v1.10.0", "immutable": True, "draft": False, "prerelease": False,
                        "html_url": self.host + "/releases/tag/v1.10.0"}
        self.pack()
        self.redirect = f"https://{app.CDN}/github-production-release-asset/{app.REPO_ID}/uuid?value=secret"
        self.calls = []
        transport = patch.object(app, "response", self.mock_response)
        transport.start()
        self.addCleanup(transport.stop)

    def pack(self, extra=None):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w", format=tarfile.USTAR_FORMAT) as tar:
            for name, data in self.files.items():
                member = tarfile.TarInfo(name)
                member.size, member.mode = len(data), 0o777
                tar.addfile(member, io.BytesIO(data))
            if extra is not None:
                tar.addfile(extra)
        self.payload = buf.getvalue()
        self.m.update(archive_size=len(self.payload), archive_sha256=sha(self.payload))
        name = sha(self.payload) + ".tar"
        self.asset = {"state": "uploaded", "name": name, "size": len(self.payload),
                      "digest": "sha256:" + sha(self.payload),
                      "browser_download_url": self.host + "/releases/download/v1.10.0/" + name}
        self.release["assets"] = [self.asset]

    def feed(self):
        raw = canonical(self.m)
        return canonical({"v": 1, "manifest_b64": b64(raw),
                          "signature_b64": b64(self.key.sign(raw)), **self.sidecars})

    def mock_response(self, host, path):
        self.calls.append((host, path))
        if host == "raw.githubusercontent.com":
            self.assertEqual(path, f"/{app.REPO}/refs/heads/release-channel/stable/feed.json")
            return Response(self.feed())
        if host == "api.github.com":
            if path == app.API:
                return Response(canonical(self.repo))
            self.assertEqual(path, app.API + "/releases/tags/" + self.release["tag_name"])
            return Response(canonical(self.release))
        if host == "github.com":
            self.assertEqual("https://" + host + path, self.asset["browser_download_url"])
            return Response(b"", status=302, Location=self.redirect)
        self.assertEqual((host, path), (app.CDN, self.redirect.split(app.CDN)[1]))
        return Response(self.payload)

    def assert_intact(self):
        self.assertEqual(self.old.read_bytes(), b"untouched")
        self.assertEqual(list(self.root.iterdir()), [self.old])

    def reject(self, **options):
        with self.assertRaises(app.Mismatch):
            app.stage(self.root, self.pin, **options)
        self.assert_intact()


class Staging(StagingFixture):
    def test_first_install_cli(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            app.main(["--root", str(self.root), "--public-key", self.pin.hex()])
        result = json.loads(output.getvalue())
        self.assertEqual(result["state"], "staged")
        self.assertEqual(result["archive_sha256"], sha(self.payload))
        directory = Path(result["directory"])
        self.assertEqual(directory.parent, self.root)
        self.assertTrue(directory.name.startswith("inactive-"))
        self.assertEqual(directory.stat().st_mode & 0o777, 0o700)
        self.assertEqual((directory / "feed.json").read_bytes(), self.feed())
        for name, data in self.files.items():
            path = directory / "payload" / name
            self.assertEqual(path.read_bytes(), data)
            self.assertFalse(path.stat().st_mode & 0o111)
        self.assertEqual(self.old.read_bytes(), b"untouched")

    def test_upgrade_progress(self):
        events = []
        got = app.stage(self.root, self.pin, current_version="1.9.9", current_sequence=6,
                        current_build_id="b" * 40,
                        progress=lambda a, b: events.append((a, b)))
        self.assertEqual(got["version"], "1.10.0")
        self.assertGreater(len(events), 1)
        self.assertEqual(events, sorted(events))
        self.assertEqual(events[-1], (len(self.payload), len(self.payload)))

    def test_current_and_downgrade(self):
        self.assertIsNone(app.stage(self.root, self.pin, current_version="1.10.0", current_sequence=7,
                                    current_build_id="a" * 40))
        self.reject(current_version="1.10.0", current_sequence=7, current_build_id="b" * 40)
        for installed, n in [("1.11.0", 6), ("1.0.1", 7), ("1.0.1", True), ("1.9.9", None), (None, 6)]:
            self.reject(current_version=installed, current_sequence=n, current_build_id="b" * 40)
        self.assertTrue(all(url == app.CHANNEL for _, url in self.calls))

    def test_invalid_signature_and_sidecar(self):
        self.pin = Ed25519PrivateKey.generate().public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        self.reject()
        self.pin = self.key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        self.sidecars["notes_b64"] = b64(b"different")
        self.reject()
        self.assertEqual(len(self.calls), 2)

    def test_signed_bad_fields(self):
        original = self.m
        for field, value in (("expires_at", "2000-01-01T00:00:00Z"), ("v", True),
                             ("sequence", False), ("channel", "testing"), ("os", "darwin"),
                             ("arch", "arm64"), ("archive_size", app.MAX_ARCHIVE + 1),
                             ("version", "1.10.0-rc1"), ("unknown", 1)):
            self.m = original | {field: value}
            self.reject()
        self.assertTrue(all(url == app.CHANNEL for _, url in self.calls))

    def test_metadata_must_match_signed_bytes_before_download(self):
        original = self.asset.copy()
        for field, value in (("size", 1), ("digest", "sha256:" + "e" * 64)):
            self.asset.update(original, **{field: value})
            self.reject()
        self.asset.update(original)
        self.repo["id"] += 1
        self.reject()
        self.assertNotIn("github.com", [host for host, _ in self.calls])

    def test_cdn_and_error_redaction(self):
        valid = self.redirect
        for bad in (valid.replace("https:", "http:"), valid.replace(str(app.REPO_ID), "23"),
                    valid.replace(app.CDN, app.CDN + ".invalid"), valid.replace(app.CDN, "user@" + app.CDN),
                    valid + "#part", valid.replace(app.CDN, app.CDN + ":443")):
            self.redirect = bad
            self.reject()
        self.assertNotIn(app.CDN, [host for host, _ in self.calls])
        error = io.StringIO()
        with contextlib.redirect_stderr(error), self.assertRaises(SystemExit):
            app.main(["--root", str(self.root), "--public-key", self.pin.hex()])
        self.assertNotIn("secret", error.getvalue())

    def test_unsafe_parent(self):
        parent = self.root / "writable"
        parent.mkdir()
        parent.chmod(0o777)
        child = parent / "private"
        child.mkdir(mode=0o700)
        with self.assertRaises(app.Mismatch):
            app.stage(child, self.pin)
        self.assertFalse(self.calls)

    def test_hidden_until_complete(self):
        def interrupted(_n, _size):
            self.assertFalse(list(self.root.glob("inactive-*")))
            raise InterruptedError

        with self.assertRaises(InterruptedError):
            app.stage(self.root, self.pin, progress=interrupted)
        self.assert_intact()

    def test_transfer(self):
        original = self.payload
        for bad in (original[:-1], original + b"0", b"X" + original[1:]):
            self.payload = bad
            self.reject()
        for stream in (Response(b"x", **{"Content-Encoding": "gzip"}), Response(b"x", status=404),
                       Response(b"x", **{"Transfer-Encoding": "chunked"})):
            with self.assertRaises(app.Mismatch):
                list(app.chunks(stream, 1))

    def test_signed_bad_archive(self):
        for kind, name in ((tarfile.SYMTYPE, "pivot_app/main.py"), (tarfile.REGTYPE, "pivot_app/main.py"),
                           (tarfile.REGTYPE, "pivot_app/new.py"), (tarfile.GNUTYPE_SPARSE, "pivot_app/x")):
            member = tarfile.TarInfo(name)
            member.type = kind
            self.pack(member)
            self.reject()
        self.files["pivot_app/main.py"] = b"changed"
        self.pack()
        self.reject()
        self.files.pop("pivot_app/main.py")
        self.pack()
        self.reject()

    def test_unsafe_signed_paths(self):
        for bad in ("pivot_app/../other", "/abs", "unlisted/a", "frontend/dist//asset"):
            self.m["files"][bad] = sha(b"")
            self.reject()
            del self.m["files"][bad]
        self.assertTrue(all(url == app.CHANNEL for _, url in self.calls))

    def test_recheck_expiry_before_handoff(self):
        with patch.object(app, "valid_now", side_effect=[None, app.Mismatch("expired")]):
            self.reject()

    def test_symlink_destination_and_incomplete_download(self):
        alias = self.root / "alias"
        alias.symlink_to(self.root)
        with self.assertRaises(app.Mismatch):
            app.stage(alias, self.pin)
        self.assertFalse(self.calls)
        stream = Response(b"123")
        stream.headers.replace_header("Content-Length", "4")
        with self.assertRaises(app.Mismatch):
            list(app.chunks(stream, 4, exact=True))


class WebDiscovery(StagingFixture):
    route = "/api/v1/user/release-status"

    def setUp(self):
        super().setUp()
        from tools.release_monitor import ReleaseMonitor

        # Exercise the actual app factory from the staged, signed entry file.
        name = "pivot_app/main.py"
        self.files[name] = (Path(__file__).resolve().parents[1] / name).read_bytes()
        self.m["files"][name] = sha(self.files[name])
        self.pack()
        self.staged = app.stage(self.root, self.pin)
        self.active = Path(self.staged["directory"])
        main = self.active / "payload" / name
        spec = importlib.util.spec_from_file_location("pivot_web_entry_under_test", main)
        self.entry = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.entry)
        self.monitor = ReleaseMonitor(active_directory=self.active, public_key=self.pin,
                                      feed_sha256=self.staged["feed_sha256"], build_id=self.m["build_id"])
        self.calls.clear()

    @contextlib.contextmanager
    def client(self, *, provisioned=True):
        from fastapi.testclient import TestClient

        cfg = self.entry.AppSettings(root_dir=self.root, database_url="", admin_token="",
                                     model_gateway_url="", model_api_key="", router_model="", use_fake_router=True)
        with patch.object(self.entry, "Ledger"), patch.object(self.entry.TurnRunner, "recover", new_callable=AsyncMock):
            service = self.entry.create_app(cfg, release_monitor=self.monitor if provisioned else None)
            with TestClient(service) as client:
                yield client

    def expect(self, client, **expected):
        end = time.monotonic() + 2
        while True:
            response = client.get(self.route)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["cache-control"], "no-store")
            if response.json() == expected or time.monotonic() >= end:
                break
            time.sleep(0.01)
        self.assertEqual(response.json(), expected)

    def advance(self):
        self.m.update(version="1.11.0", sequence=8, build_id="b" * 40)
        self.release.update(tag_name="v1.11.0", html_url=self.host + "/releases/tag/v1.11.0")
        self.asset["browser_download_url"] = self.asset["browser_download_url"].replace("v1.10.0", "v1.11.0")

    def test_unmanaged_or_tampered_local_receipt_disables_network(self):
        with self.client(provisioned=False) as client:
            self.expect(client, state="disabled")
        (self.active / "feed.json").write_bytes(b"{}")
        with self.client() as client:
            self.expect(client, state="disabled")
        self.assertEqual(self.calls, [])

    def test_wrong_running_identity_disables_network(self):
        self.monitor._build = "c" * 40
        with self.client() as client:
            self.expect(client, state="disabled")
        self.assertEqual(self.calls, [])

    def test_cached_current_and_shutdown(self):
        with self.client() as client:
            for _ in range(3):
                self.expect(client, state="current", version="1.10.0")
        self.assertEqual(self.calls, [("raw.githubusercontent.com", app.CHANNEL)])
        self.assertEqual(self.monitor.snapshot(), {"state": "disabled"})

    def test_new_release_metadata_only(self):
        self.advance()
        with self.client() as client:
            self.expect(client, state="available", version="1.11.0")
            self.assertEqual([host for host, _ in self.calls],
                             ["raw.githubusercontent.com", "api.github.com", "api.github.com"])
            with patch("tools.release_monitor.time.monotonic", return_value=float("inf")):
                self.assertEqual(self.monitor.snapshot(), {"state": "unavailable"})

    def test_corrupt_foreign_or_rollback_never_available(self):
        self.advance()
        self.repo["id"] += 1
        with self.client() as client:
            self.expect(client, state="unavailable")
        self.repo["id"] = app.REPO_ID
        self.m["sequence"] = 6
        with self.client() as client:
            self.expect(client, state="unavailable")
        self.m["sequence"] = 8
        self.key = Ed25519PrivateKey.generate()
        with self.client() as client:
            self.expect(client, state="unavailable")

    def test_cache_clears_after_failed_refresh(self):
        self.advance()
        with patch("tools.release_monitor.INTERVAL", 0.25), self.client() as client:
            self.expect(client, state="available", version="1.11.0")
            self.release["immutable"] = False
            self.expect(client, state="unavailable")
            deadline = time.monotonic() + 2
            while len(self.calls) < 6 and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertGreaterEqual(len(self.calls), 6)
            self.expect(client, state="unavailable")

    def test_blocked_feed_does_not_block_health_or_shutdown(self):
        blocked, release, finished = threading.Event(), threading.Event(), threading.Event()

        def stalled(*_):
            blocked.set()
            release.wait(4)
            finished.set()
            raise OSError("private diagnostic")

        with patch.object(app, "response", stalled):
            try:
                with self.client() as client:
                    self.assertTrue(blocked.wait(1))
                    self.expect(client, state="checking")
                    self.assertEqual(client.get("/api/health").status_code, 200)
                self.assertFalse(finished.is_set())
            finally:
                release.set()
            self.assertTrue(finished.wait(1))
            self.assertEqual(self.monitor.snapshot(), {"state": "disabled"})


if __name__ == "__main__":
    unittest.main()

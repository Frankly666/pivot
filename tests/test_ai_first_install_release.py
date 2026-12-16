"""One AI install against a signed fixture and isolated real Web/PG children."""

import hashlib
import http.client
import importlib.util
import io
import json
import os
import sys
import socket
import time
import tarfile
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from test_stage_release import StagingFixture, b64, canonical, sha
from tools import activation_receipt, first_install, launch_managed_web, stage_release

FOUNDATION = Path(__file__).resolve().parents[1]
BASE = "3" * 64


class Process:
    def __init__(self, pid):
        self.pid = pid

    def poll(self):
        return None


class FirstInstall(StagingFixture):
    def pack_selected(self):
        for package in launch_managed_web.ROOT_PACKAGES:
            for file in (FOUNDATION / package).rglob("*.py"):
                self.files[file.relative_to(FOUNDATION).as_posix()] = file.read_bytes()
        self.files["frontend/dist/index.html"] = b'<!doctype html><script type="module" src="/pivot2/assets/fixture.js"></script>'
        self.files["frontend/dist/assets/fixture.js"] = b'console.log("signed fixture only");'
        self.files["frontend/dist/assets/aaa-unrelated.js"] = b'console.log("not the entry");'
        self.files["pivot_app/release_base.json"] = canonical({"base_sha256": BASE, "v": 1})
        self.sidecars["foundation_b64"] = b64(self.files["pivot_app/release_base.json"])
        self.m["files"] = {name: sha(raw) for name, raw in self.files.items()}
        self.pack()

    def test_refuses_existing_instance_before_network(self):
        opts = dict(home=self.root, pg_bin="/fake", key=self.pin, foundation_sha=BASE,
                    domain="http://pivot.intra/pivot2/", magpie_port=26001, magpie_web_port=26002)
        with patch.object(Path, "is_file", return_value=True), patch.object(os, "access", return_value=True):
            with self.assertRaises(stage_release.Mismatch), first_install.first_install(
                    launch_managed_web, stage_release, **opts):
                self.fail("An existing installation cannot be overwritten")
        self.assertFalse(self.calls)
        self.assertEqual(self.old.read_bytes(), b"untouched")

    def test_refuses_false_endpoint(self):
        for value in ("http://localhost/pivot2/", "http://127.0.0.1/pivot2/",
                      "file://pivot.intra/pivot2/", "http://pivot.intra/admin",
                      "http://admin:pw@pivot.intra/pivot2/"):
            with self.assertRaises(ValueError):
                first_install.ingress(value, stage_release)
        self.assertEqual(first_install.ingress("http://pivot.intra/pivot2/", stage_release),
                         "http://pivot.intra/pivot2/")

    def test_foreign_database_identity_never_used(self):
        data = self.root / "pgdata"
        data.mkdir()
        record = data / "postmaster.pid"
        lines = ["42", str(data), "123", "22002", "", "127.0.0.1", "0", "ready"]
        record.write_text("\n".join(lines), encoding="utf-8")
        self.assertTrue(first_install.pg_owned(Process(42), data, 22002))
        self.assertFalse(first_install.pg_owned(Process(41), data, 22002))
        with patch.object(first_install, "child_command",
                          side_effect=AssertionError("Foreign listener must not receive credentials")):
            with self.assertRaises(stage_release.Mismatch):
                first_install.migrate(stage_release, None, Process(41), data, 22002, "test", "x", "y", data)
        self.assertFalse(first_install.pg_owned(Process(42), data, 22001))
        record.write_text("\n".join([*lines[:-1], "starting"]), encoding="utf-8")
        self.assertFalse(first_install.pg_owned(Process(42), data, 22002))

    def test_signed_html_points_to_the_entry_not_an_unrelated_chunk(self):
        table = {"frontend/dist/assets/a.js": "hash", "frontend/dist/assets/z.js": "hash"}
        page = b'<script type="module" src="/pivot2/assets/z.js"></script>'
        self.assertEqual(first_install.web_entry(page, table), ("/pivot2/assets/z.js", "frontend/dist/assets/z.js"))
        for broken in (page.replace(b"z.js", b"missing.js"), page.replace(b"/pivot2", b"https://other/pivot2"),
                       page + b'<script type="module" src="/pivot2/assets/a.js"></script>'):
            with self.assertRaises(ValueError):
                first_install.web_entry(broken, table)

    def test_interrupted_activation_does_not_publish_record(self):
        with patch.object(os, "fsync", side_effect=[None, OSError("interrupted")]):
            with self.assertRaises(OSError):
                activation_receipt.commit(self.root, {"status": "fixture"})
        self.assertFalse((self.root / "active.json").exists())
        self.assertFalse(list(self.root.glob(".activation-*")))

    def test_new_install_end_to_end(self):
        if os.getenv("PIVOT_RUN_FIRST_BOOT_PG") != "1":
            self.skipTest("Opt in to real isolated PostgreSQL and Web subprocesses")
        self.pack_selected()
        pg_bin = Path(importlib.util.find_spec("pgserver").submodule_search_locations[0]) / "pginstall/bin"
        new = self.root / "new"
        use = first_install.web_command

        def fixture_web_command(*args):
            cmd = use(*args)
            feed = (Path(args[1]["directory"]) / "feed.json").read_bytes()
            site = [str(Path(path).resolve()) for path in sys.path if path.endswith("site-packages")]
            # Only the remote read in the child is substituted. Real sockets,
            # the inherited listener and the actual launcher/app remain in use.
            # The fixture's extra cryptography lives in a second test-only
            # site-packages dir not used by a normal provisioned runtime.
            body = f"""
import sys, runpy, http.client, io
from email.message import Message
sys.path.extend({site!r})
feed = {feed!r}
def response(connection):
    assert connection.host == "raw.githubusercontent.com"
    handle = io.BytesIO(feed)
    handle.status = 200
    handle.headers = Message()
    handle.headers["Content-Length"] = str(len(feed))
    return handle
http.client.HTTPSConnection.getresponse = response
http.client.HTTPSConnection.request = lambda *_args, **_kw: None
if "--resume-activated" in sys.argv:
    import importlib.util
    from datetime import datetime, timedelta
    spec = importlib.util.spec_from_file_location("test_clock_launcher", {cmd[3]!r})
    fixture = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fixture)
    stager = fixture.foundation()
    class Future(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) + timedelta(days=31)
    stager.datetime = Future
sys.argv[0] = {cmd[3]!r}
runpy.run_path({cmd[3]!r}, run_name="__main__")
"""
            return [*cmd[:3], "-c", body, *cmd[4:]]

        poisoned = {"PGHOSTADDR": "127.0.0.2", "PGSERVICE": "do-not-use", "PGPORT": "8441"}
        with patch.object(first_install, "web_command", side_effect=fixture_web_command), patch.dict(os.environ, poisoned):
            with first_install.first_install(
                launch_managed_web, stage_release, home=new, pg_bin=pg_bin,
                key=self.pin, foundation_sha=BASE, domain="http://pivot.intra/pivot2/",
                magpie_port=26001, magpie_web_port=26002,
            ) as (proof, pg_process, web_process):
                self.assertEqual(proof["state"], "local-ready")
                self.assertEqual(proof["version"], self.m["version"])
                self.assertFalse(proof["ingress_verified"])
                port = proof["local_port"]
                health = json.loads(first_install.get(port, "/pivot2/api/health", 1024))
                self.assertGreaterEqual(health["plugins"], 4)
                prefix = "/pivot2/api/v1/user/"
                with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=3)) as connection:
                    connection.request("GET", prefix + "worker-package")
                    with connection.getresponse() as result:
                        self.assertEqual(result.status, 200)
                        bundle = result.read(2**20)
                        expected = hashlib.sha256(bundle).hexdigest()
                        self.assertEqual(result.getheader("X-Pivot-Sha256"), expected)
                    connection.request("POST", prefix + "join-codes", body=b'{}',
                                       headers={"Content-Type": "application/json"})
                    with connection.getresponse() as result:
                        self.assertEqual(result.status, 200)
                        receipt = json.loads(result.read(2**20))
                        self.assertEqual(receipt["package_sha256"], expected)
                        joined_id = receipt["code_id"]
                with tarfile.open(fileobj=io.BytesIO(bundle), mode="r:gz") as tb:
                    self.assertIn("pivot_worker/__main__.py", tb.getnames())
                    self.assertGreaterEqual(len(tb.getnames()), 13)
                script = first_install.get(port, prefix + "worker-bootstrap.sh", 2**20)
                self.assertIn(hashlib.sha256(bundle).hexdigest().encode(), script)
                profile = next(new.glob("instance-*/web.json"))
                self.assertEqual(profile.stat().st_mode & 0o777, 0o600)
                self.assertEqual((new / "first-install.log").stat().st_mode & 0o777, 0o600)
                self.assertFalse((new / "bootstrap-password").exists())
                self.assertIsNone(pg_process.poll())
                self.assertIsNone(web_process.poll())
        self.assertIsNotNone(pg_process.poll())
        self.assertIsNotNone(web_process.poll())
        self.assertEqual(self.old.read_bytes(), b"untouched")

        activated_path = new / "active.json"
        self.assertEqual(activated_path.stat().st_mode & 0o777, 0o600)
        saved = activated_path.read_bytes()
        options = dict(home=new, pg_bin=pg_bin, key=self.pin, foundation_sha=BASE)
        staged_calls = self.calls.copy()
        expired_clock = datetime.now(timezone.utc) + timedelta(days=31)

        class Future(datetime):
            @classmethod
            def now(cls, tz=None):
                return expired_clock

        with patch.object(first_install, "web_command", side_effect=fixture_web_command), \
                patch.object(first_install, "migrate", side_effect=AssertionError("must not migrate")), \
                patch.object(stage_release, "stage", side_effect=AssertionError("must not download")), \
                patch.object(stage_release, "datetime", Future):
            with first_install.resume(launch_managed_web, stage_release, **options) as (running, db, web):
                self.assertEqual(running, proof)
                codes = json.loads(first_install.get(port, prefix + "join-codes", 2**20))
                self.assertIn(joined_id, [code["code_id"] for code in codes])
                deadline = time.monotonic() + 2
                while True:
                    status = json.loads(first_install.get(port, prefix + "release-status", 1024))
                    if status["state"] != "checking" or time.monotonic() > deadline:
                        break
                    time.sleep(0.05)
                self.assertEqual(status, {"state": "unavailable"})
        self.assertIsNotNone(db.poll())
        self.assertIsNotNone(web.poll())
        self.assertEqual(self.calls, staged_calls)
        self.assertEqual(activated_path.read_bytes(), saved)
        doc = json.loads(saved)
        with patch.object(first_install, "child", side_effect=AssertionError("Must not start any owned child")):
            for wrong in (doc | {"home": str(self.root)}, doc | {"database_id": "1" * 19},
                          doc | {"key_sha256": "b" * 64}, doc | {"profile_sha256": "0" * 64}):
                activated_path.write_bytes(canonical(wrong))
                with self.assertRaises(ValueError), first_install.resume(launch_managed_web, stage_release, **options):
                    self.fail("A mismatching activation record was accepted")
            activated_path.write_bytes(saved)
            with closing(socket.socket()) as occupied:
                occupied.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                occupied.bind(("127.0.0.1", port))
                occupied.listen(1)
                with self.assertRaises(OSError), first_install.resume(launch_managed_web, stage_release, **options):
                    self.fail("Could not reserve the original Web port")
        self.assertEqual(profile.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.old.read_bytes(), b"untouched")

"""One AI install against a signed fixture and isolated real Web/PG children."""

import hashlib
import http.client
import importlib.util
import io
import json
import os
import sys
import tarfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from test_stage_release import StagingFixture, b64, canonical, sha
from tools import first_install, launch_managed_web, stage_release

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
        self.files["frontend/dist/index.html"] = b'<!doctype html><script src="/pivot2/assets/fixture.js"></script>'
        self.files["frontend/dist/assets/fixture.js"] = b'console.log("signed fixture only");'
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
                        self.assertEqual(json.loads(result.read(2**20))["package_sha256"], expected)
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

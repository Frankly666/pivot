"""First-install controller and web-updater alignment on the pinned Release.

No production Release, signing key, PostgreSQL server or browser ingress is
assumed. Local Git objects and private files are real; GitHub reads are fixtures.
"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import first_install, source_release_monitor as monitor
from tools import stable_source as pinned

ROOT = Path(__file__).resolve().parents[1]


class InstallerContract(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="pivot-install-controller-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.home = self.root / "instance"
        self.home.mkdir(mode=0o700)
        self.tag, self.commit = "v1.0.0", "a" * 40
        self.assets = "b" * 64
        self.profile_sha = "c" * 64
        self.pin_patch = patch.object(pinned, "PIN", (self.tag, self.commit))
        self.pin_patch.start()
        self.addCleanup(self.pin_patch.stop)
        self.pin_file = ROOT / "tools" / "controller_pin.json"
        self.pin_file.write_bytes(json.dumps({"v": 1, "tag": self.tag, "commit": self.commit,
                                             "archive": {"name": "pivot.tar.gz", "size": 100,
                                                         "sha256": "d" * 64}}).encode())
        self.addCleanup(lambda: self.pin_file.unlink(missing_ok=True))
        self.file_patch = patch.object(pinned, "PIN_FILE", self.pin_file.name)
        self.file_patch.start()
        self.addCleanup(self.file_patch.stop)

    def activation(self, **overrides):
        doc = {"v": 1, "home": str(self.home), "profile": "instance-" + "e" * 24 + "/web.json",
               "profile_sha256": self.profile_sha, "slot": "source-" + self.commit[:12],
               "tag": self.tag, "commit": self.commit, "assets_sha256": self.assets,
               "database_id": "1234567890", "internal_url": "http://pivot.intra/pivot2/",
               "pg_bin": "/opt/pg/bin"}
        doc.update(overrides)
        return doc

    def test_default_pin_file_is_unpublished_and_stop_is_explicit(self):
        from importlib import reload
        saved = pinned.PIN, pinned.PIN_FILE
        try:
            reloaded = reload(pinned)
            self.assertEqual(reloaded.PIN, ("", ""))
            with self.assertRaisesRegex(reloaded.Mismatch, "No independently pinned"):
                reloaded.live_pin()
            with self.assertRaisesRegex(reloaded.Mismatch, "No independently pinned"):
                reloaded.release_identity()
            doc = reloaded.canonical((ROOT / "tools/first_install_pin.json").read_bytes())
            self.assertEqual(doc["archive"]["sha256"], "")
        finally:
            pinned.PIN, pinned.PIN_FILE = saved
            reload(pinned)

    def test_web_updater_starts_from_the_same_pinned_release(self):
        watcher = monitor.SourceReleaseMonitor(checkout=self.root, installed_tag=self.tag,
                                              installed_commit=self.commit)
        self.assertEqual(watcher.installed, (self.tag, self.commit))
        with self.assertRaises(pinned.Mismatch):
            monitor.SourceReleaseMonitor(checkout=self.root, installed_tag=self.tag,
                                        installed_commit="b" * 40)
        with patch.object(pinned, "PIN", ("", "")):
            self.assertEqual(monitor.SourceReleaseMonitor(
                checkout=self.root, installed_tag="v0.9.0", installed_commit="b" * 40).installed,
                ("v0.9.0", "b" * 40))

    def test_web_command_exposes_only_pinned_identity(self):
        cmd = first_install.web_command(self.root / ("source-" + self.commit[:12]),
                                       self.home / ("instance-" + "e" * 24) / "web.json",
                                       self.profile_sha, Path("/opt/pg/bin"), "1234567890",
                                       self.tag, self.commit, self.assets, 7)
        self.assertEqual(cmd[:3], [first_install.sys.executable, "-I", "-B"])
        self.assertEqual(cmd[4:18], ["--tag", self.tag, "--commit", self.commit,
                                     "--assets-sha256", self.assets, "--profile",
                                     str(self.home / ("instance-" + "e" * 24) / "web.json"),
                                     "--profile-sha256", self.profile_sha,
                                     "--pg-bin", "/opt/pg/bin", "--pg-system-id", "1234567890"])
        self.assertIn("--listener-fd", cmd)
        self.assertIn("7", cmd)
        self.assertNotIn("--public-key", cmd)
        self.assertNotIn("--base-sha256", cmd)
        self.assertNotIn("--feed-sha256", cmd)
        resume = first_install.web_command(self.root / "slot", Path("/p"), "e" * 64, Path("/pg"),
                                          "1" * 10, self.tag, self.commit, self.assets, 8, resume=True)
        self.assertEqual(resume[-1], "--resume-activated")

    def test_active_record_must_match_pinned_identity(self):
        from tools import source_service

        def check(doc):
            path = self.home / "active.json"
            path.write_bytes(json.dumps(doc, sort_keys=True, separators=(",", ":")).encode())
            path.chmod(0o600)
            return source_service.activated_record(self.home, self.tag, self.commit, self.assets)

        self.assertEqual(check(self.activation()), self.activation())
        for wrong in (self.activation(tag="v1.0.1"), self.activation(commit="b" * 40),
                      self.activation(assets_sha256="f" * 64), self.activation(home=str(self.root)),
                      self.activation(slot="wip-slot"), self.activation(v=2),
                      self.activation() | {"extra": 1}):
            with self.subTest(wrong=wrong), self.assertRaises(pinned.Mismatch):
                check(wrong)
        loose = self.home / "active.json"
        loose.write_bytes(json.dumps(self.activation()).encode())
        loose.chmod(0o644)
        with self.assertRaises(pinned.Mismatch):
            source_service.activated_record(self.home, self.tag, self.commit, self.assets)

    def test_resume_refuses_a_different_pin_or_existing_port_before_children(self):
        with patch.object(first_install, "cluster_id", side_effect=AssertionError("must not touch PG")), \
                patch.object(first_install, "child", side_effect=AssertionError("must not start a child")):
            with self.assertRaises(pinned.Mismatch), first_install.resume(
                    pinned, home=self.home, pg_bin=Path("/opt/pg/bin")):
                self.fail("Missing activation record must stop")
        path = self.home / "active.json"
        path.write_bytes(json.dumps(self.activation(tag="v0.9.0")).encode())
        path.chmod(0o600)
        with patch.object(first_install, "child", side_effect=AssertionError("must not start a child")):
            with self.assertRaises(pinned.Mismatch), first_install.resume(
                    pinned, home=self.home, pg_bin=Path("/opt/pg/bin")):
                self.fail("A different pinned tag must stop")

    def test_first_install_stops_before_network_when_pin_is_missing(self):
        with patch.object(pinned, "PIN", ("", "")), patch.object(pinned, "_read",
                                                                 side_effect=AssertionError("no network")), \
                patch.object(first_install.os, "geteuid", return_value=1000), \
                patch.object(first_install.sys, "platform", "linux"), \
                patch.object(first_install.Path, "is_file", return_value=True), \
                patch.object(first_install.os, "access", return_value=True), \
                patch.object(first_install.os, "uname") as uname:
            uname.return_value.machine = "x86_64"
            with self.assertRaisesRegex(pinned.Mismatch, "No independently pinned"), \
                    first_install.first_install(pinned, None, home=self.root / "new", pg_bin=Path("/pg"),
                                                domain="http://pivot.intra/pivot2/", magpie_port=26001,
                                                magpie_web_port=26002):
                self.fail("An unpublished pin must not create an installation")
        self.assertFalse((self.root / "new").exists())

    def test_cli_has_no_signature_or_foundation_arguments(self):
        with patch.object(first_install.sys, "flags") as flags:
            flags.isolated = True
            with patch.object(first_install.sys, "dont_write_bytecode", True), \
                    patch.object(first_install, "load_foundation", return_value=(pinned, None)), \
                    patch.object(first_install, "first_install", side_effect=pinned.Mismatch("pinned check")):
                with self.assertRaises(SystemExit) as stopped:
                    first_install.main(["--install-dir", str(self.root / "new"), "--pg-bin", "/pg",
                                        "--magpie-port", "26001", "--magpie-web-port", "26002",
                                        "--internal-url", "http://pivot.intra/pivot2/"])
        self.assertEqual(stopped.exception.code, 2)
        source = (ROOT / "tools/first_install.py").read_text()
        for old in ("--public-key", "--base-sha256", "--feed-sha256", "release-channel"):
            self.assertNotIn(old, source)
        readme = (ROOT / "README.md").read_text()
        self.assertIn("固定的不可变正式稳定 Release", readme)
        self.assertNotIn("独立验签", readme)
        staging = (ROOT / "tools/STAGING.md").read_text()
        self.assertIn("first_install.py", staging)
        self.assertNotIn("release-channel", staging)


if __name__ == "__main__":
    unittest.main()

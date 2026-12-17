"""First-install controller and web-updater alignment on an explicit pin.

No committed pin, signing key, PostgreSQL server or browser ingress is assumed.
Local Git objects and private files are real; GitHub reads are fixtures.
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
        self.channel_patch = patch.dict("os.environ", {monitor.CHANNEL_ENV: monitor.STABLE})
        self.channel_patch.start()
        self.addCleanup(self.channel_patch.stop)

    def channel(self, value):
        return patch.dict("os.environ", {monitor.CHANNEL_ENV: value})

    def activation(self, **overrides):
        doc = {"v": 1, "home": str(self.home), "profile": "instance-" + "e" * 24 + "/web.json",
               "profile_sha256": self.profile_sha, "slot": "source-" + self.commit[:12],
               "tag": self.tag, "commit": self.commit, "assets_sha256": self.assets,
               "database_id": "1234567890", "internal_url": "http://pivot.intra/pivot2/",
               "pg_bin": "/opt/pg/bin", "source_channel": monitor.STABLE}
        doc.update(overrides)
        return doc

    def test_no_self_referential_pin_or_channel_file_exists(self):
        self.assertFalse((ROOT / "tools/first_install_pin.json").exists())
        for name in ("stable_source.py", "first_install.py", "stage_release.py",
                     "source_release_monitor.py", "source_service.py"):
            text = (ROOT / "tools" / name).read_text()
            for old in ("PIN_FILE", "first_install_pin.json", "stable_source.PIN", "pin_record"):
                self.assertNotIn(old, text)
        self.assertFalse(hasattr(pinned, "PIN"))
        with patch.object(pinned, "_read", side_effect=AssertionError("no network")):
            with self.assertRaisesRegex(pinned.Mismatch, "Supply an exact"):
                pinned.live_pin("", self.commit)
            with self.assertRaisesRegex(pinned.Mismatch, "Supply an exact"):
                pinned.release_identity(self.tag, "z" * 40)
        self.assertEqual(pinned.live_pin(self.tag, self.commit),
                         (self.tag, self.commit, monitor.STABLE))
        with self.channel(monitor.TEST):
            self.assertEqual(pinned.live_pin(self.tag, self.commit, monitor.TEST),
                             (self.tag, self.commit, monitor.TEST))
            with self.assertRaisesRegex(pinned.Mismatch, "Invalid source channel"):
                pinned.live_pin(self.tag, self.commit, monitor.STABLE)

    def test_web_updater_starts_from_the_explicit_installed_identity(self):
        watcher = monitor.SourceReleaseMonitor(checkout=self.root, installed_tag=self.tag,
                                              installed_commit=self.commit)
        self.assertEqual(watcher.installed, (self.tag, self.commit))
        with self.channel(monitor.TEST):
            test = monitor.SourceReleaseMonitor(checkout=self.root, installed_tag="v0.9.0",
                                               installed_commit="b" * 40)
        self.assertEqual(test.installed, ("v0.9.0", "b" * 40))
        with self.channel("bogus"), self.assertRaises(pinned.Mismatch):
            monitor.SourceReleaseMonitor(checkout=self.root, installed_tag=self.tag,
                                        installed_commit=self.commit)

    def test_web_command_binds_the_instance_channel(self):
        cmd = first_install.web_command(self.root / ("source-" + self.commit[:12]),
                                       self.home / ("instance-" + "e" * 24) / "web.json",
                                       self.profile_sha, Path("/opt/pg/bin"), "1234567890",
                                       self.tag, self.commit, self.assets, 7, monitor.STABLE)
        self.assertEqual(cmd[:3], [first_install.sys.executable, "-I", "-B"])
        self.assertEqual(cmd[4:20], ["--tag", self.tag, "--commit", self.commit,
                                     "--assets-sha256", self.assets, "--profile",
                                     str(self.home / ("instance-" + "e" * 24) / "web.json"),
                                     "--profile-sha256", self.profile_sha,
                                     "--pg-bin", "/opt/pg/bin", "--pg-system-id", "1234567890",
                                     "--source-channel", monitor.STABLE])
        self.assertIn("--listener-fd", cmd)
        self.assertIn("7", cmd)
        for old in ("--public-key", "--base-sha256", "--feed-sha256"):
            self.assertNotIn(old, cmd)
        with self.channel(monitor.TEST):
            test = first_install.web_command(self.root / "slot", Path("/p"), "e" * 64, Path("/pg"),
                                             "1" * 10, self.tag, self.commit, self.assets, 8,
                                             monitor.TEST, resume=True)
        self.assertEqual(test[test.index("--source-channel") + 1], monitor.TEST)
        self.assertEqual(test[-1], "--resume-activated")

    def test_active_record_must_match_channel_and_explicit_identity(self):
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
                      self.activation(source_channel=monitor.TEST),
                      self.activation(source_channel="bogus"),
                      self.activation() | {"extra": 1},
                      {k: v for k, v in self.activation().items() if k != "source_channel"}):
            with self.subTest(wrong=wrong), self.assertRaises(pinned.Mismatch):
                check(wrong)
        with self.channel(monitor.TEST):
            self.assertEqual(check(self.activation(source_channel=monitor.TEST))["source_channel"],
                             monitor.TEST)
            with self.assertRaisesRegex(pinned.Mismatch, "different installation or channel"):
                check(self.activation())
        loose = self.home / "active.json"
        loose.write_bytes(json.dumps(self.activation()).encode())
        loose.chmod(0o644)
        with self.assertRaises(pinned.Mismatch):
            source_service.activated_record(self.home, self.tag, self.commit, self.assets)

    def test_resume_refuses_a_channel_mismatch_before_children(self):
        path = self.home / "active.json"
        platform_patches = (patch.object(first_install.os, "geteuid", return_value=1000),
                            patch.object(first_install.sys, "platform", "linux"),
                            patch.object(first_install.os, "uname"))
        with platform_patches[0], platform_patches[1], platform_patches[2] as uname:
            uname.return_value.machine = "x86_64"
            self._resume_channel_cases(path)

    def _resume_channel_cases(self, path):
        with patch.object(first_install, "cluster_id", side_effect=AssertionError("must not touch PG")), \
                patch.object(first_install, "child", side_effect=AssertionError("must not start a child")):
            with self.assertRaises((pinned.Mismatch, OSError)), first_install.resume(
                    pinned, home=self.home, pg_bin=Path("/opt/pg/bin")):
                self.fail("Missing activation record must stop")
            path.write_bytes(json.dumps(self.activation(source_channel=monitor.TEST)).encode())
            path.chmod(0o600)
            with self.assertRaisesRegex(pinned.Mismatch, "different installation, pin or channel"), \
                    first_install.resume(pinned, home=self.home, pg_bin=Path("/opt/pg/bin")):
                self.fail("A different channel must not restart a stable instance")
            # The same channel and identity come from the activation record,
            # with no committed pin and no network metadata to consult.
            path.write_bytes(json.dumps(self.activation()).encode())
            path.chmod(0o600)
            with patch.object(first_install, "cluster_id", return_value="1234567890"), \
                    patch.object(first_install, "child", side_effect=AssertionError("must not start a child")):
                with self.assertRaises(OSError), \
                        first_install.resume(pinned, home=self.home, pg_bin=Path("/opt/pg/bin")):
                    self.fail("No slot or profile exists in this contract fixture")
        with self.channel(monitor.TEST), patch.object(first_install, "child",
                                                      side_effect=AssertionError("must not start a child")):
            with self.assertRaises(pinned.Mismatch), first_install.resume(
                    pinned, home=self.home, pg_bin=Path("/opt/pg/bin")):
                self.fail("A test-channel environment must not restart a stable record")

    def test_first_install_stops_before_network_when_identity_is_bad(self):
        with patch.object(pinned, "_read", side_effect=AssertionError("no network")), \
                patch.object(first_install.os, "geteuid", return_value=1000), \
                patch.object(first_install.sys, "platform", "linux"), \
                patch.object(first_install.Path, "is_file", return_value=True), \
                patch.object(first_install.os, "access", return_value=True), \
                patch.object(first_install.os, "uname") as uname:
            uname.return_value.machine = "x86_64"
            with self.assertRaisesRegex(pinned.Mismatch, "Supply an exact"), \
                    first_install.first_install(pinned, None, home=self.root / "new", pg_bin=Path("/pg"),
                                                domain="http://pivot.intra/pivot2/", magpie_port=26001,
                                                magpie_web_port=26002, tag="v1.0", commit=self.commit,
                                                channel=monitor.STABLE):
                self.fail("A malformed caller pin must not create an installation")
        self.assertFalse((self.root / "new").exists())

    def test_cli_requires_explicit_tag_commit_and_channel(self):
        base = ["--install-dir", str(self.root / "new"), "--pg-bin", "/pg",
                "--magpie-port", "26001", "--magpie-web-port", "26002",
                "--internal-url", "http://pivot.intra/pivot2/"]
        with patch.object(first_install.sys, "flags") as flags:
            flags.isolated = True
            with patch.object(first_install.sys, "dont_write_bytecode", True), \
                    patch.object(first_install, "load_foundation", return_value=(pinned, None)), \
                    patch.object(first_install, "first_install", side_effect=pinned.Mismatch("pinned check")):
                for missing in ([], ["--tag", self.tag], ["--commit", self.commit]):
                    with self.subTest(missing=missing), self.assertRaises(SystemExit) as stopped:
                        first_install.main(base + missing)
                    self.assertEqual(stopped.exception.code, 2)
                with self.assertRaises(SystemExit) as stopped:
                    first_install.main([*base, "--tag", self.tag, "--commit", self.commit])
                self.assertEqual(stopped.exception.code, 2)
                self.assertEqual(monitor.source_channel(), monitor.STABLE)
                with self.assertRaises(SystemExit):
                    first_install.main([*base, "--tag", self.tag, "--commit", self.commit,
                                        "--source-channel", monitor.TEST])
                self.assertEqual(monitor.source_channel(), monitor.TEST)
        source = (ROOT / "tools/first_install.py").read_text()
        for old in ("--public-key", "--base-sha256", "--feed-sha256", "release-channel",
                    "first_install_pin", "PIN_FILE"):
            self.assertNotIn(old, source)
        readme = (ROOT / "README.md").read_text()
        self.assertIn("--tag", readme)
        self.assertIn("--commit", readme)
        self.assertNotIn("独立验签", readme)
        staging = (ROOT / "tools/STAGING.md").read_text()
        self.assertIn("first_install.py", staging)
        self.assertIn("--source-channel", staging)
        self.assertNotIn("first_install_pin.json", staging)
        self.assertNotIn("release-channel", staging)


if __name__ == "__main__":
    unittest.main()

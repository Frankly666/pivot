"""First-install controller and web-updater alignment on an explicit pin.

No committed pin, signing key, PostgreSQL server or browser ingress is assumed.
Local Git objects and private files are real; GitHub reads are fixtures.
"""

import contextlib
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import first_install, github_read_credential as credential, source_release_monitor as monitor
from tools import stable_source as pinned

ROOT = Path(__file__).resolve().parents[1]
KEY = "K" * 48 + "-_updateonly"
SCRIPT = ROOT / "tools" / "first_install.py"
SERVICE = ROOT / "tools" / "source_service.py"


def script(*args, cwd=None, env=None):
    """Run the documented -I -B direct-script command with a clean environment."""
    clean = {k: v for k, v in os.environ.items() if k in ("PATH", "LC_ALL")}
    clean.update(env or {})
    return subprocess.run([sys.executable, "-I", "-B", str(SCRIPT), *args], cwd=cwd or ROOT,
                          env=clean, capture_output=True, text=True, timeout=30)


class DirectScript(unittest.TestCase):
    def test_documented_help_works_with_no_package_context(self):
        # README/STAGING.md run the file itself; main() must import the same
        # trusted foundation even though -I removes cwd and PYTHONPATH.
        result = script("--help", cwd=ROOT.parent)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--source-channel {stable,test}", result.stdout)
        self.assertIn("--update-key-file", result.stdout)
        self.assertNotIn("Traceback", result.stderr)

    def test_help_ignores_cwd_pythonpath_and_channel_env(self):
        with tempfile.TemporaryDirectory(prefix="pivot-cli-cwd-") as cwd:
            (Path(cwd) / "source_release_monitor.py").write_text("raise RuntimeError('hijacked')\n")
            result = script("--help", cwd=cwd, env={"PYTHONPATH": cwd,
                                                    monitor.CHANNEL_ENV: monitor.TEST})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--source-channel {stable,test}", result.stdout)
        self.assertNotIn("hijacked", result.stderr)

    def test_main_import_path_reaches_the_foundation_from_a_foreign_cwd(self):
        # A full, side-effect-free main() call: argparse's --help exits before
        # the -I -B guard, umask, load_foundation() or any install work. So in
        # addition, exercise a complete non-install argv past those steps with
        # the network/install boundary armed to fail if it is ever crossed.
        body = f"""
import importlib.util, sys, types
from pathlib import Path
script = Path({str(SCRIPT)!r})
pkg = types.ModuleType("_pivot_installer")
pkg.__path__ = [str(script.parent)]
sys.modules[pkg.__name__] = pkg
spec = importlib.util.spec_from_file_location("_pivot_installer.first_install", script)
installer = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = installer
spec.loader.exec_module(installer)
print("DISCOVERY", installer.discovery.__file__)
print("PACKAGE", installer.__package__)
print("CHANNEL", installer.discovery.source_channel())
def must_not_install(*args, **kwargs):
    raise AssertionError("must not install")
installer.first_install = must_not_install
installer.resume = must_not_install
for argv in (["--help"], ["--install-dir", "/tmp/pivot-cli-no-install", "--pg-bin", "/pg",
                         "--tag", "v1.0.0", "--commit", "a" * 40, "--source-channel", "test"]):
    sys.argv = [str(script), *argv]
    try:
        installer.main()
    except SystemExit as stopped:
        print("EXIT", stopped.code)
"""
        with tempfile.TemporaryDirectory(prefix="pivot-cli-main-") as cwd:
            result = subprocess.run([sys.executable, "-I", "-B", "-c", body], cwd=cwd,
                                    env={"PATH": os.environ["PATH"]}, capture_output=True,
                                    text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(str(ROOT / "tools" / "source_release_monitor.py"), result.stdout)
        self.assertIn("PACKAGE _pivot_installer", result.stdout)
        self.assertIn("CHANNEL stable", result.stdout)
        self.assertIn("EXIT 0", result.stdout)
        self.assertIn("EXIT 2", result.stdout)
        self.assertIn("Specify the initial URL, dedicated Magpie ports", result.stderr)
        self.assertNotIn("must not install", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_direct_script_still_refuses_a_relaxed_isolation_mode(self):
        for flags in (("-B",), ("-I",)):
            with self.subTest(flags=flags):
                result = subprocess.run([sys.executable, *flags, str(SCRIPT), "--help"], cwd=ROOT,
                                        capture_output=True, text=True, timeout=30)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Use python -I -B", result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    def test_managed_source_service_direct_script_still_works(self):
        result = subprocess.run([sys.executable, "-I", "-B", str(SERVICE), "--help"], cwd=ROOT.parent,
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--source-channel {stable,test}", result.stdout)
        self.assertNotIn("Traceback", result.stderr)

    def test_script_bootstrap_uses_only_the_fixed_foundation_path(self):
        text = SCRIPT.read_text()
        service = SERVICE.read_text()
        self.assertIn('__package__ = "_pivot_installer"', text)
        self.assertIn("sys.flags.isolated or not sys.dont_write_bytecode", text)
        self.assertIn('__package__ = "_pivot_source_service"', service)
        self.assertIn('from . import source_release_monitor as discovery', text)
        self.assertIn("package.__path__ = [str(FOUNDATION / \"tools\")]", text)
        self.assertIn("package.__path__ = [str(ROOT / \"tools\")]", service)
        bootstrap = text.split("FOUNDATION = ", 1)[1].split("DEADLINE = 20", 1)[0]
        self.assertNotIn("sys.path.insert", bootstrap)
        self.assertNotIn("sys.path.append", bootstrap)
        self.assertNotIn("environ", bootstrap)
        self.assertTrue((ROOT / "tools" / "source_release_monitor.py").is_file())


class InstallerContract(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="pivot-install-controller-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.root.chmod(0o700)
        self.home = self.root / "instance"
        self.home.mkdir(mode=0o700)
        self.tag, self.commit = "v1.0.0", "a" * 40
        self.assets = "b" * 64
        self.profile_sha = "c" * 64
        self.instance_dir = self.home / ("instance-" + "e" * 24)
        self.instance_dir.mkdir(mode=0o700)
        self.key_file = self.instance_dir / first_install._KEY_NAME
        self.key_file.write_text(KEY + "\n")
        self.key_file.chmod(0o600)
        self.key_sha = hashlib.sha256((KEY + "\n").encode()).hexdigest()
        self.profile_sha = hashlib.sha256(json.dumps(
            {"profile": str(self.instance_dir / "web.json"), "http_port": 26001,
             "db_port": 26002, "magpie_port": 26003, "magpie_web_port": 26004,
             "db_password": "d" * 48, "admin_token": "a" * 48},
            sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        self.origin = "http://pivot.intra"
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
               "pg_bin": "/opt/pg/bin", "source_channel": monitor.STABLE,
               "update_origin": self.origin, "update_key_file": self.key_file.name,
               "update_key_sha256": self.key_sha, "github_read_credential": False}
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

    def test_web_command_binds_the_instance_channel_and_managed_update_entry(self):
        cmd = first_install.web_command(self.root / ("source-" + self.commit[:12]),
                                       self.instance_dir / "web.json",
                                       self.profile_sha, Path("/opt/pg/bin"), "1234567890",
                                       self.tag, self.commit, self.assets, 7, monitor.STABLE,
                                       origin=self.origin, key_file=self.key_file)
        self.assertEqual(cmd[:3], [first_install.sys.executable, "-I", "-B"])
        self.assertEqual(cmd[4:20], ["--tag", self.tag, "--commit", self.commit,
                                     "--assets-sha256", self.assets, "--profile",
                                     str(self.instance_dir / "web.json"),
                                     "--profile-sha256", self.profile_sha,
                                     "--pg-bin", "/opt/pg/bin", "--pg-system-id", "1234567890",
                                     "--source-channel", monitor.STABLE])
        self.assertIn("--listener-fd", cmd)
        self.assertIn("7", cmd)
        self.assertEqual(cmd[cmd.index("--update-origin") + 1], self.origin)
        self.assertEqual(cmd[cmd.index("--update-key-file") + 1], str(self.key_file))
        self.assertNotIn(KEY, " ".join(cmd))
        self.assertNotIn(self.key_sha, " ".join(cmd))
        for old in ("--public-key", "--base-sha256", "--feed-sha256"):
            self.assertNotIn(old, cmd)
        with self.channel(monitor.TEST):
            test = first_install.web_command(self.root / "slot", Path("/p"), "e" * 64, Path("/pg"),
                                             "1" * 10, self.tag, self.commit, self.assets, 8,
                                             monitor.TEST, origin=self.origin,
                                             key_file=self.key_file, resume=True)
        self.assertEqual(test[test.index("--source-channel") + 1], monitor.TEST)
        self.assertEqual(test[test.index("--update-origin") + 1], self.origin)
        self.assertEqual(test[test.index("--update-key-file") + 1], str(self.key_file))
        self.assertEqual(test[-1], "--resume-activated")

    def test_update_origin_is_exactly_derived_from_the_validated_ingress(self):
        self.assertEqual(first_install.update_origin("http://pivot.intra/pivot2/"), "http://pivot.intra")
        self.assertEqual(first_install.update_origin("https://pivot.intra:8443/pivot2/"),
                         "https://pivot.intra:8443")
        self.assertEqual(first_install.update_origin("http://a.b.c:80/pivot2/"), "http://a.b.c:80")
        with self.assertRaisesRegex(pinned.Mismatch, "Expected an internal"):
            first_install.ingress("http://evil.invalid/pivot2/?origin=http://pivot.intra", pinned)
        self.assertNotIn("/pivot2", first_install.update_origin("https://pivot.intra/pivot2/"))

    def test_private_key_shape_and_separation_from_the_admin_token(self):
        self.assertEqual(first_install.private_key(self.key_file, pinned)[0], self.key_sha)
        self.assertNotEqual(KEY, first_install.private_key(self.key_file, pinned)[0])
        self.assertEqual(self.key_file.stat().st_mode & 0o777, 0o600)
        self.assertNotEqual(KEY, first_install.secrets.token_hex(24))
        cases = ["x" * 31, "x" * 129, "bad key!", "ü" * 40, "", KEY + "\n\n"]
        for i, raw in enumerate(cases):
            bad = self.root / f"bad-{i}.key"
            bad.write_text(raw)
            bad.chmod(0o600)
            with self.subTest(raw=raw[:8]), self.assertRaisesRegex(pinned.Mismatch, "ingress key"):
                first_install.private_key(bad, pinned)
        loose = self.root / "loose.key"
        loose.write_text(KEY)
        loose.chmod(0o644)
        with self.assertRaisesRegex(pinned.Mismatch, "private 0600"):
            first_install.private_key(loose, pinned)

    def test_active_record_must_match_channel_and_explicit_identity(self):
        from tools import source_service

        def check(doc):
            path = self.home / "active.json"
            path.write_bytes(json.dumps(doc, sort_keys=True, separators=(",", ":")).encode())
            path.chmod(0o600)
            return source_service.activated_record(self.home, self.tag, self.commit, self.assets)

        self.assertEqual(check(self.activation()), self.activation())
        self.assertEqual(self.key_file.read_text(), KEY + "\n")
        for wrong in (self.activation(tag="v1.0.1"), self.activation(commit="b" * 40),
                      self.activation(assets_sha256="f" * 64), self.activation(home=str(self.root)),
                      self.activation(slot="wip-slot"), self.activation(v=2),
                      self.activation(source_channel=monitor.TEST),
                      self.activation(source_channel="bogus"),
                      self.activation(update_origin="https://evil.invalid"),
                      self.activation(update_origin="http://pivot.intra:8443"),
                      self.activation(update_key_file="other.key"),
                      self.activation(update_key_sha256="short"),
                      self.activation() | {"extra": 1},
                      *({k: v for k, v in self.activation().items() if k != name}
                        for name in ("source_channel", "update_origin", "update_key_file",
                                    "update_key_sha256"))):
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

    @contextlib.contextmanager
    def resume_fixture(self):
        """Real private files and activation record; only OS/PG/children are fixture boundaries."""
        raw = json.dumps({"profile": str(self.instance_dir / "web.json"), "http_port": 26001,
                          "db_port": 26002, "magpie_port": 26003, "magpie_web_port": 26004,
                          "db_password": "d" * 48, "admin_token": "a" * 48},
                         sort_keys=True, separators=(",", ":")).encode()
        (self.instance_dir / "web.json").write_bytes(raw)
        (self.instance_dir / "web.json").chmod(0o600)
        (self.home / "first-install.log").write_bytes(b"")
        (self.home / "first-install.log").chmod(0o600)
        with patch.object(first_install.os, "geteuid", return_value=1000), \
                patch.object(first_install.sys, "platform", "linux"), \
                patch.object(first_install.os, "uname") as uname, \
                patch.object(pinned, "private_root", side_effect=lambda root: Path(root).absolute()), \
                patch.object(first_install, "cluster_id", return_value="1234567890"), \
                patch.object(pinned, "web_assets", return_value=({"index.html": b"x"},
                                                                 "/pivot2/assets/x.js")):
            uname.return_value.machine = "x86_64"
            yield

    def test_resume_reuses_one_origin_and_key_and_refuses_drift_before_children(self):
        path = self.home / "active.json"
        commands = []
        original_command = first_install.web_command

        def stopped(*args, **kwargs):
            commands.append(original_command(*args, **kwargs))
            raise OSError("fixture stops before children")

        @contextlib.contextmanager
        def no_child(argv, **kwargs):
            if argv[0].endswith("/postgres"):
                yield None  # the local DB boundary, still before any Web child
                return
            raise AssertionError("must not start a child")

        wait_db = patch.object(first_install, "wait_db", return_value=None)

        def enter(doc):
            path.write_bytes(json.dumps(doc, sort_keys=True, separators=(",", ":")).encode())
            path.chmod(0o600)
            return (patch.object(first_install, "web_command", side_effect=stopped),
                    patch.object(first_install, "child", side_effect=no_child), wait_db)

        with self.resume_fixture():
            # Same channel, same derived origin and same key file reach the
            # managed source service on resume; no key or digest is in the argv.
            patches = enter(self.activation())
            with patches[0], patches[1], patches[2], self.assertRaises((OSError, AssertionError)), \
                    first_install.resume(pinned, home=self.home, pg_bin=Path("/opt/pg/bin")):
                self.fail("No slot or profile exists in this contract fixture")
            self.assertEqual(len(commands), 1)
            cmd = commands[0]
            self.assertEqual(cmd[cmd.index("--update-origin") + 1], self.origin)
            self.assertEqual(cmd[cmd.index("--update-key-file") + 1], str(self.key_file))
            self.assertNotIn(KEY, " ".join(cmd))
            self.assertNotIn(self.key_sha, " ".join(cmd))
            self.assertEqual(cmd[cmd.index("--source-channel") + 1], monitor.STABLE)
            self.assertEqual(cmd[-1], "--resume-activated")

            for drifting in (self.activation(update_origin="https://evil.invalid"),
                             self.activation(internal_url="https://pivot.intra/pivot2/"),
                             self.activation(update_key_file="other.key"),
                             self.activation(update_key_sha256="d" * 64),
                             self.activation() | {"update_key_file": "../escape.key"}):
                with self.subTest(drift=drifting.get("update_origin")), \
                        patch.object(first_install, "child", side_effect=no_child), wait_db:
                    path.write_bytes(json.dumps(drifting).encode())
                    path.chmod(0o600)
                    with self.assertRaisesRegex(pinned.Mismatch, "drifted|different installation|Invalid update key"), \
                            first_install.resume(pinned, home=self.home, pg_bin=Path("/opt/pg/bin")):
                        self.fail("A drifting update entry must not restart the instance")
            # Key content drift is rejected even though the record is untouched.
            path.write_bytes(json.dumps(self.activation()).encode())
            path.chmod(0o600)
            self.key_file.write_text("Z" * 48 + "\n")
            self.key_file.chmod(0o600)
            with patch.object(first_install, "child", side_effect=no_child), wait_db, \
                    self.assertRaisesRegex(pinned.Mismatch, "drifted"), \
                    first_install.resume(pinned, home=self.home, pg_bin=Path("/opt/pg/bin")):
                self.fail("A changed ingress key must not restart the instance")
            self.assertEqual(len(commands), 1)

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
                                                channel=monitor.STABLE, key_file=self.key_file):
                self.fail("A malformed caller pin must not create an installation")
        self.assertFalse((self.root / "new").exists())

    def test_cli_requires_explicit_tag_commit_and_channel(self):
        base = ["--install-dir", str(self.root / "new"), "--pg-bin", "/pg",
                "--magpie-port", "26001", "--magpie-web-port", "26002",
                "--internal-url", "http://pivot.intra/pivot2/"]
        with patch.object(first_install.sys, "flags") as flags:
            flags.isolated = True
            with patch.object(first_install.sys, "dont_write_bytecode", True), \
                    patch.object(first_install, "load_foundation", return_value=(pinned, None, credential)), \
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
        self.assertIn("--update-key-file", readme)
        self.assertIn("X-Pivot-Update-Key", readme)
        self.assertNotIn("独立验签", readme)
        staging = (ROOT / "tools/STAGING.md").read_text()
        self.assertIn("first_install.py", staging)
        self.assertIn("--source-channel", staging)
        self.assertIn("--update-key-file", staging)
        self.assertIn("X-Pivot-Update-Key", staging)
        self.assertNotIn("first_install_pin.json", staging)
        self.assertNotIn("release-channel", staging)

    def test_cli_requires_a_private_key_file_only_on_first_install(self):
        base = ["--install-dir", str(self.root / "new"), "--pg-bin", "/pg",
                "--tag", self.tag, "--commit", self.commit]
        first = [*base, "--magpie-port", "26001", "--magpie-web-port", "26002",
                 "--internal-url", "http://pivot.intra/pivot2/"]
        with patch.object(first_install.sys, "flags") as flags:
            flags.isolated = True
            with patch.object(first_install.sys, "dont_write_bytecode", True), \
                    patch.object(first_install, "load_foundation", return_value=(pinned, None, credential)), \
                    patch.object(first_install, "first_install",
                                 side_effect=pinned.Mismatch("no key file")) as installed, \
                    patch.object(first_install, "resume",
                                 side_effect=pinned.Mismatch("resume reached")):
                with self.assertRaises(SystemExit) as stopped:
                    first_install.main(first)
                self.assertEqual(stopped.exception.code, 2)
                installed.assert_not_called()
                with self.assertRaises(SystemExit) as stopped:
                    first_install.main([*first, "--source-channel", monitor.TEST])
                self.assertEqual(stopped.exception.code, 2)
                installed.assert_not_called()
                with self.assertRaises(SystemExit):
                    first_install.main([*base, "--resume", "--update-key-file", str(self.key_file)])
                with self.assertRaises(SystemExit):
                    first_install.main([*first, "--update-key-file", str(self.key_file)])
                self.assertEqual(installed.call_count, 1)
                self.assertEqual(installed.call_args.kwargs["key_file"], self.key_file)
                self.assertEqual(installed.call_args.kwargs["channel"], monitor.STABLE)
        self.assertEqual(monitor.source_channel(), monitor.STABLE)


if __name__ == "__main__":
    unittest.main()

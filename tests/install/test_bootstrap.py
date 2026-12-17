"""Black-box tests for the actual private-rc bootstrap CLI, without a network or an installed app."""
from datetime import datetime, timedelta, timezone
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
BOOT = ROOT / "install/pivot.py"
SPEC = importlib.util.spec_from_file_location("pivot_first_install", BOOT)
installer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(installer)
VERSION = "1.0.0"


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def command(*args):
    return subprocess.run(args, check=True, capture_output=True, timeout=20)


def archive(files, extra=None):
    payload = io.BytesIO()
    with tarfile.open(fileobj=payload, mode="w:gz") as tar:
        for name, content in files.items():
            member = tarfile.TarInfo(name)
            member.size = len(content)
            tar.addfile(member, io.BytesIO(content))
        if extra:
            tar.addfile(extra)
    return payload.getvalue()


class FirstInstall(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name).resolve()
        self.home = self.tmp / "new"
        self.private = self.tmp / "private.pem"
        self.key = self.tmp / "public.pem"
        command("openssl", "genpkey", "-algorithm", "ed25519", "-out", self.private)
        command("openssl", "pkey", "-in", self.private, "-pubout", "-out", self.key)
        self.catalog = self.tmp / "install/v1" / VERSION
        self.catalog.mkdir(parents=True)
        self.signature = self.catalog / "manifest.sig"
        self.raw = self.catalog / "manifest.json"
        self.files = {k: b"fixture only\n" for k in installer.REQUIRED}
        self.files["deploy/magpie-release.lock"] = (ROOT / "deploy/magpie-release.lock").read_bytes()
        self.files["plugins/sample/示例.py"] = b""
        self.files["docs/" + ("x" * 145)] = b"long path"
        self.args = ["--mode", "cloud", "--origin", "https://pivot.example.test",
                     "--version", VERSION, "--key", str(self.key), "--key-sha256",
                     digest(self.key.read_bytes()), "--root", str(self.home), "--offline", str(self.tmp)]
        t = datetime.now(timezone.utc)
        self.data = {
            "v": 1, "purpose": "pivot-first-install", "channel": "private-rc", "version": VERSION,
            "build_id": "b" * 40, "build_tree": "c" * 40, "os": "linux", "arch": "x86_64", "sequence": 1,
            "published_at": (t - timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "expires_at": (t + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "bootstrap_sha256": digest(BOOT.read_bytes()), "bootstrap_size": BOOT.stat().st_size,
            "magpie_url": installer.MAGPIE, "magpie_sha256": installer.MAGPIE_SHA, "magpie_size": 98754722,
        }
        self.pack()
        self.sign()

    def pack(self, extra=None):
        payload = archive(self.files, extra)
        self.blob = self.catalog.parent / "blobs" / (digest(payload) + ".tar.gz")
        self.blob.parent.mkdir(exist_ok=True)
        self.blob.write_bytes(payload)
        self.data.update(
            files={n: digest(value) for n, value in self.files.items()},
            file_sizes={n: len(value) for n, value in self.files.items()},
            archive_size=len(payload), archive_sha256=digest(payload))

    def sign(self, raw=None):
        self.raw.write_bytes(raw or json.dumps(self.data, sort_keys=True, separators=(",", ":")).encode())
        command("openssl", "pkeyutl", "-sign", "-rawin", "-inkey", self.private,
                "-in", self.raw, "-out", self.signature)

    def cli(self, ok=False, args=None, check=True):
        argv = [sys.executable, "-I", "-B", BOOT, *(self.args if args is None else args)]
        if check:
            argv.append("--check")
        result = subprocess.run(argv, capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL)
        self.assertEqual(result.returncode, 0 if ok else 2, (result.stdout, result.stderr))
        self.assertNotIn("Traceback", result.stderr)
        self.assertNotIn("BEGIN PRIVATE KEY", result.stderr)
        return result

    def test_cloud_local_explicit_and_check_only(self):
        self.assertIn("未安装", self.cli(True).stdout)
        self.cli(True, args=["--mode", "local", *self.args[4:]])
        self.cli(args=["--mode", "cloud", *self.args[4:]])
        self.cli(args=["--mode", "local", *self.args[2:]])
        self.assertFalse(self.home.exists())

    def test_missing_source_does_not_touch_existing_site(self):
        keep = self.tmp / "existing.conf"
        keep.write_text("unchanged")
        self.raw.unlink()
        result = self.cli(check=False)
        self.assertIn("manifest.json", result.stderr)
        self.assertFalse(self.home.exists())
        self.assertEqual(keep.read_text(), "unchanged")

    def test_rerun_does_not_replace_existing_installation(self):
        self.home.mkdir()
        sentinel = self.home / "user-data"
        sentinel.write_text("keep")
        self.assertIn("不能覆盖", self.cli(check=False).stderr)
        self.assertEqual(sentinel.read_text(), "keep")

    def test_missing_or_wrong_dependencies_stops_before_user_setup(self):
        args = self.args + ["--python", "/usr/bin/python3", "--pg-bin", str(self.tmp / "missing")]
        result = self.cli(args=args, check=False)
        self.assertRegex(result.stderr, "Python 3.12|PostgreSQL 16")
        self.assertFalse(self.home.exists())

    def test_symlinked_source_and_target_rejected(self):
        link = self.tmp / "linked"
        link.symlink_to(self.tmp / "elsewhere")
        self.cli(args=[s if s != str(self.home) else str(link) for s in self.args], check=False)
        self.assertFalse((self.tmp / "elsewhere").exists())
        original = self.tmp / "copy"
        self.raw.rename(original)
        self.raw.symlink_to(original)
        self.cli()

    def test_tls_and_host_policy_before_external_requests(self):
        for value in ("http://pivot.example.org", "https://pivot.example.org:443",
                      "https://pivot.example.org/anything", "https://pivot.example.org/#",
                      "https://pivot.example.org?token=secret", "https://evil@pivot.example.org",
                      "https://127.0.0.1", "https://localhost", "https://pivot.local", "https://pivot.corp.internal", "https://pivot.a",
                      "https://127.0.0.1:18771", "https://pivot.example.org:0",
                      "https://abc.example.org\n", "https://pivot.example.org:65536"):
            with self.subTest(value=value), self.assertRaises((ValueError, installer.Blocked)):
                installer.authority(value)
        self.assertEqual(installer.authority("https://cloud.example.org:9443"), "cloud.example.org:9443")

    def test_signature_and_anchor(self):
        self.cli(args=[*self.args, "--key-sha256", "0" * 64])
        self.signature.write_bytes(bytes(64))
        self.assertIn("验签", self.cli().stderr)
        self.signature.write_bytes(bytes(63))
        self.cli()
        self.sign()
        self.raw.write_bytes(self.raw.read_bytes().replace(b"1.0.0", b"1.0.1"))
        self.cli()

    def test_refuse_even_signed_bad_metadata(self):
        original = self.data.copy()
        for key, value in {
            "v": True, "channel": "stable", "version": "2.0.0", "purpose": "upgrade",
            "bootstrap_size": 0, "bootstrap_sha256": "1" * 64,
            "magpie_url": "https://unapproved.example.test/", "magpie_size": 31, "magpie_sha256": "f" * 64,
            "published_at": "2001-01-01T00:00:00Z", "expires_at": "2002-01-01T00:00:00Z",
            "arch": "aarch64", "os": "windows", "build_id": "not-a-sha", "build_tree": "",
            "sequence": -5, "files": {}, "file_sizes": {}, "archive_size": 513 * 1024 * 1024,
            "archive_sha256": "../payload", "extra": True,
        }.items():
            with self.subTest(key=key):
                self.data = dict(original, **{key: value})
                self.sign()
                self.cli()
        self.assertFalse(self.home.exists())

    def test_refuse_noncanonical_and_duplicate_fields(self):
        valid = self.raw.read_bytes()
        for raw in (valid + b"\n", b'{"v":1,' + valid[1:], b"[]", b"{"):
            self.sign(raw)
            self.cli()

    def test_corrupted_archive_or_unavailable_blob(self):
        self.blob.write_bytes(self.blob.read_bytes() + b"extra")
        self.cli()
        self.blob.unlink()
        self.cli()
        self.assertFalse(self.home.exists())

    def test_reject_unsafe_members_including_registered(self):
        original = self.files.copy()
        for name in ("../outside", "/absolute", "pkg/../data", "a//b", "./a", "a\\b", "bin/magpie",
                     "private-data/test", ".git/config", "state/home/token", "a\nb"):
            with self.subTest(name=name):
                self.files = dict(original)
                self.files[name] = b"unsafe"
                self.pack()
                self.sign()
                self.cli()
        self.assertFalse((self.tmp / "outside").exists())

    def test_reject_special_or_unlisted_files(self):
        for kind in (tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.DIRTYPE, tarfile.FIFOTYPE, tarfile.REGTYPE):
            with self.subTest(kind=kind):
                extra = tarfile.TarInfo("unlisted")
                extra.type = kind
                self.pack(extra)
                self.sign()
                self.cli()
        self.pack(tarfile.TarInfo("alembic.ini"))
        self.sign()
        self.cli()

    def test_file_substitution(self):
        self.data["files"]["deploy/preview.py"] = "f" * 64
        self.sign()
        self.cli()
        self.files["deploy/magpie-release.lock"] = b'{"assets":{"linux-x86_64":{"url":"evil","sha256":"bad"}}}'
        self.pack()
        self.sign()
        self.cli()

    def test_verified_file_bytes_only(self):
        with self.assertRaises(installer.Blocked):
            installer.write_verified(io.BytesIO(b"xx"), self.tmp / "short", 3, digest(b"xxx"))

    def test_no_https_redirect(self):
        with patch.object(installer.http.client, "HTTPSConnection") as client, self.assertRaises(installer.Blocked):
            client.return_value.getresponse.return_value.__enter__.return_value.status = 302
            with installer.fetch("https://pivot.example.test", "/manifest.json"):
                self.fail("redirect accepted")
        client.assert_called_once()

    def test_no_tcp_fallback_or_false_cloud_ready(self):
        args = type("Args", (), {"mode": "cloud", "port": 18771})
        with patch.object(installer.socket, "socket", side_effect=PermissionError) as sock, \
                self.assertRaisesRegex(installer.Blocked, "Unix"):
            installer.check_host(args)
        sock.assert_called_once_with(installer.socket.AF_UNIX, installer.socket.SOCK_STREAM)

    def test_missing_systemd_and_occupied_port_stop_before_installation(self):
        args = type("Args", (), {"mode": "local", "port": 18771})
        with patch.object(Path, "is_dir", return_value=False), self.assertRaisesRegex(installer.Blocked, "systemd"):
            installer.check_host(args)
        with patch.object(Path, "is_dir", return_value=True), patch.object(installer.socket, "socket") as sock:
            sock.return_value.__enter__.return_value.bind.side_effect = OSError()
            with self.assertRaisesRegex(installer.Blocked, "18771"):
                installer.check_host(args)

    def test_quarantines_own_failed_setup_not_an_existing_install(self):
        args = type("Args", (), {"mode": "cloud", "version": VERSION, "origin": "https://pivot.example.org",
                    "key": self.key, "key_sha256": digest(self.key.read_bytes()),
                    "root": self.home, "port": 18771, "source": None, "pg_bin": self.tmp})
        keep = self.tmp / "another"
        keep.write_text("retained")
        def make_app(_, tmp):
            (tmp / "app").mkdir()
            return self.data
        with patch.object(installer, "acquire", side_effect=make_app), \
                patch.object(installer, "check_host"), patch.object(installer, "check_deps"), \
                patch.object(installer, "magpie"), patch.object(installer.sys.stdin, "isatty", return_value=True), \
                patch.object(installer, "prepare_runtime", side_effect=installer.Blocked("fixture")), \
                self.assertRaisesRegex(installer.Blocked, "fixture"):
            args.check = False
            installer.install(args)
        self.assertFalse(self.home.exists())
        self.assertEqual(len(list(self.tmp.glob("new.incomplete-*"))), 1)
        self.assertEqual(keep.read_text(), "retained")

    def test_local_offline_no_fallback_download(self):
        args = type("Args", (), {"magpie": None, "offline": self.tmp})
        with patch.object(installer, "fetch") as request, self.assertRaises(installer.Blocked):
            installer.magpie(args, self.tmp, self.data["magpie_size"])
        request.assert_not_called()


if __name__ == "__main__":
    unittest.main()

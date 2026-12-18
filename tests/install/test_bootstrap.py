"""Black-box tests for the actual private-rc bootstrap CLI, without a network or an installed app."""
import ast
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
from types import SimpleNamespace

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
        args = SimpleNamespace(source=None, offline=self.tmp, version=VERSION,
                               key=self.key, key_sha256=digest(self.key.read_bytes()))
        work = self.tmp / "artifact-work"
        work.mkdir()
        with self.assertRaises(FileNotFoundError):
            installer.acquire(args, work)
        self.assertFalse(self.home.exists())
        self.assertEqual(keep.read_text(), "unchanged")

    def test_rerun_does_not_replace_existing_installation(self):
        self.home.mkdir()
        sentinel = self.home / "user-data"
        sentinel.write_text("keep")
        with self.assertRaisesRegex(installer.Blocked, "不能覆盖"):
            installer.check_install_root(SimpleNamespace(root=self.home))
        self.assertEqual(sentinel.read_text(), "keep")

    def test_missing_or_wrong_dependencies_stops_before_user_setup(self):
        args = self.args + ["--python", "/usr/bin/python3", "--pg-bin", str(self.tmp / "missing")]
        result = self.cli(args=args, check=False)
        self.assertRegex(result.stderr, "Python 3.12|PostgreSQL 16|SHA-256")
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
        keep = self.tmp / "another"
        keep.write_text("retained")
        self.home.mkdir()
        (self.home / "partial").write_text("new")
        installer.quarantine_incomplete(self.home)
        self.assertFalse(self.home.exists())
        self.assertEqual(len(list(self.tmp.glob("new.incomplete-*"))), 1)
        self.assertEqual(keep.read_text(), "retained")

    def test_local_offline_no_fallback_download(self):
        args = type("Args", (), {"magpie": None, "offline": self.tmp})
        with patch.object(installer, "fetch") as request, self.assertRaises(installer.Blocked):
            installer.magpie(args, self.tmp, self.data["magpie_size"])
        request.assert_not_called()

    def test_root_prepares_then_runtime_refuses_root(self):
        with patch.object(installer.os, "geteuid", return_value=0), \
                patch.object(installer.os, "getegid", return_value=0):
            self.assertIn("降权", installer.check_privilege_for_install())
            with self.assertRaises(installer.Blocked) as raised:
                installer.runtime_service_account()
        message = str(raised.exception)
        self.assertIn("拒绝以 root", message)

    def test_host_preflight_collects_all_blockers_without_short_circuit(self):
        args = SimpleNamespace(mode="intranet-http", origin="http://pivot.example.test", root=self.home,
                               version=VERSION, port=18771, ingress_uid=65534, github_stable=False,
                               python=None, python_sha256=None, pg_bin=self.tmp, magpie=None,
                               offline=None, snapshot=None)
        with patch.object(installer, "check_platform", return_value="Linux x86_64"), \
                patch.object(installer, "check_accounts_plan", side_effect=installer.Blocked("账号阻塞")), \
                patch.object(installer, "check_install_root", return_value=str(self.home)), \
                patch.object(installer, "check_origin", return_value="domain"), \
                patch.object(installer, "plan_python", side_effect=installer.Blocked("Python 阻塞")), \
                patch.object(installer, "plan_postgres", side_effect=installer.Blocked("PG 阻塞")), \
                patch.object(installer, "check_systemd", side_effect=installer.Blocked("systemd 阻塞")), \
                patch.object(installer, "check_unix_socket", return_value="unix"), \
                patch.object(installer, "check_ports", return_value="ports"), \
                patch.object(installer, "check_ingress_uid", side_effect=installer.Blocked("入口阻塞")), \
                patch.object(installer, "check_magpie_source", side_effect=installer.Blocked("Magpie 阻塞")):
            report = installer.host_preflight(args)
        self.assertEqual(report.blocked, 6)
        failed = {label for status, label, _ in report.rows if status == "BLOCKED"}
        self.assertEqual(failed, {"服务账号", "Python 3.12", "PostgreSQL 16", "systemd", "专用入口 UID", "官方 Magpie"})
        with self.assertRaises(installer.Blocked) as raised:
            report.require_ready()
        message = str(raised.exception)
        for text in ("账号阻塞", "Python 阻塞", "PG 阻塞", "systemd 阻塞", "入口阻塞", "Magpie 阻塞"):
            self.assertIn(text, message)

    def test_check_host_cli_reports_blockers_and_never_creates_target(self):
        target = self.tmp / "not-created"
        result = subprocess.run(
            [sys.executable, "-I", "-B", str(BOOT), "--mode", "local", "--version", "invalid",
             "--root", str(target), "--check-host"],
            capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        # Invalid version is a controlled blocker regardless of host services.
        self.assertIn("[BLOCKED] 版本格式", result.stdout)
        self.assertRegex(result.stdout, r"\[(?:PASS|BLOCKED)\] systemd")
        self.assertNotIn("Traceback", result.stderr)
        self.assertFalse(target.exists())

    def test_existing_dedicated_identities_are_reusable_only_with_distinct_uids(self):
        names = (installer.SERVICE_ACCOUNT, installer.INGRESS_ACCOUNT, installer.UPDATER_ACCOUNT)
        users = {name: SimpleNamespace(pw_uid=1501 + i) for i, name in enumerate(names)}
        with patch.object(installer, "_user_or_none", side_effect=users.get):
            installer._require_distinct_identities(names)
            users[names[1]] = users[names[0]]
            with self.assertRaisesRegex(installer.Blocked, "共用 UID 1501"):
                installer._require_distinct_identities(names)

    def test_magpie_preflight_rejects_locked_size_with_wrong_digest(self):
        asset = self.tmp / "newer-magpie"
        with asset.open("xb") as stream:
            stream.truncate(installer.MAGPIE_SIZE)
        with self.assertRaisesRegex(installer.Blocked, r"Magpie 摘要不符.*v0\.1\.5565"):
            installer.check_magpie_source(SimpleNamespace(magpie=asset, github_stable=True))

    def test_stable_preflight_requires_both_admin_verifier_files_before_network(self):
        args = SimpleNamespace(
            github_stable=True, version=VERSION, build_commit="a" * 40, build_tree="b" * 40,
            bootstrap_sha256=digest(BOOT.read_bytes()), gh=None, gh_sha256=None,
            trusted_root=None, trusted_root_sha256=None)
        report = installer.Preflight()
        installer.add_stable_checks(report, args)
        failed = {label for status, label, _ in report.rows if status == "BLOCKED"}
        self.assertEqual(failed, {"GitHub 验证器 gh", "Sigstore 信任根"})
        self.assertEqual(report.blocked, 2)

    def test_install_runs_host_preflight_before_creating_temp_or_fetching(self):
        args = SimpleNamespace(
            mode="cloud", origin="https://pivot.example.test", version=VERSION,
            snapshot=None, github_stable=False, key=self.key, key_sha256=digest(self.key.read_bytes()),
            trusted_root=None, gh=None, gh_sha256=None, trusted_root_sha256=None,
            source=None, offline=self.tmp, root=self.home, port=18771, check=False,
            build_commit=None, build_tree=None, bootstrap_sha256=None, ingress_uid=None,
        )
        blocked = installer.Preflight()
        blocked.rows.append(("BLOCKED", "Python 3.12", "missing fixture runtime"))
        with patch.object(installer.sys, "platform", "linux"), \
                patch.object(installer.platform, "machine", return_value="x86_64"), \
                patch.object(installer.os, "geteuid", return_value=0), \
                patch.object(installer, "check_platform", return_value="Linux x86_64"), \
                patch.object(installer, "plan_host", return_value=blocked) as plan, \
                patch.object(installer, "install_workdir") as workdir, \
                patch.object(installer, "acquire") as fetch, \
                self.assertRaisesRegex(installer.Blocked, "missing fixture runtime"):
            installer.install(args)
        plan.assert_called_once_with(args)
        workdir.assert_not_called()
        fetch.assert_not_called()

    def test_missing_runtime_is_planned_not_blocked(self):
        args = SimpleNamespace(mode="local", github_stable=False, python=None, python_sha256=None,
                               pg_bin=None)
        with patch.object(installer, "installed_python", return_value=None):
            with self.assertRaises(installer.Planned) as planned:
                installer.plan_python(args)
        self.assertIn(str(installer.PYTHON_HOME), str(planned.exception))
        with patch.object(installer, "pg_home_present", return_value=False), \
                self.assertRaises(installer.Planned) as postgres:
            installer.plan_postgres(args)
        self.assertIn("pgserver", str(postgres.exception))
        self.assertIn(str(installer.PG_HOME), str(postgres.exception))

    def test_postgres_wheels_stay_outside_the_runtime_lock(self):
        root = Path(__file__).resolve().parents[2]
        runtime = (root / "packaging/release/python-runtime-linux-amd64.lock").read_text(encoding="ascii")
        ci = (root / "packaging/release/python-linux-amd64.lock").read_text(encoding="ascii")
        self.assertNotIn("pgserver==", runtime)
        for name, version, digest, _size, _path in installer.PG_WHEELS:
            line = f"{name}=={version} --hash=sha256:{digest}"
            self.assertIn(line, ci)
            self.assertNotIn(line, runtime)

    def test_bootstrap_parses_on_python_36_and_avoids_new_subprocess_keywords(self):
        source = BOOT.read_text(encoding="utf-8")
        tree = ast.parse(source, feature_version=(3, 6))
        for node in ast.walk(tree):
            self.assertNotIsInstance(node, ast.NamedExpr)
            if isinstance(node, ast.Call):
                keywords = {keyword.arg for keyword in node.keywords if keyword.arg}
                self.assertFalse(keywords & {"capture_output", "text"},
                                 f"line {node.lineno}: {sorted(keywords)}")

    def test_runtime_glibc_floor_accepts_glibc_228_and_newer(self):
        self.assertEqual(installer.RUNTIME_GLIBC, (2, 28))
        for version in ((2, 28), (2, 34)):
            with patch.object(installer, "host_glibc", return_value=version):
                report = installer.check_runtime_compatibility()
            self.assertIn(f"glibc {version[0]}.{version[1]}", report)
            self.assertIn("满足 >= 2.28", report)
        with patch.object(installer, "host_glibc", return_value=(2, 27)), \
                self.assertRaises(installer.Blocked):
            installer.check_runtime_compatibility()

    def test_locks_pin_glibc228_cryptography_wheel_digest(self):
        expected = ("cryptography==51.0.1 "
                    "--hash=sha256:da039a0be9bf0d9f45d9993dc73335791f254049fb0acedf83b8af86d6dd99d4")
        for name in ("python-linux-amd64.lock", "python-runtime-linux-amd64.lock"):
            with self.subTest(name=name):
                rows = (ROOT / "packaging/release" / name).read_text(encoding="ascii").splitlines()
                self.assertEqual(rows[8], expected)
                self.assertEqual(sum(row.startswith("cryptography==") for row in rows), 1)

    def test_polkit_rule_allows_only_exact_unit_verbs(self):
        rule = installer.updater_polkit_rule(1501)
        self.assertIn("subject.uid === 1501", rule)
        self.assertNotIn("subject.user", rule)
        self.assertIn('unit === "pivot2-v1.service"', rule)
        self.assertIn('verb === "start"', rule)
        self.assertIn('verb === "stop"', rule)
        self.assertNotIn("sudo", rule)
        self.assertNotIn("daemon-reload", rule)

    def test_half_configured_account_blocks_without_creating_group(self):
        account = SimpleNamespace(pw_name="pivot2", pw_uid=1500, pw_gid=1500, pw_shell="/bin/bash")
        with patch.object(installer, "_user_or_none", return_value=account), \
                patch.object(installer, "_group_or_none", return_value=None), \
                patch.object(installer, "ensure_group") as create:
            with self.assertRaisesRegex(installer.Blocked, "可登录 shell"):
                installer.check_accounts_plan()
            with self.assertRaises(installer.Blocked):
                installer._validate_service_identity("pivot2", "pivot2")
        create.assert_not_called()

    def test_github_throttle_reports_retry_time_and_keeps_source(self):
        retry = installer.Throttled(SimpleNamespace(headers={"Retry-After": "600"}))
        self.assertEqual(retry.seconds, 600)
        self.assertIn("10 分钟", str(retry))
        self.assertIn("不会切换来源", str(retry))
        reset = int(datetime.now(timezone.utc).timestamp()) + 305
        limited = installer.Throttled(SimpleNamespace(headers={"x-ratelimit-reset": str(reset)}))
        self.assertGreaterEqual(limited.seconds, 300)
        self.assertRegex(str(limited), r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z 后可重试")
        later = int(datetime.now(timezone.utc).timestamp()) + 30
        retry_wins = installer.Throttled(SimpleNamespace(
            headers={"Retry-After": "600", "x-ratelimit-reset": str(later)}))
        self.assertEqual(retry_wins.seconds, 600)
        self.assertIn("10 分钟", str(retry_wins))


if __name__ == "__main__":
    unittest.main()

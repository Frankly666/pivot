"""Synthetic signed source verification, not a running intranet service or deployment."""
from datetime import datetime, timedelta, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[2]
BOOT = ROOT / "install/pivot.py"


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


bootstrap = module("pivot_snapshot_bootstrap", BOOT)
service = module("pivot_snapshot_service", ROOT / "deploy/cloud_service.py")
VERSION = "1.2.3"
COMMIT, TREE = "a" * 40, "b" * 40
UID = 50001 if os.geteuid() != 50001 else 50002
ORIGIN = "http://pivot.example.test"
INSTANCE = "89ab" * 8
ENTRY = "frontend/dist/assets/main.js"
# Inputs shared in exact A/B authority review. The last DNS label is checked
# by the all-label rule as well as its alphabetic first-character rule.
AUTHORITY_CASES = (
    ("pivot.example.test", True), ("p.9.ab", True), ("p.9.a9", True), ("p.9.az-9", True),
    ("p.9.a", False), ("p.9.az-", False), ("p.9.-za", False), ("-p.example.test", False),
    ("p-.example.test", False), ("p.Example.test", False), ("p.example.test.", False),
    ("127.0.0.1", False), ("[::1]", False), ("p.example.local", False), ("p.localhost", False),
    ("p.example.internal", False), ("p.example.test:8448", True), ("p.example.test:0", False),
    ("p.example.test:65535", True), ("p.example.test:65536", False), ("p.example.test:080", False),
    ("p.example.test/", False), ("user@p.example.test", False), ("p.example.test?x=y", False),
    ("p.example.test#abc", False), ("p..test", False), ("p.测试", False),
    ("p." + "a" * 63, True), ("p." + "a" * 64, False), ("p.example.test\n", False),
    ("", False), ("p.example.test:-1", False),
)


def digest(data):
    return hashlib.sha256(data).hexdigest()


class SignedSnapshot(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.dist = self.tmp / "approved-source"
        self.app = self.dist / "files"
        self.target = self.tmp / "fresh-root"
        self.private = self.tmp / "test-signing.pem"
        self.public = self.tmp / "independent.pub"
        self.run_openssl("genpkey", "-algorithm", "ed25519", "-out", self.private)
        self.run_openssl("pkey", "-in", self.private, "-pubout", "-out", self.public)
        for name in bootstrap.SOURCE_REQUIRED:
            self.put(name, b"synthetic file only\n")
        self.put("deploy/cloud_service.py", b"raise AssertionError('check must not run payload')\n")
        self.put("deploy/magpie-release.lock", (ROOT / "deploy/magpie-release.lock").read_bytes())
        self.put("frontend/dist/index.html", b'<script type="module" src="/pivot2/assets/main.js"></script>')
        self.put(ENTRY, b"/* synthetic JS; not a Pivot UI */\n")
        wheel = b"synthetic bytes matching a lock; not a pip wheel"
        self.put("wheelhouse/example-1.0.0-py3-none-any.whl", wheel)
        self.put("wheelhouse/requirements.txt", f"example==1.0.0 --hash=sha256:{digest(wheel)}\n".encode())
        self.build = self.metadata()
        self.sign()

    def run_openssl(self, *args):
        subprocess.run(["/usr/bin/openssl", *args], check=True, capture_output=True, timeout=15)

    def put(self, name, content):
        path = self.app / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)

    def metadata(self):
        now = datetime.now(timezone.utc)
        fmt = "%Y-%m-%dT%H:%M:%SZ"
        prefix = BOOT.read_bytes()
        files = {str(p.relative_to(self.app)): p.read_bytes() for p in self.app.rglob("*") if p.is_file()}
        return {
            "v": 1, "purpose": "pivot-intranet-source-v1", "channel": "internal-candidate",
            "mode": "intranet-http", "version": VERSION, "build_id": COMMIT, "build_tree": TREE,
            "os": "linux", "arch": "x86_64", "sequence": 1,
            "published_at": (now - timedelta(days=1)).strftime(fmt),
            "expires_at": (now + timedelta(days=1)).strftime(fmt),
            "bootstrap_sha256": digest(prefix), "bootstrap_size": len(prefix),
            "magpie_url": bootstrap.MAGPIE, "magpie_sha256": bootstrap.MAGPIE_SHA, "magpie_size": 98754722,
            "files": {file: digest(payload) for file, payload in files.items()},
            "file_sizes": {file: len(payload) for file, payload in files.items()},
        }

    def sign(self):
        raw = self.dist / "manifest.json"
        raw.write_bytes(json.dumps(self.build, sort_keys=True, separators=(",", ":")).encode())
        self.run_openssl("pkeyutl", "-sign", "-rawin", "-in", raw, "-inkey", self.private,
                         "-out", self.dist / "manifest.sig")

    def cli(self, *, check=True, **flags):
        options = {
            "--mode": "intranet-http", "--origin": ORIGIN, "--snapshot": self.dist, "--version": VERSION,
            "--root": self.target, "--key": self.public, "--key-sha256": digest(self.public.read_bytes()),
            "--build-commit": COMMIT, "--build-tree": TREE, "--bootstrap-sha256": digest(BOOT.read_bytes()),
            "--ingress-uid": UID,
        }
        options.update({f"--{name.replace('_', '-')}": value for name, value in flags.items()})
        cmd = [sys.executable, "-I", "-B", str(BOOT)]
        for name, value in options.items():
            if value is not None:
                cmd += [name, str(value)]
        if check:
            cmd.append("--check")
        return subprocess.run(cmd, stdin=subprocess.DEVNULL, text=True, capture_output=True, timeout=20)

    def reject(self, **kwargs):
        result = self.cli(**kwargs)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertFalse(self.target.exists())
        return result

    def test_real_cli_checks_source_and_does_not_execute_or_create_root(self):
        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("未安装、未启动", result.stdout)
        self.assertFalse(self.target.exists())

    def test_exact_release_and_bootstrap_must_match_independent_record(self):
        for pin in ({"build_commit": "e" * 40}, {"build_tree": "e" * 40}, {"bootstrap_sha256": "e" * 64}):
            with self.subTest(pin=pin):
                self.reject(**pin)

    def test_independent_pubkey_and_protected_mode_do_not_fall_back(self):
        source_key = self.dist / "self-asserted.pub"
        source_key.write_bytes(self.public.read_bytes())
        self.assertIn("独立", self.reject(key=source_key).stderr)
        self.reject(key_sha256="a" * 64)
        self.reject(mode="cloud", origin="https://pivot.example.test")
        self.reject(snapshot=None, offline=self.dist)
        self.reject(snapshot=None, source="https://unused.example.test")

    def test_real_signature_is_required(self):
        (self.dist / "manifest.sig").write_bytes(b"0" * 64)
        self.assertIn("验签失败", self.reject().stderr)

    def test_even_resigned_wrong_version_mode_and_expiry_are_rejected(self):
        original = self.build.copy()
        for attr, wrong in (
            ("purpose", "pivot-first-install"), ("mode", "cloud"), ("channel", "stable"),
            ("build_id", "1" * 40), ("build_tree", "2" * 40), ("expires_at", "2020-01-01T00:00:00Z"),
        ):
            with self.subTest(attr=attr):
                self.build = dict(original, **{attr: wrong})
                self.sign()
                self.reject()

    def test_nested_and_leaf_links_are_rejected_even_with_exact_target_bytes(self):
        entry = self.app / ENTRY
        copy = self.tmp / "untouched.js"
        entry.rename(copy)
        entry.symlink_to(copy)
        self.reject()
        entry.unlink()
        copy.rename(entry)
        parent = entry.parent
        other = self.tmp / "untouched-folder"
        parent.rename(other)
        parent.symlink_to(other, target_is_directory=True)
        self.reject()

    def test_altered_source_same_size_and_unsigned_missing_frontend_checked(self):
        entry = self.app / ENTRY
        entry.write_bytes(b"x" * entry.stat().st_size)
        self.assertIn("SHA-256", self.reject().stderr)
        entry.unlink()
        self.build["files"].pop(ENTRY)
        self.build["file_sizes"].pop(ENTRY)
        self.sign()
        self.assertIn("前端入口", self.reject().stderr)

    def test_resigned_wrong_wheel_lock_is_still_rejected(self):
        self.put("wheelhouse/requirements.txt", f"example==1.0.0 --hash=sha256:{'0' * 64}\n".encode())
        self.build = self.metadata()
        self.sign()
        self.assertIn("依赖", self.reject().stderr)

    def test_signed_paths_cannot_escape_or_supply_runtime_keys(self):
        original = self.build
        for file in ("../escape", ".git/config", "state/console.key", "runtime/bin/python", "/etc/passwd"):
            with self.subTest(file=file):
                self.build = dict(original, files=dict(original["files"], **{file: "0" * 64}),
                                  file_sizes=dict(original["file_sizes"], **{file: 1}))
                self.sign()
                self.reject()
        self.assertFalse((self.tmp / "escape").exists())

    def test_connector_signed_precheck_upper_boundary_is_not_an_access_grant(self):
        result = self.cli(ingress_uid=2**31 - 1)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("未验证内网入口", result.stdout)
        self.assertFalse(self.target.exists())
        self.reject(ingress_uid=2**31)

    def test_native_magpie_path_is_exact_and_intranet_only(self):
        result = self.cli(native_magpie_path="/magpie/")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("未安装、未启动", result.stdout)
        self.reject(native_magpie_path="/other/")
        with self.assertRaises(bootstrap.Blocked):
            bootstrap.check_native_magpie_path(SimpleNamespace(
                mode="cloud", native_magpie_path="/magpie/"))
        with self.assertRaises(bootstrap.Blocked):
            bootstrap.check_native_magpie_path(SimpleNamespace(
                mode="intranet-http", native_magpie_path="/other/"))

    def test_feedback_repository_option_is_explicit_and_validated(self):
        result = self.cli(feedback_repository="Frankly666/pivot2-feedback")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.cli(feedback_repository="").returncode, 0)
        for repo in ("team", "team/extra/path", "https://github.com/team/pivot", "team/..",
                     "-team/pivot", "team-/pivot", "team--name/pivot", "team/./repo", "team/pivot "):
            with self.subTest(repo=repo):
                self.reject(feedback_repository=repo)

    def test_scheme_and_connector_uid_are_explicit_before_source_access(self):
        for opts in ({"origin": "https://pivot.example.test"}, {"origin": "http://pivot.example.test:80"},
                     {"origin": "http://127.0.0.1"}, {"ingress_uid": os.geteuid()}, {"ingress_uid": 0}):
            with self.subTest(opts=opts):
                self.reject(**opts)
        omitted = self.cli(ingress_uid=None)
        self.assertEqual(omitted.returncode, 0, omitted.stderr)
        self.assertIn("未安装、未启动", omitted.stdout)
        self.assertFalse(self.target.exists())


class NativeMagpieOption(unittest.TestCase):
    def test_helper_accepts_only_exact_intranet_value(self):
        self.assertIn("不启用", bootstrap.check_native_magpie_path(SimpleNamespace(
            mode="intranet-http")))
        self.assertIn("同源 /magpie/", bootstrap.check_native_magpie_path(SimpleNamespace(
            mode="intranet-http", native_magpie_path="/magpie/")))
        for mode, path in (("cloud", "/magpie/"), ("local", "/magpie/"),
                           ("intranet-http", "/other/"), ("intranet-http", ""),
                           ("intranet-http", "/magpie")):
            with self.subTest(mode=mode, path=path), self.assertRaises(bootstrap.Blocked):
                bootstrap.check_native_magpie_path(SimpleNamespace(
                    mode=mode, native_magpie_path=path))


class FeedbackRepositoryOption(unittest.TestCase):
    def test_empty_disables_and_owner_repo_syntax_is_enforced(self):
        self.assertEqual(bootstrap.feedback_repository(""), "")
        self.assertEqual(bootstrap.feedback_repository(None), "")
        self.assertEqual(bootstrap.feedback_repository("Frankly666/pivot2-feedback"),
                         "Frankly666/pivot2-feedback")
        self.assertIn("启用私有 GitHub 反馈仓库",
                      bootstrap.check_feedback_repository(
                          SimpleNamespace(feedback_repository="team/pivot")))
        for value in ("team", "team/extra/path", "https://github.com/team/pivot", "team/..",
                      "team/.", "-team/pivot", "team-/pivot", "team--name/pivot", "team/pivot "):
            with self.subTest(value=value), self.assertRaises(bootstrap.Blocked):
                bootstrap.feedback_repository(value)


class ServiceContract(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.cfg = {"mode": "intranet-http", "version": VERSION, "origin": ORIGIN,
                    "port": 18771, "ingress_uid": UID}

    def test_settings_preparation_writes_no_password_or_cookie(self):
        state = self.base / "state"
        with patch.object(service, "BASE", self.base), patch.object(service, "STATE", state), \
                patch.object(service.local, "STATE", state), patch.object(service.sys.stdin, "isatty", return_value=False), \
                patch.object(service.local.getpass, "getpass") as prompt:
            service.provision(service.local.Ports(18771), "c" * 64, "intranet-http")
            prompt.assert_not_called()
        self.assertEqual(json.loads((state / "settings.json").read_bytes()), {"port": 18771})
        for name in ("postgres.key", "owner.key", "gateway.key", "console.key"):
            self.assertEqual((state / name).stat().st_mode & 0o777, 0o600)

    def test_guard_bound_origin_and_connector_reject_unapproved_configuration(self):
        record = self.base / "installation.json"
        raw = json.dumps(self.cfg).encode()
        record.write_bytes(raw)
        os.chown(self.base, 1000, 1000)
        self.base.chmod(0o700)
        with patch.object(service, "BASE", self.base), patch.object(service.os, "getuid", return_value=1000), \
                patch.object(service.os, "getgid", return_value=1000), \
                patch.dict(service.os.environ, {}, clear=True):
            with self.assertRaises(service.local.Blocked):
                service.read_config()
            with patch.dict(service.os.environ, {"PIVOT_REVIEWED_INSTALLATION_SHA256": digest(raw)}):
                self.assertEqual(service.read_config(), self.cfg)
                record.write_text(json.dumps(dict(self.cfg, ingress_uid=UID + 1)))
                with self.assertRaises(service.local.Blocked):
                    service.read_config()

    def test_native_magpie_path_is_exact_and_intranet_only(self):
        record = self.base / "installation.json"
        uid, gid = service.os.getuid(), service.os.getgid()
        if uid == 0:
            uid, gid = 1000, 1000
            os.chown(self.base, uid, gid)
        self.base.chmod(0o700)
        cases = (
            (dict(self.cfg, native_magpie_path="/magpie/"), True),
            (dict(self.cfg, native_magpie_path="/other/"), False),
            ({"mode": "cloud", "origin": "https://pivot.example.test", "version": VERSION,
              "port": 18771, "native_magpie_path": "/magpie/"}, False),
        )
        with patch.object(service, "BASE", self.base), \
                patch.object(service.os, "getuid", return_value=uid), \
                patch.object(service.os, "getgid", return_value=gid), \
                patch.object(service.sys, "platform", "linux"):
            for cfg, accepted in cases:
                raw = json.dumps(cfg).encode()
                record.write_bytes(raw)
                with patch.dict(service.os.environ,
                                {"PIVOT_REVIEWED_INSTALLATION_SHA256": digest(raw)}, clear=True):
                    if accepted:
                        self.assertEqual(service.read_config(), cfg)
                    else:
                        with self.assertRaises(service.local.Blocked):
                            service.read_config()

    def test_read_config_validates_feedback_repository(self):
        record = self.base / "installation.json"
        self.base.chmod(0o700)
        current = {"mode": "cloud", "version": VERSION, "origin": "https://pivot.example.test",
                   "port": 18771}
        cases = (
            ({}, True),
            ({"feedback_repository": ""}, True),
            ({"feedback_repository": "team/pivot"}, True),
            ({"feedback_repository": "team"}, False),
            ({"feedback_repository": "team/extra/path"}, False),
            ({"feedback_repository": "https://github.com/team/pivot"}, False),
            ({"feedback_repository": "team/.."}, False),
            ({"feedback_repository": "-team/pivot"}, False),
            ({"feedback_repository": "team-/pivot"}, False),
            ({"feedback_repository": "team--name/pivot"}, False),
            ({"feedback_repository": "team/pivot "}, False),
        )
        with patch.object(service, "BASE", self.base), \
                patch.object(service.os, "getuid", return_value=os.getuid()), \
                patch.object(service.os, "getgid", return_value=os.getgid()), \
                patch.object(service, "sys", SimpleNamespace(version_info=(3, 12), platform="linux")):
            for extra, accepted in cases:
                cfg = dict(current, **extra)
                record.write_text(json.dumps(cfg))
                if accepted:
                    self.assertEqual(service.read_config(), cfg)
                else:
                    with self.assertRaises(service.local.Blocked):
                        service.read_config()

    def test_start_forwards_native_magpie_path_to_gateway_config(self):
        from deploy import cloud_web

        app = self.base / "app"
        (app / "deploy").mkdir(parents=True)
        (app / "frontend/dist").mkdir(parents=True)
        (app / "frontend/dist/index.html").write_text("<html><head></head></html>")
        magpie = app / "magpie"
        magpie.write_bytes(b"synthetic-magpie")
        (app / "deploy/magpie-release.lock").write_text(json.dumps({
            "assets": {"linux-x86_64": {"sha256": digest(magpie.read_bytes())}},
        }))
        state = self.base / "state"
        state.mkdir(mode=0o700)
        (state / "settings.json").write_text("{}")
        ports = service.local.Ports(18771)
        cfg = dict(self.cfg, origin=ORIGIN, native_magpie_path="/magpie/",
                   feedback_repository="team/pivot", pg_bin=str(self.base / "pg"))
        environment = {"UNRELATED": "1"}
        serve = MagicMock()
        with patch.object(service, "APP", app), \
                patch.object(service, "BASE", self.base), \
                patch.object(service, "STATE", state), \
                patch.object(service, "SOCKET", self.base / "owner.sock"), \
                patch.object(service.local, "MAGPIE", magpie), \
                patch.object(service.local, "preflight"), \
                patch.object(service.local, "configure", return_value={"port": ports.web}), \
                patch.object(service.local, "verify_existing"), \
                patch.object(service.local, "bind", return_value=MagicMock()), \
                patch.object(service.local, "start_pg", return_value=(None, None)), \
                patch.object(service.local, "start_magpie",
                             return_value=("http://db", "http://backend", None)), \
                patch.object(service.local, "child_env", return_value={}), \
                patch.object(service, "owner_socket", return_value=MagicMock()), \
                patch.object(service.os, "chdir"), \
                patch.object(service.os, "environ", environment), \
                patch.object(service.signal, "signal"), \
                patch.object(service.subprocess, "check_output",
                             side_effect=lambda command, **_kwargs:
                             f"{Path(command[0]).name} (PostgreSQL) 16.0".encode()), \
                patch.object(cloud_web, "serve", serve):
            service.start(cfg, ports, "a" * 32)
        self.assertEqual(environment, {
            "PATH": f"/usr/local/libexec/pivot2-v1:{self.base}/runtime/bin:/usr/bin:/bin",
        })
        forwarded = serve.call_args.args[7]
        self.assertEqual(forwarded["mode"], "intranet-http")
        self.assertEqual(forwarded["ingress_uid"], UID)
        self.assertEqual(forwarded["native_magpie_path"], "/magpie/")
        self.assertEqual(forwarded["feedback_repository"], "team/pivot")
        self.assertIs(forwarded["feedback_publish"], True)

    def test_pinned_runtime_maximum_connector_uid_matches_signed_precheck(self):
        record = self.base / "installation.json"
        os.chown(self.base, 1000, 1000)
        self.base.chmod(0o700)
        for uid, correct in ((2**31 - 1, True), (2**31, False), (True, False), (0, False), (os.geteuid(), False)):
            with self.subTest(uid=uid):
                raw = json.dumps(dict(self.cfg, ingress_uid=uid)).encode()
                record.write_bytes(raw)
                with patch.object(service, "BASE", self.base), \
                        patch.object(service.os, "getuid", return_value=1000), \
                        patch.object(service.os, "getgid", return_value=1000), \
                        patch.dict(service.os.environ, {"PIVOT_REVIEWED_INSTALLATION_SHA256": digest(raw)}):
                    if correct:
                        self.assertEqual(service.read_config()["ingress_uid"], uid)
                    else:
                        with self.assertRaises(service.local.Blocked):
                            service.read_config()

    def test_http_probe_checks_local_instance_and_must_not_open_owner_ui(self):
        raw = json.dumps({"ok": True, "contract": "pivot2-intranet-http-v1",
                          "version": VERSION, "instance": INSTANCE}).encode()
        with patch.object(service, "response") as responder:
            responder.side_effect = [(200, None, raw), (403, None, b""), (404, None, b"")]
            service.probe(self.cfg, INSTANCE, self.base / "protected.sock")
            self.assertEqual([call.args[1] for call in responder.call_args_list],
                             ["/api/health", "/pivot2/", "/login"])
            self.assertEqual(responder.call_args_list[0].args[0].host, "pivot.example.test")
            responder.side_effect = [(200, None, raw), (200, None, b"owner data")]
            with self.assertRaises(service.local.Blocked):
                service.probe(self.cfg, INSTANCE)
            wrong = raw.replace(b"pivot2-intranet-http-v1", b"pivot2-cloud-v1")
            responder.side_effect = [(200, None, wrong)]
            with self.assertRaises(service.local.Blocked):
                service.probe(self.cfg, INSTANCE)


class CloudWebFeedbackConfig(unittest.TestCase):
    def test_serve_passes_service_feedback_config_to_app_settings(self):
        cloud_web = module("pivot_snapshot_cloud_web", ROOT / "deploy/cloud_web.py")
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder).resolve()
            state = base / "state"
            state.mkdir(mode=0o700)
            (state / "owner.key").write_text("o" * 40)
            (state / "gateway.key").write_text("g" * 40)
            captured = []

            class Settings:
                def __init__(self, **kwargs):
                    captured.append(kwargs)

            app = SimpleNamespace(state=SimpleNamespace(model_catalog=MagicMock()))
            with patch.object(cloud_web, "_sockets", return_value=(MagicMock(), MagicMock())), \
                    patch.object(cloud_web, "AppSettings", Settings), \
                    patch.object(cloud_web, "create_app", return_value=app), \
                    patch("pivot_app.cloud_business.register_cloud_business"), \
                    patch.object(cloud_web, "Gateway", return_value=MagicMock()), \
                    patch.object(cloud_web.uvicorn, "Config", return_value=MagicMock()), \
                    patch.object(cloud_web.uvicorn, "Server", return_value=MagicMock()), \
                    patch.object(cloud_web.asyncio, "run", lambda coro: coro.close()):
                for repo, publish in (("team/pivot", True), ("", False)):
                    captured.clear()
                    cloud_web.serve(
                        MagicMock(), ORIGIN, "postgresql+psycopg://unused", "http://gateway",
                        "http://console", state, base,
                        {"mode": "cloud", "port": 18771, "instance_id": INSTANCE, "version": VERSION,
                         "feedback_repository": repo, "feedback_publish": publish},
                        lambda *args: "unused", None, None)
                    self.assertEqual(captured[-1]["feedback_repository"], repo)
                    self.assertIs(captured[-1]["feedback_publish"], publish)
        with self.assertRaises(ValueError):
            cloud_web._feedback_config({"feedback_repository": "team/pivot", "feedback_publish": False})
        with self.assertRaises(ValueError):
            cloud_web._feedback_config({"feedback_repository": "team/.."})


class OriginContract(unittest.TestCase):
    def test_authority_edge_cases_in_both_protected_modes(self):
        for scheme, default in (("http", 80), ("https", 443)):
            other = 80 if default == 443 else 443
            cases = (*AUTHORITY_CASES, (f"p.example.test:{default}", False), (f"p.example.test:{other}", True))
            for host, accepted in cases:
                with self.subTest(scheme=scheme, host=host):
                    if accepted:
                        self.assertEqual(bootstrap.authority(f"{scheme}://{host}", scheme), host)
                    else:
                        with self.assertRaises((bootstrap.Blocked, ValueError)):
                            bootstrap.authority(f"{scheme}://{host}", scheme)


if __name__ == "__main__":
    unittest.main()

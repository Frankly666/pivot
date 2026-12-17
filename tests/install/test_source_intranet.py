"""Synthetic signed source verification, not a running intranet service or deployment."""
from datetime import datetime, timedelta, timezone
from contextlib import contextmanager
from email.message import Message
import hashlib
import io
import tarfile
from types import SimpleNamespace
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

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

    def test_scheme_and_connector_uid_are_explicit_before_source_access(self):
        for opts in ({"origin": "https://pivot.example.test"}, {"origin": "http://pivot.example.test:80"},
                     {"origin": "http://127.0.0.1"}, {"ingress_uid": os.geteuid()}, {"ingress_uid": 0},
                     {"ingress_uid": None}):
            with self.subTest(opts=opts):
                self.reject(**opts)

    def stable_arguments(self):
        return SimpleNamespace(
            github_stable=True, build_commit=COMMIT, build_tree=TREE, version=VERSION,
            bootstrap_sha256=digest(BOOT.read_bytes()), key=self.public, key_sha256=digest(self.public.read_bytes()),
            mode="intranet-http", origin=ORIGIN, snapshot=None, source=None, ingress_uid=UID,
            check=True, port=18771, root=self.target)

    def stable_archive(self, *, channel="stable", compiled=COMMIT, extra=False):
        for name in bootstrap.STABLE_REQUIRED - bootstrap.SOURCE_REQUIRED:
            self.put(name, b"synthetic file only")
        self.put(ENTRY, f"document.body.dataset.pivotBuild='{compiled}'".encode())
        self.build = dict(self.metadata(), channel=channel)
        self.sign()
        output = self.tmp / "stable.tar"
        with tarfile.open(output, mode="w:", format=tarfile.USTAR_FORMAT) as archive:
            for name in ["manifest.json", "manifest.sig", *("files/" + x for x in sorted(self.build["files"]))]:
                data = (self.dist / name).read_bytes()
                member = tarfile.TarInfo(name)
                member.size = len(data)
                archive.addfile(member, io.BytesIO(data))
            if extra:
                archive.addfile(tarfile.TarInfo("files/deploy/unapproved.py"))
        return output

    def github(self, data):
        repo = bootstrap.REPOSITORY
        tag, ref = "v" + VERSION, "c" * 40
        def asset(name, checksum, size):
            return {"name": name, "state": "uploaded", "digest": "sha256:" + checksum, "size": size,
                    "browser_download_url": f"https://github.com/{repo}/releases/download/{tag}/{name}"}

        return {
            "": {"id": bootstrap.REPOSITORY_ID, "full_name": repo, "visibility": "public",
                 "private": False, "archived": False},
            "/releases/tags/" + tag: {
                "tag_name": tag, "draft": False, "prerelease": False, "immutable": True,
                "html_url": f"https://github.com/{repo}/releases/tag/{tag}", "published_at": "2026-12-15T10:30:00Z",
                "assets": [asset(f"pivot-{VERSION}-linux-amd64-source.tar", digest(data), len(data)),
                           asset("d" * 64 + ".tar", "d" * 64, 8096)]},
            "/git/ref/tags/" + tag: {"ref": "refs/tags/" + tag, "object": {"type": "tag", "sha": ref}},
            "/git/tags/" + ref: {"tag": tag, "sha": ref, "object": {"type": "commit", "sha": COMMIT}},
            "/git/commits/" + COMMIT: {"sha": COMMIT, "tree": {"sha": TREE}},
        }

    def test_github_stable_precheck_binds_official_tag_and_independent_source_signature(self):
        data = self.stable_archive().read_bytes()
        fixture = self.github(data)
        seen = []

        @contextmanager
        def release(host, path):
            seen.append((host, path))
            if host == "api.github.com":
                self.assertTrue(path.startswith("/repos/" + bootstrap.REPOSITORY))
                value = json.dumps(fixture[path.removeprefix("/repos/" + bootstrap.REPOSITORY)]).encode()
            else:
                self.assertEqual(host, "github.com")
                self.assertEqual(path, f"/{bootstrap.REPOSITORY}/releases/download/v{VERSION}/"
                                       f"pivot-{VERSION}-linux-amd64-source.tar")
                value = data
            with io.BytesIO(value) as response:
                response.status, response.headers = 200, Message()
                yield response

        with patch.object(bootstrap, "_official", release), patch.object(bootstrap, "activate") as activate:
            bootstrap.install(self.stable_arguments())
            activate.assert_not_called()
            self.assertFalse(self.target.exists())
            self.assertEqual(len(seen), 6)
            data = data[:-1] + b"!"
            with self.assertRaisesRegex(bootstrap.Blocked, "SHA"):
                bootstrap.install(self.stable_arguments())

    def test_stable_release_rejects_wrong_channel_tag_tree_missing_or_duplicate_asset(self):
        args = self.stable_arguments()
        for field, value in (("prerelease", True), ("draft", True), ("immutable", False), ("tag_name", "v0.0.1"),
                             ("assets", []), ("tree", "5" * 40), ("object", {"type": "commit", "sha": COMMIT}),
                             ("duplicate", None), ("digest", "sha256:" + "8" * 64)):
            fixture = self.github(b"1")
            release = fixture["/releases/tags/v" + VERSION]
            if field == "tree":
                fixture["/git/commits/" + COMMIT]["tree"]["sha"] = value
            elif field == "object":
                fixture["/git/ref/tags/v" + VERSION][field] = value
            elif field == "duplicate":
                release["assets"][1] = release["assets"][0]
            elif field == "digest":
                release["assets"][1][field] = value
            else:
                release[field] = value
            with self.subTest(field=field), patch.object(bootstrap, "_metadata", fixture.__getitem__), \
                    self.assertRaises(bootstrap.Blocked):
                bootstrap.stable_asset(args)

    def test_stable_refuses_test_channel_wrong_compiled_web_and_extra_tar_entries(self):
        cases = (dict(channel="internal-candidate"), dict(compiled="e" * 40), dict(extra=True))
        for options in cases:
            with tempfile.TemporaryDirectory(dir=self.tmp) as temp, self.subTest(options=options), \
                    self.assertRaises(bootstrap.Blocked):
                bootstrap.acquire_stable(self.stable_arguments(), Path(temp), archive=self.stable_archive(**options))
        self.assertFalse(self.target.exists())

    def test_refuses_non_github_asset_redirect(self):
        @contextmanager
        def outside(host, path):
            headers = Message()
            headers["Location"] = "https://example.invalid/private"
            yield SimpleNamespace(status=302, headers=headers)

        with patch.object(bootstrap, "_official", outside), self.assertRaises(bootstrap.Blocked):
            bootstrap._download_stable(self.github(b"1")["/releases/tags/v" + VERSION]["assets"][0],
                                       self.tmp / "bad.tar")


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
        with patch.object(service, "BASE", self.base), patch.dict(service.os.environ, {}, clear=True):
            with self.assertRaises(service.local.Blocked):
                service.read_config()
            with patch.dict(service.os.environ, {"PIVOT_REVIEWED_INSTALLATION_SHA256": digest(raw)}):
                self.assertEqual(service.read_config(), self.cfg)
                record.write_text(json.dumps(dict(self.cfg, ingress_uid=UID + 1)))
                with self.assertRaises(service.local.Blocked):
                    service.read_config()

    def test_pinned_runtime_maximum_connector_uid_matches_signed_precheck(self):
        record = self.base / "installation.json"
        for uid, correct in ((2**31 - 1, True), (2**31, False), (True, False), (0, False), (os.geteuid(), False)):
            with self.subTest(uid=uid):
                raw = json.dumps(dict(self.cfg, ingress_uid=uid)).encode()
                record.write_bytes(raw)
                with patch.object(service, "BASE", self.base), \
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

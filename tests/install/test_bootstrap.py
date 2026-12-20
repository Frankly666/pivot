"""Black-box tests for the actual private-rc bootstrap CLI, without a network or an installed app."""
import ast
from contextlib import AbstractContextManager, contextmanager
from datetime import datetime, timedelta, timezone
import errno
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from tests.install import offline_cli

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


class GitHubTransport(unittest.TestCase):
    def test_official_uses_verified_default_context_when_compiled_paths_are_unavailable(self):
        contexts = []

        class Reply:
            class Headers:
                def get_all(self, _name, default=None):
                    return default or []

            headers = Headers()

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

        class Connection:
            def __init__(self, host, timeout, context):
                contexts.append((host, timeout, context))

            def request(self, *_args, **_kwargs):
                pass

            def getresponse(self):
                return Reply()

            def close(self):
                pass

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            keylog, missing_file, missing_dir = (
                root / "keylog", root / "missing.pem", root / "missing-certs")
            with patch.dict(os.environ, {"SSLKEYLOGFILE": str(keylog)}), \
                    patch.object(installer.ssl, "get_default_verify_paths", return_value=SimpleNamespace(
                        openssl_cafile=str(missing_file), openssl_capath=str(missing_dir))), \
                    patch.object(installer.http.client, "HTTPSConnection", Connection):
                with installer._official("api.github.com", "/repos/example"):
                    pass
            _host, _timeout, context = contexts[0]
            self.assertEqual(context.verify_mode, installer.ssl.CERT_REQUIRED)
            self.assertTrue(context.check_hostname)
            self.assertGreater(context.cert_store_stats()["x509_ca"], 0)
            self.assertIsNone(context.keylog_filename)
            self.assertFalse(keylog.exists())


class UpdateReceipt(unittest.TestCase):
    def test_manifest_sha256_binds_first_install_manifest_not_update_index(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            base = root / "base"
            (base / "state").mkdir(parents=True)
            manifest = b'{"signed":"first-install-manifest"}'
            index = b'{"update":"pivot-release-index"}'
            bundle = b'{"proof":"release-bundle"}'
            installation = json.dumps({"manifest_sha256": digest(manifest)},
                                      sort_keys=True, separators=(",", ":")).encode()
            seal = b'{"bootstrap":"fixture"}'
            instance = "89ab" * 8
            files = {
                "manifest.json": manifest,
                installer.INDEX: index,
                installer.BUNDLE: bundle,
                "installation.json": installation,
                "runtime.seal": seal,
                "state/instance": instance.encode("ascii") + b"\n",
            }
            for name, content in files.items():
                target = base / name
                target.write_bytes(content)
                target.chmod(0o600)
            receipt = root / "receipt"
            receipt.mkdir()
            evidence = {name: files[name] for name in ("manifest.json", installer.INDEX, installer.BUNDLE)}
            service = SimpleNamespace(pw_uid=os.getuid(), pw_gid=os.getgid())
            updater = SimpleNamespace(pw_uid=os.getuid(), pw_gid=os.getgid() + 1)

            def admin_bytes(target, content, expected, *, mode, gid=0):
                self.assertEqual(digest(content), expected)
                self.assertEqual((mode, gid), (0o640, updater.pw_gid))
                target.write_bytes(content)

            with patch.object(installer.os, "geteuid", return_value=0), \
                    patch.object(installer, "UPDATE_RECEIPT", receipt), \
                    patch.object(installer, "install_admin_bytes", side_effect=admin_bytes):
                result = installer.write_update_receipt(
                    base, service, updater, digest(seal), evidence, "e" * 64, 2)
            approval_raw = (receipt / "approval.json").read_bytes()
            approval = json.loads(approval_raw)
            self.assertEqual(result, {"instance": instance, "approval_sha256": digest(approval_raw)})
            self.assertEqual(approval["manifest_sha256"], digest(manifest))
            self.assertNotEqual(approval["manifest_sha256"], digest(index))
            for name in ("manifest.json", installer.INDEX, installer.BUNDLE,
                         "installation.json", "runtime.seal"):
                self.assertEqual((receipt / name).read_bytes(), files[name])


class CandidateBatch(unittest.TestCase):
    @staticmethod
    def runs_path(page=1):
        return (f"/actions/workflows/tag-candidate.yml/runs?event=push"
                f"&per_page={installer.CANDIDATE_RUN_PAGE_SIZE}&page={page}")

    def test_direct_candidate_requires_current_approved_first_attempt_in_both_formats(self):
        tag, commit, run_id = "v1.0.0", "a" * 40, 918
        current = dict(id=run_id, run_attempt=1, head_branch=tag, head_sha=commit,
                       path=".github/workflows/tag-candidate.yml", event="push", status="completed",
                       conclusion="success", repository={"id": installer.REPOSITORY_ID})
        proof = {"predicate": {"runDetails": {"metadata": {"invocationId":
            f"https://github.com/{installer.REPOSITORY}/actions/runs/{run_id}/attempts/1"}}}}
        records = {
            self.runs_path(): {"total_count": 1, "workflow_runs": [current]},
            f"/actions/runs/{run_id}": current,
            f"/actions/runs/{run_id}/attempts/1": current.copy(),
        }
        for kind in (installer.NATIVE, installer.COLD):
            doc = {"source": kind, "run_id": run_id, "run_attempt": 1}
            installer.bind_candidate_proof(proof, doc, run_id)
            with self.assertRaises(installer.Blocked):
                installer.bind_candidate_proof(proof, doc, run_id + 1)
            for changes in ({"run_attempt": 2}, {"status": "in_progress"}, {"conclusion": "failure"},
                            {"head_sha": "b" * 40}, {"head_branch": "v1.0.1"}):
                records[f"/actions/runs/{run_id}"] = current | changes
                with self.assertRaises(installer.Blocked):
                    installer.current_candidate_run(
                        records.__getitem__, run_id, tag, commit, listing=records.__getitem__)
        with self.assertRaisesRegex(installer.Blocked, "candidate-run-id"):
            installer.check_candidate_acceptance(SimpleNamespace(github_candidate="/unused"))

    def test_same_tag_second_first_attempt_run_is_rejected(self):
        tag, commit, run_id = "v1.0.0", "a" * 40, 918
        first = dict(id=run_id, run_attempt=1, head_branch=tag, head_sha=commit,
                     path=".github/workflows/tag-candidate.yml", event="push", status="completed",
                     conclusion="success", repository={"id": installer.REPOSITORY_ID})
        second = first | {"id": run_id + 1}
        records = {
            self.runs_path(): {"total_count": 2, "workflow_runs": [first, second]},
            f"/actions/runs/{run_id}": first,
        }
        with self.assertRaisesRegex(installer.Blocked, "不唯一|批次"):
            installer.current_candidate_run(
                records.__getitem__, run_id, tag, commit, listing=records.__getitem__)

    def test_workflow_run_enumeration_reads_every_page_before_selecting_the_tag(self):
        size = installer.CANDIDATE_RUN_PAGE_SIZE
        tag, commit, run_id = "v1.0.0", "a" * 40, 1001
        unrelated = [
            dict(id=2000 + offset, head_branch="v0.9.9", event="push",
                 path=".github/workflows/tag-candidate.yml", status="completed")
            for offset in range(size)
        ]
        current = dict(id=run_id, run_attempt=1, head_branch=tag, head_sha=commit,
                       path=".github/workflows/tag-candidate.yml", event="push", status="completed",
                       conclusion="success", repository={"id": installer.REPOSITORY_ID})
        records = {
            self.runs_path(1): {"total_count": size + 1, "workflow_runs": unrelated},
            self.runs_path(2): {"total_count": size + 1, "workflow_runs": [current]},
            f"/actions/runs/{run_id}": current,
        }
        result = installer.current_candidate_run(
            records.__getitem__, run_id, tag, commit, listing=records.__getitem__)
        self.assertEqual(result["id"], run_id)

    def test_workflow_run_enumeration_fails_closed_on_missing_page_or_request_error(self):
        tag, run_id = "v1.0.0", 1
        size = installer.CANDIDATE_RUN_PAGE_SIZE
        page_one = [
            dict(id=run_id + offset, head_branch=tag, event="push",
                 path=".github/workflows/tag-candidate.yml", status="completed")
            for offset in range(size)
        ]
        records = {
            self.runs_path(1): {"total_count": size + 1, "workflow_runs": page_one},
            self.runs_path(2): {"total_count": size + 1, "workflow_runs": []},
        }
        with self.assertRaisesRegex(installer.Blocked, "分页"):
            installer.current_candidate_run(
                records.__getitem__, run_id, tag, "a" * 40, listing=records.__getitem__)

        def failed_request(path):
            if path == self.runs_path(2):
                raise installer.Blocked("GitHub request failed")
            return records[path]

        with self.assertRaisesRegex(installer.Blocked, "request failed"):
            installer.current_candidate_run(
                failed_request, run_id, tag, "a" * 40, listing=failed_request)

    def test_direct_verified_index_uses_the_same_unique_tag_run_gate(self):
        version, tag, commit, tree, run_id = "1.0.0", "v1.0.0", "a" * 40, "b" * 40, 918
        doc = {
            "v": 1, "source": installer.COLD, "repository": installer.REPOSITORY,
            "repository_id": installer.REPOSITORY_ID, "tag": tag, "commit": commit, "tree": tree,
            "version": version, "sequence": 2,
            "source_name": f"pivot-{version}-linux-amd64-source.tar",
            "source_sha256": "c" * 64, "source_size": 1,
            "foundation": {"v": 1, "base_sha256": "d" * 64},
            "schema": "0004", "worker_protocol": 1, "previous_index_sha256": "e" * 64,
            "published_at": "2026-01-01T00:00:00Z", "run_id": run_id, "run_attempt": 1,
        }
        raw = installer.canonical(doc)
        statement = {"predicate": {"runDetails": {"metadata": {"invocationId":
            f"https://github.com/{installer.REPOSITORY}/actions/runs/{run_id}/attempts/1"}}}}
        first = dict(id=run_id, run_attempt=1, head_branch=tag, head_sha=commit,
                     path=".github/workflows/tag-candidate.yml", event="push", status="completed",
                     conclusion="success", repository={"id": installer.REPOSITORY_ID})
        records = {
            self.runs_path(1): {"total_count": 2, "workflow_runs": [first, first | {"id": run_id + 1}]},
            f"/actions/runs/{run_id}": first,
        }
        with patch.object(installer, "verify_attestation", return_value=statement), \
                patch.object(installer, "_metadata", side_effect=records.__getitem__):
            with self.assertRaisesRegex(installer.Blocked, "不唯一|批次"):
                installer.verified_index(
                    SimpleNamespace(github_candidate="/unused"), raw, b"proof",
                    expected=(version, commit, tree), candidate=True, approved_run=run_id)


class PythonExtraction(unittest.TestCase):
    def test_extracted_directories_are_0755_under_private_umask(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder).resolve()
            work = base / "work"
            work.mkdir()
            payload = io.BytesIO()
            with tarfile.open(fileobj=payload, mode="w:gz") as package:
                for name in ("python", "python/bin", "python/lib"):
                    member = tarfile.TarInfo(name)
                    member.type = tarfile.DIRTYPE
                    package.addfile(member)
                for name, content in (("python/bin/python3.12", b"python"),
                                      ("python/lib/python3.12/site-packages/example.py", b"module")):
                    member = tarfile.TarInfo(name)
                    member.size = len(content)
                    member.mode = 0o700
                    package.addfile(member, io.BytesIO(content))
            archive_path = base / "python.tar.gz"
            archive_path.write_bytes(payload.getvalue())
            previous_umask = os.umask(0o077)
            try:
                with patch.object(installer.os, "fchown"), patch.object(installer.os, "chown"):
                    root = installer._extract_python(archive_path, work)
            finally:
                os.umask(previous_umask)
            for directory in (root, root / "bin", root / "lib",
                              root / "lib/python3.12", root / "lib/python3.12/site-packages"):
                self.assertEqual(stat.S_IMODE(directory.stat().st_mode), 0o755, str(directory))


class InstallRootPermissions(unittest.TestCase):
    @staticmethod
    def root_owned_lstat(parent):
        actual_lstat = Path.lstat

        def lstat(path):
            info = actual_lstat(path)
            if path == parent:
                return os.stat_result((info.st_mode, info.st_ino, info.st_dev, info.st_nlink,
                                       0, info.st_gid, info.st_size, info.st_atime,
                                       info.st_mtime, info.st_ctime))
            return info

        return lstat

    def test_prepare_install_root_creates_0755_parents_and_0700_root(self):
        with tempfile.TemporaryDirectory() as folder:
            parent = Path(folder).resolve()
            root = parent / "srv" / "pivot"
            previous_umask = os.umask(0o077)
            try:
                with patch.object(installer.os, "geteuid", return_value=0), \
                        patch.object(installer.os, "chown") as chown, \
                        patch.object(Path, "lstat", self.root_owned_lstat(parent)):
                    result = installer.prepare_install_root(SimpleNamespace(root=root), 1500, 1500)
            finally:
                os.umask(previous_umask)
            self.assertEqual(result, root)
            self.assertEqual(stat.S_IMODE((parent / "srv").stat().st_mode), 0o755)
            self.assertEqual(stat.S_IMODE(root.stat().st_mode), 0o700)
            chown.assert_any_call(parent / "srv", 0, 0)
            chown.assert_any_call(root, 1500, 1500)

    def test_prepare_install_root_rejects_group_or_other_writable_existing_parent(self):
        with tempfile.TemporaryDirectory() as folder:
            parent = Path(folder).resolve()
            for mode in (0o775, 0o757):
                with self.subTest(mode=mode):
                    parent.chmod(mode)
                    try:
                        with patch.object(installer.os, "geteuid", return_value=0), \
                                patch.object(Path, "lstat", self.root_owned_lstat(parent)), \
                                self.assertRaisesRegex(installer.Blocked, "可被其他账号写入"):
                            installer.prepare_install_root(
                                SimpleNamespace(root=parent / "srv" / "pivot"), 1500, 1500)
                        self.assertFalse((parent / "srv").exists())
                    finally:
                        parent.chmod(0o700)


class BootstrapDigestCaching(unittest.TestCase):
    @contextmanager
    def approved_runtime(self, *_args):
        yield 0

    def test_provision_uses_cached_bootstrap_digest_without_rereading_guard(self):
        cached = digest(b"cached bootstrap")
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder).resolve()
            runtime = base / "runtime"
            (runtime / "bin").mkdir(parents=True)
            (runtime / "bin/python").write_bytes(b"python")
            source_path = base / "base/bin/python3.12"
            (runtime / "pyvenv.cfg").write_text(
                f"home = {source_path.parent}\n"
                "include-system-site-packages = false\n"
                f"executable = {source_path}\n")
            source = {"source": str(source_path), "base_prefix": str(base / "base"),
                      "base": {"sha256": digest(b"python")}}
            with patch.object(Path, "read_bytes", side_effect=PermissionError("root-only bootstrap")):
                seal = installer.runtime_seal(base, source, bootstrap_sha256=cached)
            self.assertEqual(seal["bootstrap"], cached)
            encoded = json.dumps(seal, sort_keys=True, separators=(",", ":")).encode()
            (base / "runtime.seal").write_bytes(encoded)
            with patch.object(installer.os, "geteuid", return_value=501), \
                    patch.object(installer.os, "supports_fd", {installer.os.execve}), \
                    patch.object(installer, "approved_runtime", self.approved_runtime), \
                    patch.object(installer, "invoke", return_value=SimpleNamespace(returncode=0)) as invoke, \
                    patch.object(Path, "read_bytes", side_effect=PermissionError("root-only bootstrap")):
                installer.activate(base, digest(encoded), "provision", provisioning=True,
                                   bootstrap_sha256=cached)
            invoke.assert_called_once()

    def test_run_service_install_caches_bootstrap_before_fork(self):
        args = SimpleNamespace()
        expected = digest(BOOT.read_bytes())

        def before_fork():
            self.assertEqual(args._bootstrap_sha256, expected)
            raise RuntimeError("stop-before-fork")

        with patch.object(installer.os, "pipe", return_value=(0, 1)), \
                patch.object(installer.os, "fork", side_effect=before_fork), \
                self.assertRaisesRegex(RuntimeError, "stop-before-fork"):
            installer.run_service_install(args, None, None, None, None)

    def test_finish_service_install_forwards_cached_bootstrap_digest(self):
        cached = "a" * 64
        pin = "b" * 64
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder).resolve()
            install_root = base / "install"
            install_root.mkdir()
            work = base / "work"
            (work / "app").mkdir(parents=True)
            (work / "manifest.json").write_text("manifest")
            service = SimpleNamespace(pw_uid=1500, pw_gid=1500)
            python = {"source": "/usr/bin/python3.12", "base": {"sha256": "c" * 64}}
            metadata = {"magpie_size": installer.MAGPIE_SIZE, "build_id": "d" * 40,
                        "build_tree": "e" * 40, "sequence": 1, "archive_sha256": "f" * 64}
            for mode, native, repo in (("local", None, ""), ("cloud", None, "team/pivot"),
                                       ("intranet-http", None, "team/pivot"), ("intranet-http", "/magpie/", "")):
                with self.subTest(mode=mode, native=native, repo=repo):
                    args = SimpleNamespace(
                        mode=mode, origin="http://pivot.example.test" if mode == "intranet-http" else None,
                        version=VERSION, port=18771, pg_bin=base / "pg", root=install_root,
                        ingress_uid=1501, native_magpie_path=native, feedback_repository=repo,
                        _bootstrap_sha256=cached)
                    with patch.object(installer.os, "geteuid", return_value=1500), \
                            patch.object(installer.os, "getegid", return_value=1500), \
                            patch.object(installer, "check_systemd"), \
                            patch.object(installer, "check_unix_socket"), \
                            patch.object(installer, "check_ports"), \
                            patch.object(installer, "check_install_root"), \
                            patch.object(installer, "check_ingress_uid"), \
                            patch.object(installer, "check_postgres"), \
                            patch.object(installer, "validate_snapshot"), \
                            patch.object(installer, "verify_unpacked_tree"), \
                            patch.object(installer, "magpie"), \
                            patch.object(installer, "check_magpie_source"), \
                            patch.object(installer, "staged_move"), \
                            patch.object(installer.sys.stdin, "isatty", return_value=True), \
                            patch.object(installer, "prepare_runtime", return_value=pin) as prepare_runtime, \
                            patch.object(installer, "activate") as activate:
                        result = installer.finish_service_install(args, work, metadata, python, service)
                    self.assertEqual(result, pin)
                    self.assertEqual(prepare_runtime.call_args[1]["bootstrap_sha256"], cached)
                    self.assertEqual(activate.call_args[1]["bootstrap_sha256"], cached)
                    record = json.loads((install_root / "installation.json").read_bytes())
                    if repo:
                        self.assertEqual(record["feedback_repository"], repo)
                    else:
                        self.assertNotIn("feedback_repository", record)
                    if native is None:
                        self.assertNotIn("native_magpie_path", record)
                    else:
                        self.assertEqual(record["native_magpie_path"], native)
                    if mode == "intranet-http":
                        self.assertEqual(
                            prepare_runtime.call_args.kwargs["installation_sha256"],
                            digest((install_root / "installation.json").read_bytes()))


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
        argv = (offline_cli.command() if check else [sys.executable, "-I", "-B", BOOT])
        argv.extend(self.args if args is None else args)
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
        result = self.cli(args=args, check=not offline_cli.NATIVE)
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

    def test_staged_move_prefers_rename(self):
        source, target = self.tmp / "staged", self.tmp / "installed"
        source.write_text("payload")
        with patch.object(installer.os, "rename", wraps=installer.os.rename) as rename, \
                patch.object(installer.shutil, "move") as move:
            installer.staged_move(source, target)
        rename.assert_called_once_with(source, target)
        move.assert_not_called()
        self.assertEqual(target.read_text(), "payload")

    def test_staged_move_falls_back_only_for_cross_device(self):
        source, target = self.tmp / "staged", self.tmp / "installed"
        with patch.object(installer.os, "rename", side_effect=OSError(errno.EXDEV, "cross-device")), \
                patch.object(installer.shutil, "move") as move:
            installer.staged_move(source, target)
        move.assert_called_once_with(str(source), str(target))

        denied = PermissionError(errno.EACCES, "denied")
        with patch.object(installer.os, "rename", side_effect=denied), \
                patch.object(installer.shutil, "move") as move, \
                self.assertRaises(PermissionError) as raised:
            installer.staged_move(source, target)
        self.assertIs(raised.exception, denied)
        move.assert_not_called()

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
                patch.object(installer, "check_runtime_compatibility", return_value="glibc"), \
                patch.object(installer, "check_automatic_dependencies", return_value="ready"), \
                patch.object(installer, "check_service_registration", return_value="empty"), \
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
        if not offline_cli.NATIVE:
            self.assertIn("[BLOCKED] 平台", result.stdout)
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

    def test_fetch_locked_magpie_returns_context_manager(self):
        self.assertIsInstance(installer.fetch_locked_magpie(), AbstractContextManager)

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
        rule = installer.updater_polkit_rule()
        self.assertIn('subject.user === "pivot2-updater"', rule)
        self.assertNotIn("subject.uid", rule)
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


class StableDelivery(unittest.TestCase):
    def test_only_the_bun_download_cache_uses_a_private_filesystem(self):
        base = Path("/srv/pivot")
        args = (base, 994, 990, "f"*64)
        managed = (installer.UPDATE_PROFILE, "a"*64)
        draft = installer.service_unit(*args, managed=managed)
        unit = installer.service_unit(*args, managed=managed, isolate_cache=True)
        mount = ("TemporaryFileSystem=/srv/pivot/state/home/.config/magpie/runtimes/bun/install-cache"
                 ":rw,nosuid,nodev,mode=0700,uid=994,gid=990\n")
        self.assertIn(mount, unit.split("[Install]")[0])
        self.assertEqual(unit.replace(mount, ""), draft)
        self.assertNotIn("TemporaryFileSystem", installer.service_unit(*args))

    def test_cached_bytes_are_bound_to_exact_digest_and_checked_before_reuse(self):
        content = b"proof"
        installer._proof_bytes.cache_clear()
        self.addCleanup(installer._proof_bytes.cache_clear)

        @contextmanager
        def download(asset):
            yield io.BytesIO(content)

        with patch.object(installer, "_asset_stream", side_effect=download) as fetch:
            args = (installer.BUNDLE, "https://github.com/release", len(content))
            for _ in range(2):
                self.assertEqual(installer._proof_bytes(*args, digest(content)), content)
            self.assertEqual(fetch.call_count, 1)
            with self.assertRaises(installer.Blocked):
                installer._proof_bytes(*args, "0" * 64)
            self.assertEqual(fetch.call_count, 2)

    def test_auth_uses_only_explicit_host_secret_for_initializer(self):
        args = SimpleNamespace(_update_profile_sha256="a"*64)
        updater = SimpleNamespace(pw_uid=900, pw_gid=901)
        group = SimpleNamespace(gr_gid=902)
        with patch.dict(os.environ, {"GH_TOKEN": "publisher-not-for-service"}), \
                patch.object(installer, "_host_read_token", side_effect=[None, "host-read-only"]), \
                patch.object(installer, "run_as_user") as execute:
            installer._run_update_initializer(args, group, updater, "b"*64)
            self.assertNotIn("GH_TOKEN", execute.call_args.kwargs["env"])
            installer._run_update_initializer(args, group, updater, "b"*64)
            self.assertEqual(execute.call_args.kwargs["env"]["GH_TOKEN"], "host-read-only")
            self.assertNotIn("--check", execute.call_args.args[0])
            self.assertNotIn("host-read-only", str(execute.call_args.args))

    def test_systemd_read_credential_permissions_and_service_isolation(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {"CREDENTIALS_DIRECTORY": temp}):
            path = Path(temp).resolve() / "pivot-github"
            os.environ["CREDENTIALS_DIRECTORY"] = str(path.parent)
            path.write_bytes(b"r"*40 + b"\n")
            path.chmod(0o600)
            self.assertEqual(installer._host_read_token(), "r"*40)
            path.chmod(0o440)
            self.assertEqual(installer._host_read_token(), "r"*40)
            path.chmod(0o644)
            with self.assertRaises(installer.Blocked):
                installer._host_read_token()

    def test_credentials_go_only_to_api_and_access_denied_does_not_retry_anonymously(self):
        with patch.object(installer, "_host_read_token", return_value="h" * 32), \
                patch.object(installer.http.client, "HTTPSConnection") as connection:
            client = connection.return_value
            reply = client.getresponse.return_value.__enter__.return_value
            reply.headers.get_all.return_value = []
            reply.status = 401
            with self.assertRaisesRegex(installer.Blocked, "只读访问权限"):
                installer._metadata("/releases/latest")
            client.request.assert_called_once()
            self.assertEqual(client.request.call_args.kwargs["headers"]["Authorization"], "Bearer " + "h"*32)
            for host in ("github.com", installer.CDN):
                with installer._official(host, "/asset"):
                    self.assertNotIn("Authorization", client.request.call_args.kwargs["headers"])


if __name__ == "__main__":
    unittest.main()

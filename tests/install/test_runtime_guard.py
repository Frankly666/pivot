"""Exercise interpreter-object binding, including an actual Linux fexecve and a local pip import."""
from contextlib import contextmanager
from pathlib import Path
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

BOOT = Path(__file__).resolve().parents[2] / "install/pivot.py"
SPEC = importlib.util.spec_from_file_location("first_install", BOOT)
b = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(b)
SOURCE = os.environ.get("PIVOT_INSTALL_TEST_PYTHON")


class FirstInterpreter(unittest.TestCase):
    def test_no_path_fallback(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {"PATH": d}):
            fake = Path(d, "python3.12")
            fake.write_text("#!/bin/sh\necho fake > " + str(Path(d, "invoked")) + "\n")
            fake.chmod(0o700)
            with self.assertRaises(b.Blocked):
                b.approved_python(None, b.sha(fake.read_bytes()))
            with self.assertRaises(b.Blocked):
                b.approved_python(Path("python3.12"), b.sha(fake.read_bytes()))
            with self.assertRaises(b.Blocked):
                b.approved_python(fake, "0" * 64)
            self.assertFalse(Path(d, "invoked").exists())

    def test_service_refuses_mutable_guard_file_without_deserializing_seal(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "runtime.seal").write_text("deliberately invalid")
            with self.assertRaises(b.Blocked):
                b.activate(root, "0" * 64, "start")


@unittest.skipUnless(os.geteuid() == 0, "requires root to create root-owned fixture files")
class RootTreeSymlinkGuard(unittest.TestCase):
    def test_venv_style_symlink_inside_root_passes(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve() / "runtime"
            (root / "lib").mkdir(parents=True)
            root.chmod(0o755)
            (root / "lib").chmod(0o755)
            (root / "lib64").symlink_to("lib", target_is_directory=True)
            b.verify_root_tree(root)

    def test_out_of_bounds_or_writable_symlink_target_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder).resolve()
            root, allowed, outside = base / "runtime", base / "allowed", base / "outside"
            for path in (root, allowed, outside):
                path.mkdir(mode=0o755)
            (allowed / "target").write_text("allowed")
            (outside / "target").write_text("outside")
            (root / "escape").symlink_to(outside, target_is_directory=True)
            with self.assertRaises(b.Blocked):
                b.verify_root_tree(root, allowed_roots=(allowed,))
            (root / "escape").unlink()
            (root / "allowed-link").symlink_to(allowed / "target")
            b.verify_root_tree(root, allowed_roots=(allowed,))
            (allowed / "target").chmod(0o775)
            with self.assertRaises(b.Blocked):
                b.verify_root_tree(root, allowed_roots=(allowed,))


@unittest.skipUnless(SOURCE, "requires an explicitly approved Python 3.12 binary for an isolated venv")
class RuntimeIdentity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name).resolve()
        exe = Path(SOURCE)
        cls.source = b.approved_python(exe, b.sha(exe.read_bytes()))
        cls.template = cls.root / "template"
        with b.regular(exe) as (fd, _):
            result = b.invoke(fd, exe, ["-m", "venv", "--copies", cls.template],
                              env=b.ENV, capture_output=True, timeout=45)
        if result.returncode:
            raise AssertionError("test fixture failed to create --copies venv")

    @contextmanager
    def sample(self):
        with tempfile.TemporaryDirectory(dir=self.root) as tmp:
            base = Path(tmp)
            runtime = base / "runtime"
            shutil.copytree(self.template, runtime, symlinks=True)
            seal = b.runtime_seal(base, self.source)
            encoded = json.dumps(seal, sort_keys=True, separators=(",", ":")).encode()
            (base / "runtime.seal").write_bytes(encoded)
            yield base, seal, b.sha(encoded)

    def denied(self, base, seal):
        with self.assertRaises((OSError, b.Blocked)), b.approved_runtime(base, seal):
            self.fail("untrusted interpreter admitted")

    def test_verified_descriptor_real_venv_and_offline_package(self):
        with self.sample() as (base, seal, _):
            python = base / "runtime/bin/python"
            probe = b.PREFIX_CHECK + """
import pip, json
print(json.dumps([sys.executable,sys.prefix,sys.base_prefix,pip.__file__]))
"""
            # Same Linux fd execution as the service. No fallback to a script, python3 or PATH.
            child = """
import os, sys, json, importlib.util
from pathlib import Path
spec = importlib.util.spec_from_file_location('runtime', sys.argv[1])
b = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b)
base, seal, probe = Path(sys.argv[2]), json.loads(sys.argv[3]), sys.argv[4]
with b.approved_runtime(base, seal) as fd:
    os.execve(fd, [str(base/'runtime/bin/python'), '-I', '-B', '-c', probe,
                   str(base), seal['base_prefix']], b.ENV)
"""
            result = subprocess.run([sys.executable, "-I", "-B", "-c", child, BOOT, base, json.dumps(seal), probe],
                                    capture_output=True, timeout=10, check=True,
                                    env=dict(b.ENV, PYTHONHOME="/missing", PYTHONPATH="/unknown", PATH="/missing"))
            exe, prefix, original, package = json.loads(result.stdout)
            self.assertEqual((exe, prefix, original), (str(python), str(base / "runtime"), seal["base_prefix"]))
            self.assertTrue(Path(package).is_relative_to(base / "runtime/lib/python3.12/site-packages"))

    def test_provision_dispatch_exact_runtime_and_bad_seal_refused(self):
        with self.sample() as (base, _, pin):
            deploy = base / "app/deploy"
            deploy.mkdir(parents=True)
            (deploy / "cloud_service.py").write_text(
                "import sys,pathlib; pathlib.Path('started').write_text(sys.executable+' '+sys.argv[1])")
            with self.assertRaises(b.Blocked):
                b.activate(base, "0" * 64, "provision", provisioning=True)
            self.assertFalse((base / "started").exists())
            b.activate(base, pin, "provision", provisioning=True)
            self.assertEqual((base / "started").read_text(), str(base / "runtime/bin/python") + " provision")

    def test_config_digest_reaches_guarded_runtime_and_changed_ingress_never_executes(self):
        with self.sample() as (base, seal, _):
            signed_config = b'{"ingress_uid":50001,"mode":"intranet-http"}'
            installation = base / "installation.json"
            installation.write_bytes(signed_config)
            seal["installation_sha256"] = b.sha(signed_config)
            encoded = json.dumps(seal, sort_keys=True, separators=(",", ":")).encode()
            (base / "runtime.seal").write_bytes(encoded)
            pin = b.sha(encoded)
            deploy = base / "app/deploy"
            deploy.mkdir(parents=True)
            (deploy / "cloud_service.py").write_text(
                "import os,pathlib; pathlib.Path('guarded').write_text(os.environ['PIVOT_REVIEWED_INSTALLATION_SHA256'])")
            b.activate(base, pin, "provision", provisioning=True)
            marker = base / "guarded"
            self.assertEqual(marker.read_text(), seal["installation_sha256"])
            marker.unlink()
            installation.write_bytes(signed_config.replace(b"50001", b"50002"))
            with self.assertRaises(b.Blocked):
                b.activate(base, pin, "provision", provisioning=True)
            self.assertFalse(marker.exists())

    def test_missing_main_executable_never_uses_python3(self):
        with self.sample() as (base, seal, _):
            folder = base / "runtime/bin"
            (folder / "python").unlink()
            self.assertTrue((folder / "python3").exists())
            self.denied(base, seal)

    def test_same_bytes_replaced_inode_and_content_mutation(self):
        with self.sample() as (base, seal, _):
            exe = base / "runtime/bin/python"
            other = exe.with_name("copy")
            shutil.copy2(exe, other)
            other.replace(exe)
            self.denied(base, seal)
        with self.sample() as (base, seal, _):
            with (base / "runtime/bin/python").open("r+b") as stream:
                stream.write(b"\x00")
            self.denied(base, seal)

    def test_links_outside_root_rejected_for_file_and_parent(self):
        with self.sample() as (base, seal, _):
            exe = base / "runtime/bin/python"
            exe.unlink()
            exe.symlink_to(seal["source"])
            self.denied(base, seal)
        with self.sample() as (base, seal, _):
            bin_dir = base / "runtime/bin"
            other = base / "other"
            bin_dir.rename(other)
            bin_dir.symlink_to(other, target_is_directory=True)
            self.denied(base, seal)

    def test_pyvenv_cfg_changed_or_writable_directory(self):
        with self.sample() as (base, seal, _):
            cfg = base / "runtime/pyvenv.cfg"
            cfg.write_text(cfg.read_text().replace("false", "true"))
            self.denied(base, seal)
            with self.assertRaises(b.Blocked):
                b.runtime_seal(base, self.source)
        with self.sample() as (base, seal, _):
            (base / "runtime/bin").chmod(0o775)
            self.denied(base, seal)

    def test_explicit_non312_or_nested_python_refused(self):
        with self.sample() as (base, seal, _):
            with self.assertRaises(b.Blocked):
                b.approved_python(base / "runtime/bin/python", seal["binary"]["sha256"])
            wrong = base / "python3.13"
            shutil.copy2("/usr/bin/python3", wrong)
            with self.assertRaises(b.Blocked):
                b.approved_python(wrong, b.sha(wrong.read_bytes()))


if __name__ == "__main__":
    unittest.main()

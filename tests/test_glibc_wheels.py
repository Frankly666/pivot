"""Offline tests of the wheel filename glibc gate used by the release workflow."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
CHECK = ROOT / "packaging/release/check_glibc_wheels.py"
BASELINE = "base-1.0-py3-none-any.whl"


class GlibcWheelCheck(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.tmp = Path(holder.name)
        self.ci = self.tmp / "ci"
        self.runtime = self.tmp / "runtime"
        self.ci.mkdir()
        self.runtime.mkdir()
        (self.ci / BASELINE).write_bytes(b"")
        (self.runtime / BASELINE).write_bytes(b"")

    def add_wheel(self, directory, name):
        (directory / name).write_bytes(b"")

    def run_check(self, *directories):
        args = [sys.executable, "-I", "-B", "-S", str(CHECK)]
        args.extend(str(item) for item in (directories or (self.ci, self.runtime)))
        return subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True, timeout=30)

    def assert_passes(self):
        result = self.run_check()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")

    def assert_rejects(self, expected_name):
        result = self.run_check()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(expected_name, result.stderr)
        return result

    def test_accepts_glibc_228_x86_64_wheel(self):
        self.add_wheel(self.ci, "demo-1.0-cp312-cp312-manylinux_2_28_x86_64.whl")
        self.assert_passes()

    def test_accepts_mixed_newer_and_supported_platform_tags(self):
        name = "demo-1.0-cp312-cp312-manylinux_2_34_x86_64.manylinux_2_17_x86_64.whl"
        self.add_wheel(self.runtime, name)
        self.assert_passes()

    def test_accepts_pure_python_wheels(self):
        self.add_wheel(self.ci, "demo-1.0-py3-none-any.whl")
        self.add_wheel(self.runtime, "demo-1.0-py2.py3-none-any.whl")
        self.assert_passes()

    def test_accepts_abi3_wheels(self):
        self.add_wheel(self.ci, "demo-1.0-cp36-abi3-manylinux2014_x86_64.whl")
        self.add_wheel(self.runtime, "demo-1.0-cp312-abi3-manylinux_2_28_x86_64.whl")
        self.assert_passes()

    def test_accepts_platform_py3_none_wheel(self):
        self.add_wheel(
            self.ci,
            "ruff-0.17.7-py3-none-manylinux2014_x86_64.manylinux_2_17_x86_64.whl")
        self.assert_passes()

    def test_accepts_py312_none_glibc_228_wheel(self):
        self.add_wheel(self.runtime, "demo-1.0-py312-none-manylinux_2_28_x86_64.whl")
        self.assert_passes()

    def test_accepts_py2_py3_none_platform_wheel(self):
        self.add_wheel(self.runtime, "demo-1.0-py2.py3-none-manylinux_2_17_x86_64.whl")
        self.assert_passes()

    def test_target_platform_series(self):
        result = self.run_check("--platforms")
        self.assertEqual(result.returncode, 0, result.stderr)
        tags = result.stdout.splitlines()
        self.assertEqual([tag for tag in tags if tag.startswith("manylinux_2_")],
                         ["manylinux_2_{}_x86_64".format(n) for n in range(28, 4, -1)])
        self.assertEqual(len(set(tags)), 27)
        self.assertIn("manylinux1_x86_64", tags)
        self.assertIn("manylinux2010_x86_64", tags)
        self.assertIn("manylinux2014_x86_64", tags)

    def test_accepts_intersection_and_build_tags(self):
        for tags in ("py312-none-any", "cp312-none-any", "py310-none-manylinux_2_24_x86_64",
                     "2build.1-cp32-abi3-manylinux_2_5_x86_64",
                     "cp313.cp311-cp313.abi3-win_amd64.manylinux_2_24_x86_64"):
            self.add_wheel(self.runtime, "demo-1.0-{}.whl".format(tags))
        self.assert_passes()

    def test_rejects_invalid_or_incompatible_tag_sets(self):
        for tags in ("build-cp312-cp312-manylinux_2_28_x86_64",
                     "cp31-abi3-manylinux_2_28_x86_64", "cp32-abi3-any",
                     "py313-none-any", "cp312-cp312-any", "py3-abi3-any",
                     "cp312-cp312-manylinux_2_4_x86_64"):
            name = "demo-1.0-{}.whl".format(tags)
            with self.subTest(name=name):
                self.add_wheel(self.runtime, name)
                self.assert_rejects(name)
                (self.runtime / name).unlink()

    def test_rejects_py3_none_glibc_250_wheel(self):
        name = "demo-1.0-py3-none-manylinux_2_50_x86_64.whl"
        self.add_wheel(self.ci, name)
        self.assert_rejects(name)

    def test_rejects_py3_cp312_wheel(self):
        name = "demo-1.0-py3-cp312-manylinux_2_28_x86_64.whl"
        self.add_wheel(self.ci, name)
        self.assert_rejects(name)

    def test_rejects_cp313_none_wheel(self):
        name = "demo-1.0-cp313-none-manylinux_2_28_x86_64.whl"
        self.add_wheel(self.ci, name)
        self.assert_rejects(name)

    def test_rejects_only_glibc_234_wheel(self):
        name = "demo-1.0-cp312-cp312-manylinux_2_34_x86_64.whl"
        self.add_wheel(self.ci, name)
        self.assert_rejects(name)

    def test_rejects_only_glibc_250_wheel(self):
        name = "demo-1.0-cp312-cp312-manylinux_2_50_x86_64.whl"
        self.add_wheel(self.runtime, name)
        self.assert_rejects(name)

    def test_rejects_empty_directory(self):
        for entry in self.ci.iterdir():
            entry.unlink()
        result = self.run_check()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(str(self.ci), result.stderr)

    def test_rejects_bad_wheel_filename(self):
        name = "demo-1.0.whl"
        self.add_wheel(self.ci, name)
        self.assert_rejects(name)

    def test_rejects_macos_platform(self):
        name = "demo-1.0-cp312-cp312-macosx_11_0_x86_64.whl"
        self.add_wheel(self.runtime, name)
        self.assert_rejects(name)

    def test_rejects_other_unsupported_platform_labels(self):
        for name in (
            "demo-1.0-cp312-cp312-musllinux_1_2_x86_64.whl",
            "demo-1.0-cp312-cp312-linux_x86_64.whl",
            "demo-1.0-cp312-cp312-win_amd64.whl",
            "demo-1.0-cp312-cp312-unknown_2_28_x86_64.whl",
            "demo-1.0-cp313-abi3-manylinux_2_28_x86_64.whl",
        ):
            with self.subTest(name=name):
                holder = tempfile.TemporaryDirectory()
                self.addCleanup(holder.cleanup)
                base = Path(holder.name)
                ci, runtime = base / "ci", base / "runtime"
                ci.mkdir()
                runtime.mkdir()
                (ci / BASELINE).write_bytes(b"")
                (runtime / name).write_bytes(b"")
                result = self.run_check(ci, runtime)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(name, result.stderr)

    def test_rejects_missing_directory(self):
        result = self.run_check(self.tmp / "missing", self.runtime)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("missing", result.stderr)


if __name__ == "__main__":
    unittest.main()

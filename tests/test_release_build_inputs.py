"""Offline regression checks for the release CI gate; no GitHub or installation required."""
import hashlib
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("check_build_inputs", ROOT / "packaging/release/check_build_inputs.py")
checks = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checks)

BASE = b"demo-core==1.2.3 --hash=sha256:" + b"a" * 64 + b"\n"
TEST = b"verify==4.5 --hash=sha256:" + b"b" * 64 + b"\n"


class BuildInputs(unittest.TestCase):
    def test_runtime_must_match_a_subset_of_pinned_ci_wheels(self):
        pin = hashlib.sha256(BASE + TEST).hexdigest()
        checks.check_python(BASE + TEST, BASE, pin)
        for runtime, digest in ((BASE + TEST, pin), (BASE, None), (BASE, "0" * 64),
                                (BASE.replace(b"1.2.3", b"9.9.9"), pin)):
            with self.subTest(runtime=runtime, digest=digest), self.assertRaises(ValueError):
                checks.check_python(BASE + TEST, runtime, digest)

    def test_refuses_duplicate_names_hashes_and_unpinned_pip_options(self):
        for row in (b"", BASE.rstrip(), BASE.replace(b"\n", b"\r\n"), BASE.replace(b"-", b"_", 1),
                    BASE.replace(b"demo", b"Demo"), b"demo==1.0", b"--extra-index-url https://example.invalid",
                    BASE + TEST.replace(b"verify", b"demo.core"), BASE + TEST.replace(b"b" * 64, b"a" * 64)):
            with self.subTest(row=row), self.assertRaises(ValueError):
                checks.wheel_rows(row)

    def test_missing_native_optional_or_misdirected_tarball_is_not_a_pin(self):
        path = "node_modules/@demo/native"
        url = "https://registry.npmjs.org/@demo/native/-/native-1.2.3.tgz"
        record = {"optional": True, "resolved": url, "version": "1.2.3", "integrity": "sha512-" + "A" * 86 + "=="}
        lock = {"lockfileVersion": 3, "packages": {"": {}, path: record}}
        checks.check_web(lock)
        for bad in ({"resolved": None}, {"integrity": ""}, {"link": True},
                    {"resolved": url.replace("native-1", "other-1")},
                    {"resolved": url.replace("npmjs.org", "npmjs.org.example.invalid")}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                checks.check_web({**lock, "packages": {"": {}, path: record | bad}})


if __name__ == "__main__":
    unittest.main()

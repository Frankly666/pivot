"""Offline, no signers or real release files."""
import io
import json
import os
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

from tools import launch_managed_web as launch, prepare_unsigned_release as prep, stage_release as stage


class UnsignedRelease(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.git("init", "--quiet")
        self.ground = {}
        for name in launch.FOUNDATION_RESOURCES:
            self.write(self.repo / name, "fixture\n")
            self.ground[name] = prep.digest(b"fixture\n")
        self.source = {f"{package}/__init__.py": "__all__ = []\n" for package in launch.ROOT_PACKAGES}
        self.source["pivot_app/main.py"] = "fixture = 1\n"
        self.source["pivot_app/.env"] = "should not be packaged\n"
        self.source["pivot_app/deploy.json"] = "should not be packaged\n"
        self.source["pivot_app/deploy.log"] = "should not be packaged\n"
        for name, value in self.source.items():
            self.write(self.repo / name, value)
        self.git("add", ".")
        self.git("-c", "user.name=Pivot fixture", "-c", "user.email=pivot-fixture@example.invalid",
                 "commit", "--quiet", "-m", "Unsigned build fixture")
        self.commit = self.git("rev-parse", "HEAD").strip()
        self.tree = self.git("rev-parse", "HEAD^{tree}").strip()
        self.dist = self.root / "first"
        self.rebuilt = self.root / "second"
        self.html = '<script type="module" src="/pivot2/assets/z.js"></script>'
        self.html += '<link rel="modulepreload" href="/pivot2/assets/a.js">'
        self.html += '<link rel="stylesheet" href="/pivot2/assets/index.css">'
        for directory in (self.dist, self.rebuilt):
            directory.mkdir(mode=0o700)
            self.write(directory / "index.html", self.html)
            self.write(directory / "assets/z.js", "export const entry=1\n")
            self.write(directory / "assets/a.js", "export const preload=1\n")
            self.write(directory / "assets/index.css", "html { padding: 0; }\n")
        self.notices = self.root / "notices"
        self.notices.mkdir(mode=0o700)
        for name in prep.DISCLOSURES:
            self.write(self.notices / name, "Isolated synthetic notice, not a license.\n")
        self.basis = self.root / "foundation.json"
        self.basis.write_bytes(prep.canonical({"v": 1, "target": "linux-amd64-cp312", "files": self.ground,
                                              "wheels": {"fixture-1-py3-none-any.whl": "a" * 64},
                                              "requirements_sha256": "b" * 64}))
        self.out = self.root / "unsigned"

    def git(self, *args):
        return subprocess.check_output(["git", "-C", self.repo, *args], text=True)

    @staticmethod
    def write(path, text):
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.write_text(text)

    def prepare(self, **kwargs):
        return prep.build(**({
            "checkout": self.repo, "commit": self.commit, "tree": self.tree, "dist": self.dist,
            "rebuilt": self.rebuilt, "notices": self.notices, "basis": self.basis, "output": self.out,
        } | kwargs))

    def fail(self, expected, **kwargs):
        with self.assertRaisesRegex(stage.Mismatch, expected):
            self.prepare(**kwargs)
        self.assertFalse(self.out.exists(), "Failed preparation wrote a candidate")

    def test_deterministic_rebuild_and_original_reader(self):
        a = self.prepare()
        second = self.root / "repeat"
        b = self.prepare(output=second)
        self.assertEqual(a, b)
        self.assertEqual(a["entry"], "/pivot2/assets/z.js")
        self.assertEqual(a["state"], "unsigned_review_only")
        asset = a["archive_sha256"] + ".tar"
        self.assertEqual((self.out / asset).read_bytes(), (second / asset).read_bytes())
        draft = stage.canonical((self.out / "manifest.UNSIGNED.json").read_bytes())
        self.assertEqual(draft.keys(), stage.FIELDS)
        self.assertEqual([draft[k] for k in ("version", "sequence", "published_at", "expires_at")], [None] * 4)
        self.assertEqual(set(p.name for p in self.out.iterdir()), {asset, "manifest.UNSIGNED.json", "evidence.json"})
        with (self.out / asset).open("rb") as stream:
            stage.extract(stream, self.root / "extracted", draft["files"])
        launch.exactly_signed(self.root / "extracted", draft["files"], draft["archive_size"], stage)
        with tarfile.open(self.out / asset, "r:") as archive:
            self.assertTrue(all(member.isreg() and member.mode == 0o644 and member.mtime == 0 for member in archive))
        with self.assertRaises(stage.Mismatch):
            stage.version(draft["version"])

    def test_tampered_archive_rejected(self):
        proof = self.prepare()
        asset = bytearray((self.out / (proof["archive_sha256"] + ".tar")).read_bytes())
        asset[512] ^= 1
        draft = stage.canonical((self.out / "manifest.UNSIGNED.json").read_bytes())
        with self.assertRaisesRegex(stage.Mismatch, "Extracted file digest failed"):
            stage.extract(io.BytesIO(asset), self.root / "rejected", draft["files"])

    def test_source_is_git_not_worktree_and_only_py(self):
        self.write(self.repo / "pivot_app/main.py", "not approved")
        self.write(self.repo / "pivot_app/not_in_git.py", "not approved")
        proof = self.prepare()
        d = stage.canonical((self.out / "manifest.UNSIGNED.json").read_bytes())
        self.assertEqual(d["files"]["pivot_app/main.py"], prep.digest(b"fixture = 1\n"))
        self.assertFalse({"pivot_app/.env", "pivot_app/not_in_git.py", "pivot_app/deploy.json",
                          "pivot_app/deploy.log"}.intersection(d["files"]))
        self.assertEqual(proof["foundation_candidate_sha256"], prep.digest(self.basis.read_bytes()))

    def test_wrong_git_identity(self):
        self.fail("full commit and tree", commit=self.commit[:8])
        self.fail("Commit and tree do not match", tree="1" * 40)

    def test_single_byte_divergence(self):
        self.write(self.rebuilt / "assets/z.js", "export const entry=2\n")
        self.fail("Web build bytes differ")

    def test_links_special_files_and_oversized_files(self):
        asset = self.dist / "assets/z.js"
        asset.unlink()
        asset.symlink_to(self.rebuilt / "assets/z.js")
        self.fail("bounded regular file")
        asset.unlink()
        os.mkfifo(asset)
        self.fail("bounded regular file")
        asset.unlink()
        with asset.open("xb") as stream:
            stream.truncate(prep.MAX_FILE + 1)
        self.fail("bounded regular file")

    def test_external_inline_duplicate_and_missing_scripts_rejected(self):
        for html, message in [
            (self.html.replace("/pivot2/assets/z.js", "https://somewhere.invalid/script.js"), "Nonlocal"),
            (self.html.replace("</script>", "bad()</script>"), "Inline script"),
            (self.html.replace("</script>", "</script><script type='module' src='/pivot2/assets/a.js'></script>"),
             "one real module"),
            ("<base href='https://somewhere.invalid'>" + self.html, "active HTML"),
            ("<img src='https://somewhere.invalid/pixel'>" + self.html, "active HTML"),
            (self.html.replace("/pivot2/assets/a.js", "/pivot2/assets/absent.js"), "missing"),
            (self.html.replace("/pivot2/assets/a.js", "https://somewhere.invalid/preload.js"), "external HTML link"),
        ]:
            with self.subTest(message=message):
                for directory in (self.dist, self.rebuilt):
                    self.write(directory / "index.html", html)
                self.fail(message)

    def test_nested_input_directories_must_be_private(self):
        (self.dist / "assets").chmod(0o777)
        self.fail("Untrusted staging path")
        (self.dist / "assets").chmod(0o700)
        (self.notices / "Multica").chmod(0o755)
        self.fail("private, owner-only")

    def test_invalid_foundation_and_unknown_disclosure(self):
        basis = self.basis.read_bytes()
        doc = json.loads(basis)
        doc["files"]["agent/SYSTEM.md"] = "0" * 64
        self.basis.write_bytes(prep.canonical(doc))
        self.fail("Foundation source mismatch")
        self.basis.write_bytes(basis)
        self.write(self.notices / "unrelated.txt", "not for distribution")
        self.fail("Unexpected disclosure")

    def test_private_new_output_and_independent_build_directories(self):
        self.fail("two separate", rebuilt=self.dist)
        self.out.mkdir(mode=0o700)
        sentinel = self.out / "keep"
        sentinel.write_text("previous")
        with self.assertRaisesRegex(stage.Mismatch, "new output directory"):
            self.prepare()
        self.assertEqual(sentinel.read_text(), "previous")
        self.assertEqual(list(self.out.iterdir()), [sentinel])


if __name__ == "__main__":
    unittest.main()

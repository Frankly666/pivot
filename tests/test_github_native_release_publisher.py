"""Synthetic release bytes; never a real tag, build proof, or release."""
from datetime import datetime, timezone
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import tarfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from install import pivot as bootstrap
from scripts import pivot_github_native_release as native


class NativeReleaseTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.repo = self.root / "repo"
        self.repo.mkdir()
        lock = native.canonical_json({"assets": {"linux-x86_64": {
            "url": native.MAGPIE_URL, "sha256": native.MAGPIE_SHA}}})
        paths = (native.REQUIRED - {"frontend/dist/index.html"}) | native.BUILTINS | {
            root + "/__init__.py" for root in native.SLOT_ROOTS}
        for name in sorted(paths):
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(lock if name == "deploy/magpie-release.lock" else b"# synthetic fixture\n")
        wheel = b"wheel bytes only for synthetic proof shape"
        pin = f"test-wheel==1.0 --hash=sha256:{native.sha(wheel)}\n".encode()
        (self.repo / native.LOCK).parent.mkdir(parents=True, exist_ok=True)
        (self.repo / native.LOCK).write_bytes(pin)
        (self.repo / native.CI_LOCK).write_bytes(pin + b"synthetic-test-only-dependency\n")
        (self.repo / "install").mkdir()
        (self.repo / "install/pivot.py").write_bytes(Path(bootstrap.__file__).read_bytes())
        (self.repo / ".gitignore").write_bytes(b"frontend/dist/\n")
        self.wheels = self.root / "wheels"
        self.wheels.mkdir()
        (self.wheels / "test_wheel-1.0-py3-none-any.whl").write_bytes(wheel)
        self.git("init")
        self.git("add", ".")
        self.git("-c", "user.name=Isolated fixture", "-c", "user.email=fixture@example.invalid",
                 "commit", "-m", "synthetic tracked files")
        self.commit = self.git("rev-parse", "HEAD").strip()
        self.dist = self.repo / "frontend/dist"
        (self.dist / "assets").mkdir(parents=True)
        (self.dist / "index.html").write_bytes(b'<script type="module" src="/pivot2/assets/main.js"></script>')
        (self.dist / "assets/main.js").write_bytes(f'const pivotBuild="{self.commit}";'.encode())

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.repo), *args], stderr=subprocess.DEVNULL).decode()

    def build(self, name="candidate", sequence=1):
        where = self.root / name
        native.build(self.repo, self.commit, "0.1.0", self.dist, self.wheels, where, sequence, None)
        raw = (where / native.INDEX).read_bytes()
        doc, manifest = native.index(raw, "0.1.0", datetime.now(timezone.utc))
        return where, doc, manifest

    def test_reproducible_two_tarballs_same_web_identity(self):
        first, doc, manifest = self.build()
        second, _, _ = self.build("second")
        self.assertEqual((first / native.INDEX).read_bytes(), (second / native.INDEX).read_bytes())
        self.assertNotEqual(doc["source_sha256"], manifest.archive_sha256)
        with tarfile.open(first / doc["source_name"], "r:") as source:
            names = source.getnames()
            self.assertEqual(names, ["manifest.json", *sorted(names[1:])])
            self.assertNotIn("manifest.sig", names)
            cold = native.obj(source.extractfile("manifest.json").read())
            self.assertEqual(native.foundation(cold["files"]), doc["foundation"])
            web = "frontend/dist/assets/main.js"
            self.assertEqual(cold["files"][web], dict(manifest.files)[web])
        update = first / (manifest.archive_sha256 + ".tar")
        staged = self.root / "staged"
        with update.open("rb") as stream:
            native.stage_archive(stream, manifest, self.root / "stage.tar", staged)
        native.check_web_slot(staged, self.commit, dict(manifest.files))

    def test_refuse_incomplete_wheelhouse_without_partial_output(self):
        (self.wheels / "test_wheel-1.0-py3-none-any.whl").write_bytes(b"bad hash")
        with self.assertRaises(native.UpdateError):
            self.build()
        self.assertFalse((self.root / "candidate").exists())

    def test_receiver_reads_real_producer_tar_after_index_verification(self):
        if not hasattr(bootstrap, "unpack_stable"):
            self.skipTest("native installer not merged in this lane")
        first, doc, _ = self.build()
        args = SimpleNamespace(github_stable=True, version=doc["version"], build_commit=doc["commit"],
                               build_tree=doc["tree"], bootstrap_sha256=native.sha(Path(bootstrap.__file__).read_bytes()))
        dest = self.root / "cold"
        dest.mkdir()
        # Content cross-check only: the test has no real Actions or immutable release proof.
        result = bootstrap.unpack_stable(args, dest, doc, first / doc["source_name"])
        self.assertEqual(result["build_id"], self.commit)
        self.assertEqual((dest / "app/frontend/dist/assets/main.js").read_bytes(),
                         (self.dist / "assets/main.js").read_bytes())

    def test_future_version_requires_predecessor(self):
        with self.assertRaisesRegex(native.UpdateError, "previous index"):
            self.build(sequence=2)
        self.assertFalse((self.root / "candidate").exists())

    def test_actions_flags_and_exact_verified_native_identity(self):
        where, doc, _ = self.build()
        (where / native.BUNDLE).write_bytes(b'{"fixture_only":true}\n')
        ref = "refs/tags/" + doc["tag"]
        cert = {"sourceRepositoryIdentifier": str(native.REPOSITORY_ID),
                "sourceRepositoryURI": f"https://github.com/{native.REPOSITORY}",
                "sourceRepositoryDigest": self.commit, "sourceRepositoryRef": ref,
                "buildSignerURI": f"https://github.com/{native.REPOSITORY}/{native.WORKFLOW}@{ref}"}
        proof = {"verificationResult": {"signature": {"certificate": cert}, "verifiedTimestamps": [1],
                 "statement": {"predicateType": native.PREDICATE, "subject": [{"name": native.INDEX,
                 "digest": {"sha256": native.sha((where / native.INDEX).read_bytes())}}]}}}
        with patch.object(native, "run_gh", return_value=native.canonical_json([proof])) as cli:
            native.verify_actions(Path("/usr/bin/true"), where, doc)
            flags = cli.call_args.args
            self.assertIn("--signer-workflow", flags)
            self.assertIn("--signer-digest", flags)
            self.assertNotIn("--cert-identity", flags)
        cert["sourceRepositoryIdentifier"] = "1234"
        with patch.object(native, "run_gh", return_value=native.canonical_json([proof])):
            with self.assertRaisesRegex(native.UpdateError, "identity"):
                native.verify_actions(Path("/usr/bin/true"), where, doc)

    def test_reject_missing_proof_extra_asset_and_bad_payload(self):
        where, doc, _ = self.build()
        with self.assertRaises(native.UpdateError):
            native.local_assets(where, "0.1.0")
        (where / native.BUNDLE).write_bytes(b'{"fixture_only":true}\n')
        self.assertEqual(len(native.local_assets(where, "0.1.0")[2]), 4)
        with self.assertRaises(native.UpdateError):
            native.verify(where, "0.1.0", Path("/usr/bin/false"), released=False)
        (where / "unknown").touch()
        with self.assertRaises(native.UpdateError):
            native.local_assets(where, "0.1.0")
        (where / "unknown").unlink()
        with (where / doc["source_name"]).open("ab") as out:
            out.write(b"modified")
        with self.assertRaises(native.UpdateError):
            native.local_assets(where, "0.1.0")

    def test_published_identity_requires_exact_annotated_tag_and_all_four_assets(self):
        where, doc, _ = self.build()
        (where / native.BUNDLE).write_bytes(b'{"fixture_only":true}\n')
        tag, annotated = doc["tag"], "a" * 40
        _, _, measured = native.local_assets(where, "0.1.0")
        assets = [{"name": name, "state": "uploaded", "size": size, "digest": "sha256:" + checksum,
                   "browser_download_url": f"https://github.com/{native.REPOSITORY}/releases/download/{tag}/{name}"}
                  for name, (size, checksum) in measured.items()]
        release = {"id": 3, "tag_name": tag, "immutable": True, "draft": False, "prerelease": False,
                   "assets": assets, "html_url": f"https://github.com/{native.REPOSITORY}/releases/tag/{tag}",
                   "published_at": "2026-01-01T00:00:00Z"}
        replies = {"": {"id": native.REPOSITORY_ID, "full_name": native.REPOSITORY, "private": False,
                        "archived": False, "visibility": "public"},
                   f"/git/ref/tags/{tag}": {"ref": f"refs/tags/{tag}", "object": {"type": "tag", "sha": annotated}},
                   f"/git/tags/{annotated}": {"tag": tag, "object": {"type": "commit", "sha": self.commit}},
                   f"/git/commits/{self.commit}": {"sha": self.commit, "tree": {"sha": doc["tree"]}},
                   f"/releases/tags/{tag}": release, "/releases/latest": release}
        remote = SimpleNamespace(api=lambda path="": replies[path])
        native.verify_remote(remote, doc, measured, latest=True)
        release["immutable"] = False
        with self.assertRaisesRegex(native.UpdateError, "immutable"):
            native.verify_remote(remote, doc, measured)
        release["immutable"] = True
        assets[0]["digest"] = None
        with self.assertRaisesRegex(native.UpdateError, "metadata"):
            native.verify_remote(remote, doc, measured)

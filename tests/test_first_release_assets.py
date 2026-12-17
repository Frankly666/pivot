"""Isolated, synthetic dual-asset publisher/installer contracts; no external network or private material."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from email.message import Message
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from install import pivot as installer
from scripts import pivot_first_asset as first, pivot_release as publish
from tests.test_release_publisher import _git, FakeAssetSource, FakeGitHub, HEAD, SyntheticRelease


class TwoAssets(FakeAssetSource):
    def __init__(self, candidate, snapshot):
        super().__init__(candidate.archive.read_bytes())
        self.cold = snapshot.read_bytes()
        self.version = candidate.manifest.release.version

    @contextmanager
    def _open(self, url):
        assert url == f"https://github.com/{publish.REPOSITORY}/releases/download/v{self.version}/{first.filename(self.version)}"
        reply = BytesIO(self.cold)
        reply.status, reply.headers = 200, Message()
        yield reply


class FirstAssetTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.now = datetime.now(timezone.utc).replace(microsecond=0)
        p = self.p = SyntheticRelease(self.root / "synthetic", now=self.now)
        self.wheels = self.root / "wheelhouse"
        self.wheels.mkdir()
        self.wheel = self.wheels / "fixture-1-py3-none-any.whl"
        self.wheel.write_bytes(b"synthetic bytes: never install")
        lock = f"fixture==1 --hash=sha256:{publish.sha(self.wheel.read_bytes())}\n".encode()
        self.pin = publish.sha(lock)
        for name in (first.REQUIRED | first.BUILTINS) - {"frontend/dist/index.html"}:
            path = p.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"# synthetic\n")
        (p.repo / "deploy/magpie-release.lock").write_bytes(publish.canonical_json({
            "assets": {"linux-x86_64": {"sha256": first.MAGPIE_SHA, "url": first.MAGPIE_URL}}}))
        (p.repo / "deploy/ignored.local.conf").write_text("not release content")
        (p.repo / "install").mkdir()
        bootstrap = Path(installer.__file__).read_bytes()
        (p.repo / "install/pivot.py").write_bytes(bootstrap)
        (p.repo / first.LOCK).parent.mkdir(parents=True)
        (p.repo / first.LOCK).write_bytes(lock)
        (p.repo / first.CI_LOCK).write_bytes(lock + b"build-test==1 --hash=sha256:" + b"f" * 64 + b"\n")
        _git(p.repo, "add", ".")
        _git(p.repo, "commit", "--quiet", "-m", "Synthetic installation inputs")
        old = p.commit
        p.commit, p.tree = _git(p.repo, "rev-parse", "HEAD"), _git(p.repo, "rev-parse", "HEAD^{tree}")
        for path in (p.dist / "assets/entry.js", p.compat, p.notes):
            path.write_bytes(path.read_bytes().replace(old.encode(), p.commit.encode()))
        p.invocation["workflow_sha"] = p.commit
        p.set_spec("1.2.0", 2, self.now - timedelta(hours=1), self.now + timedelta(days=2))
        record, _ = publish.web_identity(p.repo, p.commit, "1.2.0", p.invocation, purpose=publish.TEST_BUILD_PURPOSE)
        p.evidence.write_bytes(publish.canonical_json(record))
        p.prepare()
        pem = p.keys.issuer.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo)
        key = self.root / "fixture-public.pem"
        key.write_bytes(pem)
        self.args = SimpleNamespace(github_stable=True, version="1.2.0", key=key, key_sha256=publish.sha(pem),
                                    build_commit=p.commit, build_tree=p.tree, bootstrap_sha256=publish.sha(bootstrap))

    def build(self, reuse=None):
        p = self.p
        publish.prepare_install(p.bundle, p.repo, self.wheels, self.pin, reuse=reuse, test_only=True)
        raw = (p.bundle / "installation-manifest.json").read_bytes()
        sig = p.keys.issuer.sign(raw)
        return publish.install_subject(p.bundle, p.repo, p.keys.trust, self.pin, self.now,
                                       signature=sig, test_only=True)

    def seal(self, subject, initial=True):
        p = self.p
        approval = publish.review_template(subject, "1" * 64, "2" * 64, p.evidence.read_bytes(),
                                           HEAD, initial, self.now, test_only=True)
        return publish.seal(p.bundle, approval, p.keys.approver.sign(approval),
                            p.keys.issuer.sign((p.bundle / "manifest.json").read_bytes()), p.keys.trust,
                            self.now, p.proofs, review_repo=p.repo, test_only=True)

    def remote(self, candidate):
        remote = FakeGitHub(candidate)
        tag = candidate.subject["tag"]
        remote.records["/git/ref/tags/" + tag]["object"] = {"type": "tag", "sha": "3" * 40}
        remote.records["/git/tags/" + "3" * 40] = {"sha": "3" * 40, "tag": tag,
                                                  "object": {"type": "commit", "sha": self.p.commit}}
        release = remote.records["/releases/tags/" + tag]
        cold = candidate.subject["installation"]
        release["assets"].append({"name": cold["name"], "state": "uploaded", "size": cold["size"],
                                  "digest": "sha256:" + cold["sha256"]})
        for asset in release["assets"]:
            asset["browser_download_url"] = f"https://github.com/{publish.REPOSITORY}/releases/download/{tag}/{asset['name']}"
        release["html_url"] = f"https://github.com/{publish.REPOSITORY}/releases/tag/{tag}"
        release["published_at"] = publish.instant(self.now)
        remote.records[""]["visibility"] = "public"
        return remote, release["assets"], TwoAssets(candidate, self.p.bundle / cold["name"])

    def test_publisher_to_real_bootstrap_verifies_canonical_signed_files(self):
        candidate = self.seal(self.build())
        p = self.p
        receipt = candidate.subject["installation"]
        archive = p.bundle / receipt["name"]
        with TemporaryDirectory(dir=self.root) as tmp:
            original = installer.acquire_stable(self.args, Path(tmp), archive=archive)
            self.assertEqual(original["channel"], "stable")
            self.assertTrue(first.BUILTINS <= original["files"].keys())
            self.assertNotIn("deploy/ignored.local.conf", original["files"])
            self.assertNotIn("install/pivot.py", original["files"])
            for path, value in candidate.manifest.files:
                if path not in {p[0] for p in publish.EXTRA.values()}:
                    self.assertEqual(original["files"][path], value)
            raw = (p.bundle / "installation-manifest.json").read_bytes()
            with self.assertRaises(installer.Blocked):
                installer.inspect(raw, self.args.version, self.now + timedelta(days=31), snapshot=self.args)
        remote, _, source = self.remote(candidate)
        request = publish.plan_promotion(p.bundle, p.proofs, p.keys.trust, self.now, review_repo=p.repo,
                                         remote=remote, source=source, test_only=True)
        self.assertEqual(json.loads(request)["variables"]["input"]["expectedHeadOid"], HEAD)
        self.assertEqual(source.calls, [candidate.manifest.archive_sha256])

    def test_archive_change_and_old_single_object_approval_are_blocked(self):
        p = self.p
        subject = self.build()
        with self.assertRaisesRegex(publish.UpdateError, "approval is for a different"):
            self.seal((p.bundle / "release-subject.json").read_bytes())
        path = p.bundle / json.loads(subject)["installation"]["name"]
        data = path.read_bytes()
        path.write_bytes(data[:-1] + b"X")
        with self.assertRaisesRegex(publish.UpdateError, "first-install archive"):
            self.seal(subject)
        self.assertFalse(p.proofs.exists())

    def test_authority_lock_and_subject_cannot_be_swapped(self):
        p = self.p
        with self.assertRaisesRegex(publish.UpdateError, "approved Linux lock"):
            publish.prepare_install(p.bundle, p.repo, self.wheels, "0" * 64, test_only=True)
        publish.prepare_install(p.bundle, p.repo, self.wheels, self.pin, test_only=True)
        raw = (p.bundle / "installation-manifest.json").read_bytes()
        with self.assertRaisesRegex(publish.UpdateError, "signature invalid"):
            publish.install_subject(p.bundle, p.repo, p.keys.trust, self.pin, self.now,
                                    signature=p.keys.approver.sign(raw), test_only=True)
        altered = publish.canonical_json({**json.loads(raw), "build_tree": "a" * 40})
        (p.bundle / "installation-manifest.json").write_bytes(altered)
        with self.assertRaisesRegex(publish.UpdateError, "does not reproduce"):
            publish.install_subject(p.bundle, p.repo, p.keys.trust, self.pin, self.now,
                                    signature=p.keys.issuer.sign(altered), test_only=True)
        self.assertFalse((p.bundle / "distribution-subject.json").exists())

    def test_unexpected_missing_or_modified_assets_and_lightweight_tag_fail(self):
        candidate = self.seal(self.build())
        for change in ("missing", "wrong", "third", "bytes", "tag", "url"):
            remote, assets, source = self.remote(candidate)
            if change == "missing":
                assets.pop()
            elif change == "wrong":
                assets[1]["digest"] = assets[0]["digest"]
            elif change == "third":
                assets.append({"name": "unsupported-asset"})
            elif change == "bytes":
                source.cold = b"!" + source.cold[1:]
            elif change == "url":
                assets[1]["browser_download_url"] = "https://example.invalid/non-official"
            else:
                remote.records["/git/ref/tags/v1.2.0"]["object"] = {"type": "commit", "sha": self.p.commit}
            with self.subTest(change=change), self.assertRaises(publish.UpdateError):
                publish.verify_release_remote(candidate, remote, source)
            self.assertFalse(source.calls)

    def test_renewal_reproduces_prior_immutable_installer_without_extending_it(self):
        p = self.p
        first_subject = self.build()
        self.seal(first_subject)
        original = p.bundle
        prior = (p.proofs / "feed.json").read_bytes()
        p.bundle, p.proofs = self.root / "renewed", self.root / "renewed-proofs"
        self.now += timedelta(days=3)
        p.set_spec("1.2.0", 2, self.now, self.now + timedelta(days=1))
        p.prepare()
        renewed = self.seal(self.build(reuse=original / "installation-manifest.json"), initial=False)
        self.assertEqual(renewed.subject["installation"]["sha256"], json.loads(first_subject)["installation"]["sha256"])
        publish.check_predecessor(prior, renewed, p.keys.trust, self.now)
        with self.assertRaisesRegex(publish.UpdateError, "first-publish"):
            publish.check_predecessor(None, renewed, p.keys.trust, self.now)

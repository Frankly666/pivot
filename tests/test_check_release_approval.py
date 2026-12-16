"""Synthetic keys and fixtures only; no GitHub, signing service or release publication."""
import base64
import json
import subprocess
import tempfile
import tarfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from tools import check_release_approval as gate, launch_managed_web as launch
from tools import prepare_unsigned_release as prep, stage_release as stage


def timestamp(delta):
    return (datetime.now(timezone.utc) + delta).strftime("%Y-%m-%dT%H:%M:%SZ")


def b64(raw):
    return base64.b64encode(raw).decode("ascii")


def public(key):
    return key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex()


class ReleaseApproval(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo, self.candidate, self.signed, self.pin_dir = (
            self.root / kind for kind in ("source", "candidate", "signed", "pins")
        )
        for path in (self.repo, self.candidate, self.signed, self.pin_dir):
            path.mkdir(mode=0o700)
        self.git("init", "--quiet")
        files = {f"{name}/__init__.py": b"" for name in launch.ROOT_PACKAGES}
        files["pivot_app/main.py"] = b"# synthetic app\n"
        for name in launch.FOUNDATION_RESOURCES:
            files[name] = b"# synthetic foundation\n"
        for name, value in files.items():
            target = self.repo / name
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            target.write_bytes(value)
        self.git("add", ".")
        self.git("-c", "user.name=Pivot test", "-c", "user.email=pivot-fixture@example.invalid",
                 "commit", "--quiet", "-m", "Test example")
        self.source_sha = self.git("rev-parse", "HEAD").strip()
        self.source_tree = self.git("rev-parse", "HEAD^{tree}").strip()
        self.release_key = Ed25519PrivateKey.generate()
        self.review_key = Ed25519PrivateKey.generate()
        self.trust = self.pin_dir / "trust.json"
        foundation = prep.canonical({
            "v": 1, "target": "linux-amd64-cp312",
            "files": {name: prep.digest(files[name]) for name in launch.FOUNDATION_RESOURCES},
            "wheels": {"test-1-py3-none-any.whl": "b" * 64}, "requirements_sha256": "b" * 64,
        })
        self.policy = {"v": 1, "kind": "pivot-stable-maintainer-trust-v1", "repository": stage.REPO,
                       "repository_id": stage.REPO_ID, "source_ref": "refs/heads/release/stable",
                       "foundation_sha256": prep.digest(foundation), "release_public_key_hex": public(self.release_key),
                       "review_public_key_hex": public(self.review_key), "prior": None}
        self.basis = self.root / "foundation.json"
        self.write(self.basis, foundation)

        html = b'<html><script type="module" src="/pivot2/assets/app.js"></script></html>'
        js = b"export const mock = true;\n"
        self.dist, self.rebuilt, self.disclosures = (self.root / n for n in ("dist-a", "dist-b", "notices"))
        for directory in (self.dist, self.rebuilt):
            (directory / "assets").mkdir(mode=0o700, parents=True)
            directory.chmod(0o700)
            self.write(directory / "index.html", html)
            self.write(directory / "assets/app.js", js)
        for name in prep.DISCLOSURES:
            path = self.disclosures / name
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            self.write(path, b"Synthetic notice only; not a distribution permission.\n")
        self.disclosures.chmod(0o700)

        self.release_metadata = self.root / "release-metadata.json"
        self.write(self.release_metadata, prep.canonical({"v": 1, "scope": "initial-install-only",
                    "title": "Synthetic first install", "summary": "Only a test of offline gates."}))
        self.candidate.rmdir()   # prepare requires a fresh output directory.
        self.build_candidate(self.candidate, self.release_metadata)
        self.metadata = {"version": "1.0.0", "sequence": 1, "published_at": timestamp(-timedelta(minutes=1)),
                         "expires_at": timestamp(timedelta(hours=5))}
        self.assessment = {"v": 1, "kind": "pivot-first-stable-acceptance-v1",
                           "assessment_sha256": prep.digest(b"Synthetic independent review fixture."),
                           "checks": {"rights": "approved", "rebuild": "verified", "foundation": "verified",
                                      "initial_install": "verified"}}
        self.acceptance = prep.canonical(self.assessment)
        self.arrange()

    def build_candidate(self, output, metadata=None):
        self.candidate = output
        prep.build(self.repo, self.source_sha, self.source_tree, self.dist, self.rebuilt,
                   self.disclosures, self.basis, output, metadata)
        self.draft = stage.canonical((output / "manifest.UNSIGNED.json").read_bytes())
        self.evidence = stage.canonical((output / "evidence.json").read_bytes())
        self.artifact = output / (self.draft["archive_sha256"] + ".tar")
        with tarfile.open(self.artifact, mode="r:") as archive:
            self.sidecars = {field: b64(archive.extractfile(name).read())
                             for field, (name, _) in stage.SIDECARS.items()}

    def git(self, *args):
        return subprocess.check_output(["git", "-C", self.repo, *args], text=True)

    @staticmethod
    def write(p, value):
        p.write_bytes(value)
        p.chmod(0o600)

    def arrange(self, *, final_override=None, approval_override=None, sign_as=None, domain=gate.DOMAIN):
        self.write(self.trust, prep.canonical(self.policy))
        draft, evidence = prep.canonical(self.draft), prep.canonical(self.evidence)
        self.write(self.candidate / "manifest.UNSIGNED.json", draft)
        self.write(self.candidate / "evidence.json", evidence)
        formal = prep.canonical(self.draft | self.metadata | (final_override or {}))
        blob = prep.canonical({"v": 1, "manifest_b64": b64(formal),
                               "signature_b64": b64(self.release_key.sign(formal)), **self.sidecars})
        self.write(self.signed / "feed.json", blob)
        prior = self.policy["prior"]
        self.approval = prep.canonical({
            "v": 1, "decision": "approved-for-public-stable", "repository": stage.REPO,
            "repository_id": stage.REPO_ID, "source_ref": self.policy["source_ref"],
            "source_commit": self.source_sha, "source_tree": self.evidence["tree"],
            "expected_channel_head": prior["channel_head"] if prior else None,
            "acceptance_sha256": prep.digest(self.acceptance), "draft_sha256": prep.digest(draft),
            "evidence_sha256": prep.digest(evidence), "feed_sha256": prep.digest(blob),
        } | (approval_override or {}))
        self.write(self.signed / "acceptance-record.json", self.acceptance)
        self.write(self.signed / "approval.json", self.approval)
        self.write(self.signed / "approval.sig", (sign_as or self.review_key).sign(domain + self.approval))

    def verify(self):
        return gate.check(self.repo, self.trust, self.candidate, self.signed)

    def fails(self, reason):
        with self.assertRaisesRegex(stage.Mismatch, reason):
            self.verify()

    def test_both_roles_and_genesis_pass_offline_only(self):
        self.assertEqual(self.verify(), self.verify())
        result = self.verify()
        self.assertEqual(result["state"], "offline_checks_passed")
        self.assertEqual(result["tag"], "v1.0.0")
        self.assertEqual(result["build_id"], self.source_sha)
        self.assertEqual(result["channel_path"], "stable/feed.json")
        self.assertIsNone(result["expected_previous_channel_head"])
        self.assertIs(result["published"], False)
        self.assertIs(result["remote_verified"], False)

    def test_missing_trust_or_review_signatures(self):
        self.trust.unlink()
        with self.assertRaises(FileNotFoundError):
            self.verify()
        self.arrange()
        (self.signed / "approval.sig").unlink()
        with self.assertRaises(FileNotFoundError):
            self.verify()
        self.assertRaises(SystemExit, gate.main, [
            "--checkout", str(self.repo), "--trust", str(self.trust), "--candidate", str(self.candidate),
            "--signed", str(self.signed),
        ])

    def test_merged_authorities_and_wrong_domain_rejected(self):
        self.policy["review_public_key_hex"] = public(self.release_key)
        self.arrange(sign_as=self.release_key)
        self.fails("distinct independently provisioned public keys")
        self.policy["review_public_key_hex"] = public(self.review_key)
        self.arrange(domain=b"foreign approval\0")
        self.fails("review signature failed")
        self.arrange(sign_as=self.release_key)
        self.fails("review signature failed")

    def test_review_cannot_approve_another_repository_tree_or_artifact(self):
        for key, value in [("repository_id", 1), ("source_commit", "a" * 40),
                           ("source_tree", "d" * 40), ("source_ref", "refs/heads/work/stable"),
                           ("draft_sha256", "a" * 64), ("feed_sha256", "0" * 64),
                           ("expected_channel_head", "a" * 40),
                           ("decision", "approved-for-isolated-testing-only")]:
            with self.subTest(field=key):
                self.arrange(approval_override={key: value})
                self.fails("different material")
        self.evidence["tree"] = "a" * 40
        self.arrange()
        self.fails("Commit and tree do not match")

    def test_live_file_changed_after_review(self):
        self.write(self.signed / "acceptance-record.json", prep.canonical(self.assessment | {"assessment_sha256": "a" * 64}))
        self.fails("different material")
        self.arrange()
        hostile = bytearray(self.artifact.read_bytes())
        hostile[512] ^= 1
        self.write(self.artifact, hostile)
        self.fails("Archive digest")
        self.write(self.artifact, hostile[:-1])
        self.fails("exact size")

    def test_feed_signature_expiry_draft_and_foundation(self):
        self.arrange(final_override={"archive_size": self.draft["archive_size"] + 512})
        self.fails("four formal fields")
        self.arrange(final_override={
            "published_at": timestamp(-timedelta(days=2)),
            "expires_at": timestamp(-timedelta(days=1)),
        })
        self.fails("Release is not current")
        self.policy["release_public_key_hex"] = public(Ed25519PrivateKey.generate())
        self.arrange()
        self.fails("Release signature failed")
        self.policy["release_public_key_hex"] = public(self.release_key)
        self.policy["foundation_sha256"] = "a" * 64
        self.arrange()
        self.fails("different foundation")

    def test_non_genesis_requires_exact_next_sequence_and_new_version(self):
        self.metadata["sequence"] = 2
        self.arrange()
        self.fails("sequence 1")
        self.policy["prior"] = {"channel_head": "a" * 40, "version": "0.9.0", "sequence": 1, "build_id": "b" * 40}
        self.arrange()
        self.fails("separate update acceptance gate")
        self.metadata["sequence"] = 3
        self.arrange()
        self.fails("not a new successor")
        self.metadata["sequence"] = 2
        self.metadata["version"] = "0.9.0"
        self.arrange()
        self.fails("not a new successor")
        self.metadata["version"] = "1.0.0"
        self.policy["prior"]["build_id"] = self.source_sha
        self.arrange()
        self.fails("not a new successor")

    def test_default_prepared_draft_remains_unsignable(self):
        self.build_candidate(self.root / "default-candidate")
        self.arrange()
        self.fails("Default review placeholders")

    def test_release_metadata_cannot_repeat_review_placeholders(self):
        self.write(self.release_metadata, prep.canonical({"v": 1, "scope": "initial-install-only",
                    "title": "Proposed first install", "summary": prep.REVIEW_ONLY_SUMMARY}))
        with self.assertRaisesRegex(stage.Mismatch, "cannot reuse review placeholders"):
            self.build_candidate(self.root / "disguised-candidate", self.release_metadata)
        self.assertFalse(self.candidate.exists())

    def test_empty_signed_report_is_not_an_independent_acceptance_record(self):
        self.acceptance = prep.canonical({})
        self.arrange()
        self.fails("Incomplete independent acceptance")

    def test_extra_payload_and_changed_source_rejected_even_if_both_roles_signed(self):
        self.draft["files"]["pivot_app/settings.toml"] = "a" * 64
        self.evidence["file_count"] += 1
        self.evidence["draft_sha256"] = prep.digest(prep.canonical(self.draft))
        self.arrange()
        self.fails("source package files differ")
        del self.draft["files"]["pivot_app/settings.toml"]
        self.draft["files"]["pivot_app/main.py"] = "a" * 64
        self.evidence["file_count"] -= 1
        self.evidence["draft_sha256"] = prep.digest(prep.canonical(self.draft))
        self.arrange()
        self.fails("Source blob digest")

    def test_both_roles_cannot_bypass_web_structure(self):
        with tarfile.open(self.artifact, mode="r:") as archive:
            files = {item.name: archive.extractfile(item).read() for item in archive}
        html = files["frontend/dist/index.html"] + b'<img src="https://other-origin.example.invalid">'
        files["frontend/dist/index.html"] = html
        compatible = stage.canonical(files["pivot_app/release_compat.json"]) | {"index_sha256": prep.digest(html)}
        files["pivot_app/release_compat.json"] = prep.canonical(compatible)
        artifact = prep.archive(files)
        sha = prep.digest(artifact)
        self.draft.update(archive_sha256=sha, archive_size=len(artifact),
                          files={name: prep.digest(value) for name, value in files.items()})
        self.evidence.update(archive_sha256=sha, draft_sha256=prep.digest(prep.canonical(self.draft)),
                             index_sha256=prep.digest(html))
        self.sidecars["compatibility_b64"] = b64(files["pivot_app/release_compat.json"])
        self.write(self.candidate / (sha + ".tar"), artifact)
        self.arrange()
        self.fails("Unexpected active HTML")

    def test_trust_material_cannot_be_from_the_candidate(self):
        unsafe = self.candidate / "trust.json"
        self.write(unsafe, self.trust.read_bytes())
        self.trust = unsafe
        self.fails("separate directories")


if __name__ == "__main__":
    unittest.main()

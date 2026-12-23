"""Synthetic release engineering fixtures only: no Pivot build, GitHub or production keys."""
from base64 import b64decode, b64encode
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from importlib.util import find_spec
from io import BytesIO
from http.client import IncompleteRead
import json
import os
from pathlib import Path
import re
import subprocess
import tarfile
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from scripts import pivot_release as publisher

NOW = datetime(2026, 12, 15, 16, 0, 0, tzinfo=timezone.utc)
HEAD = "a" * 40
PROMOTED = "b" * 40


@dataclass
class FixtureKeys:
    # Never persisted; these keys are not the release or approval trust roots.
    issuer: Ed25519PrivateKey
    approver: Ed25519PrivateKey

    @property
    def trust(self):
        return publisher.Trust(self.issuer.public_key().public_bytes_raw(), self.approver.public_key().public_bytes_raw())


def ephemeral_keys():
    return FixtureKeys(Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate())


def _git(repo, *args):
    return subprocess.check_output(
        ["git", "-c", "user.name=Fixture publisher", "-c", "user.email=fixture@localhost",
         "-c", "commit.gpgSign=false", "-C", str(repo), *args], stderr=subprocess.PIPE,
    ).decode().strip()


class SyntheticRelease:
    """Creates a tiny, standalone Git and compiled-entry fixture, not a product checkout."""

    def __init__(self, root, *, version="1.2.0", sequence=2, now=NOW, keys=None, label="candidate"):
        self.root, self.now, self.keys = root, now, keys or ephemeral_keys()
        self.repo, self.bundle, self.proofs = root / "repo", root / "bundle", root / "proofs"
        self.repo.mkdir(parents=True)
        _git(self.repo, "init", "--quiet")
        for name in sorted(publisher.SLOT_ROOTS):
            path = self.repo / name
            path.mkdir()
            (path / "__init__.py").write_text(f"# synthetic {name}\n", encoding="ascii")
        (self.repo / "pivot_app/main.py").write_text(f"# synthetic {label}\n", encoding="ascii")
        (self.repo / "not-public-fixture.txt").write_text("# excluded tracked fixture\n", encoding="ascii")
        (self.repo / ".gitignore").write_text("frontend/dist/\n", encoding="ascii")
        (self.repo / "frontend").mkdir()
        (self.repo / "frontend/package-lock.json").write_bytes(b'{"fixture":true}\n')
        _git(self.repo, "add", ".")
        _git(self.repo, "commit", "--quiet", "-m", label)
        self.commit = _git(self.repo, "rev-parse", "HEAD")
        self.tree = _git(self.repo, "rev-parse", "HEAD^{tree}")
        self.dist = self.repo / "frontend/dist"
        (self.dist / "assets").mkdir(parents=True)
        (self.dist / "images").mkdir()
        (self.dist / "index.html").write_text(
            '<head><script type="module" src="/pivot2/assets/entry.js"></script></head>', encoding="ascii"
        )
        (self.dist / "assets/entry.js").write_text(
            f"document.documentElement.dataset.pivotBuild='{self.commit}';", encoding="ascii"
        )
        (self.dist / "images/fixture.svg").write_bytes(b"<svg/>")
        self.spec = root / "spec.json"
        self.compat = root / "compatibility.json"
        self.notes = root / "notes.json"
        self.evidence = root / "build-evidence.json"
        self.set_spec(version, sequence, now - timedelta(hours=1), now + timedelta(days=2))
        self.compat.write_bytes(publisher.canonical_json({
            "v": 1, "build_id": self.commit, "apis": ["pivot.plugin/v1"], "runners": ["claude-code"],
            "renderers": ["generic"], "builtins": ["research"],
        }))
        self.notes.write_bytes(publisher.canonical_json({
            "v": 1, "build_id": self.commit, "version": version, "locale": "zh-CN",
            "features": ["合成发布，不可公开"], "improvements": [], "fixes": [],
        }))
        tag_ref = f"refs/tags/v{version}"
        self.invocation = {"build_run": 1, "run_attempt": 1, "git_ref": tag_ref,
                           "ref_type": "tag", "event": "push", "workflow_sha": self.commit,
                           "workflow_ref": f"{publisher.REPOSITORY}/{publisher.WORKFLOW}@{tag_ref}"}
        evidence, _ = publisher.web_identity(self.repo, self.commit, version, self.invocation,
                                             purpose=publisher.TEST_BUILD_PURPOSE)
        self.evidence.write_bytes(publisher.canonical_json(evidence))
        (self.repo / "not-tracked-fixture.env").write_bytes(b"# excluded untracked fixture\n")

    def set_spec(self, version, sequence, published, expires):
        self.spec.write_bytes(publisher.canonical_json({
            "v": 1, "commit": self.commit, "tree": self.tree, "version": version, "sequence": sequence,
            "schema": "0005", "worker_protocol": 2, "base_sha256": "c" * 64,
            "published_at": publisher.instant(published), "expires_at": publisher.instant(expires),
        }))

    def prepare(self, out=None, *, test_only=True):
        return publisher.prepare(self.repo, self.spec, self.evidence, self.compat, self.notes,
                                 self.bundle if out is None else out, test_only=test_only)

    def approve(self, *, first=True, parent=HEAD, now=None, bundle=None, purpose=True):
        bundle = self.bundle if bundle is None else bundle
        subject = (bundle / "release-subject.json").read_bytes()
        return publisher.review_template(
            subject, "d" * 64, "e" * 64, (bundle / "build-evidence.json").read_bytes(),
            parent, first, self.now if now is None else now, test_only=purpose,
        )

    def seal(self, *, first=True, parent=HEAD, now=None, bundle=None, out=None):
        bundle = self.bundle if bundle is None else bundle
        raw = self.approve(first=first, parent=parent, now=now, bundle=bundle)
        return publisher.seal(
            bundle, raw, self.keys.approver.sign(raw),
            self.keys.issuer.sign((bundle / "manifest.json").read_bytes()), self.keys.trust,
            self.now if now is None else now, self.proofs if out is None else out,
            review_repo=self.repo, test_only=True,
        )


def unit_test_codec():
    # A separate worktree owns the actual codec. Use the real version whenever
    # integrated; only the B-only unit run uses this clearly synthetic pair.
    if find_spec("pivot_release_update.github_source") is not None:
        return publisher._codec()
    names = ("raw_manifest", "raw_signature", "raw_compat", "raw_foundation", "raw_notes")

    def fake_encode(*members):
        return publisher.canonical_json(dict(zip(names, [b64encode(m).decode() for m in members], strict=True)))

    def fake_decode(raw):
        record = json.loads(raw)
        return SimpleNamespace(**{name: b64decode(record[name]) for name in names})

    return None, fake_decode, fake_encode


class FakeAssetSource:
    def __init__(self, data):
        self.data, self.calls = data, []

    @contextmanager
    def open_archive(self, manifest):
        self.calls.append(manifest.archive_sha256)
        yield BytesIO(self.data)


class FakeGitHub:
    def __init__(self, candidate, prior=None):
        self.candidate, self.prior = candidate, prior
        self.heads, self.live, self.immutable_at_head = [HEAD], None, None
        self.calls = []
        subject, manifest = candidate.subject, candidate.manifest
        name = manifest.archive_sha256 + ".tar"
        self.records = {
            "": {"full_name": publisher.REPOSITORY, "id": publisher.REPOSITORY_ID, "private": False, "archived": False},
            f"/actions/runs/{subject['build_run']}": {
                "id": subject["build_run"], "event": "push", "status": "completed", "conclusion": "success",
                "head_sha": subject["commit"], "path": publisher.WORKFLOW, "head_branch": subject["tag"],
                "run_attempt": subject["run_attempt"], "repository": {"id": publisher.REPOSITORY_ID},
                "head_repository": {"id": publisher.REPOSITORY_ID},
            },
            "/git/ref/tags/" + subject["tag"]: {
                "ref": "refs/tags/" + subject["tag"], "object": {"type": "commit", "sha": subject["commit"]},
            },
            "/git/commits/" + subject["commit"]: {"sha": subject["commit"], "tree": {"sha": subject["tree"]}},
            "/releases/tags/" + subject["tag"]: {
                "tag_name": subject["tag"], "draft": False, "prerelease": False, "immutable": True,
                "assets": [{"name": name, "state": "uploaded", "size": manifest.archive_size,
                            "digest": "sha256:" + manifest.archive_sha256}],
            },
            "/git/commits/" + PROMOTED: {"sha": PROMOTED, "parents": [{"sha": HEAD}]},
        }
        route = f"/actions/runs/{subject['build_run']}"
        self.records[f"{route}/attempts/{subject['run_attempt']}"] = self.records[route].copy()

    def api(self, path=""):
        self.calls.append(("api", path))
        return self.records[path]

    def channel_head(self):
        self.calls.append(("head", None))
        return self.heads.pop(0) if len(self.heads) > 1 else self.heads[0]

    def prior_at(self, ref):
        self.calls.append(("prior", ref))
        assert ref == HEAD
        return self.prior

    def feed_at(self, ref):
        self.calls.append(("feed", ref))
        return self.immutable_at_head if ref == PROMOTED else self.live


class PublisherTest(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory(prefix="pivot-publisher-fixture-")
        self.addCleanup(work.cleanup)
        self.path = Path(work.name).resolve()
        self.fixture = SyntheticRelease(self.path / "new")
        codec = unit_test_codec()
        switch = patch.object(publisher, "_codec", return_value=codec)
        switch.start()
        self.addCleanup(switch.stop)

    def ready(self, *, first=True):
        self.fixture.prepare()
        candidate = self.fixture.seal(first=first)
        return candidate, FakeAssetSource(candidate.archive.read_bytes())

    def plan(self, remote, source):
        pivot = self.fixture
        return publisher.plan_promotion(pivot.bundle, pivot.proofs, pivot.keys.trust, pivot.now,
                                        review_repo=pivot.repo, remote=remote, source=source, test_only=True)

    def test_deterministic_tar_uses_exact_product_roots_and_compiled_entry(self):
        pivot = self.fixture
        first = pivot.prepare()
        second = pivot.prepare(self.path / "repeat")
        self.assertEqual(first, second)
        subject = json.loads(first)
        manifest = json.loads((pivot.bundle / "manifest.json").read_bytes())
        package = subject["archive_sha256"] + ".tar"
        self.assertEqual((pivot.bundle / package).read_bytes(), (self.path / "repeat" / package).read_bytes())
        with tarfile.open(pivot.bundle / package, "r:") as archive:
            self.assertEqual(sorted(manifest["files"]), archive.getnames())
            self.assertTrue(all(m.isfile() and m.mtime == m.uid == m.gid == 0 for m in archive.getmembers()))
        self.assertNotIn("not-public-fixture.txt", manifest["files"])
        self.assertNotIn("not-tracked-fixture.env", manifest["files"])
        self.assertEqual(subject["commit"], pivot.commit)
        self.assertEqual(subject["tree"], pivot.tree)

    def test_wrong_tree_dirty_track_and_wrong_compiled_entry_fail_without_output(self):
        pivot = self.fixture
        original = pivot.spec.read_bytes()
        pivot.spec.write_bytes(publisher.canonical_json({**json.loads(original), "tree": "0" * 40}))
        with self.assertRaisesRegex(publisher.UpdateError, "receipt mismatch"):
            pivot.prepare()
        self.assertFalse(pivot.bundle.exists())
        pivot.spec.write_bytes(original)
        source = pivot.repo / "pivot_app/main.py"
        tracked = source.read_bytes()
        source.write_bytes(b"changed")
        with self.assertRaisesRegex(publisher.UpdateError, "dirty"):
            pivot.prepare()
        source.write_bytes(tracked)
        (pivot.dist / "assets/entry.js").write_bytes(b"/* no build id */")
        with self.assertRaisesRegex(publisher.UpdateError, "actual startup script"):
            pivot.prepare()
        self.assertFalse(pivot.bundle.exists())

    def test_dist_symlink_and_private_source_maps_are_rejected(self):
        link = self.fixture.dist / "assets/link.js"
        link.symlink_to(self.fixture.dist / "assets/entry.js")
        with self.assertRaisesRegex(publisher.UpdateError, "link"):
            self.fixture.prepare()
        link.unlink()
        (self.fixture.dist / "assets/entry.js.map").write_bytes(b"{}")
        with self.assertRaisesRegex(publisher.UpdateError, "source map"):
            self.fixture.prepare()

    def test_dist_change_after_measurement_fails_and_fake_build_cannot_be_public(self):
        pivot = self.fixture
        with self.assertRaisesRegex(publisher.UpdateError, "receipt mismatch"):
            pivot.prepare(test_only=False)
        (pivot.dist / "images/fixture.svg").write_bytes(b"<svg>changed since receipt</svg>")
        with self.assertRaisesRegex(publisher.UpdateError, "receipt mismatch"):
            pivot.prepare()

    def test_approval_anchor_subject_expiry_and_public_vs_synthetic_are_enforced(self):
        pivot = self.fixture
        pivot.prepare()
        manifest = (pivot.bundle / "manifest.json").read_bytes()
        sig = pivot.keys.issuer.sign(manifest)
        review = pivot.approve()
        with self.assertRaisesRegex(publisher.UpdateError, "approval signature invalid"):
            publisher.seal(pivot.bundle, review, pivot.keys.issuer.sign(review), sig, pivot.keys.trust,
                           NOW, pivot.proofs, review_repo=pivot.repo, test_only=True)
        with self.assertRaisesRegex(publisher.UpdateError, "different release or environment"):
            publisher.seal(pivot.bundle, review, pivot.keys.approver.sign(review), sig, pivot.keys.trust,
                           NOW, pivot.proofs, review_repo=pivot.repo)
        with self.assertRaisesRegex(publisher.UpdateError, "not current"):
            publisher.seal(pivot.bundle, review, pivot.keys.approver.sign(review), sig, pivot.keys.trust,
                           NOW + timedelta(hours=24), pivot.proofs, review_repo=pivot.repo, test_only=True)
        tampered = publisher.canonical_json({**json.loads(review), "subject_sha256": "f" * 64})
        with self.assertRaisesRegex(publisher.UpdateError, "different release"):
            publisher.seal(pivot.bundle, tampered, pivot.keys.approver.sign(tampered), sig, pivot.keys.trust,
                           NOW, pivot.proofs, review_repo=pivot.repo, test_only=True)
        wrong_observed = publisher.canonical_json({**json.loads(review), "verified_build_evidence_sha256": "0" * 64})
        with self.assertRaisesRegex(publisher.UpdateError, "exact build evidence"):
            publisher.seal(pivot.bundle, wrong_observed, pivot.keys.approver.sign(wrong_observed),
                           sig, pivot.keys.trust, NOW, pivot.proofs, review_repo=pivot.repo, test_only=True)
        self.assertFalse(pivot.proofs.exists())

    def test_trust_pin_and_distinct_two_anchors(self):
        pivot = self.fixture
        trust = {
            "v": 1, "repository": publisher.REPOSITORY, "repository_id": publisher.REPOSITORY_ID,
            "release_public_key": pivot.keys.trust.release.hex(), "approval_public_key": pivot.keys.trust.approval.hex(),
        }
        path = self.path / "trust.json"
        payload = publisher.canonical_json(trust)
        path.write_bytes(payload)
        self.assertEqual(publisher.trusted_keys(path, publisher.sha(payload)), pivot.keys.trust)
        with self.assertRaisesRegex(publisher.UpdateError, "independently pinned"):
            publisher.trusted_keys(path, "f" * 64)
        payload = publisher.canonical_json({**trust, "approval_public_key": trust["release_public_key"]})
        path.write_bytes(payload)
        with self.assertRaisesRegex(publisher.UpdateError, "separate trust anchors"):
            publisher.trusted_keys(path, publisher.sha(payload))

    def test_tampered_local_archive_and_notes_fail_even_with_two_genuine_fixture_signatures(self):
        pivot = self.fixture
        subject = json.loads(pivot.prepare())
        notes = pivot.bundle / "notes.json"
        raw_notes = notes.read_bytes()
        notes.write_bytes(b"{}")
        with self.assertRaisesRegex(publisher.UpdateError, "metadata digest"):
            pivot.seal()
        notes.write_bytes(raw_notes)
        asset = pivot.bundle / (subject["archive_sha256"] + ".tar")
        asset.write_bytes(asset.read_bytes()[:-1])
        with self.assertRaisesRegex(publisher.UpdateError, "truncated"):
            pivot.seal()
        self.assertFalse(pivot.proofs.exists())

    def test_signed_archive_still_requires_exact_reproduced_git_paths_and_bytes(self):
        pivot = self.fixture
        subject = json.loads(pivot.prepare())
        manifest_path = pivot.bundle / "manifest.json"
        manifest = json.loads(manifest_path.read_bytes())
        original_files = manifest["files"].copy()
        original = pivot.bundle / (subject["archive_sha256"] + ".tar")
        replacement = self.path / "different-archive.tar"
        with tarfile.open(original, "r:") as existing, tarfile.open(replacement, "x", format=tarfile.USTAR_FORMAT) as out:
            for member in existing.getmembers():
                body = existing.extractfile(member).read()
                if member.name == "pivot_app/main.py":
                    body = b"# signed differently from exact Git commit"
                    manifest["files"][member.name] = publisher.sha(body)
                    member.size = len(body)
                out.addfile(member, BytesIO(body))
        raw_asset = replacement.read_bytes()
        arch_sha = publisher.sha(raw_asset)
        (pivot.bundle / (arch_sha + ".tar")).write_bytes(raw_asset)
        manifest.update(archive_sha256=arch_sha, archive_size=len(raw_asset))
        raw_manifest = publisher.canonical_json(manifest)
        manifest_path.write_bytes(raw_manifest)
        subject.update(archive_sha256=arch_sha, archive_size=len(raw_asset), manifest_sha256=publisher.sha(raw_manifest))
        (pivot.bundle / "release-subject.json").write_bytes(publisher.canonical_json(subject))
        with self.assertRaisesRegex(publisher.UpdateError, "source differs from the approved Git tree"):
            pivot.seal()
        self.assertFalse(pivot.proofs.exists())
        record = json.loads(pivot.evidence.read_bytes())
        # Compare file sets as well as digests, even when the keys look like Python.
        for files in ({**original_files, "pivot_app/extra.py": "0" * 64},
                      {k: v for k, v in original_files.items() if k != "pivot_tools/__init__.py"}):
            with self.assertRaisesRegex(publisher.UpdateError, "source differs"):
                publisher.verify_reproduction(pivot.repo, record, files)

    def test_seal_requires_independent_compiled_reproduction(self):
        pivot = self.fixture
        pivot.prepare()
        (pivot.dist / "images/fixture.svg").write_bytes(b"<svg>not the independent rebuild</svg>")
        with self.assertRaisesRegex(publisher.UpdateError, "independent frontend build"):
            pivot.seal()


    def test_promotion_checks_independent_build_before_any_remote_read(self):
        candidate, source = self.ready()
        fixture = self.fixture
        (fixture.dist / "images/fixture.svg").write_bytes(b"<svg>review checkout drifted</svg>")
        remote = FakeGitHub(candidate)
        with self.assertRaisesRegex(publisher.UpdateError, "independent frontend build"):
            self.plan(remote, source)
        self.assertEqual(remote.calls, [])
        self.assertEqual(source.calls, [])

    def test_named_tag_run_receipt_cannot_be_substituted_with_branch_or_another_attempt(self):
        pivot = self.fixture
        subject = pivot.prepare()
        observed = json.loads(pivot.evidence.read_bytes())
        for change, message in (({"git_ref": "refs/heads/v1.2.0", "ref_type": "branch"}, "tag workflow"),
                                ({"run_attempt": 2}, "observed tag attempt"),
                                ({"workflow_sha": "0" * 40}, "tag workflow")):
            with self.subTest(change=change), self.assertRaisesRegex(publisher.UpdateError, message):
                publisher.review_template(subject, "d" * 64, "e" * 64,
                                          publisher.canonical_json({**observed, **change}), HEAD, True, NOW)

    def test_first_channel_requires_signed_empty_approval(self):
        candidate, source = self.ready(first=False)
        with self.assertRaisesRegex(publisher.UpdateError, "not independently approved"):
            self.plan(FakeGitHub(candidate), source)
        self.assertEqual(source.calls, [])

    def test_exact_remote_release_then_single_file_compare_and_swap(self):
        candidate, source = self.ready()
        remote = FakeGitHub(candidate)
        direct = "/git/ref/tags/" + candidate.subject["tag"]
        remote.records[direct]["object"] = {"type": "tag", "sha": "1" * 40}
        remote.records["/git/tags/" + "1" * 40] = {
            "tag": candidate.subject["tag"], "object": {"type": "commit", "sha": candidate.subject["commit"]},
        }
        request = json.loads(self.plan(remote, source))
        final = request["variables"]["input"]
        self.assertEqual(final["expectedHeadOid"], HEAD)
        self.assertEqual(final["branch"], {"repositoryNameWithOwner": publisher.REPOSITORY,
                                           "refName": "refs/heads/release-channel"})
        self.assertEqual(len(final["fileChanges"]["additions"]), 1)
        item = final["fileChanges"]["additions"][0]
        self.assertEqual(item["path"], "stable/feed.json")
        self.assertEqual(b64decode(item["contents"]), (self.fixture.proofs / "feed.json").read_bytes())
        self.assertEqual(source.calls, [candidate.manifest.archive_sha256])
        self.assertEqual(remote.calls[0], ("head", None))
        self.assertEqual(remote.calls[-1], ("head", None))

    def test_wrong_tag_tree_release_or_duplicate_assets_never_download(self):
        candidate, source = self.ready()
        tag = candidate.subject["tag"]
        release_path = "/releases/tags/" + tag
        for case, path, change in (
            ("repo", "", {"id": 1}),
            ("build failed", "/actions/runs/1", {"conclusion": "failure"}),
            ("ordinary branch", "/actions/runs/1", {"head_branch": "main"}),
            ("same SHA rerun", "/actions/runs/1", {"run_attempt": 2}),
            ("wrong attempt record", "/actions/runs/1/attempts/1", {"run_attempt": 2}),
            ("same-name branch", "/actions/runs/1/attempts/1",
             {"path": f"{publisher.WORKFLOW}@refs/heads/{tag}"}),
            ("build wrong head", "/actions/runs/1", {"head_sha": "0" * 40}),
            ("not tag CI", "/actions/runs/1", {"path": ".github/workflows/candidate-created.yml"}),
            ("build from fork", "/actions/runs/1", {"head_repository": {"id": 1}}),
            ("tag", "/git/ref/tags/" + tag, {"object": {"type": "commit", "sha": "0" * 40}}),
            ("tree", "/git/commits/" + candidate.subject["commit"], {"tree": {"sha": "0" * 40}}),
            ("draft", release_path, {"draft": True}),
            ("prerelease", release_path, {"prerelease": True}),
            ("mutable", release_path, {"immutable": False}),
            ("name", release_path, {"assets": [{"name": "archive.tar"}]}),
        ):
            with self.subTest(case=case):
                remote = FakeGitHub(candidate)
                remote.records[path].update(change)
                with self.assertRaises(publisher.UpdateError):
                    self.plan(remote, source)
        remote = FakeGitHub(candidate)
        remote.records[release_path]["assets"] *= 2
        with self.assertRaisesRegex(publisher.UpdateError, "asset missing"):
            self.plan(remote, source)
        self.assertEqual(source.calls, [])

    def test_changed_remote_bytes_and_race_do_not_produce_promotion(self):
        candidate, source = self.ready()
        source.data = b"X" + source.data[1:]
        with self.assertRaisesRegex(publisher.UpdateError, "asset bytes"):
            self.plan(FakeGitHub(candidate), source)
        source.data = candidate.archive.read_bytes()
        raced = FakeGitHub(candidate)
        raced.heads = [HEAD, PROMOTED]
        with self.assertRaisesRegex(publisher.UpdateError, "during remote asset verification"):
            self.plan(raced, source)
        changed = FakeGitHub(candidate)
        changed.heads = [PROMOTED]
        previous_reads = len(source.calls)
        with self.assertRaisesRegex(publisher.UpdateError, "fresh approval"):
            self.plan(changed, source)
        self.assertEqual(len(source.calls), previous_reads)

    def test_expired_verified_predecessor_still_holds_version_and_sequence_high_water(self):
        candidate, source = self.ready(first=False)
        older = SyntheticRelease(self.path / "old", version="1.1.0", sequence=2, now=NOW - timedelta(days=4),
                                 keys=self.fixture.keys)
        older.prepare()
        older.seal()
        remote = FakeGitHub(candidate, (older.proofs / "feed.json").read_bytes())
        with self.assertRaisesRegex(publisher.UpdateError, "advance version, build and sequence"):
            self.plan(remote, source)
        self.assertEqual(source.calls, [])

    def test_only_identical_payload_can_renew_a_stable_release(self):
        fixture = self.fixture
        old_time = NOW - timedelta(days=1)
        fixture.set_spec("1.2.0", 2, old_time, NOW + timedelta(days=1))
        fixture.prepare()
        first = fixture.seal(now=old_time)
        old_feed = (fixture.proofs / "feed.json").read_bytes()
        fixture.set_spec("1.2.0", 2, NOW, NOW + timedelta(days=3))
        second_bundle = self.path / "renew-bundle"
        second_proof = self.path / "renew-proof"
        fixture.prepare(second_bundle)
        renewed = fixture.seal(first=False, bundle=second_bundle, out=second_proof)
        self.assertEqual(renewed.manifest.archive_sha256, first.manifest.archive_sha256)
        result = publisher.plan_promotion(second_bundle, second_proof, fixture.keys.trust, NOW,
                                          review_repo=fixture.repo, remote=FakeGitHub(renewed, old_feed),
                                          source=FakeAssetSource(renewed.archive.read_bytes()), test_only=True)
        self.assertEqual(json.loads(result)["variables"]["input"]["expectedHeadOid"], HEAD)
        fixture.notes.write_bytes(publisher.canonical_json({
            **json.loads(fixture.notes.read_bytes()), "features": ["same-version changed payload"],
        }))
        third = self.path / "not-renewal"
        fixture.prepare(third)
        altered = fixture.seal(first=False, bundle=third, out=self.path / "altered-proof")
        with self.assertRaisesRegex(publisher.UpdateError, "renewal changed"):
            publisher.check_predecessor(old_feed, altered, fixture.keys.trust, NOW)

    def test_lost_ack_check_requires_the_new_parent_and_both_feed_urls(self):
        candidate, _ = self.ready()
        pivot = self.fixture
        remote = FakeGitHub(candidate)
        remote.heads = [PROMOTED]
        remote.live = remote.immutable_at_head = (pivot.proofs / "feed.json").read_bytes()
        outcome = publisher.verify_promoted(pivot.bundle, pivot.proofs, pivot.keys.trust, None, pivot.now,
                                            review_repo=pivot.repo, remote=remote, test_only=True)
        self.assertEqual(outcome, {"channel_head": PROMOTED, "feed_sha256": publisher.sha(remote.live),
                                   "approval_expired": False, "manifest_expired": False})
        # A lost acknowledgement can be investigated after expiry, but this
        # read-only observation does not generate a fresh mutation request.
        elapsed = publisher.verify_promoted(pivot.bundle, pivot.proofs, pivot.keys.trust, None,
                                            pivot.now + timedelta(days=3), review_repo=pivot.repo,
                                            remote=remote, test_only=True)
        self.assertTrue(elapsed["approval_expired"] and elapsed["manifest_expired"])
        with self.assertRaisesRegex(publisher.UpdateError, "not current"):
            publisher.plan_promotion(pivot.bundle, pivot.proofs, pivot.keys.trust, pivot.now + timedelta(days=3),
                                     review_repo=pivot.repo, remote=remote,
                                     source=FakeAssetSource(candidate.archive.read_bytes()), test_only=True)
        remote.live = b"late CDN cache"
        with self.assertRaisesRegex(publisher.UpdateError, "not yet confirmed"):
            publisher.verify_promoted(pivot.bundle, pivot.proofs, pivot.keys.trust, PROMOTED, pivot.now,
                                      review_repo=pivot.repo, remote=remote, test_only=True)
        remote.records["/git/commits/" + PROMOTED]["parents"][0]["sha"] = "0" * 40
        with self.assertRaisesRegex(publisher.UpdateError, "parent could not be confirmed"):
            publisher.verify_promoted(pivot.bundle, pivot.proofs, pivot.keys.trust, None, pivot.now,
                                      review_repo=pivot.repo, remote=remote, test_only=True)


    def test_github_reads_pin_urls_and_require_positive_tree_proof_for_empty_channel(self):
        class Reply(BytesIO):
            status = 200

            def getheader(self, key, default):
                self.asserted = key
                return default

        connection = publisher.GitHubReads()
        records = {}
        seen = []
        parent_tree, stable_tree = "c" * 40, "d" * 40
        fake_feed = b"fixture channel feed"
        blob_oid = publisher.hashlib.sha1(
            f"blob {len(fake_feed)}\0".encode() + fake_feed,
            usedforsecurity=False,
        ).hexdigest()
        api = f"{publisher.API}/repos/{publisher.REPOSITORY}"
        raw = f"{publisher.RAW}/{publisher.REPOSITORY}/{HEAD}/{publisher.FEED_PATH}"
        records[api + "/git/commits/" + HEAD] = json.dumps({"sha": HEAD, "tree": {"sha": parent_tree}}).encode()
        records[api + "/git/trees/" + parent_tree] = json.dumps({
            "sha": parent_tree, "truncated": False, "tree": [],
        }).encode()

        class Connection:
            def __init__(self, host, *, timeout, context):
                self.host, self.timeout, self.tls = host, timeout, context

            def request(self, method, path, *, headers):
                assert method == "GET"
                self.url = "https://" + self.host + path
                seen.append((self.url, headers.get("Authorization"), self.timeout))

            def getresponse(self):
                return Reply(records[self.url])

            def close(self):
                pass

        with patch.object(publisher, "HTTPSConnection", Connection):
            self.assertIsNone(connection.prior_at(HEAD))
            self.assertEqual([row[0] for row in seen], [api + "/git/commits/" + HEAD, api + "/git/trees/" + parent_tree])
            self.assertTrue(all(auth is None for _, auth, _ in seen))
            records[api + "/git/trees/" + parent_tree] = json.dumps({
                "sha": parent_tree, "truncated": False,
                "tree": [{"path": "stable", "mode": "040000", "type": "tree", "sha": stable_tree}],
            }).encode()
            sub_tree = {"sha": stable_tree, "truncated": False,
                        "tree": [{"path": "feed.json", "mode": "100644", "type": "blob", "sha": blob_oid}]}
            records[api + "/git/trees/" + stable_tree] = json.dumps(sub_tree).encode()
            records[raw] = fake_feed
            self.assertEqual(connection.prior_at(HEAD), fake_feed)
            records[raw] = b"different raw bytes"
            with self.assertRaisesRegex(publisher.UpdateError, "recorded parent"):
                connection.prior_at(HEAD)
            records[api + "/git/trees/" + stable_tree] = json.dumps({**sub_tree, "truncated": True}).encode()
            with self.assertRaisesRegex(publisher.UpdateError, "complete channel tree"):
                connection.prior_at(HEAD)

    def test_git_https_does_not_read_redirects_or_ambient_ssl_configuration(self):
        keylog = self.path / "unexpected-keylog"
        with patch.dict(os.environ, {"SSLKEYLOGFILE": str(keylog), "SSL_CERT_FILE": "/fixture-nonexistent.pem",
                                     "SSL_CERT_DIR": "/fixture-nonexistent"}):
            connection = publisher.GitHubReads()
        self.assertIsNone(connection._tls.keylog_filename)
        self.assertFalse(keylog.exists())
        for bad in (302, 404, 200):
            with self.subTest(http=bad):
                packet = SimpleNamespace(close=lambda: None, request=lambda *args, **kw: None)

                class Reply:
                    status = bad

                    def __enter__(self):
                        return self

                    def __exit__(self, *_):
                        pass

                    def getheader(self, name, default):
                        self_test.assertEqual(name, "Content-Encoding")
                        return default

                    def read(self, _limit):
                        raise IncompleteRead(b"private test fragment", 123)

                self_test = self
                packet.getresponse = lambda: Reply()
                with patch.object(publisher, "HTTPSConnection", return_value=packet) as transport:
                    with self.assertRaisesRegex(publisher.UpdateError, "no stable promotion") as raised:
                        connection.api()
                    self.assertNotIn("private test fragment", str(raised.exception))
                    transport.assert_called_once()
        with patch.object(publisher, "HTTPSConnection") as transport:
            with self.assertRaisesRegex(publisher.UpdateError, "fixed GitHub origin"):
                connection._get("https://api.github.com.attacker.invalid/", 10, json_api=True)
            transport.assert_not_called()
        self.assertFalse(keylog.exists())

    def test_stable_foundation_change_is_not_a_web_release(self):
        old = SyntheticRelease(self.path / "old-base", version="1.1.0", sequence=1,
                               now=NOW - timedelta(days=1), keys=self.fixture.keys)
        old.prepare()
        old.seal()
        pivot = self.fixture
        pivot.spec.write_bytes(publisher.canonical_json({
            **json.loads(pivot.spec.read_bytes()), "base_sha256": "f" * 64,
        }))
        candidate, source = self.ready(first=False)
        remote = FakeGitHub(candidate, (old.proofs / "feed.json").read_bytes())
        with self.assertRaisesRegex(publisher.UpdateError, "running foundation"):
            self.plan(remote, source)
        self.assertEqual(source.calls, [])

    def test_activated_workflow_matches_reviewed_template(self):
        root = Path(__file__).resolve().parents[1]
        template = root / "packaging/release/workflows/tag-candidate.yml"
        activated = root / ".github/workflows/tag-candidate.yml"
        self.assertEqual(activated.read_bytes(), template.read_bytes())
        text = template.read_text()
        import yaml
        doc = yaml.load(text, Loader=yaml.BaseLoader)
        self.assertEqual(doc["on"], {"push": {"tags": ["v*"]}})
        self.assertEqual(doc["permissions"], {"contents": "read"})
        for step in doc["jobs"]["build"]["steps"]:
            if "uses" in step:
                self.assertRegex(step["uses"], r"^actions/[\w-]+@[0-9a-f]{40}$")
            if "run" in step:
                subprocess.run(["bash", "-n"], input=step["run"], text=True, check=True)
                self.assertNotRegex(step["run"], re.compile(r"\b(gh|upload-artifact|curl|git push|openssl)\b"))
        self.assertNotIn("secrets.", text)


if __name__ == "__main__":
    unittest.main()

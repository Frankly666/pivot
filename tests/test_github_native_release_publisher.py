"""Synthetic release bytes; never a real tag, build proof, or release."""
from contextlib import redirect_stdout
from datetime import datetime, timezone
import hashlib
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import tarfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from install import pivot as bootstrap
from scripts import pivot_github_native_release as native


FAKE_GH = r'''#!{python}
import hashlib
import json
import os
from pathlib import Path
import sys

state_path = Path({state})
log_path = Path({log})
args = sys.argv[1:]
with log_path.open("a", encoding="utf-8") as stream:
    stream.write(json.dumps(args) + "\n")
state = json.loads(state_path.read_text(encoding="utf-8"))
def save():
    state_path.write_text(json.dumps(state), encoding="utf-8")
fail = state.setdefault("fail", {{}})
key = " ".join(args[:2])
if fail.get(key, 0) > 0:
    fail[key] -= 1
    save()
    sys.exit("simulated failure: " + key)
if args[:2] == ["auth", "status"]:
    sys.exit(0 if os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or state.get("logged_in") else 1)
if args[:1] == ["api"] and "PATCH" not in args:
    endpoint = args[1]
    prefix = "repos/Frankly666/pivot-agent-console"
    if not endpoint.startswith(prefix):
        sys.exit("unexpected repository")
    endpoint = endpoint[len(prefix):]
    if endpoint == "/releases?state=all&per_page=100":
        print(json.dumps([state["releases"]]))
    elif endpoint == "/releases/latest":
        matches = [item for item in state["releases"] if item["id"] == state.get("latest")]
        if not matches:
            sys.exit("gh: Not Found (HTTP 404)")
        print(json.dumps(matches[0]))
    elif endpoint.startswith("/actions/"):
        run = dict(id=726, run_attempt=1, head_branch="v0.1.1", head_sha=state["commit"],
                   path=".github/workflows/tag-candidate.yml", event="push", status="completed",
                   conclusion="success", repository={{"id": 1487027785}})
        if endpoint.startswith("/actions/workflows/"):
            print(json.dumps({{"total_count":1, "workflow_runs":[run]}}))
        else:
            run["run_attempt"] = state.get("attempt", 1)
            print(json.dumps(run))
    elif endpoint.startswith("/git/ref/tags/"):
        tag = endpoint.rsplit("/", 1)[1]
        info = state.get("tags", {{}}).get(tag)
        if not info:
            sys.exit("gh: Not Found (HTTP 404)")
        print(json.dumps({{"ref": "refs/tags/" + tag, "object": {{"type": "tag", "sha": info["annotation"]}}}}))
    elif endpoint.startswith("/git/tags/"):
        sha = endpoint.rsplit("/", 1)[1]
        matches = [(tag, info) for tag, info in state.get("tags", {{}}).items() if info["annotation"] == sha]
        if not matches:
            sys.exit("gh: Not Found (HTTP 404)")
        tag, info = matches[0]
        print(json.dumps({{"sha": sha, "tag": tag, "message": info.get("message"), "object": {{"type": "commit", "sha": info["commit"]}}}}))
    else:
        sys.exit("unexpected api endpoint: " + endpoint)
elif args[:2] == ["release", "create"]:
    tag = args[2]
    if any(item["tag_name"] == tag for item in state["releases"]):
        sys.exit("Release already exists")
    release_id = max([item["id"] for item in state["releases"]] or [0]) + 1
    state["releases"].append({{
        "id": release_id, "tag_name": tag, "name": tag, "draft": True,
        "prerelease": False, "immutable": False, "assets": [], "published_at": None,
    }})
    save()
elif args[:2] == ["release", "upload"]:
    tag = args[2]
    files = args[3:args.index("--repo")]
    matches = [item for item in state["releases"] if item["tag_name"] == tag]
    if len(matches) != 1 or matches[0]["draft"] is not True:
        sys.exit("no draft Release")
    release = matches[0]
    existing = {{asset["name"] for asset in release["assets"]}}
    for name in files:
        path = Path(name)
        if path.name in existing:
            sys.exit("asset already exists")
        data = path.read_bytes()
        release["assets"].append({{
            "name": path.name, "state": "uploaded", "size": len(data),
            "digest": "sha256:" + hashlib.sha256(data).hexdigest(),
            "browser_download_url": "https://github.com/Frankly666/pivot-agent-console/releases/download/"
                                    + tag + "/" + path.name,
        }})
    save()
elif args[:1] == ["api"] and "PATCH" in args:
    release_id = int(args[1].rsplit("/", 1)[1])
    release, = [item for item in state["releases"] if item["id"] == release_id]
    assert "draft=false" in args and "prerelease=false" in args and "make_latest=true" in args
    release["draft"] = False
    state["latest"] = release["id"]
    if release["draft"] is False:
        release["immutable"] = True
        release["published_at"] = "2026-12-19T00:00:00Z"
    save()
    if state.get("lost_response"):
        sys.exit(1)
else:
    sys.exit("unexpected gh command: " + " ".join(args))
'''


class NativeReleaseTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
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

    def successor(self, *, change_base, declare):
        first, previous, _ = self.build()
        prior = first / native.INDEX
        name = "pivot_worker/host.py" if change_base else "pivot_app/main.py"
        with (self.repo / name).open("ab") as changed:
            changed.write(b"# successor fixture\n")
        if declare == "both":
            (self.repo / native.DECLARATION).write_bytes(b"foundation-only\n")
            (self.repo / native.UPDATE_DECLARATION).write_bytes(b"update-baseline\n")
        elif declare in (True, "foundation-only"):
            (self.repo / native.DECLARATION).write_bytes(b"foundation-only\n")
        elif declare == "update-baseline":
            (self.repo / native.UPDATE_DECLARATION).write_bytes(b"update-baseline\n")
        self.git("add", ".")
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                 "commit", "-m", "candidate fixture")
        self.commit = self.git("rev-parse", "HEAD").strip()
        (self.dist / "assets/main.js").write_bytes(f'const pivotBuild="{self.commit}";'.encode())
        return previous, prior, self.root / "successor"

    def build_next(self, prior, output, **overrides):
        params = dict(run_id=726, run_attempt=1, verified_previous_sha256=native.sha(prior.read_bytes()))
        native.build(self.repo, self.commit, "0.1.1", self.dist, self.wheels, output, 2, prior,
                     **(params | overrides))

    @staticmethod
    def run_listing(*runs):
        path = (f"/actions/workflows/tag-candidate.yml/runs?event=push"
                f"&per_page={bootstrap.CANDIDATE_RUN_PAGE_SIZE}&page=1")
        return {path: {"total_count": len(runs), "workflow_runs": list(runs)}}

    def test_unchanged_foundation_normal_successor(self):
        _, prior, where = self.successor(change_base=False, declare=False)
        self.assertEqual(native.preflight_kind(self.repo, self.commit, prior), "normal")
        with self.assertRaisesRegex(native.UpdateError, "wrong verified previous index digest"):
            self.build_next(prior, where, verified_previous_sha256="f" * 64)
        self.assertFalse(where.exists())
        self.build_next(prior, where)
        self.assertIsNotNone(native.index((where / native.INDEX).read_bytes(), "0.1.1", datetime.now(timezone.utc))[1])

    def test_changed_foundation_does_not_fallback(self):
        _, prior, where = self.successor(change_base=True, declare=False)
        with self.assertRaises(native.UpdateError):
            native.preflight_kind(self.repo, self.commit, prior)
        with self.assertRaisesRegex(native.UpdateError, "Web update cannot change"):
            self.build_next(prior, where)
        self.assertFalse(where.exists())

    def test_stale_or_wrong_declaration_refused(self):
        _, prior, where = self.successor(change_base=False, declare=True)
        with self.assertRaisesRegex(native.UpdateError, "unchanged foundation"):
            self.build_next(prior, where)
        self.assertFalse(where.exists())

    def test_update_baseline_declaration_refuses_unchanged_foundation(self):
        _, prior, where = self.successor(change_base=False, declare="update-baseline")
        with self.assertRaisesRegex(native.UpdateError, "unchanged foundation"):
            native.preflight_kind(self.repo, self.commit, prior)
        with self.assertRaisesRegex(native.UpdateError, "unchanged foundation"):
            self.build_next(prior, where)
        self.assertFalse(where.exists())

    def test_mutually_exclusive_declarations_are_refused(self):
        _, prior, where = self.successor(change_base=True, declare="both")
        with self.assertRaisesRegex(native.UpdateError, "mutually exclusive"):
            native.preflight_kind(self.repo, self.commit, prior)
        with self.assertRaisesRegex(native.UpdateError, "mutually exclusive"):
            self.build_next(prior, where)
        self.assertFalse(where.exists())

    def test_update_baseline_build_is_standard_four_asset_native_candidate(self):
        previous, prior, where = self.successor(change_base=True, declare="update-baseline")
        self.assertEqual(native.preflight_kind(self.repo, self.commit, prior), "update-baseline")
        self.build_next(prior, where)
        now = datetime.now(timezone.utc)
        raw = (where / native.INDEX).read_bytes()
        doc, manifest = native.candidate_index(raw, "0.1.1", now)
        self.assertEqual(doc["source"], native.NATIVE)
        self.assertIsNotNone(manifest)
        self.assertNotEqual(doc["foundation"], previous["foundation"])
        self.assertEqual({path.name for path in where.iterdir()},
                         {native.INDEX, doc["source_name"], manifest.archive_sha256 + ".tar"})
        native.predecessor_bytes(prior.read_bytes(), doc, now, allow_foundation_change=True)
        with self.assertRaisesRegex(native.UpdateError, "Web update cannot change"):
            native.predecessor_bytes(prior.read_bytes(), doc, now)
        native.require_artifact_declaration(self.repo, doc, manifest)
        (where / native.BUNDLE).write_bytes(b"synthetic evidence only\n")
        verified_doc, verified_manifest, measured = native.local_assets(where, "0.1.1")
        self.assertEqual((verified_doc, verified_manifest), (doc, manifest))
        self.assertEqual(len(measured), 4)
        with self.assertRaisesRegex(native.UpdateError, "differs from committed declaration"):
            native.require_artifact_declaration(self.repo, doc, None)

    def test_cold_only_build_projection_predecessor_and_asset_set(self):
        previous, prior, where = self.successor(change_base=True, declare=True)
        self.assertEqual(native.preflight_kind(self.repo, self.commit, prior), "foundation-only")
        with self.assertRaisesRegex(native.UpdateError, "previous index digest"):
            self.build_next(prior, where, verified_previous_sha256="1" * 64)
        self.build_next(prior, where)
        now = datetime.now(timezone.utc)
        raw = (where / native.INDEX).read_bytes()
        doc, manifest = native.candidate_index(raw, "0.1.1", now)
        self.assertIsNone(manifest)
        self.assertEqual(doc["source"], native.COLD)
        self.assertNotIn("manifest", doc)
        self.assertEqual(doc["previous_index_sha256"], native.sha(prior.read_bytes()))
        self.assertNotEqual(doc["foundation"], previous["foundation"])
        with self.assertRaises(native.UpdateError):
            native.predecessor(prior, doc | {"previous_index_sha256": "0"*64}, now)
        with self.assertRaises(native.UpdateError):
            native.index(raw, "0.1.1", now)  # Formal parser never negotiates the candidate type.
        with self.assertRaises(bootstrap.Blocked):
            bootstrap.verified_index(SimpleNamespace(github_stable=True), raw, b"{}")
        args = SimpleNamespace(github_candidate=where, mode="intranet-http", version=doc["version"], build_commit=self.commit,
                               build_tree=doc["tree"], bootstrap_sha256=native.sha(Path(bootstrap.__file__).read_bytes()))
        dest = self.root / "reader"
        dest.mkdir()
        first = bootstrap.unpack_native_content(args, dest, doc, where / doc["source_name"])
        self.assertFalse(bootstrap.uses_update_slot(args))
        with self.assertRaises(bootstrap.Blocked):
            bootstrap.compare_projection(first, doc | {"foundation": previous["foundation"]})
        with self.assertRaises(bootstrap.Blocked):
            bootstrap.unpack_stable(args, dest, doc, where / doc["source_name"])
        with self.assertRaises(native.UpdateError):
            native.local_assets(where, "0.1.1")
        proof = where / native.BUNDLE
        proof.write_bytes(b"synthetic evidence only\n")
        self.assertEqual(set(native.local_assets(where, "0.1.1")[2]), {native.INDEX, native.BUNDLE, doc["source_name"]})
        with self.assertRaisesRegex(native.UpdateError, "not a formal Release"):
            native.verify(where, "0.1.1", Path("/usr/bin/true"), released=True)
        extra = where / ("0" * 64 + ".tar")
        extra.touch()
        with self.assertRaises(native.UpdateError):
            native.local_assets(where, "0.1.1")
        extra.unlink()
        (where / doc["source_name"]).unlink()
        with self.assertRaises(native.UpdateError):
            native.local_assets(where, "0.1.1")

    def test_verify_previous_accepts_update_baseline_and_refuses_conflicting_declaration(self):
        _, prior, where = self.successor(change_base=True, declare="update-baseline")
        self.build_next(prior, where)
        raw = (where / native.INDEX).read_bytes()
        doc, _ = native.index(raw, "0.1.1", datetime.now(timezone.utc))
        readback = self.root / "previous-readback"
        readback.mkdir()
        (readback / native.INDEX).write_bytes(raw)
        (readback / native.BUNDLE).write_bytes(b"synthetic proof only\n")
        gh = self.root / "gh"
        gh.write_bytes(b"#!/bin/sh\nexit 0\n")
        gh.chmod(0o755)
        package_tree, release_tree = "9" * 40, "8" * 40
        def tree_replies(declarations):
            entries = [{"path": name, "mode": "100644", "type": "blob",
                        "sha": native.git_blob_sha(declarations[name])}
                       for name in declarations]
            return {
                f"/git/commits/{doc['commit']}": {
                    "sha": doc["commit"], "tree": {"sha": doc["tree"]}},
                f"/git/trees/{doc['tree']}": {
                    "sha": doc["tree"], "truncated": False,
                    "tree": [{"path": "packaging", "mode": "040000", "type": "tree", "sha": package_tree}]},
                f"/git/trees/{package_tree}": {
                    "sha": package_tree, "truncated": False,
                    "tree": [{"path": "release", "mode": "040000", "type": "tree", "sha": release_tree}]},
                f"/git/trees/{release_tree}": {
                    "sha": release_tree, "truncated": False, "tree": entries},
            }
        replies = tree_replies({"update-baseline": b"update-baseline\n"})
        remote = SimpleNamespace(api=replies.__getitem__)
        with patch.object(native, "verify_actions", return_value={}), patch.object(
                native, "verify_remote"), patch.object(native, "GitHubReads", return_value=remote), patch.object(
                native, "run_gh", return_value=b""):
            self.assertEqual(native.verify_previous(readback, "0.1.1", gh),
                             hashlib.sha256(raw).hexdigest())
            replies.update(tree_replies({"foundation-only": b"foundation-only\n"}))
            with self.assertRaisesRegex(native.UpdateError, "conflicting committed declaration"):
                native.verify_previous(readback, "0.1.1", gh)

    def test_cold_install_requires_matching_live_predecessor_and_proof_attempt(self):
        previous, prior, where = self.successor(change_base=True, declare=True)
        self.build_next(prior, where)
        raw = (where / native.INDEX).read_bytes()
        doc = native.obj(raw)
        policy = SimpleNamespace(github_candidate=where)
        ref = f"https://github.com/{native.REPOSITORY}/actions/runs/726/attempts/"
        run = dict(id=726, run_attempt=1, head_branch=doc["tag"], head_sha=self.commit,
                   path=native.WORKFLOW, event="push", status="completed", conclusion="success",
                   repository={"id": native.REPOSITORY_ID})
        metadata = self.run_listing(run) | {"/actions/runs/726": run}
        for suffix, good in (("1", True), ("2", False)):
            statement = {"predicate": {"runDetails": {"metadata": {"invocationId": ref + suffix}}}}
            with patch.object(bootstrap, "verify_attestation", return_value=statement), patch.object(
                    bootstrap, "_metadata", side_effect=metadata.__getitem__):
                if good:
                    self.assertEqual(bootstrap.verified_index(policy, raw, b"fixture", candidate=True, approved_run=726), doc)
                else:
                    with self.assertRaises(bootstrap.Blocked):
                        bootstrap.verified_index(policy, raw, b"fixture", candidate=True, approved_run=726)
        top = {"id": 1, "tag_name": previous["tag"], "immutable": True,
               "draft": False, "prerelease": False, "assets": []}
        def metadata(path):
            self.assertEqual(path, "/releases/latest")
            return top
        with patch.object(bootstrap, "_metadata", side_effect=metadata), patch.object(
                bootstrap, "native_release", return_value=(previous, prior.read_bytes(), None, None, None)):
            for n, value in enumerate((doc, doc | {"previous_index_sha256": "f" * 64})):
                root = self.root / f"predecessor-{n}"
                root.mkdir()
                if n == 0:
                    bootstrap.check_cold_predecessor(policy, root, value)
                else:
                    with self.assertRaises(bootstrap.Blocked):
                        bootstrap.check_cold_predecessor(policy, root, value)

    def test_acquire_candidate_rejects_marker_before_io_and_reads_cold_source_only(self):
        _, prior, where = self.successor(change_base=True, declare=True)
        self.build_next(prior, where)
        doc = native.obj((where / native.INDEX).read_bytes())
        (where / native.BUNDLE).write_bytes(b"synthetic proof only\n")
        args = SimpleNamespace(github_candidate=where, candidate_run_id=726, mode="intranet-http", version=doc["version"],
                               build_commit=doc["commit"], build_tree=doc["tree"],
                               bootstrap_sha256=native.sha(Path(bootstrap.__file__).read_bytes()))
        with patch.object(bootstrap, "check_candidate_acceptance", side_effect=bootstrap.Blocked("missing marker")), \
                patch.object(bootstrap, "verify_attestation") as verifier:
            with self.assertRaisesRegex(bootstrap.Blocked, "missing marker"):
                bootstrap.acquire_candidate(args, self.root)
            verifier.assert_not_called()
        dest = self.root / "acquired"
        dest.mkdir()
        invocation = f"https://github.com/{native.REPOSITORY}/actions/runs/726/attempts/1"
        statement = {"predicate": {"runDetails": {"metadata": {"invocationId": invocation}}}}
        # Exercise real index, source bytes, projection and bootstrap. Never claim a real GitHub run.
        run = dict(id=726, run_attempt=1, head_branch=doc["tag"], head_sha=self.commit,
                   path=native.WORKFLOW, event="push", status="completed", conclusion="success",
                   repository={"id": native.REPOSITORY_ID})
        metadata = self.run_listing(run) | {"/actions/runs/726": run}
        with patch.object(bootstrap, "_metadata", side_effect=metadata.__getitem__), \
                patch.object(bootstrap, "check_candidate_acceptance") as admission, \
                patch.object(bootstrap, "verify_attestation", return_value=statement) as verifier, \
                patch.object(bootstrap, "native_tag") as tag, patch.object(bootstrap, "check_cold_predecessor") as previous:
            self.assertEqual(bootstrap.acquire_candidate(args, dest)["build_id"], self.commit)
            admission.assert_called_once_with(args)
            verifier.assert_called_once()
            tag.assert_called_once_with(doc)
            previous.assert_called_once_with(args, dest, doc)
        self.assertFalse(bootstrap.uses_update_slot(args))

    def test_verify_build_rejects_historical_success_for_both_candidate_types(self):
        for source in (native.NATIVE, native.COLD):
            doc = dict(source=source, tag="v0.1.9", commit=self.commit, run_id=726, run_attempt=1)
            run = dict(id=726, run_attempt=1, head_branch=doc["tag"], head_sha=self.commit,
                       path=native.WORKFLOW, event="push", status="completed", conclusion="success",
                       repository={"id": native.REPOSITORY_ID})
            records = {"/actions/runs/726": run, "/actions/runs/726/attempts/1": run.copy()}
            statement = {"predicate": {"runDetails": {"metadata": {"invocationId":
                f"https://github.com/{native.REPOSITORY}/actions/runs/726/attempts/1"}}}}
            listing = self.run_listing(run)
            remote = SimpleNamespace(api=lambda path: (records | listing)[path])
            measured = {native.INDEX: (1, "a" * 64)}
            with patch.object(native, "local_assets", return_value=(doc, object() if source == native.NATIVE else None,
                                                                    measured)), patch.object(
                    native, "verify_actions", return_value=statement), patch.object(
                    native, "GitHubReads", return_value=remote), patch.object(
                    bootstrap, "_metadata", side_effect=listing.__getitem__):
                run["run_attempt"] = 2
                with self.assertRaisesRegex(native.UpdateError, "重跑"):
                    native.verify(self.root, "0.1.9", Path("/usr/bin/true"), released=False, approved_run=726)
                run["run_attempt"] = 1
                with self.assertRaisesRegex(native.UpdateError, "批次"):
                    native.verify(self.root, "0.1.9", Path("/usr/bin/true"), released=False, approved_run=727)
                second = run | {"id": 727}
                listing.update(self.run_listing(run, second))
                with patch.object(bootstrap, "_metadata", side_effect=listing.__getitem__):
                    with self.assertRaisesRegex(native.UpdateError, "批次"):
                        native.verify(self.root, "0.1.9", Path("/usr/bin/true"), released=False, approved_run=726)

    def test_direct_verifier_requires_pinned_live_latest_before_consuming_its_proof(self):
        previous, prior, where = self.successor(change_base=True, declare=True)
        self.build_next(prior, where)
        doc = native.obj((where / native.INDEX).read_bytes())
        assets = [
            dict(name=native.INDEX, state="uploaded", size=prior.stat().st_size,
                 digest="sha256:" + doc["previous_index_sha256"]),
            dict(name=native.BUNDLE, state="uploaded", size=8), {}, {},
        ]
        latest = dict(tag_name=previous["tag"], immutable=True, draft=False, prerelease=False, assets=assets)
        remote = SimpleNamespace(api=lambda path: latest)
        def download(gh, action, verb, tag, repo_flag, repo_name, pattern_flag, name, dir_flag, directory):
            self.assertEqual((action, verb, tag, repo_name), ("release", "download", previous["tag"], native.REPOSITORY))
            (Path(directory) / name).write_bytes(prior.read_bytes() if name == native.INDEX else b"fixture\n")
        with patch.object(native, "run_gh", side_effect=download), patch.object(
                native, "verify_previous", return_value=doc["previous_index_sha256"]) as previous_verifier:
            native.verify_cold_previous(remote, Path("/fixture/gh"), self.root / "prior-readback", doc)
            previous_verifier.assert_called_once()
        assets[0]["digest"] = "sha256:" + "0" * 64
        with patch.object(native, "run_gh") as cli, self.assertRaises(native.UpdateError):
            native.verify_cold_previous(remote, Path("/fixture/gh"), self.root / "wrong-prior", doc)
        cli.assert_not_called()

    def remote_assets(self, directory, doc, bundle=b"previous proof\n"):
        index = (directory / native.INDEX).read_bytes()
        source = directory / doc["source_name"]
        update = directory / (doc["manifest"]["archive_sha256"] + ".tar")
        values = {
            native.INDEX: (len(index), native.sha(index)),
            native.BUNDLE: (len(bundle), native.sha(bundle)),
            doc["source_name"]: (source.stat().st_size, native.sha(source.read_bytes())),
            doc["manifest"]["archive_sha256"] + ".tar": (update.stat().st_size, native.sha(update.read_bytes())),
        }
        return [{"name": name, "state": "uploaded", "size": size, "digest": "sha256:" + checksum,
                 "browser_download_url": f"https://github.com/{native.REPOSITORY}/releases/download/{doc['tag']}/{name}"}
                for name, (size, checksum) in values.items()]

    def promote_setup(self, *, legacy=False):
        first, previous, _ = self.build()
        previous_commit, prior = self.commit, first / native.INDEX
        with (self.repo / "pivot_app/main.py").open("ab") as changed:
            changed.write(b"# promote fixture\n")
        pin = {"tag": previous["tag"], "commit": previous_commit,
               "index_sha256": native.sha(prior.read_bytes()),
               "bundle_sha256": native.sha(b"previous proof\n")}
        if legacy:
            target = self.repo / native.PIN
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(native.canonical_json(pin))
        self.git("add", ".")
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                 "commit", "-m", "pin previous release")
        self.commit = self.git("rev-parse", "HEAD").strip()
        (self.dist / "assets/main.js").write_bytes(f'const pivotBuild="{self.commit}";'.encode())
        where = self.root / "promote-candidate"
        self.build_next(prior, where)
        (where / native.BUNDLE).write_bytes(b'{"fixture_only":true}\n')
        doc, manifest, measured = native.local_assets(where, "0.1.1")
        state = {
            "releases": [{"id": 10, "tag_name": previous["tag"], "name": previous["tag"],
                          "draft": False, "prerelease": False, "immutable": True,
                          "assets": self.remote_assets(first, previous)}],
            "latest": 10, "commit": self.commit,
            "tags": {previous["tag"]: {"annotation": "a" * 40, "commit": previous_commit},
                     "v0.1.1": {"annotation": "b" * 40, "commit": self.commit,
                                "message": native.tag_message("v0.1.1", pin) + "\n"}},
            "fail": {},
        }
        state_path, log_path = self.root / "gh-state.json", self.root / "gh-log.jsonl"
        state_path.write_text(json.dumps(state))
        log_path.write_text("")
        gh = self.root / "gh"
        gh.write_text(FAKE_GH.format(python=sys.executable, state=json.dumps(str(state_path)),
                                     log=json.dumps(str(log_path))))
        gh.chmod(0o755)
        return SimpleNamespace(directory=where, commit=self.commit, pin=pin, doc=doc, manifest=manifest,
                               measured=measured, gh=gh, state_path=state_path, log_path=log_path)

    def verify_seam(self, calls):
        def verify(directory, version, gh, *, released, approved_run=None, repo=None):
            self.assertEqual(repo, self.repo)
            calls.append({"directory": Path(directory), "version": version, "released": released,
                          "approved_run": approved_run})
            return native.sha((Path(directory) / native.INDEX).read_bytes())
        return verify

    def gh_log(self, fixture):
        return [json.loads(line) for line in fixture.log_path.read_text().splitlines()]

    def empty_gh(self):
        state_path, log_path = self.root / "gh-state.json", self.root / "gh-log.jsonl"
        state_path.write_text(json.dumps({"releases": [], "latest": None, "tags": {}, "fail": {}}))
        log_path.write_text("")
        gh = self.root / "gh"
        gh.write_text(FAKE_GH.format(python=sys.executable, state=json.dumps(str(state_path)),
                                     log=json.dumps(str(log_path))))
        gh.chmod(0o755)
        return SimpleNamespace(gh=gh, state_path=state_path, log_path=log_path)

    def mutations(self, fixture):
        return [entry for entry in self.gh_log(fixture)
                if entry[:2] in (["release", "create"], ["release", "upload"], ["release", "edit"],
                                 ["release", "delete"]) or "PATCH" in entry]

    def test_promote_requires_authentication_and_exact_confirmation(self):
        fixture = self.promote_setup()
        calls = []
        with patch.object(native, "verify", side_effect=self.verify_seam(calls)) as verifier, \
                patch.dict(os.environ, {"GH_TOKEN": "", "GITHUB_TOKEN": ""}):
            with self.assertRaisesRegex(native.UpdateError, "auth status"):
                native.promote(self.repo, "0.1.1", fixture.commit, 726, fixture.directory, fixture.gh,
                               execute=True, confirm="v0.1.1")
            with self.assertRaisesRegex(native.UpdateError, "auth status"):
                native.promote(self.repo, "0.1.1", fixture.commit, 726, fixture.directory, fixture.gh)
            with self.assertRaisesRegex(native.UpdateError, "--confirm"):
                native.promote(self.repo, "0.1.1", fixture.commit, 726, fixture.directory, fixture.gh,
                               execute=True, confirm="v0.1.0")
        verifier.assert_not_called()
        self.assertEqual(self.mutations(fixture), [])
        self.assertEqual(len(json.loads(fixture.state_path.read_text())["releases"]), 1)

    def test_promote_requires_exact_clean_checkout_before_verify(self):
        fixture = self.promote_setup()
        untracked = self.repo / "untracked-during-promote.txt"
        untracked.write_text("dirty", encoding="utf-8")
        with patch.object(native, "verify") as verifier, \
                patch.dict(os.environ, {"GH_TOKEN": "synthetic-token"}):
            with self.assertRaisesRegex(native.UpdateError, "clean"):
                native.promote(self.repo, "0.1.1", fixture.commit, 726, fixture.directory, fixture.gh,
                               execute=True, confirm="v0.1.1")
            verifier.assert_not_called()
        untracked.unlink()
        tracked = self.repo / "pivot_app/main.py"
        original = tracked.read_bytes()
        tracked.write_bytes(original + b"# uncommitted\n")
        with patch.object(native, "verify") as verifier, \
                patch.dict(os.environ, {"GH_TOKEN": "synthetic-token"}):
            with self.assertRaisesRegex(native.UpdateError, "clean"):
                native.promote(self.repo, "0.1.1", fixture.commit, 726, fixture.directory, fixture.gh,
                               execute=True, confirm="v0.1.1")
            verifier.assert_not_called()
        tracked.write_bytes(original)
        self.git("checkout", "-q", fixture.commit + "~1")
        with patch.object(native, "verify") as verifier, \
                patch.dict(os.environ, {"GH_TOKEN": "synthetic-token"}):
            with self.assertRaisesRegex(native.UpdateError, "exact candidate commit"):
                native.promote(self.repo, "0.1.1", fixture.commit, 726, fixture.directory, fixture.gh,
                               execute=True, confirm="v0.1.1")
            verifier.assert_not_called()
        self.git("checkout", "-q", fixture.commit)
        self.assertEqual(self.mutations(fixture), [])

    def test_promote_dry_run_verifies_and_prints_plan_without_mutation(self):
        fixture = self.promote_setup()
        calls, output = [], StringIO()
        argv = ["pivot_github_native_release.py", "promote", "--repo", str(self.repo),
                "--version", "0.1.1", "--commit", fixture.commit, "--run-id", "726",
                "--directory", str(fixture.directory), "--gh", str(fixture.gh)]
        with patch.object(native, "verify", side_effect=self.verify_seam(calls)), \
                patch.object(sys, "argv", argv), patch.dict(os.environ, {"GH_TOKEN": "synthetic-token"}), \
                redirect_stdout(output):
            native.main()
        self.assertIn("PROMOTION PLAN ONLY", output.getvalue())
        self.assertIn("asset pivot-release.json", output.getvalue())
        self.assertEqual(calls, [{"directory": fixture.directory, "version": "0.1.1",
                                  "released": False, "approved_run": 726}])
        self.assertEqual(self.mutations(fixture), [])
        state = json.loads(fixture.state_path.read_text())
        self.assertEqual([item["tag_name"] for item in state["releases"]], ["v0.1.0"])

    def test_promote_refuses_foundation_only(self):
        _, prior, where = self.successor(change_base=True, declare=True)
        self.build_next(prior, where)
        (where / native.BUNDLE).write_bytes(b"synthetic proof\n")
        fixture = self.empty_gh()
        with patch.object(native, "verify") as verifier, \
                patch.dict(os.environ, {"GH_TOKEN": "synthetic-token"}):
            with self.assertRaisesRegex(native.UpdateError, "foundation-only"):
                native.promote(self.repo, "0.1.1", self.commit, 726, where, fixture.gh,
                               execute=True, confirm="v0.1.1")
            verifier.assert_not_called()
        self.assertEqual(self.mutations(fixture), [])

    def test_promote_refuses_update_baseline(self):
        _, prior, where = self.successor(change_base=True, declare="update-baseline")
        self.build_next(prior, where)
        (where / native.BUNDLE).write_bytes(b"synthetic proof\n")
        fixture = self.empty_gh()
        with patch.object(native, "verify") as verifier, \
                patch.dict(os.environ, {"GH_TOKEN": "synthetic-token"}):
            with self.assertRaisesRegex(native.UpdateError, "only normal candidates"):
                native.promote(self.repo, "0.1.1", self.commit, 726, where, fixture.gh,
                               execute=True, confirm="v0.1.1")
            verifier.assert_not_called()
        self.assertEqual(self.mutations(fixture), [])

    def test_promote_refuses_missing_asset_wrong_digest_and_wrong_run(self):
        fixture = self.promote_setup()
        bundle = (fixture.directory / native.BUNDLE).read_bytes()
        (fixture.directory / native.BUNDLE).unlink()
        with patch.object(native, "verify") as verifier, \
                patch.dict(os.environ, {"GH_TOKEN": "synthetic-token"}):
            with self.assertRaises(native.UpdateError):
                native.promote(self.repo, "0.1.1", fixture.commit, 726, fixture.directory, fixture.gh,
                               execute=True, confirm="v0.1.1")
            verifier.assert_not_called()
        (fixture.directory / native.BUNDLE).write_bytes(bundle)
        source = fixture.directory / fixture.doc["source_name"]
        original = source.read_bytes()
        source.write_bytes(original + b"tampered")
        with patch.object(native, "verify") as verifier, \
                patch.dict(os.environ, {"GH_TOKEN": "synthetic-token"}):
            with self.assertRaises(native.UpdateError):
                native.promote(self.repo, "0.1.1", fixture.commit, 726, fixture.directory, fixture.gh,
                               execute=True, confirm="v0.1.1")
            verifier.assert_not_called()
        source.write_bytes(original)
        def wrong_run(directory, version, gh, *, released, approved_run=None, repo=None):
            if approved_run != 726:
                raise native.UpdateError("同一标签的 Actions 构建批次不唯一或不是独立批准的运行。")
            return native.sha((Path(directory) / native.INDEX).read_bytes())
        with patch.object(native, "verify", side_effect=wrong_run), \
                patch.dict(os.environ, {"GH_TOKEN": "synthetic-token"}):
            with self.assertRaisesRegex(native.UpdateError, "批次"):
                native.promote(self.repo, "0.1.1", fixture.commit, 999, fixture.directory, fixture.gh,
                               execute=True, confirm="v0.1.1")
        self.assertEqual(self.mutations(fixture), [])

    def test_promote_refuses_previous_latest_drift_before_first_mutation(self):
        fixture = self.promote_setup()
        good = fixture.state_path.read_text()
        state = json.loads(good)
        state["releases"][0]["assets"][0]["digest"] = "sha256:" + "0" * 64
        fixture.state_path.write_text(json.dumps(state))
        calls = []
        with patch.object(native, "verify", side_effect=self.verify_seam(calls)), \
                patch.dict(os.environ, {"GH_TOKEN": "synthetic-token"}):
            with self.assertRaisesRegex(native.UpdateError, "proof metadata changed"):
                native.promote(self.repo, "0.1.1", fixture.commit, 726, fixture.directory, fixture.gh,
                               execute=True, confirm="v0.1.1")
        self.assertEqual(self.mutations(fixture), [])
        fixture.state_path.write_text(good)
        fixture.log_path.write_text("")
        def drift(directory, version, gh, *, released, approved_run=None, repo=None):
            current = json.loads(fixture.state_path.read_text())
            previous = dict(current["releases"][0], id=11, tag_name="v0.0.9", name="v0.0.9")
            current["releases"].append(previous)
            current["latest"] = 11
            fixture.state_path.write_text(json.dumps(current))
            return native.sha((Path(directory) / native.INDEX).read_bytes())
        with patch.object(native, "verify", side_effect=drift), \
                patch.dict(os.environ, {"GH_TOKEN": "synthetic-token"}):
            with self.assertRaisesRegex(native.UpdateError, "current Latest"):
                native.promote(self.repo, "0.1.1", fixture.commit, 726, fixture.directory, fixture.gh,
                               execute=True, confirm="v0.1.1")
        self.assertEqual(self.mutations(fixture), [])

    def test_legacy_candidate_uses_only_its_committed_pin(self):
        fixture = self.promote_setup(legacy=True)
        self.assertEqual(native.previous_pin(self.repo, fixture.commit, "0.1.1", fixture.gh), fixture.pin)
        self.assertFalse(self.gh_log(fixture))

    def test_promote_creates_draft_uploads_exact_four_publishes_and_reads_back(self):
        fixture = self.promote_setup()
        calls = []
        with patch.object(native, "verify", side_effect=self.verify_seam(calls)), \
                patch.dict(os.environ, {"GH_TOKEN": "", "GITHUB_TOKEN": "synthetic-token"}):
            checksum, plan, executed = native.promote(
                self.repo, "0.1.1", fixture.commit, 726, fixture.directory, fixture.gh,
                execute=True, confirm="v0.1.1")
        self.assertTrue(executed)
        self.assertEqual(checksum, native.sha((fixture.directory / native.INDEX).read_bytes()))
        self.assertEqual(plan["assets"].keys(), fixture.measured.keys())
        self.assertEqual([call["released"] for call in calls], [False, True])
        self.assertEqual(calls[0]["approved_run"], 726)
        mutations = self.mutations(fixture)
        self.assertEqual([entry[0] for entry in mutations], ["release", "release", "api"])
        self.assertTrue(mutations[2][1].endswith("/releases/11"))
        self.assertIn("PATCH", mutations[2])
        self.assertIn("--draft", mutations[0])
        self.assertIn("--verify-tag", mutations[0])
        self.assertEqual([Path(name).name for name in mutations[1][3:mutations[1].index("--repo")]],
                         sorted(fixture.measured))
        self.assertIn("draft=false", mutations[2])
        self.assertIn("prerelease=false", mutations[2])
        self.assertIn("make_latest=true", mutations[2])
        self.assertFalse(any("--clobber" in entry or "delete" in entry for entry in self.gh_log(fixture)))
        state = json.loads(fixture.state_path.read_text())
        published = [item for item in state["releases"] if item["tag_name"] == "v0.1.1"]
        self.assertEqual(len(published), 1)
        self.assertFalse(published[0]["draft"])
        self.assertFalse(published[0]["prerelease"])
        self.assertTrue(published[0]["immutable"])
        self.assertEqual(state["latest"], published[0]["id"])
        self.assertEqual({asset["name"] for asset in published[0]["assets"]}, set(fixture.measured))
        for asset in published[0]["assets"]:
            size, value = fixture.measured[asset["name"]]
            self.assertEqual((asset["size"], asset["digest"]), (size, "sha256:" + value))

    def test_promote_refuses_existing_draft_or_release_without_deleting(self):
        fixture = self.promote_setup()
        good = json.loads(fixture.state_path.read_text())
        for draft in (True, False):
            state = json.loads(json.dumps(good))
            state["releases"].append({
                "id": 20, "tag_name": "v0.1.1", "name": "v0.1.1", "draft": draft,
                "prerelease": False, "immutable": not draft, "assets": [], "published_at": None,
            })
            fixture.state_path.write_text(json.dumps(state))
            fixture.log_path.write_text("")
            with patch.object(native, "verify", side_effect=self.verify_seam([])), \
                    patch.dict(os.environ, {"GH_TOKEN": "synthetic-token"}):
                with self.assertRaisesRegex(native.UpdateError, "already exists"):
                    native.promote(self.repo, "0.1.1", fixture.commit, 726, fixture.directory, fixture.gh,
                                   execute=True, confirm="v0.1.1")
            self.assertEqual(self.mutations(fixture), [])
            after = json.loads(fixture.state_path.read_text())
            kept = [item for item in after["releases"] if item["tag_name"] == "v0.1.1"]
            self.assertEqual(len(kept), 1)
            self.assertEqual(kept[0]["draft"], draft)

    def test_promote_failure_preserves_draft_and_never_retries(self):
        fixture = self.promote_setup()
        state = json.loads(fixture.state_path.read_text())
        state["fail"] = {"release upload": 1}
        fixture.state_path.write_text(json.dumps(state))
        with patch.object(native, "verify", side_effect=self.verify_seam([])), \
                patch.dict(os.environ, {"GH_TOKEN": "synthetic-token"}):
            with self.assertRaises(native.UpdateError):
                native.promote(self.repo, "0.1.1", fixture.commit, 726, fixture.directory, fixture.gh,
                               execute=True, confirm="v0.1.1")
        log = self.gh_log(fixture)
        self.assertEqual([entry[:2] for entry in log if entry[:2] in (["release", "create"], ["release", "upload"])],
                         [["release", "create"], ["release", "upload"]])
        after = json.loads(fixture.state_path.read_text())
        draft = [item for item in after["releases"] if item["tag_name"] == "v0.1.1"][0]
        self.assertTrue(draft["draft"])
        self.assertEqual(draft["assets"], [])
        before = len(log)
        with patch.object(native, "verify", side_effect=self.verify_seam([])), \
                patch.dict(os.environ, {"GH_TOKEN": "synthetic-token"}):
            with self.assertRaisesRegex(native.UpdateError, "already exists"):
                native.promote(self.repo, "0.1.1", fixture.commit, 726, fixture.directory, fixture.gh,
                               execute=True, confirm="v0.1.1")
        resend = self.gh_log(fixture)[before:]
        self.assertFalse(any(entry[:2] in (["release", "create"], ["release", "upload"], ["release", "edit"],
                                           ["release", "delete"]) for entry in resend))

    def test_gh_login_and_lost_publish_response_are_reconciled_by_reading(self):
        fixture = self.promote_setup()
        state = json.loads(fixture.state_path.read_text()) | {"logged_in": True, "lost_response": True}
        fixture.state_path.write_text(json.dumps(state))
        with patch.object(native, "verify", side_effect=self.verify_seam([])), \
                patch.dict(os.environ, {"GH_TOKEN": "", "GITHUB_TOKEN": ""}):
            self.assertTrue(native.promote(self.repo, "0.1.1", fixture.commit, 726, fixture.directory, fixture.gh,
                                           execute=True, confirm="v0.1.1")[2])
        self.assertEqual(sum("PATCH" in entry for entry in self.gh_log(fixture)), 1)

    def test_rerun_during_upload_leaves_draft_unpublished(self):
        fixture = self.promote_setup()
        state = json.loads(fixture.state_path.read_text()) | {"attempt": 2, "logged_in": True}
        fixture.state_path.write_text(json.dumps(state))
        with patch.object(native, "verify", side_effect=self.verify_seam([])), self.assertRaises(bootstrap.Blocked):
            native.promote(self.repo, "0.1.1", fixture.commit, 726, fixture.directory, fixture.gh,
                           execute=True, confirm="v0.1.1")
        self.assertFalse(any("PATCH" in entry for entry in self.gh_log(fixture)))

    def test_promote_post_publish_readback_failure_never_republishes(self):
        fixture = self.promote_setup()
        def fail_readback(directory, version, gh, *, released, approved_run=None, repo=None):
            if released:
                raise native.UpdateError("published asset readback failed")
            return native.sha((Path(directory) / native.INDEX).read_bytes())
        with patch.object(native, "verify", side_effect=fail_readback), \
                patch.dict(os.environ, {"GH_TOKEN": "synthetic-token"}):
            with self.assertRaisesRegex(native.UpdateError, "published asset readback failed"):
                native.promote(self.repo, "0.1.1", fixture.commit, 726, fixture.directory, fixture.gh,
                               execute=True, confirm="v0.1.1")
        published = [item for item in json.loads(fixture.state_path.read_text())["releases"]
                     if item["tag_name"] == "v0.1.1"]
        self.assertEqual(len(published), 1)
        self.assertFalse(published[0]["draft"])
        before = len(self.gh_log(fixture))
        with patch.object(native, "verify", side_effect=self.verify_seam([])), \
                patch.dict(os.environ, {"GH_TOKEN": "synthetic-token"}):
            with self.assertRaisesRegex(native.UpdateError, "already exists"):
                native.promote(self.repo, "0.1.1", fixture.commit, 726, fixture.directory, fixture.gh,
                               execute=True, confirm="v0.1.1")
        resend = self.gh_log(fixture)[before:]
        self.assertFalse(any(entry[:2] in (["release", "create"], ["release", "upload"], ["release", "edit"])
                             for entry in resend))

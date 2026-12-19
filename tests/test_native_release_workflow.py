"""Offline tests of the real workflow gates. Fixtures never sign or authorize a release."""
import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / "packaging/release/workflows/tag-candidate.yml"
BODY = WORKFLOW.read_text()
SPEC = yaml.load(BODY, Loader=yaml.BaseLoader)
ATTEST = SPEC["jobs"]["attest"]
SHA = "1" * 40
TREE = "2" * 40
INDEX = {
    "v": 1, "source": "github-immutable-v1", "repository": "Frankly666/pivot-agent-console",
    "repository_id": 1487027785, "tag": "v0.1.0", "version": "0.1.0", "commit": SHA,
    "tree": TREE, "source_name": "pivot-0.1.0-linux-amd64-source.tar",
    "source_sha256": "3" * 64,
    "manifest": {"build_id": SHA, "version": "0.1.0", "archive_sha256": "4" * 64},
}


def canonical(doc):
    return json.dumps(doc, separators=(",", ":"), sort_keys=True).encode("ascii")


class NativeReleaseWorkflow(unittest.TestCase):
    def test_active_workflow_is_identical_and_preserves_three_artifacts(self):
        self.assertEqual(WORKFLOW.read_bytes(), (ROOT / ".github/workflows/tag-candidate.yml").read_bytes())
        names = [s["with"]["name"].split("-" + "$")[0]
                 for job in SPEC["jobs"].values() for s in job["steps"]
                 if s.get("uses", "").startswith("actions/upload-artifact@")]
        self.assertEqual(names, ["pivot-payloads", "pivot-index", "pivot-proof"])

    def test_protected_tag_only_and_grants_are_separated(self):
        self.assertEqual(SPEC["on"], {"push": {"tags": ["v*"]}})
        self.assertEqual(SPEC["permissions"], {"contents": "read"})
        self.assertEqual(set(SPEC["jobs"]), {"build", "attest"})
        build = SPEC["jobs"]["build"]
        self.assertNotIn("permissions", build)
        self.assertEqual(ATTEST["permissions"], {"contents": "read", "id-token": "write", "attestations": "write"})
        self.assertEqual(ATTEST["needs"], "build")
        self.assertIn("needs.build.outputs.attempt == github.run_attempt", ATTEST["if"])
        for key in ("github.event.created", "!github.event.deleted", "!github.event.forced"):
            self.assertIn(key, build["if"])
        for job in (build, ATTEST):
            self.assertEqual(job["runs-on"], "ubuntu-24.04")
            for condition in ("github.ref_protected", "github.repository_id == '1487027785'", "github.ref_type == 'tag'"):
                self.assertIn(condition, job["if"])
            for step in job["steps"]:
                if "uses" in step:
                    self.assertRegex(step["uses"], r"^actions/[\w-]+@[a-f0-9]{40}$")
                if "run" in step:
                    self.assertNotIn("$" + "{{", step["run"])
                    subprocess.run(["bash", "-n"], input=step["run"], text=True, check=True)
        for blocked in ("secrets.", "contents: write", "pull_request", "workflow_dispatch",
                        "gh release", "git push", "artifact-metadata:", "self-hosted"):
            self.assertNotIn(blocked, BODY)
        self.assertIn("git cat-file -t", BODY)
        self.assertIn("git cat-file tag", BODY)
        self.assertIn("persist-credentials: false", BODY)
        self.assertIn("--require-hashes", BODY)
        self.assertIn("pivot_github_native_release.py build", BODY)
        for name in ("CI_PYTHON", "RUNTIME_PYTHON", "FRONTEND"):
            self.assertIn("vars.PIVOT_" + name + "_LOCK_SHA256", BODY)

    def test_no_checkout_or_script_from_build_in_privileged_job(self):
        steps = ATTEST["steps"]
        actions = [s["uses"].split("@")[0] for s in steps if "uses" in s]
        self.assertEqual(actions, ["actions/download-artifact", "actions/attest", "actions/upload-artifact"])
        self.assertEqual(steps[1]["with"]["digest-mismatch"], "error")
        self.assertIn("needs.build.outputs.index_id", steps[1]["with"]["artifact-ids"])
        self.assertEqual(steps[3]["with"], {"subject-path": "$" + "{{ runner.temp }}/index/pivot-release.json",
                                             "create-storage-record": "false", "push-to-registry": "false"})
        self.assertEqual(steps[5]["with"]["path"], "$" + "{{ runner.temp }}/pivot-release.jsonl")
        for step in steps:
            self.assertNotRegex(step.get("run", ""), r"\b(?:npm|pip|curl|wget|eval|source |git )\b|scripts/")

    def run_gate(self, step, root, ok, **env):
        params = {"PATH": "/usr/local/bin:/usr/bin:/bin", "RUNNER_TEMP": str(root),
                  "KIND": "normal", "GITHUB_REF_NAME": "v0.1.0", "GITHUB_SHA": SHA, "TREE_SHA": TREE,
                  "INDEX_SHA": hashlib.sha256(canonical(INDEX)).hexdigest(), **env}
        proc = subprocess.run(["bash", "-c", ATTEST["steps"][step]["run"]], env=params,
                              cwd=root, capture_output=True, text=True)
        self.assertEqual(proc.returncode == 0, ok, proc.stderr)

    def test_index_gate_refuses_wrong_repo_tag_tree_or_modified_payload(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "index/pivot-release.json"
            target.parent.mkdir()
            target.write_bytes(canonical(INDEX))
            self.run_gate(2, root, True)
            self.run_gate(2, root, True, KIND="update-baseline")
            target.write_bytes(canonical(INDEX | {"source": "github-foundation-only-v1"}))
            self.run_gate(2, root, False, KIND="update-baseline",
                          INDEX_SHA=hashlib.sha256(target.read_bytes()).hexdigest())
            target.write_bytes(canonical(INDEX))
            self.run_gate(2, root, False, INDEX_SHA="0" * 64)
            self.run_gate(2, root, False, TREE_SHA="0" * 40)
            for modified in ({"repository_id": 1}, {"tag": "v0.1.1"}, {"commit": "2" * 40},
                             {"source_name": "../other.tar"}, {"source": "other"}):
                raw = canonical(INDEX | modified)
                target.write_bytes(raw)
                self.run_gate(2, root, False, INDEX_SHA=hashlib.sha256(raw).hexdigest())
            target.write_bytes(canonical(INDEX))
            (target.parent / "extra").touch()
            self.run_gate(2, root, False)

    def test_tag_gate_classifies_declarations_and_rejects_mutual_exclusion(self):
        step = SPEC["jobs"]["build"]["steps"][2]["run"]
        snippet = step[step.index("cold=false"):step.index("for pin in")]
        cases = [
            ({}, True, "kind=normal\n"),
            ({"foundation-only": b"foundation-only\n"}, True, "kind=foundation-only\n"),
            ({"update-baseline": b"update-baseline\n"}, True, "kind=update-baseline\n"),
            ({"foundation-only": b"foundation-only\n", "update-baseline": b"update-baseline\n"}, False, ""),
            ({"update-baseline": b"wrong\n"}, False, ""),
        ]
        for files, ok, expected in cases:
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                repo = root / "repo"
                declarations = repo / "packaging/release"
                declarations.mkdir(parents=True)
                for name, raw in files.items():
                    (declarations / name).write_bytes(raw)
                subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
                subprocess.run(["git", "-C", str(repo), "config", "user.name", "Fixture"], check=True)
                subprocess.run(["git", "-C", str(repo), "config", "user.email", "fixture@example.invalid"],
                               check=True)
                subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
                subprocess.run(["git", "-C", str(repo), "-c", "commit.gpgsign=false",
                                "commit", "-q", "--allow-empty", "-m", "fixture"], check=True)
                sha = subprocess.check_output(
                    ["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
                output = root / "github-output"
                output.write_text("", encoding="utf-8")
                proc = subprocess.run(
                    ["bash", "-euo", "pipefail", "-c", snippet], cwd=repo,
                    env=dict(os.environ, GITHUB_SHA=sha, GITHUB_OUTPUT=str(output)),
                    capture_output=True, text=True)
                self.assertEqual(proc.returncode == 0, ok, proc.stderr)
                self.assertEqual(output.read_text(encoding="utf-8"), expected)

    def test_bundle_gate_binds_single_subject_and_rejects_duplicates(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proof = root / "example.json"
            digest = hashlib.sha256(canonical(INDEX)).hexdigest()
            good = {"name": "pivot-release.json", "digest": {"sha256": digest}}
            for subjects in ([good, good], [good | {"name": "other"}], [good | {"digest": {}}], [good]):
                statement = {"predicateType": "https://slsa.dev/provenance/v1", "subject": subjects}
                encoded = base64.b64encode(canonical(statement)).decode("ascii")
                proof.write_bytes(canonical({"dsseEnvelope": {"payload": encoded}}))
                self.run_gate(4, root, subjects == [good], PROOF_PATH=str(proof))
            self.assertEqual((root / "pivot-release.jsonl").read_bytes(), proof.read_bytes() + b"\n")

    def test_first_release_requires_positive_evidence_not_a_missing_latest(self):
        gates = SPEC["jobs"]["build"]["steps"]
        self.assertEqual(gates[1]["name"], "Require the tagged commit to be accepted on main")
        self.assertIn("check_main_acceptance.py --commit", gates[1]["run"])
        self.assertLess(
            next(i for i, step in enumerate(gates) if step.get("name") == gates[1]["name"]),
            next(i for i, step in enumerate(gates) if str(step.get("uses", "")).startswith("actions/setup-python")),
        )
        self.assertEqual(gates[3]["if"], "github.ref_name == 'v0.1.0'")
        self.assertIn("test ! -e packaging/release/native-previous.json", gates[2]["run"])
        self.assertEqual(gates[3]["env"], {"READ_TOKEN": "$" + "{{ github.token }}"})
        self.assertEqual(gates[5]["if"], "github.ref_name != 'v0.1.0'")
        self.assertEqual(gates[5]["env"], {"GH_TOKEN": "$" + "{{ github.token }}"})
        self.assertIn("check_previous_release.py verify", gates[5]["run"])
        self.assertIn("--previous-index", BODY)
        self.assertIn("check_previous_release.py sequence", BODY)
        self.assertNotIn("github.token", json.dumps(gates[6:]))
        self.assertNotIn("github.token", json.dumps(ATTEST))
        # Exercise the template's Python offline with no credentials or HTTP connection.
        from unittest.mock import patch
        code = gates[3]["run"].split("<<'PY'\n", 1)[1].split("\nPY", 1)[0]
        repo = {"id": 1487027785, "full_name": "Frankly666/pivot-agent-console",
                "visibility": "public", "archived": False}
        item = {"tag_name": "v0.0.6", "prerelease": True, "draft": False}
        for status, pages, releases, ok in (
            (200, None, [item], True), (404, None, [], False), (200, "next", [], False),
            (200, None, [item] * 100, False),
            (200, None, [item | {"prerelease": False}], False),
            (200, None, [item | {"draft": True}], False),
            (200, None, [item | {"tag_name": "v0.1.0"}], False),
        ):
            with patch("http.client.HTTPSConnection") as endpoint, patch.dict("os.environ", {"READ_TOKEN": "fixture"}):
                reply = endpoint.return_value.getresponse.return_value
                reply.status = status
                reply.getheader.return_value = pages
                reply.read.side_effect = [canonical(repo), canonical(releases)]
                if ok:
                    exec(code, {})
                    self.assertEqual(endpoint.call_count, 2)
                    endpoint.assert_called_with("api.github.com", timeout=20)
                else:
                    with self.assertRaises(SystemExit):
                        exec(code, {})

    def test_successor_requires_a_verified_monotone_predecessor_and_both_pins(self):
        import importlib.util
        from unittest.mock import Mock
        from pivot_release_update.manifest import UpdateError
        spec = importlib.util.spec_from_file_location("previous", ROOT / "packaging/release/check_previous_release.py")
        previous = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(previous)
        files = {"pivot-release.json": canonical(INDEX | {"sequence": 1}), "pivot-release.jsonl": b"proof\n"}
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            for name, raw in files.items():
                (directory / name).write_bytes(raw)
            pin = previous.pin_for(directory)
            from scripts.pivot_github_native_release import tag_message, tag_pin
            message = tag_message("v0.1.1", pin)
            self.assertEqual(tag_pin(message + "\n", "0.1.1", TREE), pin)
            for bad in (message.splitlines()[0], message + "x", message.replace("v0.1.1", "v0.1.2")):
                with self.assertRaises(UpdateError):
                    tag_pin(bad, "0.1.1", TREE)
            for version, commit in (("0.1.0", TREE), ("0.0.9", TREE), ("0.1.1", SHA)):
                with self.assertRaises(UpdateError):
                    tag_pin(tag_message("v" + version, pin), version, commit)
            self.assertEqual(previous.bound_sequence(directory, pin), 2)
            for name, raw in files.items():
                (directory / name).write_bytes(raw + b" ")
                with self.assertRaises(UpdateError):
                    previous.bound_sequence(directory, pin)
                (directory / name).write_bytes(raw)
            github = Mock()
            assets = [{"name": name, "state": "uploaded", "size": len(raw),
                       "digest": "sha256:" + previous.sha(raw),
                       "browser_download_url": f"https://github.com/{previous.REPOSITORY}/releases/download/v0.1.0/{name}"}
                      for name, raw in files.items()] + [{"name": "cold.tar"}, {"name": "update.tar"}]
            release = dict(tag_name="v0.1.0", immutable=True, prerelease=False, draft=False, assets=assets)
            download = Mock()
            for change in ({"immutable": False}, {"tag_name": "v0.0.9"}, {"draft": True}, {"prerelease": True},
                           {"assets": assets[:3]}, {"assets": [assets[0] | {"digest": "wrong"}, *assets[1:]]}):
                github.api.return_value = release | change
                with self.assertRaises(UpdateError):
                    previous.fetch(pin, directory, github, download)
            download.assert_not_called()
            github.api.return_value = release
            previous.fetch(pin, directory, github, download)
            self.assertEqual(download.call_count, 2)
            github.api.assert_called_with("/releases/latest")

    def test_cold_gate_requires_declared_kind_batch_predecessor_and_no_web_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "index/pivot-release.json"
            target.parent.mkdir()
            cold = {k: v for k, v in INDEX.items() if k != "manifest"}
            cold.update(source="github-foundation-only-v1", run_id=7, run_attempt=1, sequence=2,
                        source_size=42, previous_index_sha256="5"*64, schema="0003", worker_protocol=1,
                        published_at="2026-01-01T00:00:00Z", foundation={"v": 1, "base_sha256": "6"*64})
            env = dict(GITHUB_RUN_ID="7", GITHUB_RUN_ATTEMPT="1", PREVIOUS_SHA="5"*64, KIND="foundation-only")
            for overrides, good in (({}, True), ({"run_id": 8}, False), ({"run_attempt": 2}, False),
                                    ({"previous_index_sha256": "4"*64}, False),
                                    ({"schema": "0004"}, False), ({"manifest": INDEX["manifest"]}, False)):
                raw = canonical(cold | overrides)
                target.write_bytes(raw)
                self.run_gate(2, root, good, INDEX_SHA=hashlib.sha256(raw).hexdigest(), **env)
            target.write_bytes(canonical(cold))
            self.run_gate(2, root, False, INDEX_SHA=hashlib.sha256(canonical(cold)).hexdigest(), KIND="normal")

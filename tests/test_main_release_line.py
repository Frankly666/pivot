"""Main is the only release line. These tests do not create a tag or contact GitHub."""
import importlib.util
from pathlib import Path
import subprocess
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("main_gate", ROOT / "packaging/release/check_main_acceptance.py")
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)
CHECK, Refusal, accepted = gate.CHECK, gate.Refusal, gate.accepted
SHA = "a" * 40
OTHER = "b" * 40


def compare(status, base=SHA):
    return {"status": status, "merge_base_commit": {"sha": base}}


def checks(*runs, total=None):
    return {"total_count": len(runs) if total is None else total, "check_runs": list(runs)}


def run(name=CHECK, conclusion="success", head=SHA, check_id=10, status="completed"):
    return {"id": check_id, "name": name, "conclusion": conclusion, "head_sha": head, "status": status}


class MainAcceptance(unittest.TestCase):
    def fetch(self, compare_doc, runs_doc):
        def fetch(path, token):
            self.assertEqual(token, "read-only")
            if "/compare/" in path:
                self.assertIn(f"/{SHA}...main", path)
                return compare_doc
            self.assertIn("/check-runs?", path)
            self.assertIn("Main%20release%20line", path)
            return runs_doc
        return fetch

    def test_accepts_main_tip_and_ancestor_after_successful_check(self):
        for status in ("identical", "ahead"):
            with self.subTest(status=status):
                result = accepted(SHA, "read-only", self.fetch(compare(status), checks(run(check_id=3), run(check_id=9))))
                self.assertEqual(result, 9)

    def test_refuses_commit_that_is_not_on_main(self):
        for status, base in (("diverged", OTHER), ("behind", SHA), ("ahead", OTHER), ("identical", OTHER)):
            with self.subTest(status=status, base=base):
                with self.assertRaisesRegex(Refusal, "not on main"):
                    accepted(SHA, "read-only", self.fetch(compare(status, base), checks(run())))

    def test_refuses_missing_failed_or_mismatched_check(self):
        cases = (
            checks(),
            checks(run(conclusion="failure", check_id=4)),
            checks(run(conclusion="success", check_id=2), run(conclusion="failure", check_id=8)),
            checks(run(head=OTHER)),
            checks(run(name="Other check")),
            checks(run(status="queued", conclusion=None)),
            checks(run(), total=2),
        )
        for document in cases:
            with self.subTest(document=document):
                with self.assertRaises(Refusal):
                    accepted(SHA, "read-only", self.fetch(compare("identical"), document))

    def test_refuses_a_commit_that_does_not_match_the_accepted_sha(self):
        with self.assertRaisesRegex(Refusal, "full SHA"):
            accepted(SHA[:-1], "read-only", self.fetch(compare("identical"), checks(run())))


class MainWorkflow(unittest.TestCase):
    def test_main_workflow_is_read_only_and_matches_the_tag_template(self):
        active = ROOT / ".github/workflows/tag-candidate.yml"
        template = ROOT / "packaging/release/workflows/tag-candidate.yml"
        self.assertEqual(active.read_bytes(), template.read_bytes())
        workflow = yaml.load((ROOT / ".github/workflows/main-release-line.yml").read_text(), Loader=yaml.BaseLoader)
        self.assertEqual(workflow["on"], {"pull_request": {"branches": ["main"]}, "push": {"branches": ["main"]}})
        self.assertEqual(workflow["permissions"], {"contents": "read"})
        job = workflow["jobs"]["release-line"]
        self.assertEqual(job["name"], CHECK)
        self.assertNotIn("id-token", workflow["permissions"])
        text = (ROOT / ".github/workflows/main-release-line.yml").read_text()
        for blocked in ("contents: write", "actions/attest", "git tag", "git push", "gh release"):
            self.assertNotIn(blocked, text)
        for step in job["steps"]:
            if "run" in step:
                subprocess.run(["bash", "-n"], input=step["run"], text=True, check=True)


if __name__ == "__main__":
    unittest.main()

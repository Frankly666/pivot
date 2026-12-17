"""No network: use a local Git source and intercept only fetch and package/build processes."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import source_update_stage as stage


def git(root, *args):
    return subprocess.check_output(
        ["git", "-C", str(root), "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
         "-c", "core.hooksPath=/dev/null", *args],
        env=dict(PATH=os.defpath, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull),
        stderr=subprocess.DEVNULL, text=True,
    ).strip()


def build_result(web):
    dest = web / "dist"
    (dest / "assets").mkdir(parents=True)
    (dest / "assets/main.js").write_bytes(b"console.log(2)")
    (dest / "index.html").write_bytes(b'<script type="module" src="/pivot2/assets/main.js"></script>')


class StageTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.slots = self.base / "slots"
        self.slots.mkdir(mode=0o700)
        self.old = self.base / "current"
        self.new = self.base / "fixture"
        self.old.mkdir()
        git(self.old, "init", "--template=")
        for rel in ("pyproject.toml", "alembic.ini", "migrations/one.py", "frontend/package.json",
                    "frontend/vite.config.ts", ".gitignore", "frontend/package-lock.json", "pivot_app/main.py"):
            path = self.old / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("")
        (self.old / "frontend/package-lock.json").write_text('{"lockfileVersion":3,"packages":{}}')
        (self.old / ".gitignore").write_text("dist/\n")
        self.commit(self.old, "old")
        shutil.copytree(self.old, self.new)
        (self.new / "pivot_app/main.py").write_text("version = 2")
        self.target = self.commit(self.new, "new")
        git(self.new, "tag", "-a", "v1.1.0", "-m", "release")
        p = patch.object(stage, "_fetch", side_effect=self.local_fetch)
        self.fetch = p.start()
        self.addCleanup(p.stop)
        if os.geteuid() == 0:
            p = patch.object(stage.os, "geteuid", return_value=1001)
            p.start()
            self.addCleanup(p.stop)

    @staticmethod
    def commit(root, msg):
        git(root, "add", ".")
        git(root, "commit", "-m", msg)
        return git(root, "rev-parse", "HEAD")

    def local_fetch(self, root, tag):
        git(root, "clone", "--no-checkout", "--no-local", str(self.new), ".")
        git(root, "remote", "set-url", "origin", stage._ORIGIN)

    def run_stage(self, tag="v1.1.0", commit=None):
        return stage.stage_release(current_root=self.old, slots=self.slots, tag=tag, commit=commit or self.target)

    def test_real_checkout_and_assets_do_not_touch_current_or_existing_slots(self):
        def fixture_build(root):
            build_result(root / "frontend")
        with patch.object(stage, "_build", side_effect=fixture_build):
            first, pin = self.run_stage()
            second, again = self.run_stage()
        self.assertNotEqual(first, second)
        self.assertEqual(pin, again)
        self.assertEqual(git(first, "rev-parse", "HEAD"), self.target)
        self.assertEqual(stage.source_service.assets(first, pin)[1], "/pivot2/assets/main.js")
        self.assertEqual((self.old / "pivot_app/main.py").read_text(), "")
        self.assertFalse((self.old / "frontend/dist").exists())

    def test_invalid_tag_sha_and_nonprivate_directory_never_fetch(self):
        for tag, sha in [("v1.1.0/../", self.target), ("v1.1.0", "abcd"), ("-h", self.target)]:
            with self.assertRaises(ValueError):
                self.run_stage(tag, sha)
        self.slots.chmod(0o755)
        with self.assertRaises(ValueError):
            self.run_stage()
        self.fetch.assert_not_called()

    def test_tag_mismatch_and_dependency_or_schema_drift_never_build(self):
        with patch.object(stage, "_build") as build:
            with self.assertRaises(ValueError):
                self.run_stage(commit="b" * 40)
            for rel in stage._PINNED:
                name = "migrations/one.py" if rel == "migrations" else rel
                p = self.new / name
                p.write_text("changed")
                git(self.new, "tag", "-d", "v1.1.0")
                self.target = self.commit(self.new, name)
                git(self.new, "tag", "-a", "v1.1.0", "-m", "changed")
                with self.assertRaisesRegex(ValueError, "managed upgrade"):
                    self.run_stage()
                git(self.new, "revert", "--no-edit", self.target)
            build.assert_not_called()
        self.assertEqual(list(self.slots.iterdir()), [])

    def test_link_is_rejected_before_checkout_and_build_failure_cleans_private_scratch_only(self):
        kept = self.slots / "keep"
        kept.touch()
        with patch.object(stage, "_build", side_effect=RuntimeError("build failed")):
            with self.assertRaisesRegex(RuntimeError, "build failed"):
                self.run_stage()
            (self.new / "redirect").symlink_to(self.old)
            self.target = self.commit(self.new, "disallow links")
            git(self.new, "tag", "-a", "v1.2.0", "-m", "link")
            with self.assertRaisesRegex(ValueError, "Unsupported links"):
                self.run_stage(tag="v1.2.0")
        self.assertEqual(list(self.slots.iterdir()), [kept])

    def test_only_credential_free_egress_for_download(self):
        with patch.dict(os.environ, {"HTTPS_PROXY": "http://fixture@proxy.invalid:8080"}, clear=True):
            with self.assertRaises(ValueError):
                stage._transport(npm=True)
        with patch.dict(os.environ, {"HTTPS_PROXY": "http://proxy.invalid:8080", "TOKEN": "unused"}, clear=True):
            self.assertEqual(stage._transport(npm=False), {"HTTPS_PROXY": "http://proxy.invalid:8080"})

    def test_build_clean_environment_locked_ci_without_shell_and_no_source_mutation(self):
        commands = []

        def run(cmd, **kwargs):
            commands.append(cmd)
            self.assertNotIn("PIVOT_DATABASE_URL", kwargs["env"])
            self.assertEqual(kwargs["env"]["NPM_CONFIG_REGISTRY"], "https://registry.npmjs.org/")
            self.assertFalse(kwargs.get("shell"))
            self.assertNotEqual(kwargs["cwd"], self.new / "frontend")
            if cmd[0] == "node":
                self.assertNotIn("HTTPS_PROXY", kwargs["env"])
                self.assertNotIn("NODE_EXTRA_CA_CERTS", kwargs["env"])
            if "build" in cmd:
                build_result(kwargs["cwd"])

        with patch.dict(os.environ, {"PIVOT_DATABASE_URL": "test-only", "PATH": os.defpath}, clear=True), \
                patch.object(stage.subprocess, "run", run):
            stage._build(self.new)
        self.assertEqual(commands[0][1], "ci")
        self.assertIn("--ignore-scripts", commands[0])
        self.assertEqual(commands[1][1:], ["node_modules/vite/bin/vite.js", "build"])
        self.assertTrue((self.new / "frontend/dist/index.html").is_file())
        self.assertFalse((self.new / "frontend/node_modules").exists())

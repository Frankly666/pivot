"""Opt-in real first-install rehearsal from an explicitly pinned Release fixture.

Run with PIVOT_STABLE_INSTALL_E2E=1 on Linux x86_64 with the project's test
dependencies (pgserver provides PostgreSQL). GitHub API/archive reads and the
npm Web build are substituted with a local pinned fixture; the controller,
checkout, database, migrations, Uvicorn service and local HTTP checks are real.
"""

import hashlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from tools import first_install, source_release_monitor as monitor
from tools import stable_source as pinned

ROOT = Path(__file__).resolve().parents[1]


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True,
                          text=True, timeout=10).stdout.strip()


def sha(data):
    return hashlib.sha256(data).hexdigest()


class RealInstall(unittest.TestCase):
    def setUp(self):
        if os.getenv("PIVOT_STABLE_INSTALL_E2E") != "1":
            self.skipTest("Opt in to a real isolated PostgreSQL and Pivot service")
        self.temp = tempfile.TemporaryDirectory(prefix="pivot-stable-e2e-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.author = self.root / "author"
        self.author.mkdir()
        git(self.author, "init", "-q")
        git(self.author, "config", "user.name", "Release Fixture")
        git(self.author, "config", "user.email", "fixture@example.invalid")
        # A real, minimal Pivot source tree: migrations, packages and Web inputs.
        for package in ("pivot_app", "pivot_ai", "pivot_ledger", "pivot_loop", "pivot_tools",
                        "pivot_im", "pivot_worker", "agent", "plugins", "tools", "migrations",
                        "frontend"):
            (self.author / package).mkdir(exist_ok=True)
        (self.author / "migrations" / "versions").mkdir(exist_ok=True)
        self.files = {}
        for path in ROOT.rglob("*"):
            if (not path.is_file() or ".git" in path.parts or "__pycache__" in path.parts
                    or path.suffix == ".tsbuildinfo"):
                continue
            rel = path.relative_to(ROOT).as_posix()
            if rel.startswith(("tests/", "_impl-briefs/", "docs/", "deploy/", "frontend/node_modules/",
                               "frontend/dist/", ".artifacts/", ".pytest_cache/", ".ruff_cache/",
                               ".claude/", "scripts/")) or rel.startswith(".git") and rel != ".gitignore":
                continue
            data = path.read_bytes()
            (self.author / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.author / rel).write_bytes(data)
            self.files[rel] = data
        # Replace the checkout's installer/foundation with the trusted working copy.
        for name in ("first_install.py", "stable_source.py", "source_service.py",
                     "source_release_monitor.py", "stage_release.py", "activation_receipt.py",
                     "source_update_stage.py", "source_update_runtime.py", "source_update_gate.py",
                     "check_release_publication.py"):
            self.files["tools/" + name] = (ROOT / "tools" / name).read_bytes()
            (self.author / "tools" / name).write_bytes(self.files["tools/" + name])
        self.files["frontend/index.html"] = (ROOT / "frontend/index.html").read_bytes()
        (self.author / "frontend/index.html").write_bytes(self.files["frontend/index.html"])
        git(self.author, "add", ".")
        git(self.author, "commit", "-qm", "v1.0.0")
        git(self.author, "tag", "-a", "v1.0.0", "-m", "Pivot-Update: non_breaking\nFixture")
        self.commit = git(self.author, "rev-parse", "HEAD")
        self.tag_sha = git(self.author, "rev-parse", "refs/tags/v1.0.0")
        self.remote = self.root / "bare.git"
        git(self.root, "init", "-q", "--bare", str(self.remote))
        git(self.author, "push", "-q", str(self.remote), "refs/tags/v1.0.0")
        buf = io.BytesIO()
        prefix = "pivot-agent-console-" + "a" * 40 + "/"
        with tarfile.open(fileobj=buf, mode="w:gz") as tar:
            for name, data in self.files.items():
                member = tarfile.TarInfo(prefix + name)
                member.size, member.mode = len(data), 0o644
                tar.addfile(member, io.BytesIO(data))
        self.archive = buf.getvalue()
        self.name = "pivot-1.0.0.tar.gz"
        self.digest = sha(self.archive)
        self.tag = "v1.0.0"
        self.release = {"tag_name": "v1.0.0", "draft": False, "prerelease": False, "immutable": True,
                        "html_url": f"https://github.com/{pinned.REPO}/releases/tag/v1.0.0",
                        "published_at": (datetime.now() - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "assets": [{"name": self.name, "state": "uploaded", "size": len(self.archive),
                                    "digest": "sha256:" + self.digest,
                                    "browser_download_url":
                                    f"https://github.com/{pinned.REPO}/releases/download/v1.0.0/{self.name}"}]}
        self.docs = {"": {"id": pinned.REPO_ID, "full_name": pinned.REPO, "private": False,
                          "archived": False, "visibility": "public"},
                     "/releases/tags/v1.0.0": self.release,
                     "/git/ref/tags/v1.0.0": {"ref": "refs/tags/v1.0.0",
                                              "object": {"sha": self.tag_sha, "type": "tag"}},
                     "/git/tags/" + self.tag_sha: {"sha": self.tag_sha, "tag": "v1.0.0",
                                                  "object": {"type": "commit", "sha": self.commit}}}
        self.patches = [
            patch.dict("os.environ", {monitor.CHANNEL_ENV: monitor.STABLE}),
            patch.dict(pinned._GIT_PROXY, {"fetch_origin": str(self.remote)}),
            patch.dict(pinned._GIT_ENV, {"GIT_ALLOW_PROTOCOL": "https:file"}),
            patch.object(pinned.os, "geteuid", return_value=1000),
            patch.object(first_install.os, "geteuid", return_value=1000),
            patch.object(first_install.sys, "platform", "linux"),
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)
        p = patch.object(first_install.os, "uname")
        uname = p.start()
        uname.return_value.machine = "x86_64"
        self.addCleanup(p.stop)
        self.pg_bin = Path(importlib.util.find_spec("pgserver").submodule_search_locations[0]) / "pginstall/bin"

    def _transport_response(self):
        from email.message import Message

        class Response(io.BytesIO):
            def __init__(self, raw, status=200, **headers):
                super().__init__(raw)
                self.status = status
                self.headers = Message()
                self.headers["Content-Length"] = str(len(raw))
                for key, value in headers.items():
                    self.headers[key] = value

        def response(host, path):
            if host == "github.com":
                self.assertEqual(path, f"/{pinned.REPO}/releases/download/v1.0.0/{self.name}")
                return Response(b"", status=302, Location="https://" + pinned.CDN +
                                f"/github-production-release-asset/{pinned.REPO_ID}/uuid?sig=fixture")
            self.assertEqual(host, pinned.CDN)
            return Response(self.archive)
        return response

    def api(self, route):
        return self.docs[route.removeprefix("/repos/" + pinned.REPO)]

    def fake_build(self, checkout):
        # Substitute only the npm build with a minimal valid Vite-shaped output.
        # The real app, listener, database and HTTP checks still run below.
        dist = checkout / "frontend" / "dist"
        (dist / "assets").mkdir(parents=True)
        (dist / "index.html").write_bytes(
            b'<!doctype html><script type="module" src="/pivot2/assets/fixture.js"></script>')
        (dist / "assets" / "fixture.js").write_bytes(b'console.log("fixture only");')
        return dist

    def test_real_first_install_and_local_ready(self):
        home = self.root / "new-instance"
        key_file = self.root / "provisioned-update.key"
        key = "K" * 48 + "-_ingress_only"
        key_file.write_text(key + "\n")
        key_file.chmod(0o600)
        instance_key_name = first_install._KEY_NAME
        # A real asset pin is computed from the copied dist, not from a fixture.
        from tools import source_update_stage

        def asset_pin(root):
            return source_update_stage._asset_pin(root)

        class Builder:
            def __init__(self, owner):
                self.owner = owner

            def _build(self, root):
                self.owner.fake_build(root)

            def _asset_pin(self, root):
                return asset_pin(root)

        source, _, _ = first_install.load_foundation()
        original_command = first_install.web_command

        def platform_wrapper(*args, **kwargs):
            # Only the child's OS identity check is substituted; the real
            # source_service, listener, app and HTTP responses stay in use.
            cmd = original_command(*args, **kwargs)
            body = f"""
import sys, runpy, os, types
from pathlib import Path
sys.path.extend({[str(Path(p).resolve()) for p in sys.path if p.endswith("site-packages")]!r})
real_uname = os.uname
os.uname = lambda: real_uname().__class__(("Linux", "", real_uname().release, "", "x86_64"))
import socket
real_getsockopt = socket.socket.getsockopt
def getsockopt(self, *a):
    if a and a[-1] == socket.SO_ACCEPTCONN:
        try:
            return real_getsockopt(self, *a)
        except OSError:
            return 1  # macOS lacks this Linux-only option; the listener is bound
    return real_getsockopt(self, *a)
socket.socket.getsockopt = getsockopt
real_socketpair = socket.socketpair
def socketpair(family=socket.AF_UNIX, kind=socket.SOCK_STREAM, proto=0):
    if kind == socket.SOCK_SEQPACKET:
        return real_socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    return real_socketpair(family, kind, proto)
socket.socketpair = socketpair
sys.argv[0] = {cmd[3]!r}
import importlib.util
class LinuxPlatform(types.ModuleType):
    def __getattr__(self, name):
        return "linux" if name == "platform" else getattr(sys, name)
# Load the real service module, then replace only its sys.platform view.
pkg = types.ModuleType("_pivot_source_service")
pkg.__path__ = [str(Path({cmd[3]!r}).parent)]
sys.modules[pkg.__name__] = pkg
spec = importlib.util.spec_from_file_location("_pivot_source_service.source_service", {cmd[3]!r})
mod = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = mod
spec.loader.exec_module(mod)
mod.sys = LinuxPlatform("sys")
mod.main()
"""
            return [*cmd[:3], "-c", body, *cmd[4:]]

        # load_foundation() creates an isolated trusted-foundation package, so
        # patch the returned module rather than tools.stable_source.
        with patch.dict("os.environ", {monitor.CHANNEL_ENV: monitor.STABLE}), \
                patch.dict(source._GIT_PROXY, {"fetch_origin": str(self.remote)}), \
                patch.dict(source._GIT_ENV, {"GIT_ALLOW_PROTOCOL": "https:file"}), \
                patch.object(source, "_read", side_effect=self.api), \
                patch.object(source, "response", side_effect=self._transport_response()), \
                patch.object(first_install, "web_command", side_effect=platform_wrapper):
            with first_install.first_install(source, Builder(self), home=home, pg_bin=self.pg_bin,
                                            domain="http://pivot.intra/pivot2/", magpie_port=26001,
                                            magpie_web_port=26002, tag=self.tag, commit=self.commit,
                                            channel=monitor.STABLE, key_file=key_file) as (proof, database, web):
                self.assertEqual(proof["state"], "local-ready")
                self.assertEqual(proof["tag"], "v1.0.0")
                self.assertEqual(proof["commit"], self.commit)
                self.assertFalse(proof["ingress_verified"])
                import http.client
                port = proof["local_port"]
                with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=2)) as conn:
                    conn.request("GET", "/pivot2/api/health")
                    with conn.getresponse() as resp:
                        self.assertEqual(resp.status, 200)
                        self.assertTrue(json.loads(resp.read())["ok"])
                    conn.request("GET", "/pivot2/")
                    with conn.getresponse() as resp:
                        self.assertEqual(resp.status, 200)
                        self.assertTrue(resp.read())
                self.assertIsNone(database.poll())
                self.assertIsNone(web.poll())
                self.assertTrue((home / "active.json").is_file())
                self.assertTrue((home / "first-install.log").is_file())
                self.assertEqual((home / "active.json").stat().st_mode & 0o777, 0o600)
                active = json.loads((home / "active.json").read_bytes())
                self.assertEqual(active["source_channel"], monitor.STABLE)
                self.assertEqual(active["update_origin"], "http://pivot.intra")
                self.assertEqual(active["update_key_file"], instance_key_name)
                self.assertEqual(active["update_key_sha256"], sha((key + "\n").encode()))
                self.assertNotIn(key, (home / "active.json").read_text())
                self.assertNotIn(key, (home / "first-install.log").read_bytes().decode("utf-8", "replace"))
                instance_key = next(home.glob(f"instance-*/{instance_key_name}"))
                self.assertEqual(instance_key.stat().st_mode & 0o777, 0o600)
                self.assertEqual(instance_key.read_text(), key + "\n")
                self.assertFalse((home / "bootstrap-password").exists())
                self.assertTrue((home / "postgres" / "postmaster.pid").exists())
        self.assertIsNotNone(database.poll())
        self.assertIsNotNone(web.poll())

        # Restart the same instance with --resume: no download, no migration.
        with patch.dict("os.environ", {monitor.CHANNEL_ENV: monitor.STABLE}), \
                patch.object(first_install, "migrate", side_effect=AssertionError("must not migrate")), \
                patch.object(source, "_read", side_effect=AssertionError("must not fetch metadata")), \
                patch.object(first_install, "web_command", side_effect=platform_wrapper):
            with first_install.resume(source, home=home, pg_bin=self.pg_bin) as (again, db, web2):
                self.assertEqual(again, proof)
                import http.client
                with closing(http.client.HTTPConnection("127.0.0.1", proof["local_port"], timeout=2)) as conn:
                    conn.request("GET", "/pivot2/api/health")
                    with conn.getresponse() as resp:
                        self.assertEqual(resp.status, 200)
                        self.assertTrue(json.loads(resp.read())["ok"])
                self.assertIsNone(db.poll())
                self.assertIsNone(web2.poll())


if __name__ == "__main__":
    unittest.main()

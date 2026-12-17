"""Explicitly pinned immutable Release identity: real Git, synthetic GitHub API.

The archive fixture has the exact GitHub codeload layout. The tag and full
commit SHA are supplied by the caller (and a stable/test channel bound), with no
committed pin, public key or archive-digest file. The asset's GitHub-reported
digest is checked against bytes, but the Git tree of that exact commit is the
independent authority. No production Release or browser ingress is assumed.
"""

import hashlib
import io
import json
import subprocess
import tarfile
import tempfile
import unittest
from contextlib import contextmanager
from datetime import datetime, timedelta
from email.message import Message
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from tools import stable_source as pinned
from tools import stage_release, first_install, source_release_monitor as monitor

ROOT = Path(__file__).resolve().parents[1]


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True,
                          text=True, timeout=10).stdout.strip()


def sha(data):
    return hashlib.sha256(data).hexdigest()


class Response(io.BytesIO):
    def __init__(self, raw, status=200, **headers):
        super().__init__(raw)
        self.status = status
        self.headers = Message()
        self.headers["Content-Length"] = str(len(raw))
        for name, value in headers.items():
            self.headers[name] = value


class PinnedFixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="pivot-stable-source-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.private = self.root / "private"
        self.private.mkdir(mode=0o700)
        self.remote = self.root / "bare.git"
        git(self.root, "init", "-q", "--bare", str(self.remote))
        self.author = self.root / "author"
        self.author.mkdir()
        git(self.author, "init", "-q")
        git(self.author, "config", "user.name", "Release Fixture")
        git(self.author, "config", "user.email", "fixture@example.invalid")
        (self.author / "pivot_app").mkdir()
        (self.author / "frontend").mkdir()
        (self.author / "migrations" / "versions").mkdir(parents=True)
        (self.author / "tools").mkdir()
        files = {
            "pivot_app/main.py": b"# pinned app entry\n",
            "frontend/index.html": b'<!doctype html><script type="module" src="/pivot2/assets/app.js"></script>',
            "frontend/package.json": b'{"name":"fixture"}',
            "frontend/package-lock.json": b'{"lockfileVersion":3}',
            "frontend/vite.config.ts": b"export default {}",
            "alembic.ini": b"[alembic]\n",
            "pyproject.toml": b"[project]\n",
            "tools/source_service.py": b"# service\n",
            "tools/source_release_monitor.py": b"# monitor\n",
            "migrations/versions/0001_initial_9_tables.py": b"# 0001\n",
            "migrations/versions/0002_jobs_available_at.py": b"# 0002\n",
        }
        for name, data in files.items():
            (self.author / name).write_bytes(data)
        git(self.author, "add", ".")
        git(self.author, "commit", "-qm", "v1.2.3")
        git(self.author, "tag", "-a", "v1.2.3", "-m", "Pivot-Update: non_breaking\nFixture notes")
        self.commit = git(self.author, "rev-parse", "HEAD")
        self.tag_sha = git(self.author, "rev-parse", "refs/tags/v1.2.3")
        git(self.author, "push", "-q", str(self.remote), "refs/tags/v1.2.3")
        self.files = {name: (self.author / name).read_bytes() for name in files}
        self.archive = self.codeload(files)
        self.name = "pivot-1.2.3.tar.gz"
        self.digest = sha(self.archive)
        self.size = len(self.archive)
        self.release = {"tag_name": "v1.2.3", "draft": False, "prerelease": False,
                        "immutable": True, "html_url":
                        f"https://github.com/{pinned.REPO}/releases/tag/v1.2.3",
                        "published_at": (datetime.now() - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "assets": [{"name": self.name, "state": "uploaded", "size": self.size,
                                    "digest": "sha256:" + self.digest,
                                    "browser_download_url":
                                    f"https://github.com/{pinned.REPO}/releases/download/v1.2.3/{self.name}"}]}
        self.docs = {
            "": {"id": pinned.REPO_ID, "full_name": pinned.REPO, "private": False,
                 "archived": False, "visibility": "public"},
            "/releases/tags/v1.2.3": self.release,
            "/git/ref/tags/v1.2.3": {"ref": "refs/tags/v1.2.3",
                                      "object": {"sha": self.tag_sha, "type": "tag"}},
            "/git/tags/" + self.tag_sha: {"sha": self.tag_sha, "tag": "v1.2.3",
                                           "object": {"type": "commit", "sha": self.commit},
                                           "message": "Pivot-Update: non_breaking\nFixture notes"},
        }
        self.routes = []
        self.channel_patch = patch.dict("os.environ", {monitor.CHANNEL_ENV: monitor.STABLE})
        self.channel_patch.start()
        self.addCleanup(self.channel_patch.stop)
        self.tag, self.commit_arg = "v1.2.3", self.commit
        self.fetch_patch = patch.dict(pinned._GIT_PROXY, {"fetch_origin": str(self.remote)})
        self.fetch_patch.start()
        self.addCleanup(self.fetch_patch.stop)
        self.protocol_patch = patch.dict(pinned._GIT_ENV, {"GIT_ALLOW_PROTOCOL": "https:file"})
        self.protocol_patch.start()
        self.addCleanup(self.protocol_patch.stop)

    def codeload(self, files):
        buf = io.BytesIO()
        prefix = "pivot-agent-console-" + "a" * 40 + "/"
        with tarfile.open(fileobj=buf, mode="w:gz") as tar:
            for name, data in files.items():
                member = tarfile.TarInfo(prefix + name)
                member.size, member.mode = len(data), 0o644
                tar.addfile(member, io.BytesIO(data))
        return buf.getvalue()

    @contextmanager
    def github(self, docs=None):
        docs = self.docs if docs is None else docs
        responses = []

        class Fixture(BaseHTTPRequestHandler):
            def do_GET(self):
                route = self.path.removeprefix("/repos/" + pinned.REPO)
                responses.append(route)
                if route in docs and self.path.startswith("/repos/" + pinned.REPO):
                    payload = json.dumps(docs[route]).encode()
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                else:
                    self.send_error(404)

            def log_message(self, *_args):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as server:
            import threading
            runner = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
            runner.start()
            try:
                def read(route):
                    import http.client
                    connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=3)
                    connection.request("GET", "/repos/" + pinned.REPO + route)
                    with connection.getresponse() as stream:
                        return pinned.canonical(stream.read())
                with patch.object(pinned, "_read", side_effect=read):
                    yield responses
            finally:
                server.shutdown()
                runner.join(2)

    def transport(self):
        def response(host, path):
            self.routes.append((host, path))
            if host == "github.com":
                self.assertEqual(path, f"/{pinned.REPO}/releases/download/v1.2.3/{self.name}")
                return Response(b"", status=302, Location="https://" + stage_release.CDN +
                                f"/github-production-release-asset/{pinned.REPO_ID}/uuid?sig=fixture")
            self.assertEqual(host, stage_release.CDN)
            return Response(self.archive)
        return patch.object(pinned, "response", side_effect=response)

    def channel(self, value):
        return patch.dict("os.environ", {monitor.CHANNEL_ENV: value})

    def test_explicit_identity_required_before_any_network_or_channel_file(self):
        with patch.object(pinned, "_read", side_effect=AssertionError("no network")):
            for tag, commit in [("", self.commit), ("v1.2", self.commit), ("v1.2.3", "a" * 39),
                                ("v1.2.3", "A" * 40), ("branch", self.commit), (None, self.commit)]:
                with self.subTest(tag=tag, commit=commit), \
                        self.assertRaisesRegex(pinned.Mismatch, "Supply an exact"):
                    pinned.live_pin(tag, commit)
            with self.assertRaisesRegex(pinned.Mismatch, "Supply an exact"):
                pinned.release_identity("v1.2.3", "a" * 39)
            with self.assertRaisesRegex(pinned.Mismatch, "Supply an exact"):
                stage_release.discover(tag="", commit=self.commit)
        self.assertFalse((ROOT / "tools/first_install_pin.json").exists())
        self.assertFalse(hasattr(pinned, "PIN"))
        self.assertFalse(hasattr(pinned, "PIN_FILE"))
        for bad in ("", "prerelease", "TEST", "../releases"):
            with self.subTest(bad=bad), self.channel(bad), \
                    self.assertRaisesRegex(pinned.Mismatch, "Invalid source release channel"):
                pinned.live_pin("v1.2.3", self.commit)
        with self.channel(monitor.TEST), self.assertRaisesRegex(pinned.Mismatch, "Invalid source channel"):
            pinned.live_pin("v1.2.3", self.commit, monitor.STABLE)

    def test_pinned_release_identity_and_archive_digest(self):
        with self.github() as routes, self.transport():
            tag, commit, release = pinned.release_identity(self.tag, self.commit_arg)
            self.assertEqual((tag, commit), ("v1.2.3", self.commit))
            self.assertEqual(routes, ["", "/releases/tags/v1.2.3", "/git/ref/tags/v1.2.3",
                                      "/git/tags/" + self.tag_sha])
            self.assertEqual(pinned.archive_identity(release, tag, commit),
                             (self.name, self.size, self.digest))
            self.assertEqual(stage_release.discover(tag=tag, commit=commit)["source_channel"],
                             monitor.STABLE)
            with pinned.download_archive(tag, self.name, self.size, self.digest, self.private) as archive:
                self.assertEqual(archive.read(), self.archive)
        self.assertEqual(self.routes[0][0], "github.com")

    def test_rejects_draft_prerelease_mutable_wrong_tag_or_commit(self):
        bad = []
        for field, value in [("draft", True), ("prerelease", True), ("immutable", False),
                             ("tag_name", "v9.9.9"), ("html_url", "https://example.invalid/")]:
            docs = json.loads(json.dumps(self.docs))
            docs["/releases/tags/v1.2.3"][field] = value
            bad.append(docs)
        for route, field, value in [("/git/ref/tags/v1.2.3", "ref", "refs/tags/v1.2.4"),
                                    ("/git/tags/" + self.tag_sha, "tag", "v1.2.4"),
                                    ("/git/tags/" + self.tag_sha, "object",
                                     {"type": "commit", "sha": "a" * 40})]:
            docs = json.loads(json.dumps(self.docs))
            docs[route][field] = value
            bad.append(docs)
        docs = json.loads(json.dumps(self.docs))
        docs[""]["id"] += 1
        bad.append(docs)
        for docs in bad:
            with self.subTest(docs=docs), self.github(docs), self.assertRaises(pinned.Mismatch):
                pinned.release_identity(self.tag, self.commit_arg)

    def test_rejects_invalid_asset_metadata(self):
        for field, value in [("size", 0), ("size", "100"),
                             ("digest", None), ("state", "error"), ("name", "other.tar.gz"),
                             ("browser_download_url", "https://example.invalid/")]:
            release = json.loads(json.dumps(self.release))
            release["assets"][0][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(pinned.Mismatch):
                pinned.archive_identity(release, self.tag, self.commit_arg)
        for name, size, digest, reason in [(self.name, self.size - 1, "f" * 64, "Response outside size limit"),
                                           (self.name, self.size, "f" * 64, "Archive digest failed")]:
            with self.subTest(digest=digest, size=size), self.transport(), \
                    self.assertRaisesRegex(pinned.Mismatch, reason):
                # A GitHub-reported digest is metadata, not independent trust:
                # the exact bytes must agree with it before anything is extracted.
                with pinned.download_archive(self.tag, name, size, digest, self.private):
                    self.fail("An asset whose bytes disagree with its digest must not be handed on")

    def test_channel_status_is_never_mixed_between_stable_and_test(self):
        prerelease = json.loads(json.dumps(self.release))
        prerelease["prerelease"] = True
        stable = self.release
        for channel, release, accepted in [
            (monitor.STABLE, stable, True), (monitor.STABLE, prerelease, False),
            (monitor.TEST, prerelease, True), (monitor.TEST, stable, False),
        ]:
            with self.subTest(channel=channel, prerelease=release["prerelease"]), \
                    self.channel(channel), self.github({**self.docs, "/releases/tags/v1.2.3": release}):
                if accepted:
                    _, _, found = pinned.release_identity(self.tag, self.commit_arg, channel)
                    self.assertEqual(found["prerelease"], channel == monitor.TEST)
                    self.assertEqual(pinned.archive_identity(found, self.tag, self.commit_arg, channel)[0],
                                     self.name)
                else:
                    with self.assertRaisesRegex(pinned.Mismatch, "Not the pinned published immutable"):
                        pinned.release_identity(self.tag, self.commit_arg, channel)
                    with self.assertRaisesRegex(pinned.Mismatch, "Release differs"):
                        pinned.archive_identity(release, self.tag, self.commit_arg, channel)
        self.assertEqual(monitor.source_channel(), monitor.STABLE)

    def test_download_rechecks_exact_bytes_and_rejects_tampering(self):
        with self.transport():
            with pinned.download_archive("v1.2.3", self.name, self.size, self.digest, self.private) as archive:
                files = pinned.extract_source(archive, self.private / "tree")
                self.assertEqual(files, {name: sha(data) for name, data in self.files.items()})
        self.archive = self.archive[:-1] + b"X"
        with self.transport(), self.assertRaisesRegex(pinned.Mismatch, "Archive digest failed"):
            with pinned.download_archive("v1.2.3", self.name, self.size, self.digest, self.private):
                self.fail("Tampered archive must not be handed to the extractor")

    def test_archive_blobs_and_git_blobs_match_only_for_the_pinned_commit(self):
        checkout = self.private / "checkout"
        pinned.checkout(checkout, "v1.2.3", self.commit)
        with self.transport():
            with pinned.download_archive("v1.2.3", self.name, self.size, self.digest, self.private) as archive:
                self.assertEqual(pinned.git_blobs(checkout, self.commit), pinned.archive_blobs(archive))
        with self.assertRaises(pinned.Mismatch):
            pinned.checkout(self.private / "other", "v1.2.3", "b" * 40)

    def test_stage_release_checks_out_the_pinned_commit(self):
        with self.github(), self.transport(), patch.object(stage_release.platform, "system", return_value="Linux"), \
                patch.object(stage_release.platform, "machine", return_value="x86_64"):
            result = stage_release.stage(self.private, tag=self.tag, commit=self.commit_arg)
        self.assertEqual(result["state"], "staged")
        self.assertEqual((result["tag"], result["commit"]), ("v1.2.3", self.commit))
        slot = Path(result["directory"])
        self.assertTrue(slot.name.startswith("inactive-"))
        self.assertEqual((slot / "payload" / "pivot_app/main.py").read_bytes(), self.files["pivot_app/main.py"])
        self.assertEqual(git(slot / "payload", "rev-parse", "HEAD"), self.commit)
        self.assertEqual(json.loads((slot / "identity.json").read_bytes())["tag"], "v1.2.3")

    def test_ingress_and_entry_checks(self):
        self.assertEqual(first_install.ingress("http://pivot.intra/pivot2/", pinned),
                         "http://pivot.intra/pivot2/")
        for value in ("http://localhost/pivot2/", "http://127.0.0.1/pivot2/", "file://pivot.intra/pivot2/",
                      "http://pivot.intra/admin", "http://admin:pw@pivot.intra/pivot2/"):
            with self.subTest(value=value), self.assertRaises(pinned.Mismatch):
                first_install.ingress(value, pinned)
        page = b'<script type="module" src="/pivot2/assets/app.js"></script>'
        hashes = {"frontend/dist/assets/app.js": sha(b"entry"), "frontend/dist/assets/other.js": sha(b"other")}
        self.assertEqual(first_install.web_entry(page, hashes),
                         ("/pivot2/assets/app.js", "frontend/dist/assets/app.js"))
        for broken in (page.replace(b"app.js", b"missing.js"), page + page,
                       page.replace(b"/pivot2", b"https://other/pivot2")):
            with self.assertRaises(ValueError):
                first_install.web_entry(broken, hashes)

    def test_web_updater_reads_the_same_immutable_release_routes(self):
        from tools import source_release_monitor as monitor
        with self.github() as routes:
            # The web monitor uses its own HTTPS reader; here only its routes
            # and validation are checked against the same Release metadata.
            tag, commit, _ = pinned.release_identity(self.tag, self.commit_arg)
            self.assertEqual(monitor._version(tag), (1, 2, 3))
            self.assertEqual(monitor._sha(commit), self.commit)
        self.assertEqual(routes[-1], "/git/tags/" + self.tag_sha)


if __name__ == "__main__":
    unittest.main()

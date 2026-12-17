"""Optional deployment-owned api.github.com read credential: offline acceptance.

No real token, live GitHub request or Linux acceptance is used here: the token
byte string is a synthetic fixture, and every HTTPS request is intercepted so
the host scoping of the Authorization header is observable. All existing
release identity, immutable/tag/commit/notes/risk and channel checks stay in
force on both discovery paths.

The recorded request log holds only host, route and a boolean "authenticated"
flag, so it can never contain token bytes or an Authorization header value.
"""

import hashlib
import http.client
import io
import json
import os
import stat
import subprocess
import tempfile
import time
import unittest
from contextlib import contextmanager
from email.message import Message
from pathlib import Path
from unittest.mock import patch

from tools import first_install
from tools import github_read_credential as credential
from tools import source_release_monitor as monitor
from tools import source_service, source_update_runtime as runtime
from tools import stable_source as pinned

ROOT = Path(__file__).resolve().parents[1]
TOKEN = b"ghp_" + b"F" * 36  # synthetic fixture, never a real credential
CREDENTIAL = first_install._CREDENTIAL_NAME
_PREFIX = "/repos/" + monitor.REPO


class Response(io.BytesIO):
    def __init__(self, raw, status=200, **headers):
        super().__init__(raw)
        self.status = status
        self.headers = Message()
        self.headers["Content-Length"] = str(len(raw))
        for name, value in headers.items():
            self.headers[name] = value


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True,
                          text=True, timeout=10).stdout.strip()


def wait_for(predicate):
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline:
        result = predicate()
        if result:
            return result
        time.sleep(0.005)
    raise AssertionError("release poll did not reach expected state")


class CredentialFixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="pivot-github-read-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.root.chmod(0o700)
        self.root_patch = patch.object(pinned, "private_root", side_effect=self.private_root)
        self.root_patch.start()
        self.addCleanup(self.root_patch.stop)
        self.private = self.root / "secrets"
        self.private.mkdir(mode=0o700)
        self.file = self.private / CREDENTIAL
        self.write(TOKEN)
        self.calls = []
        self.uid_patch = patch.object(credential.os, "geteuid", return_value=1000)
        self.uid_patch.start()
        self.addCleanup(self.uid_patch.stop)
        self.addCleanup(credential.configure, None)
        self.channel_patch = patch.dict("os.environ", {monitor.CHANNEL_ENV: monitor.STABLE})
        self.channel_patch.start()
        self.addCleanup(self.channel_patch.stop)
        # A real annotated-tag Git checkout for the monitor's identity binding.
        self.author = self.root / "author"
        self.author.mkdir()
        git(self.author, "init", "-q")
        git(self.author, "config", "user.name", "Release Fixture")
        git(self.author, "config", "user.email", "fixture@example.invalid")
        (self.author / "pivot_app").mkdir()
        (self.author / "pivot_app" / "main.py").write_text("# fixture\n")
        git(self.author, "add", "pivot_app/main.py")
        git(self.author, "commit", "-qm", "v1.1.0")
        git(self.author, "tag", "-a", "v1.1.0", "-m", "Pivot-Update: non_breaking\nFixture")
        self.commit = git(self.author, "rev-parse", "HEAD")
        self.tag_sha = git(self.author, "rev-parse", "refs/tags/v1.1.0")
        self.checkout = self.root / "installed"
        self.checkout.mkdir()
        git(self.checkout, "init", "-q")
        remote = self.root / "bare"
        git(self.root, "init", "-q", "--bare", str(remote))
        git(self.author, "push", "-q", str(remote), "refs/tags/v1.1.0")
        git(self.checkout, "fetch", "-q", str(remote), "refs/tags/v1.1.0:refs/tags/v1.1.0")
        git(self.checkout, "checkout", "-q", "--detach", self.commit)

    def private_root(self, root):
        """Fixture boundary for macOS /var's group-writable ancestor chain."""
        root = Path(root).absolute()
        return root

    def write(self, raw, path=None):
        path = path or self.file
        path.write_bytes(raw)
        path.chmod(0o600)

    def metadata(self, *, tag="v1.2.0", prerelease=False):
        """Same-repo fixture with one real annotated tag object per channel."""
        release = {"tag_name": tag, "draft": False, "prerelease": prerelease, "immutable": True,
                   "published_at": "2025-01-01T00:00:00Z",
                   "html_url": f"https://github.com/{monitor.REPO}/releases/tag/{tag}"}
        return {
            "": {"id": monitor.REPO_ID, "full_name": monitor.REPO, "private": False,
                 "archived": False, "visibility": "public"},
            "/releases/latest": release,
            monitor._TEST_LISTING: [release] if prerelease else [],
            "/releases/tags/" + tag: release,
            f"/git/ref/tags/{tag}": {"ref": "refs/tags/" + tag, "object": {"sha": self.tag_sha, "type": "tag"}},
            "/git/tags/" + self.tag_sha: {"tag": tag, "sha": self.tag_sha,
                                          "object": {"type": "commit", "sha": self.commit},
                                          "message": "Pivot-Update: non_breaking\nReal notes\n"},
        }

    @contextmanager
    def api(self, docs=None, status=None, failure=None):
        """Intercept both pinned HTTPS API readers; record only safe metadata."""
        docs = self.metadata() if docs is None else docs
        calls = self.calls

        def response(host, path):
            calls.append((host, path, credential.authorization(host) is not None))
            if host != credential.API_HOST:
                return Response(b"", status=302,
                                Location="https://" + pinned.CDN +
                                f"/github-production-release-asset/{pinned.REPO_ID}/uuid?sig=fixture")
            if failure:
                raise failure
            if status is not None:
                return Response(b"", status=status)
            route = path.removeprefix(_PREFIX)
            if route not in docs:
                return Response(b"", status=404)
            return Response(json.dumps(docs[route]).encode())

        class Connection:
            def __init__(self, host, timeout=None):
                self.host = host
                self.timeout = timeout

            def request(self, method, path, headers=None):
                calls.append((self.host, path, bool(headers and headers.get("Authorization"))))
                self.route = path.removeprefix(_PREFIX)

            def getresponse(self):
                if failure:
                    raise failure
                if status is not None:
                    return Response(b"", status=status)
                if self.route not in docs:
                    return Response(b"", status=404)
                return Response(json.dumps(docs[self.route]).encode())

            def close(self):
                pass

        with patch.object(pinned, "response", side_effect=response), \
                patch.object(monitor.http.client, "HTTPSConnection", Connection):
            yield

    def requests(self, *, with_auth=None):
        return [c for c in self.calls if
                (with_auth is None or c[2] == with_auth)]

    def assert_no_leaks(self, *values):
        text = " ".join(str(v) for v in values) + " " + json.dumps(self.calls)
        self.assertNotIn(TOKEN.decode(), text)
        self.assertNotIn("Bearer", text)
        self.assertNotIn("Authorization", text)


class CredentialValidation(CredentialFixture):
    def test_private_file_owner_mode_symlink_size_and_shape(self):
        self.assertEqual(credential.read_private(self.file), TOKEN)
        self.write(TOKEN + b"\n")
        self.assertEqual(credential.read_private(self.file), TOKEN)
        bad = []

        def reject(name, prepare):
            path = self.private / name
            prepare(path)
            bad.append((path, 1000))

        reject("missing", lambda p: None)
        reject("loose", lambda p: (self.write(TOKEN, p), p.chmod(0o644)))
        reject("group", lambda p: (self.write(TOKEN, p), p.chmod(0o660)))
        reject("symlink", lambda p: p.symlink_to(self.file))
        reject("directory", lambda p: p.mkdir(mode=0o700))
        reject("fifo", lambda p: os.mkfifo(p))
        reject("empty", lambda p: self.write(b"", p))
        reject("oversized", lambda p: self.write(b"ghp_" + b"A" * 400, p))
        for name, raw in [("plain", b"not-a-token"), ("spaces", TOKEN + b" extra"),
                          ("newline", TOKEN + b"\n\n"), ("binary", TOKEN + b"\x00"),
                          ("short", b"short"), ("header", b"Bearer " + TOKEN),
                          ("unicode", b"ghp_" + "ü".encode() * 36)]:
            reject(name, lambda p, raw=raw: self.write(raw, p))
        # A different owning uid and a group-writable parent are both rejected.
        other = self.root / "other"
        other.mkdir(mode=0o700)
        self.write(TOKEN, other / CREDENTIAL)
        bad.append((other / CREDENTIAL, 1001))
        loose_dir = self.root / "loose-dir"
        loose_dir.mkdir(mode=0o755)
        self.write(TOKEN, loose_dir / CREDENTIAL)
        bad.append((loose_dir / CREDENTIAL, 1000))
        for path, uid in bad:
            with self.subTest(path=path.name, uid=uid):
                with patch.object(credential.os, "getuid", return_value=uid), \
                        self.assertRaises(pinned.Mismatch) as caught:
                    credential.read_private(path)
                self.assertNotIn(TOKEN.decode(), str(caught.exception))
                self.assertNotIn("Bearer", str(caught.exception))
                self.assertNotIn("Authorization", str(caught.exception))
                self.assertNotIn(str(path), str(caught.exception))
        self.assertEqual(stat.S_IMODE(self.file.stat().st_mode), 0o600)

    def test_configure_reload_and_anonymous_default(self):
        self.assertIsNone(credential.configured())
        credential.configure(None)
        self.assertIsNone(credential.authorization(credential.API_HOST))
        self.assertFalse(credential.reload())
        self.assertTrue(credential.configure(self.file))
        self.assertEqual(credential.configured(), self.file)
        self.assertEqual(credential.authorization(credential.API_HOST), b"Bearer " + TOKEN)
        self.assertTrue(credential.reload())
        for host in ("github.com", pinned.CDN, "API.github.com", "api.github.com.evil.invalid",
                     "api.github.com:443", "registry.npmjs.org", "127.0.0.1", ""):
            with self.subTest(host=host):
                self.assertIsNone(credential.authorization(host))
        self.assertEqual(credential.api_headers({}, "github.com"), {})
        self.assertEqual(credential.api_headers({}, credential.API_HOST),
                         {"Authorization": b"Bearer " + TOKEN})
        self.file.chmod(0o644)
        with self.assertRaises(pinned.Mismatch):
            credential.reload()
        with self.assertRaises(pinned.Mismatch):
            credential.authorization(credential.API_HOST)
        self.file.chmod(0o600)
        self.file.unlink()
        with self.assertRaises(pinned.Mismatch):
            credential.reload()
        self.assertEqual(credential.configured(), self.file)  # no silent anonymous fallback
        credential.configure(None)
        self.assertIsNone(credential.authorization(credential.API_HOST))

    def test_no_token_configured_keeps_anonymous_behavior(self):
        credential.configure(None)
        with self.api():
            self.assertEqual(monitor.latest_source_release(), ("v1.2.0", self.commit))
            pinned._read("")
        self.assertTrue(self.requests())
        self.assertEqual(self.requests(with_auth=True), [])
        self.assertEqual({c[0] for c in self.requests()}, {credential.API_HOST})
        self.assert_no_leaks()


class HeaderScope(CredentialFixture):
    def test_archive_redirect_github_com_and_cdn_have_no_authorization(self):
        credential.configure(self.file)
        calls = self.calls
        raw = b"archive"

        def response(host, path):
            calls.append((host, path, credential.authorization(host) is not None))
            if host == "github.com":
                return Response(b"", status=302,
                                Location="https://" + pinned.CDN +
                                f"/github-production-release-asset/{pinned.REPO_ID}/uuid?sig=fixture")
            self.assertEqual(host, pinned.CDN)
            return Response(raw)

        with patch.object(pinned, "response", side_effect=response):
            with pinned.download_archive("v1.2.0", "pivot-1.2.0.tar.gz", len(raw),
                                         hashlib.sha256(raw).hexdigest(), self.private) as archive:
                self.assertEqual(archive.read(), raw)
        self.assertEqual([c[0] for c in calls], ["github.com", pinned.CDN])
        self.assertEqual([c[2] for c in calls], [False, False])
        self.assertEqual(credential.authorization(credential.API_HOST), b"Bearer " + TOKEN)
        self.assert_no_leaks()

    def test_every_api_read_is_authenticated_and_nothing_else_is(self):
        credential.configure(self.file)
        with self.api():
            self.assertEqual(monitor.latest_source_release(), ("v1.2.0", self.commit))
            self.assertEqual(pinned._read(""), self.metadata()[""])
        self.assertTrue(self.requests())
        for host, route, auth in self.requests():
            self.assertEqual(host, credential.API_HOST)
            self.assertTrue(auth)
            self.assertTrue(route.startswith(_PREFIX))
        self.assert_no_leaks()


class FailureSemantics(CredentialFixture):
    def watcher(self):
        return (monitor.SourceReleaseMonitor(checkout=self.checkout, installed_tag="v1.1.0",
                                             installed_commit=self.commit),
                self.checkout / "pivot_app/main.py")

    def test_http_error_statuses_and_network_failure_produce_unavailable(self):
        credential.configure(self.file)
        errors = [401, 403, 404, 429, 500, 502, 503,
                  OSError("network down"), http.client.HTTPException("broken")]
        for error in errors:
            with self.subTest(error=error):
                status = error if type(error) is int else None
                failure = error if type(error) is not int else None
                with self.api(status=status, failure=failure):
                    with self.assertRaises((pinned.Mismatch, OSError, http.client.HTTPException)):
                        monitor.latest_source_release()
                    watcher, main = self.watcher()
                    with watcher.running(main):
                        self.assertTrue(wait_for(lambda: watcher.snapshot() == {"state": "unavailable"}))
                        self.assertIsNone(watcher.candidate())
                        self.assertIsNone(watcher.candidate_details())
                        self.assertNotEqual(watcher.snapshot()["state"], "current")
                        self.assert_no_leaks(repr(watcher.snapshot()), repr(watcher.__dict__))
                self.assert_no_leaks()
                self.calls.clear()

    def test_invalid_or_unreadable_configured_credential_stays_unavailable(self):
        credential.configure(self.file)
        for damage in (lambda: self.file.chmod(0o644), lambda: self.file.write_bytes(b"bad"),
                       lambda: self.file.unlink()):
            self.file.chmod(0o600)
            self.write(TOKEN)
            with self.api():
                self.assertEqual(monitor.latest_source_release(), ("v1.2.0", self.commit))
                damage()
                with self.assertRaises(pinned.Mismatch):
                    monitor.latest_source_release()
                watcher, main = self.watcher()
                with watcher.running(main):
                    self.assertTrue(wait_for(lambda: watcher.snapshot()["state"] == "unavailable"))
                    self.assertIsNone(watcher.candidate())
                    self.assert_no_leaks(repr(watcher.snapshot()))
            self.calls.clear()

    def test_supervisor_does_not_switch_when_credential_is_invalid(self):
        credential.configure(self.file)
        self.file.chmod(0o644)
        with patch.object(runtime, "_fresh", side_effect=AssertionError("must not discover")), \
                self.assertRaises(pinned.Mismatch):
            runtime.supervise(listener=None, home=self.private, settings={}, origin="http://pivot.intra",
                              owner_key="K" * 48, initial={}, binding={}, credential=credential)
        self.file.chmod(0o600)

    def test_stable_and_test_channels_still_check_all_identities(self):
        credential.configure(self.file)
        with self.api(docs=self.metadata()):
            with patch.dict("os.environ", {monitor.CHANNEL_ENV: monitor.STABLE}):
                self.assertEqual(monitor.latest_source_details(),
                                 ("v1.2.0", self.commit, "Real notes", "non_breaking"))
            self.assertEqual([c[2] for c in self.requests()], [True] * 4)
            self.assertEqual(self.requests()[1][1], _PREFIX + "/releases/latest")
            self.assertNotIn(monitor._TEST_LISTING, " ".join(c[1] for c in self.requests()))
        self.assert_no_leaks()
        self.calls.clear()
        docs = self.metadata(tag="v1.3.0", prerelease=True)
        with self.api(docs=docs):
            with patch.dict("os.environ", {monitor.CHANNEL_ENV: monitor.TEST}):
                self.assertEqual(monitor.latest_source_details(),
                                 ("v1.3.0", self.commit, "Real notes", "non_breaking"))
            routes = [c[1] for c in self.requests()]
            self.assertIn(_PREFIX + monitor._TEST_LISTING, routes)
            self.assertIn(_PREFIX + "/releases/tags/v1.3.0", routes)
            self.assertNotIn(_PREFIX + "/releases/latest", routes)
            for _, _, auth in self.requests():
                self.assertTrue(auth)
        self.assert_no_leaks()
        self.calls.clear()
        # Immutable/draft/prerelease/identity/notes/risk checks are unchanged.
        for field, value in [("immutable", False), ("draft", True), ("prerelease", True),
                             ("html_url", "https://example.invalid/")]:
            docs = self.metadata()
            docs["/releases/latest"][field] = value
            with self.subTest(field=field), self.api(docs=docs), self.assertRaises(pinned.Mismatch):
                monitor.latest_source_details()
        docs = self.metadata()
        docs["/git/tags/" + self.tag_sha]["message"] = "no declaration"
        with self.api(docs=docs), self.assertRaises(pinned.Mismatch):
            monitor.latest_source_details()
        docs = self.metadata()
        docs[""]["id"] += 1
        with self.api(docs=docs), self.assertRaises(pinned.Mismatch):
            monitor.latest_source_details()


class Propagation(CredentialFixture):
    def test_first_install_and_resume_propagation_without_exposure(self):
        self.assertIn("--github-read-credential-file", (ROOT / "tools" / "first_install.py").read_text())
        cmd = first_install.web_command(self.root / ("source-" + "a" * 12), self.private / "web.json",
                                       "c" * 64, Path("/pg"), "1" * 10, "v1.0.0", "a" * 40,
                                       "b" * 64, 7, monitor.STABLE, origin="http://pivot.intra",
                                       key_file=self.private / first_install._KEY_NAME,
                                       credential_file=self.file, resume=True)
        self.assertEqual(cmd[cmd.index("--github-read-credential-file") + 1], str(self.file))
        self.assertNotIn(TOKEN.decode(), " ".join(cmd))
        self.assertEqual(credential.read_private(Path(cmd[cmd.index("--github-read-credential-file") + 1])),
                         TOKEN)
        cmd = first_install.web_command(self.root / ("source-" + "a" * 12), self.private / "web.json",
                                       "c" * 64, Path("/pg"), "1" * 10, "v1.0.0", "a" * 40,
                                       "b" * 64, 7, monitor.STABLE, origin="http://pivot.intra",
                                       key_file=self.private / first_install._KEY_NAME)
        self.assertNotIn("--github-read-credential-file", cmd)
        service = (ROOT / "tools" / "source_service.py").read_text()
        self.assertIn("--github-read-credential-file", service)
        self.assertIn("credential.configure(args.github_read_credential_file)", service)
        for name in ("source_release_monitor.py", "source_update_runtime.py", "stable_source.py",
                     "stage_release.py"):
            self.assertIn("github_read_credential", (ROOT / "tools" / name).read_text())

    def test_active_record_only_has_a_boolean_and_never_the_token(self):
        doc = {"v": 1, "home": str(self.private), "profile": "instance-" + "e" * 24 + "/web.json",
               "profile_sha256": "c" * 64, "slot": "source-" + "a" * 12,
               "tag": "v1.0.0", "commit": "a" * 40, "assets_sha256": "b" * 64,
               "database_id": "1234567890", "internal_url": "http://pivot.intra/pivot2/",
               "pg_bin": "/opt/pg/bin", "source_channel": monitor.STABLE,
               "update_origin": "http://pivot.intra", "update_key_file": first_install._KEY_NAME,
               "update_key_sha256": "d" * 64, "github_read_credential": True}
        path = self.private / "active.json"
        path.write_bytes(json.dumps(doc).encode())
        path.chmod(0o600)
        self.assertEqual(source_service.activated_record(self.private, "v1.0.0", "a" * 40, "b" * 64), doc)
        self.assertNotIn(TOKEN.decode(), path.read_text())
        for wrong in (doc | {"github_read_credential": "true"},
                      doc | {"github_read_credential": TOKEN.decode()},
                      {k: v for k, v in doc.items() if k != "github_read_credential"}):
            path.write_bytes(json.dumps(wrong).encode())
            path.chmod(0o600)
            with self.assertRaises(pinned.Mismatch):
                source_service.activated_record(self.private, "v1.0.0", "a" * 40, "b" * 64)

    def test_first_install_explicit_invalid_credential_stops_before_network(self):
        source, _, module = first_install.load_foundation()
        key = self.private / first_install._KEY_NAME
        self.write(b"K" * 48 + b"\n", key)
        for damage in (lambda: self.file.chmod(0o644), lambda: self.file.write_bytes(b"bad"),
                       lambda: self.file.unlink()):
            self.file.chmod(0o600)
            self.write(TOKEN)
            damage()
            with patch.object(pinned, "_read", side_effect=AssertionError("no network")), \
                    patch.object(first_install.os, "geteuid", return_value=1000), \
                    patch.object(first_install.sys, "platform", "linux"), \
                    patch.object(first_install.os, "uname") as uname, \
                    self.assertRaises((pinned.Mismatch, OSError)):
                uname.return_value.machine = "x86_64"
                with first_install.first_install(
                        source, None, home=self.root / "new", pg_bin=Path("/pg"),
                        domain="http://pivot.intra/pivot2/", magpie_port=26001,
                        magpie_web_port=26002, tag="v1.0.0", commit="a" * 40,
                        channel=monitor.STABLE, key_file=key,
                        credential_file=self.file, credential=module):
                    self.fail("An invalid credential must stop first install")

    def test_resume_refuses_a_missing_instance_credential(self):
        source, _, module = first_install.load_foundation()
        home = self.root / "instance"
        home.mkdir(mode=0o700)
        instance = home / ("instance-" + "e" * 24)
        instance.mkdir(mode=0o700)
        self.write(b"K" * 48 + b"\n", instance / first_install._KEY_NAME)
        doc = {"v": 1, "home": str(home), "profile": instance.name + "/web.json",
               "profile_sha256": "c" * 64, "slot": "source-" + "a" * 12,
               "tag": "v1.0.0", "commit": "a" * 40, "assets_sha256": "b" * 64,
               "database_id": "1234567890", "internal_url": "http://pivot.intra/pivot2/",
               "pg_bin": "/opt/pg/bin", "source_channel": monitor.STABLE,
               "update_origin": "http://pivot.intra", "update_key_file": first_install._KEY_NAME,
               "update_key_sha256": "d" * 64, "github_read_credential": True}
        path = home / "active.json"
        path.write_bytes(json.dumps(doc).encode())
        path.chmod(0o600)
        with patch.object(first_install.os, "geteuid", return_value=1000), \
                patch.object(first_install.sys, "platform", "linux"), \
                patch.object(first_install.os, "uname") as uname, \
                patch.object(first_install, "cluster_id", side_effect=AssertionError("must not reach PG")), \
                self.assertRaises((pinned.Mismatch, OSError)):
            uname.return_value.machine = "x86_64"
            with first_install.resume(source, home=home, pg_bin=Path("/opt/pg/bin"), credential=module):
                self.fail("A configured but absent instance credential must stop resume")

    def test_no_credential_value_in_module_errors_or_repr(self):
        credential.configure(self.file)
        self.assertNotIn(TOKEN.decode(), repr(credential.__dict__))
        self.assertNotIn(TOKEN.decode(), repr(credential.configured()))
        with patch.object(credential, "read_private", side_effect=pinned.Mismatch("invalid")):
            with self.assertRaises(pinned.Mismatch) as caught:
                credential.authorization(credential.API_HOST)
        self.assertNotIn(TOKEN.decode(), str(caught.exception))
        self.assertNotIn("Bearer", str(caught.exception))


if __name__ == "__main__":
    unittest.main()

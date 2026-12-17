"""Offline acceptance for the production source monitor, not a GitHub live check."""

import json
import subprocess
import tempfile
import threading
import time
import unittest
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.request import ProxyHandler, build_opener

from tools import source_release_monitor as monitor


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                          text=True, timeout=5).stdout.strip()


def wait_for(predicate):
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline:
        result = predicate()
        if result:
            return result
        time.sleep(0.005)
    raise AssertionError("release poll did not reach expected state")


class SourceReleaseMonitorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory(prefix="pivot-source-monitor-")
        cls.addClassCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        cls.remote = root / "bare"
        cls.checkouts = {}
        cls.objects = {}
        git(root, "init", "-q", "--bare", str(cls.remote))
        author = root / "author"
        author.mkdir()
        git(author, "init", "-q")
        git(author, "config", "user.name", "Release Fixture")
        git(author, "config", "user.email", "fixture@example.invalid")
        (author / "pivot_app").mkdir()
        for i in range(1, 4):
            tag = f"v1.{i}.0"
            (author / "pivot_app" / "main.py").write_text(f"# fixture v{i}\n", encoding="utf-8")
            git(author, "add", "pivot_app/main.py")
            git(author, "commit", "-qm", tag)
            git(author, "tag", "-a", tag, "-m", tag)
            git(author, "push", "-q", str(cls.remote), f"refs/tags/{tag}")
            cls.objects[tag] = (git(cls.remote, "rev-parse", "refs/tags/" + tag),
                                git(cls.remote, "rev-parse", "refs/tags/" + tag + "^{commit}"))
            target = root / f"installed-{i}"
            target.mkdir()
            git(target, "init", "-q")
            git(target, "fetch", "-q", str(cls.remote), f"refs/tags/{tag}:refs/tags/{tag}")
            git(target, "checkout", "-q", "--detach", cls.objects[tag][1])
            cls.checkouts[tag] = target

    def metadata(self, tag="v1.2.0", **release_overrides):
        tag_sha, commit = self.objects["v1.2.0"]
        if tag in self.objects:
            tag_sha, commit = self.objects[tag]
        release = {
            "tag_name": tag, "draft": False, "prerelease": False, "immutable": True,
            "published_at": "2025-01-01T00:00:00Z", "target_commitish": "not-a-commit",
            "html_url": f"https://github.com/{monitor.REPO}/releases/tag/{tag}",
        }
        release.update(release_overrides)
        return {
            "": {"id": monitor.REPO_ID, "full_name": monitor.REPO, "private": False,
                 "archived": False, "visibility": "public"},
            "/releases/latest": release,
            f"/git/ref/tags/{tag}": {"ref": "refs/tags/" + tag, "object": {"sha": tag_sha, "type": "tag"}},
            "/git/tags/" + tag_sha: {"tag": tag, "sha": tag_sha,
                                   "object": {"type": "commit", "sha": commit}},
        }

    @contextmanager
    def local_github(self, docs):
        routes = []
        missing = []  # routes that returned 404, recorded separately
        prefix = "/repos/" + monitor.REPO

        class Fixture(BaseHTTPRequestHandler):
            def do_GET(self):
                route = self.path.removeprefix(prefix)
                routes.append(route)
                if self.path != prefix + route or route not in docs:
                    missing.append(route)
                    self.send_error(404)
                    return
                payload = json.dumps(docs[route]).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args):
                pass

        # Only test transport is loopback HTTP. The actual client uses pinned HTTPS.
        with ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as server:
            runner = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
            runner.start()
            opener = build_opener(ProxyHandler({}))

            def read(route):
                with opener.open(f"http://127.0.0.1:{server.server_port}{prefix}{route}", timeout=2) as response:
                    return json.load(response)

            def read_listing(route):
                if route not in docs:
                    return None
                return read(route)

            try:
                with patch.object(monitor, "_read", side_effect=read), \
                        patch.object(monitor, "_read_listing", side_effect=read_listing):
                    yield routes
            finally:
                server.shutdown()
                runner.join(2)

    @contextmanager
    def channel(self, value):
        with patch.dict("os.environ", {monitor.CHANNEL_ENV: value} if value is not None else {},
                        clear=value is None):
            yield

    def prerelease(self, tag="v1.2.0", **overrides):
        release = {"tag_name": tag, "draft": False, "prerelease": True, "immutable": True,
                   "published_at": "2025-01-01T00:00:00Z",
                   "html_url": f"https://github.com/{monitor.REPO}/releases/tag/{tag}"}
        release.update(overrides)
        return release

    def test_docs(self, releases=(), *, stable="v1.2.0", extra=None):
        """Same-repo fixture with a stable /releases/latest and a test listing."""
        docs = self.metadata(stable)
        docs.update(self.metadata("v1.3.0"))
        docs["/releases/latest"] = self.metadata(stable)["/releases/latest"]
        docs[monitor._TEST_LISTING] = list(releases)
        for release in [docs["/releases/latest"], *releases]:
            docs["/releases/tags/" + release["tag_name"]] = release
        docs.update(extra or {})
        return docs

    def new_monitor(self, tag="v1.1.0"):
        path = self.checkouts[tag]
        watcher = monitor.SourceReleaseMonitor(checkout=path, installed_tag=tag,
                                               installed_commit=self.objects[tag][1])
        return watcher, path / "pivot_app/main.py"

    def test_real_bare_git_resolves_annotated_commit_not_target_commitish(self):
        with self.local_github(self.metadata()) as routes:
            self.assertEqual(monitor.latest_source_release(), ("v1.2.0", self.objects["v1.2.0"][1]))
        self.assertEqual(routes, ["", "/releases/latest", "/git/ref/tags/v1.2.0",
                                  "/git/tags/" + self.objects["v1.2.0"][0]])

    def test_rejects_unpublished_mutable_wrong_origin_or_nonstable_release(self):
        bad = [(tag, flags) for tag, flags in [
            ("v1.2.0-rc.1", {}), ("v01.2.0", {}), ("v1.2.0", {"draft": True}),
            ("v1.2.0", {"prerelease": True}), ("v1.2.0", {"published_at": None}),
            ("v1.2.0", {"immutable": False}), ("v1.2.0", {"html_url": "https://example.invalid/"}),
        ]]
        bad_docs = [self.metadata(tag, **flags) for tag, flags in bad]
        docs = self.metadata()
        docs[""]["id"] = 11
        bad_docs.append(docs)
        docs = self.metadata()
        del docs["/releases/latest"]
        bad_docs.append(docs)
        for docs in bad_docs:
            with self.subTest(docs=docs), self.local_github(docs):
                with self.assertRaises((ValueError, OSError)):
                    monitor.latest_source_release()

    def test_rejects_wrong_ref_lightweight_wrong_tag_and_indirect_object(self):
        tag_sha, commit_sha = self.objects["v1.2.0"]
        ref, annotated = "/git/ref/tags/v1.2.0", "/git/tags/" + tag_sha
        for route, field, value in [
            (ref, "ref", "refs/tags/v1.3.0"), (ref, "object", {"type": "commit", "sha": commit_sha}),
            (annotated, "tag", "v1.3.0"), (annotated, "sha", commit_sha),
            (annotated, "object", {"type": "tag", "sha": commit_sha}),
            (annotated, "object", {"type": "commit", "sha": "e" * 7}),
        ]:
            docs = self.metadata()
            docs[route][field] = value
            with self.subTest(field=field, value=value), self.local_github(docs):
                with self.assertRaises(ValueError):
                    monitor.latest_source_release()

    def test_checkout_identity_mismatch_stays_disabled_and_does_not_call_network(self):
        watcher, _ = self.new_monitor()
        _, wrong_main = self.new_monitor("v1.2.0")
        root = self.checkouts["v1.1.0"]
        wrong_pin = monitor.SourceReleaseMonitor(checkout=root, installed_tag="v1.1.0",
                                                 installed_commit=self.objects["v1.2.0"][1])
        with patch.object(monitor, "_read", side_effect=AssertionError("must stay offline")) as read:
            with watcher.running(wrong_main):
                self.assertEqual(watcher.snapshot(), {"state": "disabled"})
            with wrong_pin.running(root / "pivot_app/main.py"):
                self.assertIsNone(wrong_pin.candidate())
            read.assert_not_called()

    def test_snapshot_compatibility_lifecycle_and_no_auto_install(self):
        self.assertEqual(monitor.INTERVAL, 300)
        watcher, main = self.new_monitor()
        with self.local_github(self.metadata()) as routes:
            with watcher.running(main):
                self.assertTrue(wait_for(lambda: watcher.snapshot() == {"state": "available", "version": "1.2.0"}))
                original_requests = len(routes)
                self.assertEqual(watcher.candidate(), ("v1.2.0", self.objects["v1.2.0"][1]))
                for _ in range(10):
                    self.assertEqual(watcher.snapshot()["state"], "available")
                self.assertEqual(len(routes), original_requests, "GET snapshots must not make network requests")
                self.assertEqual(git(main.parent.parent, "rev-parse", "HEAD"), self.objects["v1.1.0"][1])
        self.assertEqual(watcher.snapshot(), {"state": "disabled"})
        self.assertIsNone(watcher.candidate())

    def test_current_and_rollback_or_identity_changes(self):
        tag, candidate = "v1.2.0", self.objects["v1.2.0"][1]
        watcher, main = self.new_monitor()
        docs = self.metadata("v1.1.0")
        with self.local_github(docs), watcher.running(main):
            self.assertTrue(wait_for(lambda: watcher.snapshot() == {"state": "current", "version": "1.1.0"}))
        # Each monitor activation performs a fresh poll; its high-water mark stays in-process.
        scenarios = [
            (self.metadata(tag), "available"),
            (self.metadata("v1.1.0"), "unavailable"),
            (self.metadata(tag), "available"),
        ]
        changed = self.metadata(tag)
        changed["/git/tags/" + self.objects[tag][0]]["object"]["sha"] = self.objects["v1.3.0"][1]
        scenarios.append((changed, "unavailable"))
        reused = self.metadata("v1.3.0")
        reused["/git/tags/" + self.objects["v1.3.0"][0]]["object"]["sha"] = candidate
        scenarios.append((reused, "unavailable"))
        for docs, expected in scenarios:
            with self.local_github(docs), watcher.running(main):
                self.assertTrue(wait_for(lambda: watcher.snapshot()["state"] == expected))
                if expected == "unavailable":
                    self.assertIsNone(watcher.candidate())

    def test_expired_metadata_hidden_on_get_even_before_next_poll(self):
        watcher, main = self.new_monitor()
        with self.local_github(self.metadata()), watcher.running(main):
            self.assertTrue(wait_for(lambda: watcher.candidate()))
            now = time.monotonic()
            with patch.object(monitor.time, "monotonic", return_value=now + monitor.INTERVAL + 1):
                self.assertEqual(watcher.snapshot(), {"state": "unavailable"})
                self.assertIsNone(watcher.candidate())

    def test_preview_annotation_is_cached_but_confirmation_reads_and_rebinds(self):
        tag = "v1.2.0"
        docs = self.metadata(body="Pivot-Update: non_breaking\nMutable body")
        annotation = docs["/git/tags/" + self.objects[tag][0]]
        annotation["message"] = "Pivot-Update: breaking_reversible\r\nCheck configuration.\n"
        watcher, main = self.new_monitor()
        with self.local_github(docs) as routes, watcher.running(main):
            self.assertTrue(wait_for(watcher.candidate))
            expected = (tag, self.objects[tag][1], "Check configuration.", "breaking_reversible")
            self.assertEqual(watcher.candidate_details(), expected)
            self.assertEqual(len(routes), 4)
            self.assertEqual(watcher.candidate_details(fresh=True), expected)
            self.assertEqual(len(routes), 8)
            annotation["message"] = "Pivot-Update: non_breaking\nChanged declaration"
            self.assertIsNone(watcher.candidate_details(fresh=True))
            with patch.object(watcher, "_bind", side_effect=monitor.Mismatch):
                with self.assertRaises(monitor.Mismatch):
                    watcher.candidate_details(fresh=True)
            with patch.object(monitor.time, "monotonic", return_value=time.monotonic() + monitor.INTERVAL + 1):
                self.assertIsNone(watcher.candidate_details())
        self.assertIsNone(watcher.candidate_details())

    def test_missing_conflicting_or_unsafe_declaration_never_authorizes_switch(self):
        docs = self.metadata(body="Pivot-Update: non_breaking\nMutable release body")
        annotation = docs["/git/tags/" + self.objects["v1.2.0"][0]]
        with self.local_github(docs):
            for message in (None, "notes only", "Pivot-Update: unknown\nnotes",
                            "Pivot-Update: non_breaking\n", "Pivot-Update: non_breaking\n\u202eunsafe",
                            "Pivot-Update: non_breaking\nnotes\nPivot-Update: breaking_reversible",
                            "Pivot-Update: non_breaking\n" + "n" * 4097):
                annotation["message"] = message
                with self.subTest(message=repr(message)[:50]), self.assertRaises(monitor.Mismatch):
                    monitor.latest_source_details()


class TestSourceChannelTests(SourceReleaseMonitorTests):
    """Explicit same-repository prerelease discovery, never the stable entrance."""

    def test_channel_defaults_to_stable_and_only_exact_literal_binds_test(self):
        with self.channel(None):
            self.assertEqual(monitor.source_channel(), monitor.STABLE)
        with self.channel(monitor.STABLE):
            self.assertEqual(monitor.source_channel(), monitor.STABLE)
        with self.channel(monitor.TEST):
            self.assertEqual(monitor.source_channel(), monitor.TEST)
        for bad in ("", "prerelease", "TEST", "stable,test", "test\n", "../releases"):
            with self.subTest(bad=bad), self.channel(bad):
                with self.assertRaises(monitor.Mismatch):
                    monitor.source_channel()
        for bad in (None, 1, b"test", "test "):
            with self.subTest(bad=bad), self.assertRaises(monitor.Mismatch):
                monitor.bind_source_channel(bad)
        with self.channel(None):
            monitor.bind_source_channel(monitor.TEST)
            self.assertEqual(monitor.source_channel(), monitor.TEST)

    def test_stable_default_ignores_prereleases_and_never_reads_listing(self):
        docs = self.test_docs([self.prerelease()], stable="v1.1.0")
        with self.channel(None), self.local_github(docs) as routes:
            self.assertEqual(monitor.latest_source_release(), ("v1.1.0", self.objects["v1.1.0"][1]))
            self.assertNotIn(monitor._TEST_LISTING, routes)
            self.assertEqual(routes[1], "/releases/latest")
        with self.channel(monitor.STABLE), self.local_github(docs) as routes:
            self.assertEqual(monitor.latest_source_release()[0], "v1.1.0")
            self.assertNotIn(monitor._TEST_LISTING, routes)

    def test_production_stable_entrance_rejects_a_prerelease(self):
        docs = self.test_docs([self.prerelease()])
        docs["/releases/latest"]["prerelease"] = True
        with self.channel(None), self.local_github(docs), self.assertRaises(monitor.Mismatch):
            monitor.latest_source_release()

    def test_test_channel_discovers_highest_prerelease_with_full_identity_and_notes(self):
        releases = [self.prerelease("v1.3.0"), self.prerelease("v1.2.0")]
        docs = self.test_docs(releases, stable="v1.1.0")
        annotation = docs["/git/tags/" + self.objects["v1.3.0"][0]]
        annotation["message"] = "Pivot-Update: non_breaking\nReal test release notes\n"
        with self.channel(monitor.TEST), self.local_github(docs) as routes:
            expected = ("v1.3.0", self.objects["v1.3.0"][1], "Real test release notes", "non_breaking")
            self.assertEqual(monitor.latest_source_details(), expected)
            self.assertEqual(routes[1], monitor._TEST_LISTING)
            self.assertEqual(routes[2], "/releases/tags/v1.3.0")
            self.assertNotIn("/releases/latest", routes)
            self.assertEqual(routes[3:], ["/git/ref/tags/v1.3.0",
                                         "/git/tags/" + self.objects["v1.3.0"][0]])
        with self.channel(monitor.TEST):
            watcher, main = self.new_monitor()
            with self.local_github(docs), watcher.running(main):
                self.assertTrue(wait_for(lambda: watcher.snapshot() ==
                                        {"state": "available", "version": "1.3.0"}))
                self.assertEqual(watcher.candidate(), expected[:2])
                self.assertEqual(watcher.candidate_details(fresh=True), expected)

    def test_test_channel_ignores_stable_and_draft_but_selects_highest_prerelease(self):
        """The real /releases listing mixes stable, draft and prerelease entries."""
        low, high = self.prerelease("v1.2.0"), self.prerelease("v1.3.0")
        stable = dict(low, tag_name="v1.1.0", prerelease=False,
                      html_url=f"https://github.com/{monitor.REPO}/releases/tag/v1.1.0")
        draft = dict(high, tag_name="v1.9.0", draft=True, published_at=None,
                     html_url=f"https://github.com/{monitor.REPO}/releases/tag/v1.9.0")
        # Newest-first, with stable/draft entries interleaved ahead of both candidates.
        docs = self.test_docs([high, draft, stable, low], stable="v1.1.0")
        annotation = docs["/git/tags/" + self.objects["v1.3.0"][0]]
        annotation["message"] = "Pivot-Update: non_breaking\nReal test release notes\n"
        expected = ("v1.3.0", self.objects["v1.3.0"][1], "Real test release notes", "non_breaking")
        with self.channel(monitor.TEST), self.local_github(docs) as routes:
            self.assertEqual(monitor.latest_source_details(), expected)
            self.assertEqual(routes[1], monitor._TEST_LISTING)
            self.assertEqual(routes[2], "/releases/tags/v1.3.0")
            self.assertNotIn("/releases/tags/v1.1.0", routes)
            self.assertNotIn("/releases/tags/v1.9.0", routes)
            self.assertNotIn("/releases/latest", routes)
            self.assertEqual(routes[3:], ["/git/ref/tags/v1.3.0",
                                         "/git/tags/" + self.objects["v1.3.0"][0]])
        # The stable entrance is unchanged even with a mixed listing present.
        with self.channel(None), self.local_github(docs) as routes:
            self.assertEqual(monitor.latest_source_release(), ("v1.1.0", self.objects["v1.1.0"][1]))
            self.assertNotIn(monitor._TEST_LISTING, routes)
            self.assertEqual(routes[1], "/releases/latest")
        # Only stable/draft entries leave no valid test candidate.
        with self.channel(monitor.TEST), self.local_github(self.test_docs([stable, draft, stable])), \
                self.assertRaises(monitor.Mismatch):
            monitor.latest_source_release()

    def test_test_channel_rejects_any_stable_draft_mutable_or_mismatched_entry(self):
        base = self.prerelease()
        bad = [("prerelease", False), ("prerelease", None), ("draft", True), ("draft", None),
               ("immutable", False), ("immutable", 1), ("published_at", None),
               ("html_url", f"https://github.com/other/repo/releases/tag/{base['tag_name']}"),
               ("tag_name", "v1.2.0-rc.1"), ("tag_name", "v01.2.0")]
        for field, value in bad:
            docs = self.test_docs([dict(base, **{field: value})])
            with self.subTest(field=field, value=value), self.channel(monitor.TEST), \
                    self.local_github(docs), self.assertRaises(monitor.Mismatch):
                monitor.latest_source_release()
        for field in ("draft", "prerelease", "immutable", "published_at", "html_url"):
            docs = self.test_docs([base])
            del docs[monitor._TEST_LISTING][0][field]
            with self.subTest(missing=field), self.channel(monitor.TEST), \
                    self.local_github(docs), self.assertRaises(monitor.Mismatch):
                monitor.latest_source_release()

    def test_test_channel_rejects_invalid_listing_and_exact_tag_disagreement(self):
        for listing in (None, [], "v1.2.0", [None], [dict(self.prerelease(), extra="x")],
                        [self.prerelease()] * (monitor._MAX_LISTING + 1)):
            docs = self.test_docs()
            docs[monitor._TEST_LISTING] = listing
            with self.subTest(listing=type(listing).__name__), self.channel(monitor.TEST), \
                    self.local_github(docs), self.assertRaises(monitor.Mismatch):
                monitor.latest_source_release()
        docs = self.test_docs([self.prerelease()])
        del docs["/releases/tags/v1.2.0"]
        with self.channel(monitor.TEST), self.local_github(docs), \
                self.assertRaises((monitor.Mismatch, OSError)):
            monitor.latest_source_release()
        docs = self.test_docs([self.prerelease()])
        docs["/releases/tags/v1.2.0"]["prerelease"] = False
        with self.channel(monitor.TEST), self.local_github(docs), self.assertRaises(monitor.Mismatch):
            monitor.latest_source_release()

    def test_test_channel_still_requires_same_repo_annotated_tag_and_declaration(self):
        docs = self.test_docs([self.prerelease()])
        docs[""]["id"] = 11
        with self.channel(monitor.TEST), self.local_github(docs), self.assertRaises(monitor.Mismatch):
            monitor.latest_source_release()
        docs = self.test_docs([self.prerelease()])
        ref = "/git/ref/tags/v1.2.0"
        docs[ref]["object"] = {"type": "commit", "sha": self.objects["v1.2.0"][1]}
        with self.channel(monitor.TEST), self.local_github(docs), self.assertRaises(monitor.Mismatch):
            monitor.latest_source_release()
        docs = self.test_docs([self.prerelease()])
        with self.channel(monitor.TEST), self.local_github(docs):
            with self.assertRaises(monitor.Mismatch):
                monitor.latest_source_details()
            docs["/git/tags/" + self.objects["v1.2.0"][0]]["message"] = (
                "Pivot-Update: breaking_reversible\nCheck the risk marker.\n")
            self.assertEqual(monitor.latest_source_details(),
                             ("v1.2.0", self.objects["v1.2.0"][1],
                              "Check the risk marker.", "breaking_reversible"))


if __name__ == "__main__":
    unittest.main()

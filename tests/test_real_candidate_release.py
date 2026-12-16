"""Opt-in first install of an independently produced, unsigned product build.

No test key is persisted or trusted by real installations. Only the GitHub
responses are emulated; the package, Web frontend, browser and database are
real. The supplied build SHA and hashes are independent evidence, not taken
from an untrusted download to bootstrap trust.
"""

import hashlib
import http.client
import io
import json
import os
import subprocess
import tarfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

import test_stage_release as fixture
from tools import first_install, launch_managed_web, stage_release

ROOT = Path(__file__).resolve().parents[1]


def sha(data):
    return hashlib.sha256(data).hexdigest()


class CandidateInstall(fixture.StagingFixture):
    def use_candidate(self, directory):
        manifest = (directory / "manifest.UNSIGNED.json").read_bytes()
        self.assertEqual(sha(manifest), os.environ["PIVOT_REAL_MANIFEST_SHA256"])
        unsigned = stage_release.canonical(manifest)
        self.assertEqual({name for name, value in unsigned.items() if value is None},
                         {"version", "sequence", "published_at", "expires_at"})
        commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
        self.assertEqual(commit, unsigned["build_id"])
        self.assertEqual(commit, os.environ["PIVOT_REAL_COMMIT"])
        foundation = (directory / "foundation.candidate.json").read_bytes()
        base = sha(foundation)
        self.assertEqual(base, os.environ["PIVOT_REAL_FOUNDATION_SHA256"])
        for name, expected in stage_release.canonical(foundation)["files"].items():
            path = ROOT / name
            self.assertTrue(path.resolve().is_relative_to(ROOT))
            data = path.read_bytes() if path.is_file() else subprocess.check_output(
                ["git", "cat-file", "blob", "HEAD:" + name], cwd=ROOT)
            self.assertEqual(sha(data), expected, name)
        archive = (directory / (unsigned["archive_sha256"] + ".tar")).read_bytes()
        self.assertEqual(len(archive), unsigned["archive_size"])
        self.assertEqual(sha(archive), unsigned["archive_sha256"])
        files = unsigned["files"]
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:") as package:
            for field, (path, limit) in stage_release.SIDECARS.items():
                with package.extractfile(path) as stream:
                    data = stream.read(limit + 1)
                self.assertEqual(sha(data), files[path])
                self.sidecars[field] = fixture.b64(data)
        self.m = unsigned | {name: self.m[name] for name, value in unsigned.items() if value is None}
        self.payload = archive
        tag = "v" + self.m["version"]
        name = unsigned["archive_sha256"] + ".tar"
        self.asset = {"name": name, "state": "uploaded", "size": len(archive), "digest": "sha256:" + sha(archive),
                      "browser_download_url": f"{self.host}/releases/download/{tag}/{name}"}
        self.release.update(tag_name=tag, html_url=f"{self.host}/releases/tag/{tag}", assets=[self.asset])
        return base

    @staticmethod
    def command_with_local_feed(*args):
        cmd = first_install_command(*args)
        feed = (Path(args[1]["directory"]) / "feed.json").read_bytes()
        code = f"""
import sys, runpy, http.client, io
from email.message import Message
feed = {feed!r}
def signed_test_feed(connection):
    assert connection.host == "raw.githubusercontent.com"
    body = io.BytesIO(feed)
    body.status = 200
    body.headers = Message()
    body.headers["Content-Length"] = str(len(feed))
    return body
http.client.HTTPSConnection.request = lambda *_args, **_kw: None
http.client.HTTPSConnection.getresponse = signed_test_feed
sys.argv[0] = {cmd[3]!r}
runpy.run_path({cmd[3]!r}, run_name="__main__")
"""
        return [*cmd[:3], "-c", code, *cmd[4:]]

    def verify_browser(self, port):
        from playwright.sync_api import sync_playwright

        origin = f"http://127.0.0.1:{port}"
        files = self.m["files"]
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ["PIVOT_REAL_CHROME"])
            context = browser.new_context(viewport={"width": 1440, "height": 900})
            responses, failures, errors, blocked = {}, [], [], []

            def intercept(route):
                if route.request.url.startswith(origin + "/"):
                    route.continue_()
                else:
                    blocked.append(urlsplit(route.request.url).hostname)
                    route.abort()

            context.route("**/*", intercept)
            page = context.new_page()
            page.on("response", lambda obj: responses.__setitem__(obj.url, obj))
            page.on("requestfailed", lambda request: failures.append(request.url) if request.url.startswith(
                origin + "/pivot2/assets/") else None)
            page.on("pageerror", lambda error: errors.append(type(error).__name__))
            try:
                with page.expect_response(lambda r: r.url == origin + "/pivot2/api/v1/user/snapshot", timeout=12000):
                    html = page.goto(origin + "/pivot2/", wait_until="domcontentloaded", timeout=12000)
                self.assertEqual(html.status, 200)
                self.assertEqual(sha(html.body()), files["frontend/dist/index.html"])
                src, signed_path = first_install.web_entry(html.body(), files)
                nav = page.locator('[data-mc="app-rail"]')
                nav.wait_for(state="visible", timeout=12000)
                nav.get_by_role("button", name="设置", exact=True).click()
                appearance = page.get_by_role("dialog", name="外观", exact=True)
                appearance.wait_for(state="visible", timeout=7000)
                appearance.get_by_role("button", name="安全与记忆", exact=True).click(timeout=7000)
                page.get_by_role("dialog", name="设置", exact=True).wait_for(state="visible", timeout=7000)
                self.assertEqual(responses[origin + "/pivot2/api/v1/user/snapshot"].status, 200)
                self.assertEqual(responses[origin + src].status, 200)
                self.assertEqual(sha(responses[origin + src].body()), files[signed_path])
                styles = [r for url, r in responses.items() if url.startswith(origin + "/pivot2/assets/")
                          and r.request.resource_type == "stylesheet"]
                self.assertTrue(styles)
                for response in styles:
                    name = "frontend/dist" + urlsplit(response.url).path.removeprefix("/pivot2")
                    self.assertEqual(response.status, 200)
                    self.assertEqual(sha(response.body()), files[name])
                self.assertEqual(failures, [])
                self.assertEqual(errors, [])
                print("isolated browser: build=" + self.m["build_id"] + "; entry=" + src
                      + "; application + Settings + API loaded; external resources blocked="
                      + ",".join(sorted(set(v for v in blocked if v))))
            finally:
                context.close()
                browser.close()

    def test_actual_public_candidate(self):
        if not os.getenv("PIVOT_REAL_CANDIDATE_DIR"):
            self.skipTest("Opt in with an independently verified unsigned build and a fresh browser")
        candidate = Path(os.environ["PIVOT_REAL_CANDIDATE_DIR"]).resolve(strict=True)
        base = self.use_candidate(candidate)
        home = self.root / "product"
        args = dict(home=home, pg_bin=os.environ["PIVOT_REAL_PG_BIN"], key=self.pin,
                    foundation_sha=base, domain="http://pivot.test/pivot2/", magpie_port=26001,
                    magpie_web_port=26002)
        with patch.object(first_install, "web_command", side_effect=self.command_with_local_feed):
            with first_install.first_install(launch_managed_web, stage_release, **args) as (proof, pg, web):
                self.assertEqual(proof["state"], "local-ready")
                self.assertFalse(proof["ingress_verified"])
                port = proof["local_port"]
                self.verify_browser(port)
                health = json.loads(first_install.get(port, "/pivot2/api/health", 1024))
                self.assertEqual(health["plugins"], 4)
                with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=5)) as conn:
                    conn.request("GET", "/pivot2/api/v1/user/worker-package")
                    with conn.getresponse() as response:
                        self.assertEqual(response.status, 200)
                        worker = response.read(2**20)
                        self.assertEqual(response.getheader("X-Pivot-Sha256"), sha(worker))
                with tarfile.open(fileobj=io.BytesIO(worker), mode="r:gz") as bundle:
                    expected = sorted(p for p in launch_managed_web.FOUNDATION_RESOURCES
                                      if p.startswith("pivot_worker/"))
                    self.assertEqual(sorted(bundle.getnames()), expected)
                    for name in expected:
                        with bundle.extractfile(name) as stream:
                            self.assertEqual(sha(stream.read()), sha((ROOT / name).read_bytes()))
                self.assertIsNone(pg.poll())
                self.assertIsNone(web.poll())
        self.assertIsNotNone(pg.poll())
        self.assertIsNotNone(web.poll())


first_install_command = first_install.web_command

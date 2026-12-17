from datetime import datetime, timedelta, timezone
from hashlib import sha256
import unittest

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from pivot_release_update.discovery import (
    COMPAT_PATH, PluginContract, ReleaseDiscovery, ReleasePreview,
)
from pivot_release_update.manifest import Release, canonical_json
from pivot_release_update.web import register_release_status


class Source:
    def __init__(self, key):
        self.key = key
        self.calls = []
        self.compat = canonical_json({
            "v": 1, "build_id": "build-new", "apis": ["pivot.plugin/v1"],
            "runners": ["claude-code"], "renderers": ["generic"], "builtins": ["research"],
        })
        self.changes = {}
        self.bad_sig = False
        self.with_compatibility = True

    def read_manifest(self):
        self.calls.append("manifest")
        files = {"pivot_app/main.py": "1" * 64, "frontend/dist/index.html": "2" * 64}
        if self.with_compatibility:
            files[COMPAT_PATH] = sha256(self.compat).hexdigest()
        document = {
            "v": 1, "channel": "stable", "sequence": 4, "version": "1.2.0", "build_id": "build-new",
            "published_at": "2026-12-14T00:00:00Z", "expires_at": "2026-12-16T00:00:00Z",
            "os": "linux", "arch": "amd64", "updater_protocol": 1, "schema": "pg-1",
            "worker_protocol": 2, "archive_size": 1024, "archive_sha256": "0" * 64, "files": files,
        }
        raw = canonical_json({**document, **self.changes})
        return raw, b"0" * 64 if self.bad_sig else self.key.sign(raw)

    def read_compatibility(self, _):
        self.calls.append("compatibility")
        return self.compat


def plugin(**change):
    return PluginContract(**{
        "name": "my-docs", "version": "1.0", "digest": "3" * 64, "api": "pivot.plugin/v1",
        "runner": "claude-code", "renderer": "generic", "followups": ("research",),
        **change,
    })


class PreviewTests(unittest.TestCase):
    def setUp(self):
        key = Ed25519PrivateKey.generate()
        self.source = Source(key)
        self.current = Release("1.1.0", "build-running", 3, "pg-1", 2)
        self.now = datetime(2026, 12, 15, tzinfo=timezone.utc)
        self.args = dict(current=self.current, source=self.source, public_key=key.public_key().public_bytes_raw(),
                         platform=("linux", "amd64"), high_water=3, ready=lambda: True, now=lambda: self.now)

    def test_absent_trust_or_adapter_does_not_touch_origin(self):
        for change in ({"public_key": None}, {"ready": None}, {"ready": lambda: False}, {"current": None}):
            with self.subTest(change=change):
                preview = ReleaseDiscovery(**{**self.args, **change})
                self.assertEqual(preview.check(()).state, "unconfigured")
        self.assertEqual(self.source.calls, [])

    def test_verified_distinct_running_and_candidate_identity(self):
        view = ReleaseDiscovery(**self.args)
        initial = view.read((plugin(),))
        self.assertEqual(initial.state, "unchecked")
        self.assertEqual(self.source.calls, [])
        checked = view.check((plugin(),))
        self.assertEqual(checked.state, "available")
        self.assertEqual(checked.current.build_id, "build-running")
        self.assertEqual(checked.target.build_id, "build-new")
        self.assertEqual(view.read((plugin(),)), checked)
        self.assertEqual(self.source.calls, ["manifest", "compatibility"])

    def test_bad_signature_never_fetches_compatibility(self):
        self.source.bad_sig = True
        view = ReleaseDiscovery(**self.args)
        self.assertEqual(view.check(()).state, "unchecked")
        self.assertEqual(self.source.calls, ["manifest"])
        self.assertIsNone(view.read(()).target)

    def test_compatibility_missing_or_not_bound_to_manifest_stays_blocked(self):
        view = ReleaseDiscovery(**self.args)
        for setup in (
            lambda: setattr(self.source, "with_compatibility", False),
            lambda: setattr(self.source, "with_compatibility", True),
        ):
            setup()
            if self.source.with_compatibility:
                self.source.changes["files"] = {
                    "pivot_app/main.py": "1" * 64, "frontend/dist/index.html": "2" * 64,
                    COMPAT_PATH: "7" * 64,
                }
            result = view.check(())
            self.assertEqual(result.state, "blocked")
            self.assertEqual(result.findings[0].code, "compatibility_unknown")

    def test_inventory_unknown_is_not_empty_and_disk_is_not_rescanned(self):
        view = ReleaseDiscovery(**self.args)
        result = view.check(None)
        self.assertEqual(result.findings[0].code, "plugin_inventory_unknown")
        self.assertEqual(view.read(()).state, "unchecked")
        self.assertEqual(view.check(()).state, "available")
        self.assertEqual(self.source.calls, ["manifest", "compatibility"] * 2)

    def test_active_user_plugin_reports_specific_structural_mismatches(self):
        view = ReleaseDiscovery(**self.args)
        result = view.check((
            plugin(name="research", runner="tool-script", renderer="custom", api="pivot.plugin/v2",
                   followups=("not-installed",)),
        ))
        self.assertEqual(result.state, "blocked")
        self.assertEqual({item.code for item in result.findings}, {
            "plugin_builtin_collision", "plugin_api_unsupported", "plugin_runner_unsupported",
            "plugin_renderer_unsupported", "plugin_followup_missing",
        })
        self.assertEqual({item.plugin for item in result.findings}, {"research"})
        self.assertNotIn("digest", result.dto()["findings"][0])

    def test_expired_snapshot_and_plugin_digest_change_do_not_show_old_candidate(self):
        view = ReleaseDiscovery(**self.args)
        view.check((plugin(),))
        self.assertEqual(view.read((plugin(digest="4" * 64),)).state, "unchecked")
        self.now += timedelta(minutes=10)
        self.assertEqual(view.read((plugin(),)).state, "unchecked")
        self.assertIsNone(view.read((plugin(),)).target)
        self.assertEqual(self.source.calls, ["manifest", "compatibility"])

    def test_wrong_platform_and_migration_block_before_compatibility_request(self):
        view = ReleaseDiscovery(**self.args)
        for change in ({"schema": "pg-2"}, {"os": "macos"}, {"sequence": 1, "version": "1.0.0"}):
            self.source.changes = change
            self.assertEqual(view.check(()).state, "blocked")
        self.assertEqual(self.source.calls, ["manifest"] * 3)

    def test_unchanged_signed_version_reports_current_without_compatibility_fetch(self):
        view = ReleaseDiscovery(**self.args)
        self.source.changes = {"version": self.current.version, "sequence": self.current.sequence,
                               "build_id": self.current.build_id}
        self.assertEqual(view.check(()).state, "current")
        self.assertEqual(self.source.calls, ["manifest"])

    def test_read_route_does_not_call_fetch_or_expose_secrets_and_has_no_mutation(self):
        view = ReleaseDiscovery(**self.args)
        authorized = []

        def owner(request: Request):
            header = request.headers.get("origin")
            authorized.append(header)
            if request.cookies.get("fake-owner") != "fixture" or (header and header != "http://localhost"):
                raise HTTPException(403, "hidden configuration")

        app = FastAPI()
        register_release_status(app, authorize=owner, read=lambda: view.read((plugin(),)))
        url = "/api/v1/user/release-status"
        client = TestClient(app, base_url="http://localhost")
        response = client.get(url)
        self.assertEqual(response.status_code, 403)
        self.assertNotIn("hidden configuration", response.text)
        client.cookies.set("fake-owner", "fixture")
        self.assertEqual(client.get(url, headers={"origin": "https://other.test"}).status_code, 403)
        self.assertEqual(client.post(url, json={}).status_code, 405)
        response = client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(response.json()["state"], "unchecked")
        self.assertEqual(response.json()["current"]["build_id"], "build-running")
        self.assertEqual(self.source.calls, [])
        view.check((plugin(),))
        response = client.get(url)
        self.assertEqual(response.json()["target"]["build_id"], "build-new")
        self.assertEqual(self.source.calls, ["manifest", "compatibility"])
        self.assertEqual(len(authorized), 4)

    def test_unconfigured_route_has_no_invented_version(self):
        app = FastAPI()
        register_release_status(app, authorize=lambda _: None)
        response = TestClient(app).get("/api/v1/user/release-status")
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()["current"])
        self.assertEqual(response.json()["state"], "unconfigured")


if __name__ == "__main__":
    unittest.main()

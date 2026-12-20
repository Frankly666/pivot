"""No processes should run against linked state, even for version checks."""
from pathlib import Path
from contextlib import nullcontext
from dataclasses import replace
import hashlib
import json
import tempfile
import unittest
from unittest.mock import patch

from deploy import preview


class PrivatePreviewTest(unittest.TestCase):
    def setUp(self):
        # Exercise the Linux installer contract on developer Macs as a unit.
        self.enterContext(patch.object(preview.sys, "platform", "linux"))
        self.enterContext(patch.object(preview.platform, "machine", return_value="x86_64"))

    def test_links_stop_before_first_child_or_external_change(self):
        with tempfile.TemporaryDirectory() as parent:
            folder = Path(parent).resolve()
            state = folder / "private-data"
            outside = folder / "external"
            outside.mkdir(mode=0o700)
            keep = outside / "keep"
            keep.write_text("unchanged")
            for suffix, target in [
                ("", outside), ("postgres", outside), ("postgres/base/data", outside),
                ("postgres/pg_wal/old", keep), ("logs", outside), ("logs/magpie.log", keep),
                ("logs/postgres.log", keep), ("logs/broken", outside / "missing"),
                ("settings.json", keep), ("runtime/bin/python", keep), ("home/.config", outside),
                ("home/.config/magpie/missing", outside / "missing"),
            ]:
                with self.subTest(link=suffix), patch.object(preview, "STATE", state), \
                        patch.object(preview.subprocess, "Popen") as popen:
                    link = state / suffix
                    link.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                    link.symlink_to(target)
                    before = (outside.stat().st_mtime_ns, keep.stat().st_mtime_ns, keep.read_bytes())
                    with self.assertRaisesRegex(preview.Blocked, "链接"):
                        preview.run(preview.Ports(18771))
                    popen.assert_not_called()
                    self.assertEqual(before, (outside.stat().st_mtime_ns, keep.stat().st_mtime_ns, keep.read_bytes()))
                    self.assertFalse((state / ".lock").exists())
                    link.unlink()
                    while link.parent != folder:
                        link = link.parent
                        link.rmdir()

    def test_regular_private_tree(self):
        with tempfile.TemporaryDirectory() as parent:
            state = Path(parent).resolve()
            (state / "postgres").mkdir()
            (state / "postgres/PG_VERSION").write_text("16")
            preview.preflight(state)
            (state / "postgres/PG_VERSION").chmod(0o600)
            state.chmod(0o755)
            with self.assertRaisesRegex(preview.Blocked, "0700"):
                preview.preflight(state)

    def test_missing_database_never_recreates_cluster(self):
        with tempfile.TemporaryDirectory() as parent:
            state = Path(parent).resolve()
            (state / "settings.json").write_text('{"port": 18771}')
            for key in ("console", "postgres", "gateway", "owner"):
                preview.private_write(state / (key + ".key"), "x" * 43)
            with patch.object(preview, "STATE", state), patch.object(preview.subprocess, "Popen") as child:
                with self.assertRaisesRegex(preview.Blocked, "原数据不完整"):
                    preview.verify_existing(preview.Ports(18771))
                child.assert_not_called()
                self.assertFalse((state / "postgres").exists())

    def test_wrong_postgres_version_does_not_consume_first_install(self):
        with tempfile.TemporaryDirectory() as parent:
            root = Path(parent).resolve()
            lock = root / "deploy/magpie-release.lock"
            binary = root / "bin/magpie"
            dist = root / "frontend/dist/index.html"
            for item in (lock, binary, dist):
                item.parent.mkdir(parents=True, exist_ok=True)
            binary.write_bytes(b"fixture")
            dist.touch()
            lock.write_text(json.dumps({"assets": {"linux-x86_64": {
                "sha256": hashlib.sha256(b"fixture").hexdigest()}}}))
            state = root / "private-data"
            with patch.multiple(preview, ROOT=root, MAGPIE=binary, STATE=state), \
                 patch.object(preview, "bind", side_effect=lambda _: nullcontext()), \
                 patch.object(preview, "pg_bin", return_value=Path("/fixture")), \
                 patch.object(preview, "runtime") as runtime, patch.object(preview, "configure") as configure, \
                 patch.object(preview.subprocess, "check_output", return_value="postgres (PostgreSQL) 17.1") as output:
                with self.assertRaisesRegex(preview.Blocked, "请使用 PostgreSQL 16"):
                    preview.run(preview.Ports(18771))
                runtime.assert_not_called()
                configure.assert_not_called()
                self.assertEqual(output.call_args.kwargs["env"]["HOME"], str(state / "home"))
                self.assertEqual({item.name for item in state.iterdir()}, {".lock"})

    def test_magpie_output_never_opens_a_log(self):
        with tempfile.TemporaryDirectory() as parent, patch.object(preview, "STATE", Path(parent).resolve()), \
                patch.object(preview.subprocess, "Popen") as child:
            child.return_value.poll.return_value = 1
            with self.assertRaisesRegex(preview.Blocked, "请检查体验包及本机端口"):
                with preview.service("magpie", ["fixture"], {}, [], wait=0):
                    self.fail("did not start")
            self.assertFalse(list(Path(parent).resolve().iterdir()))
            self.assertEqual(child.call_args.kwargs["stdout"], preview.subprocess.DEVNULL)
            self.assertEqual(child.call_args.kwargs["stderr"], preview.subprocess.DEVNULL)

    def test_browser_ticket_expiry_and_rotation(self):
        from deploy.preview_web import BrowserSession

        with patch("deploy.preview_web.monotonic", return_value=20) as tick:
            browser = BrowserSession()
            first = browser.issue()
            self.assertTrue(browser.accepts(first))
            second = browser.issue()
            self.assertFalse(browser.accepts(first))
            self.assertTrue(browser.accepts(second))
            self.assertFalse(BrowserSession().accepts(second))
            tick.return_value += 12 * 60 * 60
            self.assertFalse(browser.accepts(second))

    def test_server_console_session_and_non_delivery(self):
        import httpx
        from starlette.applications import Starlette
        from starlette.routing import Route
        from starlette.testclient import TestClient
        from deploy.preview_web import LocalCatalog, console
        from pivot_app.model_catalog import ConsoleDto
        from pivot_app.settings import AppSettings

        console_key = "fixture-CONSOLE-KEY-private"
        gateway_key = "fixture-GATEWAY-KEY-private"
        official = "fixture-MAGPIE-original-private-cookie"
        expected = "magpie_web_fixture=" + official
        forwarded = []

        def upstream(request):
            key = request.headers.get("cookie")
            name = request.url.path
            forwarded.append((name, key))
            if name == "/_magpie/sign-in":
                self.assertIsNone(key)
                self.assertEqual(request.content, ("key=" + console_key).encode())
                return httpx.Response(303, headers={"set-cookie": expected + "; Path=/; HttpOnly"})
            if name == "/api/session-expired":
                return httpx.Response(401, text=console_key)
            self.assertEqual(key, expected)
            self.assertIsNone(request.headers.get("authorization"))
            if name == "/api/body":
                return httpx.Response(422, text=console_key)
            if name == "/api/redirect":
                return httpx.Response(303, headers={"location": "/?key=" + official})
            if name == "/api/gateway":
                return httpx.Response(200, json={"key": gateway_key})
            return httpx.Response(200, json={"ok":True}, headers={"set-cookie": expected})

        with tempfile.TemporaryDirectory() as parent:
            key_file = Path(parent).resolve() / "console.key"
            key_file.write_text(console_key)
            key_file.chmod(0o600)
            settings = replace(AppSettings.from_env(), model_console_backend="http://127.0.0.1:18774",
                               model_gateway_url="http://127.0.0.1:18773", model_console_mode="same-origin",
                               model_console_key_file=str(key_file), model_api_key=gateway_key)
            catalog = LocalCatalog(settings)

            async def route(request):
                return await console(request, catalog)

            transport = httpx.MockTransport(upstream)
            client, async_client = httpx.Client, httpx.AsyncClient
            with TestClient(Starlette(routes=[Route("/magpie/{rest:path}", route, methods=["GET", "POST"])])) as browser, \
                patch.object(catalog, "console_dto", return_value=ConsoleDto(state="ready")), \
                patch("deploy.preview_web.httpx.Client", side_effect=lambda **kw: client(transport=transport, **kw)), \
                patch("deploy.preview_web.httpx.AsyncClient", side_effect=lambda **kw: async_client(transport=transport, **kw)):
                self.assertEqual(browser.get("/magpie/api/state").status_code, 401)
                view, cookies = catalog.console_response({"host":"127.0.0.1:18771"},
                    {"pivot_owner":"must-strip","magpie_web_fixture":"untrusted"})
                self.assertEqual(view.state, "ready")
                self.assertEqual(cookies, [])
                self.assertEqual(forwarded, [("/_magpie/sign-in", None), ("/api/state", expected)])
                response = browser.get("/magpie/api/state", headers={"cookie":"pivot_preview=no; magpie_web_fixture=no",
                                                                     "authorization":"Bearer dont-pass"})
                self.assertEqual(response.json(), {"ok":True})
                self.assertNotIn("set-cookie", response.headers)
                action_count = len(forwarded)
                self.assertEqual(browser.post("/magpie/_magpie/sign-in", data={"key":"untrusted"}).status_code, 404)
                self.assertEqual(len(forwarded), action_count)
                for name in ("body", "redirect", "gateway"):
                    response = browser.get("/magpie/api/" + name)
                    self.assertEqual(response.status_code, 502)
                    self.assertNotIn("location", response.headers)
                    self.assertNotIn("set-cookie", response.headers)
                    for value in (console_key, gateway_key, official):
                        self.assertNotIn(value, response.text)
                self.assertEqual(browser.get("/magpie/api/session-expired").status_code, 401)
                self.assertEqual(browser.get("/magpie/api/state").status_code, 401)
                self.assertEqual(catalog.console_response({"host":"127.0.0.1:18771"}, {})[1], [])
                self.assertEqual(browser.get("/magpie/api/state").status_code, 200)

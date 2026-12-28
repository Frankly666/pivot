"""The real browser policy with a synthetic accepted peer. Never touch a live owner."""
import asyncio
from pathlib import Path
import subprocess
import sys
from time import time
from types import SimpleNamespace

import httpx
import pytest

from pivot_cloud.access import COOKIE, ENDPOINT, _code
from pivot_cloud.gateway import Gateway, _stream
from pivot_cloud.peer import _MARK

ORIGIN = "http://owner.pivot.test"
UID = 37425
CONFIG = {"mode": "intranet-http", "version": "test", "instance_id": "ff" * 16}
WRITE = {"Origin": ORIGIN, "X-Pivot-Intent": "access"}
PASSWORD = "a private test passphrase"


@pytest.fixture
def edge(tmp_path):
    site = tmp_path / "frontend/dist"
    site.mkdir(parents=True)
    (site / "index.html").write_text("<head></head>")
    key = tmp_path / "owner.key"
    key.write_text("a" * 64)
    key.chmod(0o600)
    settings = SimpleNamespace(root_dir=tmp_path, intranet_ingress_uid=UID, cloud_origin=ORIGIN,
                               terminal_cookie=key.read_text(), port=18771)
    app = SimpleNamespace(state=SimpleNamespace(settings=settings))
    return Gateway(app, CONFIG, None, "/owner.sock", (), owner_state=tmp_path)


def browser(edge, uid=UID):
    async def accepted(scope, receive, send):
        await edge(dict(scope, server=None, client=None, **{"pivot.intranet_peer": (_MARK, uid)}), receive, send)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=accepted), base_url=ORIGIN, trust_env=False)


def code(edge, minutes_ago=0):
    a = edge.access
    return _code(a.key, a.data["nonce"], int(time() // 60) - minutes_ago)


async def post(client, action, **args):
    return await client.post(ENDPOINT, headers=WRITE, json={"action": action, **args})


async def test_locked_even_on_migrated_instance(edge):
    with pytest.raises(ValueError):
        Gateway(edge.app, CONFIG, None, "/owner.sock", ())
    async with browser(edge) as visitor, browser(edge, UID + 1) as outsider:
        page = await visitor.get("/pivot2/")
        assert page.status_code == 200 and 'name="pivot-owner-access"' in page.text
        assert (await visitor.get(ENDPOINT)).json() == {"mode": "claim", "authorized": False}
        assert (await outsider.get(ENDPOINT)).status_code == 403
        for path in ("/pivot2/api/v1/user/snapshot", "/pivot2/api/v1/user/stream", "/magpie/",
                     "/_magpie/sign-in", "/pivot2/api/v1/user/cloud/companion", "/api/health"):
            response = await visitor.get(path)
            assert response.status_code == 401 and "www-authenticate" not in response.headers
        assert (await visitor.post(ENDPOINT, headers={**WRITE, "Origin": "http://other.test"},
                                   json={"action": "skip"})).status_code == 403
        assert (await visitor.post(ENDPOINT, headers=WRITE, json={"large": "s"*5000})).status_code == 400
        assert (await post(visitor, "skip", code=code(edge))).status_code == 400
        assert (await post(visitor, "set", password=PASSWORD, code=code(edge, 11))).status_code == 401
        assert (await post(visitor, "set", password="too short", code=code(edge))).status_code == 422


async def test_claim_race_rotate_expire_and_logout(edge):
    async with browser(edge) as a, browser(edge) as b:
        pin = code(edge)
        results = await asyncio.gather(*[post(client, "set", code=pin, password=PASSWORD) for client in (a, b)])
        assert sorted(response.status_code for response in results) == [200, 403]
        owner, second = (a, b) if results[0].status_code == 200 else (b, a)
        saved = edge.access.path
        assert saved.stat().st_mode & 0o777 == 0o600
        assert PASSWORD not in saved.read_text() and pin not in saved.read_text()
        assert (await post(second, "login", current=PASSWORD)).status_code == 200
        old = list(edge.access.sessions.values())
        assert (await post(owner, "set", current="wrong", password=PASSWORD)).status_code == 401
        assert (await post(owner, "set", current=PASSWORD, password=PASSWORD+"!")).status_code == 200
        assert all(not d.active for d in old)
        assert (await second.get(ENDPOINT + "/check")).status_code == 401
        assert (await post(second, "login", current=PASSWORD)).status_code == 401
        assert (await post(second, "login", current=PASSWORD+"!")).status_code == 200
        next(reversed(edge.access.sessions.values())).until = 0
        assert (await second.get(ENDPOINT + "/check")).status_code == 401
        raw = owner.cookies.get(COOKIE)
        assert (await post(owner, "logout")).status_code == 200
        assert (await owner.get(ENDPOINT+"/check", headers={"cookie": COOKIE+"="+raw})).status_code == 401


async def test_pair_survives_restart_and_recovery_requires_local_access(edge):
    async with browser(edge) as a:
        pin = code(edge)
        response = await post(a, "skip", risk="understood", code=pin)
        assert "HttpOnly" in response.headers["set-cookie"] and "SameSite=strict" in response.headers["set-cookie"]
        root = edge.access.path.parent
        fresh = Gateway(edge.app, CONFIG, None, "/owner.sock", (), owner_state=root)
        async with browser(fresh) as other:
            assert (await post(other, "pair", code=pin)).status_code == 401
            other.cookies.update(a.cookies)
            assert (await other.get(ENDPOINT+"/check")).status_code == 204
            assert (await post(other, "set", password=PASSWORD)).status_code == 200
            assert (await post(other, "disable", current=PASSWORD)).status_code == 400
            assert (await post(other, "disable", current=PASSWORD, risk="understood")).status_code == 200
            assert (await post(other, "logout")).status_code == 200
            assert (await post(other, "pair", code=code(fresh))).status_code == 200
        cli = Path(__file__).resolve().parents[2] / "pivot_cloud/access.py"
        subprocess.run([sys.executable, "-I", "-B", cli, "recover", "--state", root],
                       input=b"RESET\n", check=True, capture_output=True)
        recovered = Gateway(edge.app, CONFIG, None, "/owner.sock", (), owner_state=root)
        assert recovered.access.data["mode"] == "claim"


async def test_throttle_and_idle_stream_revocation(edge):
    async with browser(edge) as a:
        for _ in range(8):
            assert (await post(a, "skip", risk="understood", code="invalid")).status_code == 401
        assert (await post(a, "skip", risk="understood", code=code(edge))).status_code == 429
        edge.access.attempts.clear()
        await post(a, "skip", risk="understood", code=code(edge))
        device, = edge.access.sessions.values()
        start, end = asyncio.Event(), asyncio.Event()

        async def idle(scope, receive, send):
            await send({"type": "http.response.start"})
            start.set()
            await asyncio.Event().wait()

        async def push(data):
            if data.get("body") == b"":
                end.set()

        running = asyncio.create_task(_stream(idle, {}, None, push, device))
        await asyncio.wait_for(start.wait(), 1)
        await post(a, "logout")
        await asyncio.wait_for(running, 1)
        assert end.is_set()


def test_invalid_or_public_record_never_reopens_claim(edge):
    import json
    from pivot_cloud.access import OwnerAccess

    path = edge.access.path
    for value in [None, {}, {"mode": "claim", "nonce": True},
                  dict(edge.access.data, mode="password"),
                  dict(edge.access.data, mode="paired", browser="0" * 64, expires="forever")]:
        path.write_text(json.dumps(value))
        with pytest.raises(ValueError):
            OwnerAccess(path.parent)
        assert json.loads(path.read_text()) == value
    path.chmod(0o644)
    with pytest.raises(PermissionError):
        OwnerAccess(path.parent)


async def test_native_magpie_proxy_requires_auth_and_forwards_when_authorized(edge):
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = b'fetch("/api/state")'
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    opened = []

    class FakeMagpie:
        backend = f"http://127.0.0.1:{server.server_port}"

        def _open_session(self):
            opened.append(True)

        def session(self):
            return {"magpie_web_test": "session-value"}

        def contains_private_key(self, body, cookies):
            return False

    try:
        edge.magpie = FakeMagpie()
        async with browser(edge) as visitor:
            assert (await visitor.get("/magpie/")).status_code == 401
            assert opened == []
            assert (await post(visitor, "skip", risk="understood", code=code(edge))).status_code == 200
            res = await visitor.get("/magpie/")
            assert res.status_code == 200 and '"/magpie/api/state"' in res.text
            assert opened == [True]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

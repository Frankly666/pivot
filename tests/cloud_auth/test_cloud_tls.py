"""Loopback TLS application tests. These do not certify the production Unix socket or a public DNS setup."""
from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager
from pathlib import Path
import socket
import ssl
import subprocess

import httpx
import pytest
import uvicorn

from .test_cloud_entry import API, PASSWORD, make_gateway

HOST = "ui.pivot.test"


def _test_cert(root: Path):
    cert, key = root / "tls.crt", root / "tls.key"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                    "-subj", f"/CN={HOST}", "-addext", f"subjectAltName=DNS:{HOST}",
                    "-keyout", key, "-out", cert], check=True, stderr=subprocess.DEVNULL)
    return cert, key


@asynccontextmanager
async def _tls(database, directory, web_dist=None):
    # Exercise the owner web layer via real TLS *instead of* terminating TLS at nginx.
    # No mocked UDS/server address in this test and no production listener changes.
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        origin = f"https://{HOST}:{port}"
        gateway = make_gateway(database, directory, origin, web_dist=web_dist)
        cert, key = _test_cert(directory)
        server = uvicorn.Server(uvicorn.Config(
            gateway.owner_web, interface="asgi3", ssl_certfile=str(cert), ssl_keyfile=str(key), lifespan="off",
            timeout_graceful_shutdown=3, access_log=False, log_level="warning", proxy_headers=False, ws="none",
        ))
        async with gateway.app.router.lifespan_context(gateway.app):
            runner = asyncio.create_task(server.serve(sockets=[listener]))
            try:
                async with asyncio.timeout(6):
                    while not server.started:
                        if runner.done():
                            runner.result()
                        await asyncio.sleep(.01)
                yield origin, cert
            finally:
                server.should_exit = True
                await runner


async def test_local_tls_verified_name_and_isolated_owner_devices(database, tmp_path, monkeypatch):
    resolve = socket.getaddrinfo

    def resolve_test(host, *args, **kwargs):
        assert host in (HOST, HOST.encode(), "127.0.0.1", b"127.0.0.1")
        return resolve("127.0.0.1", *args, **kwargs)

    async with _tls(database, tmp_path) as (origin, cert):
        monkeypatch.setattr(socket, "getaddrinfo", resolve_test)
        tls = ssl.create_default_context(cafile=str(cert))
        cfg = {"base_url": origin, "verify": tls, "trust_env": False}
        async with httpx.AsyncClient(**cfg) as a, httpx.AsyncClient(**cfg) as b:
            for ui in (a, b):
                assert (await ui.get("/api/health")).json()["contract"] == "pivot2-cloud-v1"
                assert (await ui.get("/pivot2/")).headers["location"] == "/login"
                login = await ui.post("/login", data={"password": PASSWORD}, headers={"origin": origin})
                assert login.status_code == 303
                assert (await ui.get(API + "/snapshot")).status_code == 200
            assert a.cookies != b.cookies
            response = await b.put(API + "/navigation", headers={"origin": origin},
                                   json={"order": ["chat", "work"], "revision": 0})
            assert response.status_code == 200 and (await a.get(API + "/navigation")).json() == response.json()
            assert "event: heartbeat" in (await b.get(API + "/stream?once=true")).text


@pytest.mark.skipif(not os.getenv("PIVOT_CLOUD_TEST_DIST"), reason="requires a built frontend and Chromium")
async def test_local_tls_chromium_two_independent_contexts(database, tmp_path):
    from playwright.async_api import async_playwright

    dist = Path(os.environ["PIVOT_CLOUD_TEST_DIST"])
    chrome = os.environ["PIVOT_CLOUD_TEST_BROWSER"]
    home = tmp_path / "browser-home"
    home.mkdir(mode=0o700)
    nss = home / ".pki" / "nssdb"
    nss.mkdir(parents=True)
    browser_env = {"HOME": str(home), "PATH": os.defpath, "XDG_RUNTIME_DIR": str(home)}
    async with _tls(database, tmp_path, dist) as (origin, cert), async_playwright() as engine:
        # A temporary browser home trusts only the local test certificate, never the user's browser.
        subprocess.run(["certutil", "-N", "--empty-password", "-d", "sql:" + str(nss)], check=True, env=browser_env)
        subprocess.run(["certutil", "-A", "-d", "sql:" + str(nss), "-t", "P,,", "-n", "Test Pivot",
                        "-i", cert], check=True, env=browser_env)
        browser = await engine.chromium.launch(
            executable_path=chrome, headless=True, env=browser_env,
            args=[f"--host-resolver-rules=MAP {HOST} 127.0.0.1,MAP * ~NOTFOUND",
                  "--disable-background-networking", "--no-proxy-server"])
        try:
            pages = []
            for mobile in (False, True):
                context = await browser.new_context(
                    viewport=({"width": 390, "height": 820} if mobile else {"width": 1440, "height": 940}),
                    is_mobile=mobile, has_touch=mobile, service_workers="block",
                    user_agent="Synthetic Mobile" if mobile else "Synthetic Desktop",
                )

                async def restrict(route):
                    if route.request.url.startswith(origin + "/"):
                        await route.continue_()
                    else:
                        await route.abort()
                await context.route("**/*", restrict)
                page = await context.new_page()
                page.set_default_timeout(10000)
                errors = []
                page.on("pageerror", lambda e: errors.append(e.name))
                await page.goto(origin + "/pivot2/")
                assert page.url == origin + "/login"
                await page.locator("input[name=password]").fill(PASSWORD)
                async with page.expect_response(lambda r: r.url.startswith(origin + API + "/snapshot")) as snapshot:
                    async with page.expect_response(lambda r: r.url == origin + "/login" and r.request.method == "POST") as signin:
                        await page.get_by_role("button", name="进入工作台").click()
                    assert (await signin.value).status == 303
                assert (await snapshot.value).status == 200
                await page.wait_for_selector("[data-pivot-shell]")
                assert await page.locator("meta[name=pivot-cloud]").get_attribute("content") == "1"
                assert await page.evaluate("window.isSecureContext")
                assert await page.evaluate("!document.cookie.includes('__Host-pivot')")
                assert "heartbeat" in await page.evaluate(
                    "() => fetch('/pivot2/api/v1/user/stream?once=true').then(r=>r.text())")
                assert not errors
                pages.append(page)
            desktop, phone = pages
            await desktop.reload()
            await desktop.wait_for_selector("[data-pivot-shell]")
            await desktop.goto(origin + "/devices")
            assert await desktop.get_by_role("button", name="移除").count() == 1
            await desktop.get_by_role("button", name="移除").click()
            await desktop.get_by_role("button", name="移除").wait_for(state="detached")
            assert await phone.evaluate("() => fetch('/pivot2/api/v1/user/snapshot').then(r=>r.status)") == 401
            await desktop.goto(origin + "/pivot2/")
            await desktop.wait_for_selector("[data-pivot-shell]")
            assert await desktop.evaluate("() => fetch('/pivot2/api/v1/user/snapshot').then(r=>r.status)") == 200
        finally:
            await browser.close()

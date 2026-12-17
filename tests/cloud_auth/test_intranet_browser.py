"""Real Chromium on an untrustworthy HTTP origin; this is not the Unix ingress acceptance test."""
from __future__ import annotations

import asyncio
import hashlib
import os
from pathlib import Path
import socket
import subprocess

import pytest
import uvicorn
from starlette.responses import HTMLResponse, Response

ROOT = Path(__file__).resolve().parents[2]
HOST = "ids.intranet.test"


@pytest.mark.skipif(not os.getenv("PIVOT_CLOUD_TEST_BROWSER"), reason="requires reviewed Chromium")
async def test_actual_non_localhost_http_webcrypto_request_ids(tmp_path):
    from playwright.async_api import async_playwright

    chromium = Path(os.environ["PIVOT_CLOUD_TEST_BROWSER"])
    with chromium.open("rb") as stream:
        assert hashlib.file_digest(stream, "sha256").hexdigest() == (
            "7ddc6837ec0e0c9ff488cf8c8fa64d8eef71cc3fa7c79752c52367bddbfe94dd"
        )
    module = subprocess.run(
        ["node", "--input-type=module", "-e", """
import fs from 'node:fs'
import { stripTypeScriptTypes } from 'node:module'
process.stdout.write(stripTypeScriptTypes(fs.readFileSync(process.argv[1], 'utf8')))
""", str(ROOT / "frontend/src/lib/ids.ts")],
        capture_output=True, check=True, timeout=15,
    ).stdout

    async def fixture(scope, receive, send):
        if scope["path"] == "/ids.js":
            payload = Response(module, media_type="text/javascript")
        elif scope["path"] == "/":
            payload = HTMLResponse("<!doctype html><title>Local HTTP browser capability check</title>")
        else:
            payload = Response(status_code=404)
        await payload(scope, receive, send)

    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        origin = f"http://{HOST}:{listener.getsockname()[1]}"
        server = uvicorn.Server(uvicorn.Config(
            fixture, interface="asgi3", lifespan="off", ws="none", proxy_headers=False,
            log_level="warning", access_log=False, timeout_graceful_shutdown=2,
        ))
        task = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            async with asyncio.timeout(8):
                while not server.started:
                    if task.done():
                        task.result()
                    await asyncio.sleep(.02)
            async with async_playwright() as engine:
                browser = await engine.chromium.launch(
                    executable_path=chromium, headless=True,
                    env={"HOME": str(tmp_path), "XDG_RUNTIME_DIR": str(tmp_path), "PATH": os.defpath},
                    args=[f"--host-resolver-rules=MAP {HOST} 127.0.0.1,MAP * ~NOTFOUND",
                          "--disable-background-networking", "--no-proxy-server"],
                )
                try:
                    for mobile in (False, True):
                        context = await browser.new_context(
                            is_mobile=mobile, viewport={"width": 390 if mobile else 1440, "height": 840},
                            has_touch=mobile, service_workers="block",
                        )

                        async def local_only(route):
                            if route.request.url.startswith(origin + "/"):
                                await route.continue_()
                            else:
                                await route.abort()
                        await context.route("**/*", local_only)
                        page = await context.new_page()
                        await page.goto(origin)
                        assert await page.evaluate("window.isSecureContext") is False
                        assert await page.evaluate("typeof crypto.randomUUID") == "undefined"
                        ids = await page.evaluate("""async () => {
                          const ids = await import('/ids.js')
                          return Array.from({length: 256}, () => ids.requestUuid())
                        }""")
                        from uuid import UUID
                        assert len(set(ids)) == len(ids)
                        assert all(UUID(raw).version == 4 and str(UUID(raw)) == raw for raw in ids)
                        assert await page.evaluate("(async()=> (await import('/ids.js')).uid('msg').startsWith('msg_'))()")
                        await context.close()
                finally:
                    await browser.close()
        finally:
            server.should_exit = True
            await task

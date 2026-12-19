"""Disposable PostgreSQL + compiled UI. No existing instance or account is used by default."""
import asyncio
import os
from pathlib import Path
import secrets
import socket
import sys

import pytest
from sqlalchemy import select
import uvicorn

from pivot_app.cloud_business import CLOUD_ROUTES, register_cloud_business
from pivot_app.first_run import ROUTES, register
from pivot_app.main import AppSettings, create_app
from pivot_cloud.gateway import Gateway
from pivot_cloud.peer import _MARK
from pivot_ledger.schema import Job
from tests.cloud_business.test_business import SECRET, gateway as gateway

ROOT = Path(__file__).resolve().parents[1]
HOST = "guide.pivot.test"


@pytest.mark.skipif(not os.getenv("PIVOT_PLAYWRIGHT_MODULE"), reason="needs a local Playwright ES module and Chromium")
@pytest.mark.parametrize("mode", ["desktop", "phone", "live"])
async def test_onboarding(database, gateway, tmp_path, mode):
    """Only explicit live mode sends the canned model probe and the public arithmetic example."""
    live = mode == "live"
    if live and os.getenv("PIVOT_ONBOARDING_LIVE") != "1":
        pytest.skip("requires approved local Magpie, WorkBuddy and Claude Code")
    assert (ROOT / "frontend/dist/index.html").is_file()
    key = tmp_path / "owner.key"
    key.write_text(secrets.token_hex(32))
    key.chmod(0o600)
    gateway.data = [{"id": "workbuddy/hy4std"}]
    gateway.behavior = "reject"
    uid = os.getuid() + 43000
    with socket.socket() as ui, socket.socket() as worker:
        for listener in (ui, worker):
            listener.bind(("127.0.0.1", 0))
            listener.listen()
        origin = f"http://{HOST}:{ui.getsockname()[1]}"
        settings = AppSettings(
            root_dir=ROOT, database_url=database, admin_token=secrets.token_hex(32), router_model="",
            use_fake_router=False, coding_projects={}, terminal_cookie=key.read_text(),
            cloud_origin=origin, intranet_ingress_uid=uid, port=worker.getsockname()[1],
            model_gateway_url="http://127.0.0.1:3425" if live else gateway.url,
            model_api_key="magpie" if live else SECRET, artifacts_dir=tmp_path / "blobs",
            attachments_dir=tmp_path / "attachments")
        app = create_app(settings)
        cfg = {"instance_id": secrets.token_hex(16), "version": "test", "mode": "intranet-http"}
        register_cloud_business(app, settings=settings, state=tmp_path, config=cfg, catalog=app.state.model_catalog)
        register(app, settings, cfg["instance_id"])
        app.state.model_catalog.refresh()
        edge = Gateway(app, cfg, None, "/test", (*CLOUD_ROUTES, *ROUTES), owner_state=tmp_path)
        address = ui.getsockname()

        async def serve(scope, receive, send):
            # Model just the accepted socket. Linux SO_PEERCRED has separate coverage.
            if scope.get("server") == address:
                scope = dict(scope, server=None, client=None, **{"pivot.intranet_peer": (_MARK, uid)})
            return await edge(scope, receive, send)

        server = uvicorn.Server(uvicorn.Config(serve, interface="asgi3", proxy_headers=False, access_log=False,
                                               timeout_graceful_shutdown=2, ws="none"))
        task = asyncio.create_task(server.serve(sockets=[ui, worker]))
        try:
            async with asyncio.timeout(12):
                while not server.started:
                    if task.done():
                        task.result()
                    await asyncio.sleep(.05)
            proc = await asyncio.create_subprocess_exec(
                "node", ROOT / "tests/onboarding.mjs", origin, mode, tmp_path, sys.executable, cwd=ROOT)
            assert await proc.wait() == 0
            with app.state.ledger.readonly() as db:
                jobs = list(db.scalars(select(Job)))
                if live:
                    assert len(jobs) == 1 and jobs[0].attempts == 1 and jobs[0].state == "done"
                else:
                    assert not jobs
        finally:
            server.should_exit = True
            await task

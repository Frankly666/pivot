"""Composition root for pivot_app FastAPI application."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from contextlib import asynccontextmanager, nullcontext
from pathlib import Path
from typing import Any

from fastapi import APIRouter, FastAPI, Response

from pivot_ai import StreamFn
from pivot_app.attachments import AttachmentStore
from pivot_app.api import make_admin_router, make_user_router, make_worker_router
from pivot_app.plugin import PluginRegistry
from pivot_app.model_catalog import ModelCatalog, console_origin
from pivot_app.runner import TurnRunner
from pivot_app.settings import AppSettings
from pivot_app.sse import EventBus
from pivot_app.terminals import TerminalRegistry
from pivot_ledger import Ledger


def create_app(settings: AppSettings | None = None, *, stream_fn: StreamFn | None = None, stream_for_model: Callable[[str], StreamFn] | None = None, catalog: ModelCatalog | None = None, release_monitor: Any | None = None, source_updates: APIRouter | None = None) -> FastAPI:
    cfg = settings or AppSettings.from_env()
    search_dirs: list[Path] = [cfg.root_dir / "plugins", *cfg.plugin_paths]
    plugins = PluginRegistry(search_dirs)
    ledger = Ledger(cfg.database_url, plugin_exists=plugins.exists)
    bus = EventBus()
    terminals = TerminalRegistry()
    catalog = catalog or ModelCatalog(cfg)
    runner = TurnRunner(ledger, plugins, bus, cfg, stream_fn=stream_fn, stream_for_model=stream_for_model, catalog=catalog)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        _app.state.source_maintenance = False
        _app.state.source_draining = False
        await runner.recover()
        terminals.bind(asyncio.get_running_loop())

        async def _expire_loop() -> None:
            while True:
                if _app.state.source_draining:
                    await asyncio.sleep(1)
                    continue
                _app.state.source_maintenance = True
                try:
                    ledger.expire()
                    AttachmentStore(ledger, cfg).expire()
                    terminals.expire()
                    await runner.recover()
                except Exception:
                    pass
                finally:
                    _app.state.source_maintenance = False
                await asyncio.sleep(15)

        task = asyncio.create_task(_expire_loop())
        try:
            with release_monitor.running(__file__) if release_monitor is not None else nullcontext():
                yield
        finally:
            task.cancel()
            ledger.dispose()

    app = FastAPI(title="Pivot2 Control Plane", version="2.0.0", lifespan=lifespan)

    @app.middleware("http")
    async def browser_security(request: Any, call_next: Any) -> Any:
        response = await call_next(request)
        if request.url.path == "/" or request.url.path.endswith((".js", ".css", ".html")):
            if request.url.path == "/" and "Content-Security-Policy" not in response.headers:
                frames = " frame-src 'self'" if cfg.model_console_mode == "same-origin" else (f" frame-src {console_origin(cfg.model_console_url)}" if console_origin(cfg.model_console_url) else "")
                response.headers["Content-Security-Policy"] = f"default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'{frames}"
            response.headers["X-Content-Type-Options"] = "nosniff"
        return response
    app.state.ledger = ledger
    app.state.plugins = plugins
    app.state.bus = bus
    app.state.runner = runner
    app.state.settings = cfg
    app.state.terminals = terminals

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        # U2 source-update acceptance marker: this key exists only in the
        # switched revision. Additive so existing health consumers stay valid.
        return {"ok": True, "contract": "pivot2", "plugins": len(plugins.list_views()),
                "source_update_marker": "u2-observability"}

    @app.get("/api/v1/user/release-status",
             response_model=dict[str, str | bool] if source_updates is not None else dict[str, str])
    async def release_status(response: Response) -> dict[str, str | bool]:
        response.headers["Cache-Control"] = "no-store"
        return {"state": "disabled"} if release_monitor is None else release_monitor.snapshot()

    if source_updates is not None:
        app.include_router(source_updates)
    app.include_router(make_user_router(ledger, plugins, runner, bus, cfg, catalog, terminals))
    app.include_router(make_worker_router(ledger, plugins, bus, cfg, terminals))
    app.include_router(make_admin_router(ledger, plugins, cfg))
    return app


def main() -> None:
    import uvicorn

    cfg = AppSettings.from_env()
    uvicorn.run(create_app(cfg), host=cfg.host, port=cfg.port)


if __name__ == "__main__":
    main()

"""Composition root for pivot_app FastAPI application."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI

from pivot_ai import StreamFn
from pivot_app.api import make_admin_router, make_user_router, make_worker_router
from pivot_app.plugin import PluginRegistry
from pivot_app.runner import TurnRunner
from pivot_app.settings import AppSettings
from pivot_app.sse import EventBus
from pivot_ledger import Ledger


def create_app(settings: AppSettings | None = None, *, stream_fn: StreamFn | None = None) -> FastAPI:
    cfg = settings or AppSettings.from_env()
    search_dirs: list[Path] = [cfg.root_dir / "plugins", *cfg.plugin_paths]
    plugins = PluginRegistry(search_dirs)
    ledger = Ledger(cfg.database_url, plugin_exists=plugins.exists)
    bus = EventBus()
    runner = TurnRunner(ledger, plugins, bus, cfg, stream_fn=stream_fn)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        ledger.requeue_processing()

        async def _expire_loop() -> None:
            while True:
                try:
                    ledger.expire()
                except Exception:
                    pass
                await asyncio.sleep(15)

        task = asyncio.create_task(_expire_loop())
        try:
            yield
        finally:
            task.cancel()
            ledger.dispose()

    app = FastAPI(title="Pivot2 Control Plane", version="2.0.0", lifespan=lifespan)
    app.state.ledger = ledger
    app.state.plugins = plugins
    app.state.bus = bus
    app.state.runner = runner
    app.state.settings = cfg

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"ok": True, "contract": "pivot2", "plugins": len(plugins.list_views())}

    app.include_router(make_user_router(ledger, plugins, runner, bus, cfg))
    app.include_router(make_worker_router(ledger, plugins, bus, cfg))
    app.include_router(make_admin_router(ledger, plugins, cfg))
    return app


def main() -> None:
    import uvicorn

    cfg = AppSettings.from_env()
    uvicorn.run(create_app(cfg), host=cfg.host, port=cfg.port)


if __name__ == "__main__":
    main()

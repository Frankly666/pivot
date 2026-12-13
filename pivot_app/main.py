"""Composition root for pivot_app FastAPI application."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI

from pivot_ai import StreamFn
from pivot_app.attachments import AttachmentStore
from pivot_app.api import make_admin_router, make_user_router, make_worker_router
from pivot_app.plugin import PluginRegistry
from pivot_app.model_catalog import ModelCatalog, console_origin
from pivot_app.runner import TurnRunner
from pivot_app.settings import AppSettings
from pivot_app.feedback.runtime import Feedback
from pivot_app.sse import EventBus
from pivot_app.terminals import TerminalRegistry
from pivot_ledger import Ledger


def create_app(settings: AppSettings | None = None, *, stream_fn: StreamFn | None = None, stream_for_model: Callable[[str], StreamFn] | None = None, catalog: ModelCatalog | None = None) -> FastAPI:
    cfg = settings or AppSettings.from_env()
    search_dirs: list[Path] = [cfg.root_dir / "plugins", *cfg.plugin_paths]
    plugins = PluginRegistry(search_dirs)
    from pivot_app.blobs import verified_blob
    ledger = Ledger(cfg.database_url, plugin_exists=plugins.exists,
                    verify_blob=lambda digest: verified_blob(cfg.artifacts_dir, digest))
    bus = EventBus()
    terminals = TerminalRegistry()
    catalog = catalog or ModelCatalog(cfg)
    runner = TurnRunner(ledger, plugins, bus, cfg, stream_fn=stream_fn, stream_for_model=stream_for_model, catalog=catalog)

    feedback = Feedback(ledger, cfg, catalog)
    lifespan = _runtime(cfg, ledger, runner, terminals, feedback)
    app = FastAPI(title="Pivot2 Control Plane", version="2.0.0", lifespan=lifespan)

    @app.middleware("http")
    async def browser_security(request: Any, call_next: Any) -> Any:
        response = await call_next(request)
        if request.url.path == "/" or request.url.path.endswith((".js", ".css", ".html")):
            if request.url.path == "/" and "Content-Security-Policy" not in response.headers:
                frames = " frame-src 'self'" if cfg.model_console_mode == "same-origin" else (f" frame-src {console_origin(cfg.model_console_url)}" if console_origin(cfg.model_console_url) else "")
                response.headers["Content-Security-Policy"] = f"default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self' ws: wss:; object-src 'none'; base-uri 'self'; frame-ancestors 'none'{frames}"
            response.headers["X-Content-Type-Options"] = "nosniff"
        return response
    app.state.model_catalog = catalog
    app.state.ledger = ledger
    app.state.plugins = plugins
    app.state.bus = bus
    app.state.runner = runner
    app.state.settings = cfg
    app.state.terminals = terminals

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"ok": True, "contract": "pivot2", "plugins": len(plugins.list_views())}

    app.include_router(make_user_router(ledger, plugins, runner, bus, cfg, catalog, terminals))
    app.include_router(feedback.router)
    app.include_router(make_worker_router(ledger, plugins, bus, cfg, terminals))
    app.include_router(make_admin_router(ledger, plugins, cfg))
    return app


def _runtime(cfg, ledger, runner, terminals, feedback):
    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        # Sync routes and thread-pool callers post turn hand-offs back to this loop; no extra loop is made.
        loop = asyncio.get_running_loop()
        runner.bind_loop(loop)
        def hand_over(turn_id: str, session_id: str, channel: str) -> None:
            runner.schedule(turn_id, session_id=session_id, channel=channel)

        ledger.bind_turn_scheduler(hand_over, loop)
        await runner.recover()
        terminals.bind(loop)

        async def _expire_loop() -> None:
            while True:
                try:
                    ledger.expire()
                    AttachmentStore(ledger, cfg).expire()
                    terminals.expire()
                    await runner.recover()
                except Exception:
                    pass
                await asyncio.sleep(15)

        from pivot_app.coordinator import pump
        from pivot_app.compression import compact
        compression = asyncio.create_task(compact(runner))
        coordinator = asyncio.create_task(pump(runner))
        inbox = asyncio.create_task(feedback.run())
        task = asyncio.create_task(_expire_loop())
        try:
            yield
        finally:
            inbox.cancel()
            task.cancel()
            coordinator.cancel()
            compression.cancel()
            await asyncio.gather(task, coordinator, compression, inbox, return_exceptions=True)
            ledger.dispose()

    return lifespan


def main() -> None:
    import uvicorn

    cfg = AppSettings.from_env()
    uvicorn.run(create_app(cfg), host=cfg.host, port=cfg.port)


if __name__ == "__main__":
    main()

"""Composition root for pivot_app FastAPI application."""

from __future__ import annotations

import asyncio
import json
import logging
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
from pivot_release_update.discovery import PluginContract, ReleasePreview
from pivot_release_update.web import register_release_status

logger = logging.getLogger(__name__)


def create_app(
    settings: AppSettings | None = None, *, stream_fn: StreamFn | None = None,
    stream_for_model: Callable[[str], StreamFn] | None = None, catalog: ModelCatalog | None = None,
    release_read: Callable[[tuple[PluginContract, ...]], ReleasePreview] | None = None,
    release_control=None, release_fence=None,
) -> FastAPI:
    cfg = settings or AppSettings.from_env()
    search_dirs: list[Path] = [cfg.root_dir / "plugins", *cfg.plugin_paths]
    plugins = PluginRegistry(search_dirs, builtin_root=search_dirs[0])
    from pivot_app.blobs import verified_blob
    ledger = Ledger(cfg.database_url, plugin_exists=plugins.exists,
                    verify_blob=lambda digest: verified_blob(cfg.artifacts_dir, digest), release_fence=release_fence)
    bus = EventBus()
    terminals = TerminalRegistry()
    catalog = catalog or ModelCatalog(cfg)
    runner = TurnRunner(ledger, plugins, bus, cfg, stream_fn=stream_fn, stream_for_model=stream_for_model, catalog=catalog)

    feedback = Feedback(ledger, cfg, catalog)
    from pivot_app.local_worker import LocalWorkerSetup
    local_worker = LocalWorkerSetup()
    runner._local_worker = local_worker
    runtime = _runtime(cfg, ledger, runner, terminals, feedback, local_worker)
    lifespan = _deferred_runtime(runtime, release_fence) if release_fence is not None else runtime
    app = FastAPI(title="Pivot2 Control Plane", version="2.0.0", lifespan=lifespan)

    @app.middleware("http")
    async def browser_security(request: Any, call_next: Any) -> Any:
        response = await call_next(request)
        if request.url.path == "/" or request.url.path.endswith((".js", ".css", ".html")):
            if request.url.path == "/" and "Content-Security-Policy" not in response.headers:
                console = console_origin(cfg.model_console_url)
                if cfg.model_console_mode == "same-origin" or not console:
                    frames = "frame-src 'self'"
                else:
                    frames = f"frame-src 'self' {console}"
                script_src = "'self' 'unsafe-inline'" if cfg.model_console_mode == "local-dev" else "'self'"
                response.headers["Content-Security-Policy"] = (
                    f"default-src 'self'; script-src {script_src}; style-src 'self' 'unsafe-inline'; "
                    "img-src 'self' data: blob:; connect-src 'self' ws: wss:; object-src 'none'; "
                    f"base-uri 'self'; form-action 'self'; {frames}; frame-ancestors 'none'"
                )
                response.headers.setdefault("Referrer-Policy", "same-origin")
            response.headers["X-Content-Type-Options"] = "nosniff"
        return response
    app.state.model_catalog = catalog
    app.state.ledger = ledger
    app.state.plugins = plugins
    app.state.bus = bus
    app.state.runner = runner
    app.state.settings = cfg
    app.state.terminals = terminals
    app.state.local_worker = local_worker
    app.state.release_control = release_control if cfg.cloud_origin else None
    app.state.release_fence = release_fence
    app.state.release_runtime_ready = release_fence is None
    app.state.release_sibling_ready = release_fence is None
    app.state.worker_wake = {"event": asyncio.Event()}

    def _release_identity() -> dict[str, str]:
        """Expose the immutable build identity when this slot was published.

        Development and pre-production trees do not have this file, so the
        health contract stays backwards compatible for those callers. A
        malformed identity is deliberately omitted instead of being reported
        as a successful release.
        """
        try:
            path = cfg.root_dir / "production-release.json"
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return {}
            values = {
                key: data.get(key)
                for key in ("version", "build_id", "commit_sha", "artifact_sha256")
            }
            return {key: value for key, value in values.items()
                    if isinstance(value, str) and value}
        except (OSError, UnicodeError, ValueError, TypeError):
            return {}

    app.state.release_identity = _release_identity

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"ok": True, "contract": "pivot2", "plugins": len(plugins.list_views()),
                **_release_identity()}

    app.include_router(make_user_router(ledger, plugins, runner, bus, cfg, catalog, terminals, local_worker))
    app.include_router(feedback.router)
    app.include_router(make_worker_router(ledger, plugins, bus, cfg, terminals))
    app.include_router(make_admin_router(ledger, plugins, cfg))

    from pivot_app.api.coding_projects import private_web

    def release_owner(request):
        from pivot_cloud.auth import require_cloud_owner
        device = require_cloud_owner(request, cfg)
        return device.binding

    register_release_status(
        app, authorize=lambda request: private_web(request, cfg), control=app.state.release_control,
        authorized_binding=release_owner,
        read=(lambda: release_read(plugins.release_compatibility_inventory())) if release_read else None,
    )
    return app


def _deferred_runtime(runtime, fence):
    @asynccontextmanager
    async def lifespan(app):
        async def run():
            await fence.wait_active()
            while not app.state.release_sibling_ready:
                await asyncio.sleep(.15)
            async with runtime(app):
                app.state.release_runtime_ready = True
                try:
                    await asyncio.Event().wait()
                finally:
                    app.state.release_runtime_ready = False

        task = asyncio.create_task(run())
        try:
            yield
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    return lifespan


def _runtime(cfg, ledger, runner, terminals, feedback, local_worker):
    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        # Sync routes and thread-pool callers post turn hand-offs back to this loop; no extra loop is made.
        loop = asyncio.get_running_loop()
        runner.bind_loop(loop)
        def hand_over(turn_id: str, session_id: str, channel: str) -> None:
            runner.schedule(turn_id, session_id=session_id, channel=channel)

        ledger.bind_turn_scheduler(hand_over, loop)

        def wake_workers() -> None:
            state = _app.state.worker_wake
            prev = state["event"]
            state["event"] = asyncio.Event()
            prev.set()

        ledger.bind_worker_wakeup(wake_workers, loop)
        await runner.recover()
        terminals.bind(loop)

        async def _expire_loop() -> None:
            while True:
                try:
                    report = await asyncio.to_thread(ledger.expire)
                    bus = _app.state.bus
                    for task_id, channel in report.changed_cards:
                        await asyncio.to_thread(bus.projector.publish, bus, task_id, channel, gates=True)
                    await asyncio.to_thread(AttachmentStore(ledger, cfg).expire)
                    terminals.expire()
                    await runner.recover()
                except Exception:
                    logger.exception("background expire loop iteration failed")
                await asyncio.sleep(15)

        from pivot_app.api.schedules import run_schedules
        from pivot_app.coordinator import pump
        from pivot_app.compression import compact
        compression = asyncio.create_task(compact(runner))
        coordinator = asyncio.create_task(pump(runner))
        inbox = asyncio.create_task(feedback.run())
        schedules = asyncio.create_task(run_schedules(ledger, cfg))
        task = asyncio.create_task(_expire_loop())
        try:
            if getattr(cfg, "super_agent", None):
                from pivot_app.api.super_agent import listen
                async with listen(_app):
                    yield
            else:
                yield
        finally:
            await asyncio.to_thread(local_worker.close)
            schedules.cancel()
            inbox.cancel()
            task.cancel()
            coordinator.cancel()
            compression.cancel()
            await asyncio.gather(task, coordinator, compression, inbox, schedules, return_exceptions=True)
            await runner.close()
        ledger.dispose()

    return lifespan


def main() -> None:
    import uvicorn

    cfg = AppSettings.from_env()
    uvicorn.run(create_app(cfg), host=cfg.host, port=cfg.port)


if __name__ == "__main__":
    main()

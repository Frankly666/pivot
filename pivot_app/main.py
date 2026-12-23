"""Composition root for pivot_app FastAPI application."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable, Iterable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI

from pivot_ai import StreamFn
from pivot_app.attachments import AttachmentStore
from pivot_app.api import make_admin_router, make_user_router, make_worker_router
from pivot_app.executor_catalog import DEFAULT_EXECUTORS
from pivot_app.extensions import discover_extension_dirs
from pivot_app.features import HostReceiptPolicy, builtin_feature_plugins
from pivot_app.host import EffectScope, FeaturePlugin, PluginHost, discover_feature_plugins
from pivot_app.plugin import PluginRegistry
from pivot_app.model_catalog import ModelCatalog, console_origin
from pivot_app.runner import TurnRunner
from pivot_app.settings import AppSettings
from pivot_app.sse import EventBus
from pivot_app.terminals import TerminalRegistry
from pivot_ledger import Ledger
from pivot_ledger.policy import ReceiptPolicy
from pivot_release_update.discovery import PluginContract, ReleasePreview
from pivot_release_update.web import register_release_status

logger = logging.getLogger(__name__)


def _attach_browser_security(app: FastAPI, cfg: AppSettings) -> None:
    @app.middleware("http")
    async def browser_security(request: Any, call_next: Any) -> Any:
        response = await call_next(request)
        if request.url.path == "/" or request.url.path.endswith((".js", ".css", ".html")):
            if request.url.path == "/" and "Content-Security-Policy" not in response.headers:
                console = console_origin(cfg.model_console_url)
                frames = "frame-src 'self'" if (cfg.model_console_mode == "same-origin" or not console) else f"frame-src 'self' {console}"
                script_src = "'self' 'unsafe-inline'" if cfg.model_console_mode == "local-dev" else "'self'"
                response.headers["Content-Security-Policy"] = (
                    f"default-src 'self'; script-src {script_src}; style-src 'self' 'unsafe-inline'; "
                    "img-src 'self' data: blob:; connect-src 'self' ws: wss:; object-src 'none'; "
                    f"base-uri 'self'; form-action 'self'; {frames}; frame-ancestors 'none'"
                )
                response.headers.setdefault("Referrer-Policy", "same-origin")
            response.headers["X-Content-Type-Options"] = "nosniff"
        return response


def _read_release_identity(root_dir: Path) -> dict[str, str]:
    try:
        data = json.loads((root_dir / "production-release.json").read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return {}
        return {k: v for k in ("version", "build_id", "commit_sha", "artifact_sha256")
                if isinstance((v := data.get(k)), str) and v}
    except (OSError, UnicodeError, ValueError, TypeError):
        return {}


def _mount_microkernel(
    app: FastAPI, cfg: AppSettings, ledger: Ledger, plugins: PluginRegistry, runner: TurnRunner,
    bus: EventBus, catalog: ModelCatalog, terminals: TerminalRegistry, local_worker: Any,
    host: PluginHost, extra_plugins: Iterable[FeaturePlugin],
) -> None:
    user_router = make_user_router(ledger, plugins, runner, bus, cfg, catalog, terminals, local_worker,
                                   include_builtin_features=False, host=host)
    for key, svc in (
        ("app", app), ("user_router", user_router), ("settings", cfg), ("ledger", ledger),
        ("plugins", plugins), ("bus", bus), ("catalog", catalog), ("terminals", terminals),
        ("runner", runner), ("local_worker", local_worker), ("executors", DEFAULT_EXECUTORS),
    ):
        host.provide(key, svc)
    host.mount_all((*builtin_feature_plugins(), *discover_feature_plugins(cfg.feature_plugins), *extra_plugins))
    app.include_router(user_router)
    app.include_router(make_worker_router(ledger, plugins, bus, cfg, terminals))
    app.include_router(make_admin_router(ledger, plugins, cfg))
    ext_overrides: dict[str, bool] = {}
    try:
        for key, val in ledger.list_settings("extension").items():
            if isinstance(val.get("enabled"), bool):
                ext_overrides[key] = val["enabled"]
    except Exception:
        logger.debug("skipping persisted extension overrides before schema ready")
    ext_result = discover_extension_dirs((cfg.root_dir / "extensions", *cfg.extension_dirs), overrides=ext_overrides)
    for manifest in ext_result.manifests:
        cfg_overrides: dict[str, Any] = {}
        try:
            cfg_overrides = {k: v["value"] for k, v in ledger.list_settings(f"ext_cfg:{manifest.id}").items() if "value" in v}
        except Exception:
            logger.debug("skipping extension config overrides for %s", manifest.id)
        host.record_manifest(manifest.to_dict(config_overrides=cfg_overrides))
    for diag in ext_result.diagnostics:
        host.record_diagnostic(diag["name"], status=diag["status"], error=diag["error"], source=diag["source"])
    host.mount_safe(ext_result.plugins, source="extensions")


def create_app(
    settings: AppSettings | None = None, *, stream_fn: StreamFn | None = None,
    stream_for_model: Callable[[str], StreamFn] | None = None, catalog: ModelCatalog | None = None,
    release_read: Callable[[tuple[PluginContract, ...]], ReleasePreview] | None = None,
    release_control=None, release_fence=None,
    extra_plugins: Iterable[FeaturePlugin] = (),
    receipt_policy: ReceiptPolicy | None = None,
) -> FastAPI:
    cfg = settings or AppSettings.from_env()
    search_dirs: list[Path] = [cfg.root_dir / "plugins", *cfg.plugin_paths]
    plugins = PluginRegistry(search_dirs, builtin_root=search_dirs[0])
    host = PluginHost()
    from pivot_app.blobs import verified_blob
    ledger = Ledger(cfg.database_url, plugin_exists=plugins.exists,
                    verify_blob=lambda digest: verified_blob(cfg.artifacts_dir, digest),
                    release_fence=release_fence,
                    receipt_policy=HostReceiptPolicy(host, receipt_policy))
    bus, terminals, catalog = EventBus(), TerminalRegistry(), catalog or ModelCatalog(cfg)
    runner = TurnRunner(ledger, plugins, bus, cfg, stream_fn=stream_fn, stream_for_model=stream_for_model, catalog=catalog, host=host)
    from pivot_app.local_worker import LocalWorkerSetup
    local_worker = LocalWorkerSetup()
    runner._local_worker = local_worker
    runtime = _runtime(cfg, ledger, runner, terminals, host)
    lifespan = _deferred_runtime(runtime, release_fence) if release_fence is not None else runtime
    app = FastAPI(title="Pivot2 Control Plane", version="2.0.0", lifespan=lifespan)
    _attach_browser_security(app, cfg)
    for attr, val in (
        ("model_catalog", catalog), ("ledger", ledger), ("plugins", plugins), ("bus", bus),
        ("runner", runner), ("settings", cfg), ("terminals", terminals), ("local_worker", local_worker),
        ("release_control", release_control if cfg.cloud_origin else None), ("release_fence", release_fence),
        ("release_runtime_ready", release_fence is None), ("release_sibling_ready", release_fence is None),
        ("worker_wake", {"event": asyncio.Event()}), ("host", host), ("executors", DEFAULT_EXECUTORS),
        ("release_identity", lambda: _read_release_identity(cfg.root_dir)),
    ):
        setattr(app.state, attr, val)

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"ok": True, "contract": "pivot2", "plugins": len(plugins.list_views()), **_read_release_identity(cfg.root_dir)}

    _mount_microkernel(app, cfg, ledger, plugins, runner, bus, catalog, terminals, local_worker, host, extra_plugins)
    from pivot_app.api.coding_projects import private_web

    def release_owner(request):
        from pivot_cloud.auth import require_cloud_owner
        return require_cloud_owner(request, cfg).binding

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


def _bind_ledger_callbacks(app: FastAPI, ledger: Ledger, runner: TurnRunner, loop: asyncio.AbstractEventLoop) -> None:
    runner.bind_loop(loop)
    ledger.bind_turn_scheduler(lambda tid, sid, ch: runner.schedule(tid, session_id=sid, channel=ch), loop)

    def wake_workers() -> None:
        state = app.state.worker_wake
        prev = state["event"]
        state["event"] = asyncio.Event()
        prev.set()

    ledger.bind_worker_wakeup(wake_workers, loop)


async def _run_expire_loop(app: FastAPI, cfg: AppSettings, ledger: Ledger, runner: TurnRunner, terminals: TerminalRegistry) -> None:
    while True:
        try:
            report = await asyncio.to_thread(ledger.expire)
            bus = app.state.bus
            for task_id, channel in report.changed_cards:
                await asyncio.to_thread(bus.projector.publish, bus, task_id, channel, gates=True)
            await asyncio.to_thread(AttachmentStore(ledger, cfg).expire)
            terminals.expire()
            await runner.recover()
        except Exception:
            logger.exception("background expire loop iteration failed")
        await asyncio.sleep(15)


def _runtime(cfg, ledger, runner, terminals, host: PluginHost):
    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        # Sync routes and thread-pool callers post turn hand-offs back to this loop; no extra loop is made.
        loop = asyncio.get_running_loop()
        _bind_ledger_callbacks(_app, ledger, runner, loop)
        await runner.recover()
        terminals.bind(loop)
        async with EffectScope("runtime") as scope:
            await host.start_runtime(scope)
            if getattr(cfg, "super_agent", None):
                from pivot_app.api.super_agent import listen
                async with listen(_app):
                    yield
            else:
                yield
        await host.close()

    return lifespan


def main() -> None:
    import uvicorn

    cfg = AppSettings.from_env()
    uvicorn.run(create_app(cfg), host=cfg.host, port=cfg.port)


if __name__ == "__main__":
    main()

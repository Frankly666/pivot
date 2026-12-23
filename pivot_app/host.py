"""Pivot Microkernel Host: reversible EffectScope, typed Service Registry,
topological FeaturePlugin lifecycle, and Cordis-style Waterfall/Event hooks.

Zero third-party dependencies. Designed so every backend capability—routes,
background loops, policy hooks, executor catalogs, and future extensions—mounts
through one reversible contract without bloating `pivot_ledger` or `main.py`.
"""

from __future__ import annotations

import asyncio
import importlib
import importlib.metadata
import inspect
import logging
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

logger = logging.getLogger("pivot_app.host")

Disposer = Callable[[], Any]


async def _invoke_disposer(fn: Disposer) -> None:
    res = fn()
    if inspect.isawaitable(res):
        await res


class EffectScope:
    """Reversible resource & background-task scope (LIFO teardown, fail-safe).

    Every registration returns a disposer. If startup fails partway through,
    previously registered effects and spawned tasks unwind in reverse order.
    """

    def __init__(self, name: str = "root") -> None:
        self.name = name
        self._disposers: list[tuple[str, Disposer]] = []
        self._tasks: dict[str, asyncio.Task[Any]] = {}
        self._closed = False

    @property
    def active_tasks(self) -> tuple[str, ...]:
        return tuple(k for k, t in self._tasks.items() if not t.done())

    def effect(self, disposer: Disposer, *, label: str = "effect") -> Disposer:
        if self._closed:
            raise RuntimeError(f"EffectScope '{self.name}' is already closed")
        entry = (label, disposer)
        self._disposers.append(entry)

        def undo() -> None:
            if entry in self._disposers:
                self._disposers.remove(entry)
                res = disposer()
                if inspect.isawaitable(res):
                    raise RuntimeError(f"Async disposer '{label}' must be unwound via EffectScope.close()")

        return undo

    def spawn(self, name: str, coro_factory: Callable[[], Awaitable[Any]]) -> asyncio.Task[Any]:
        if self._closed:
            raise RuntimeError(f"EffectScope '{self.name}' is already closed")
        if name in self._tasks and not self._tasks[name].done():
            raise ValueError(f"duplicate supervised task: {name}")
        task = asyncio.create_task(coro_factory(), name=f"pivot:{self.name}:{name}")
        self._tasks[name] = task

        async def _stop_task() -> None:
            if not task.done():
                task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            except Exception:
                logger.exception("supervised task '%s' exited with error during shutdown", name)
            finally:
                self._tasks.pop(name, None)

        self._disposers.append((f"task:{name}", _stop_task))
        return task

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        pending = list(reversed(self._disposers))
        self._disposers.clear()
        for label, disposer in pending:
            try:
                await _invoke_disposer(disposer)
            except Exception:
                logger.exception("EffectScope '%s' disposer '%s' failed", self.name, label)

    async def __aenter__(self) -> EffectScope:
        return self

    async def __aexit__(self, _exc_type: Any, _exc: Any, _tb: Any) -> None:
        await self.close()


@dataclass(frozen=True)
class _HookEntry:
    plugin: str
    priority: int
    order: int
    handler: Callable[..., Any]


@runtime_checkable
class FeaturePlugin(Protocol):
    """Self-contained backend extension mounted into PluginHost."""

    name: str
    requires: tuple[str, ...]

    def setup(self, host: PluginHost, scope: EffectScope) -> None: ...


class PluginHost:
    """Microkernel container owning Services, Events, Waterfalls, and FeaturePlugins."""

    def __init__(self) -> None:
        self._services: dict[str, Any] = {}
        self._events: dict[str, list[_HookEntry]] = {}
        self._waterfalls: dict[str, list[_HookEntry]] = {}
        self._plugins: dict[str, FeaturePlugin] = {}
        self._scopes: dict[str, EffectScope] = {}
        self._mount_order: list[str] = []
        self._runtime_hooks: list[tuple[str, Callable[[EffectScope], Any]]] = []
        self._diagnostics: list[dict[str, Any]] = []
        self._manifests: list[dict[str, Any]] = []
        self._runtime_active = False
        self._seq = 0
        self.root_scope = EffectScope("host")

    # -- Service Registry --

    def provide(self, name: str, service: Any, *, scope: EffectScope | None = None,
                dispose: Disposer | None = None) -> None:
        if not name or name in self._services:
            raise ValueError(f"service already registered or empty: {name}")
        self._services[name] = service
        target = scope or self.root_scope

        if dispose is not None and inspect.iscoroutinefunction(dispose):
            async def _remove_async() -> None:
                self._services.pop(name, None)
                await dispose()

            target.effect(_remove_async, label=f"service:{name}")
        else:
            def _remove_sync() -> Any:
                self._services.pop(name, None)
                return dispose() if dispose is not None else None

            target.effect(_remove_sync, label=f"service:{name}")

    def service(self, name: str) -> Any:
        if name not in self._services:
            raise KeyError(f"required service not available: {name}")
        return self._services[name]

    def has_service(self, name: str) -> bool:
        return name in self._services

    def services(self) -> tuple[str, ...]:
        return tuple(sorted(self._services))

    # -- Runtime Startup Hooks (run inside FastAPI lifespan EffectScope) --

    def on_runtime(self, starter: Callable[[EffectScope], Any], *, plugin: str = "host",
                   scope: EffectScope | None = None) -> Disposer:
        entry = (plugin, starter)
        self._runtime_hooks.append(entry)
        target_scope = scope or self.root_scope

        def _remove() -> None:
            if entry in self._runtime_hooks:
                self._runtime_hooks.remove(entry)

        target_scope.effect(_remove, label=f"runtime:{plugin}")
        if self._runtime_active:
            res = starter(target_scope)
            if inspect.isawaitable(res) and not isinstance(res, asyncio.Task):
                asyncio.get_running_loop().create_task(res)  # type: ignore[arg-type]
        return _remove

    async def start_runtime(self, runtime_scope: EffectScope) -> None:
        self._runtime_active = True

        def _mark_stopped() -> None:
            self._runtime_active = False

        runtime_scope.effect(_mark_stopped, label="runtime:active-flag")
        for _plugin, starter in list(self._runtime_hooks):
            res = starter(runtime_scope)
            if inspect.isawaitable(res) and not isinstance(res, asyncio.Task):
                await res

    # -- Typed Event & Waterfall Hooks --

    def on(self, event: str, handler: Callable[..., Any], *, priority: int = 100,
           plugin: str = "host", scope: EffectScope | None = None) -> Disposer:
        self._seq += 1
        entry = _HookEntry(plugin=plugin, priority=priority, order=self._seq, handler=handler)
        bucket = self._events.setdefault(event, [])
        bucket.append(entry)
        bucket.sort(key=lambda item: (item.priority, item.order))

        def _remove() -> None:
            if entry in bucket:
                bucket.remove(entry)

        (scope or self.root_scope).effect(_remove, label=f"on:{event}:{plugin}")
        return _remove

    def emit(self, event: str, *args: Any, **kwargs: Any) -> None:
        for entry in list(self._events.get(event, ())):
            entry.handler(*args, **kwargs)

    async def emit_async(self, event: str, *args: Any, **kwargs: Any) -> None:
        for entry in list(self._events.get(event, ())):
            res = entry.handler(*args, **kwargs)
            if inspect.isawaitable(res):
                await res

    def waterfall(self, hook: str, handler: Callable[..., Any], *, priority: int = 100,
                  plugin: str = "host", scope: EffectScope | None = None) -> Disposer:
        self._seq += 1
        entry = _HookEntry(plugin=plugin, priority=priority, order=self._seq, handler=handler)
        bucket = self._waterfalls.setdefault(hook, [])
        bucket.append(entry)
        bucket.sort(key=lambda item: (item.priority, item.order))

        def _remove() -> None:
            if entry in bucket:
                bucket.remove(entry)

        (scope or self.root_scope).effect(_remove, label=f"waterfall:{hook}:{plugin}")
        return _remove

    def run_waterfall(self, hook: str, payload: Any, default: Callable[[Any], Any]) -> Any:
        chain = list(self._waterfalls.get(hook, ()))

        def invoke(idx: int, current: Any) -> Any:
            if idx >= len(chain):
                return default(current)
            return chain[idx].handler(
                current,
                lambda next_val=None: invoke(idx + 1, current if next_val is None else next_val),
            )

        return invoke(0, payload)

    async def run_waterfall_async(self, hook: str, payload: Any, default: Callable[[Any], Any]) -> Any:
        chain = list(self._waterfalls.get(hook, ()))

        async def invoke(idx: int, current: Any) -> Any:
            if idx >= len(chain):
                res = default(current)
                return await res if inspect.isawaitable(res) else res

            async def _next(next_val: Any = None) -> Any:
                return await invoke(idx + 1, current if next_val is None else next_val)

            res = chain[idx].handler(current, _next)
            return await res if inspect.isawaitable(res) else res

        return await invoke(0, payload)

    def record_manifest(self, manifest: dict[str, Any]) -> None:
        ext_id = manifest.get("id")
        self._manifests = [m for m in self._manifests if m.get("id") != ext_id]
        self._manifests.append(dict(manifest))

    def record_diagnostic(self, name: str, *, status: str, error: str = "", source: str = "extension") -> None:
        self._diagnostics = [d for d in self._diagnostics if d.get("name") != name]
        self._diagnostics.append({"name": name, "status": status, "error": error, "source": source})

    def clear_diagnostic(self, name: str) -> None:
        self._diagnostics = [d for d in self._diagnostics if d.get("name") != name]

    def introspect(self) -> dict[str, Any]:
        return {
            "plugins": [
                {
                    "name": name,
                    "requires": list(self._plugins[name].requires),
                    "provides": list(getattr(self._plugins[name], "provides", ())),
                }
                for name in self._mount_order
                if name in self._plugins
            ],
            "extensions": list(self._manifests),
            "diagnostics": list(self._diagnostics),
            "services": list(self.services()),
            "events": sorted(k for k, v in self._events.items() if v),
            "waterfalls": sorted(k for k, v in self._waterfalls.items() if v),
        }

    # -- Topological Plugin Lifecycle --

    def mount_all(self, plugins: Iterable[FeaturePlugin]) -> tuple[str, ...]:
        """Resolve `requires`/`provides` dependencies and mount plugins; rolls back on error."""
        pending: dict[str, FeaturePlugin] = {}
        for plugin in plugins:
            if not plugin.name or plugin.name in self._plugins or plugin.name in pending:
                raise ValueError(f"duplicate or invalid plugin name: {getattr(plugin, 'name', '')}")
            pending[plugin.name] = plugin

        ordered = _topo_sort(pending, available=set(self._services) | set(self._plugins))
        mounted: list[str] = []
        try:
            for name in ordered:
                plugin = pending[name]
                missing = [dep for dep in plugin.requires if dep not in self._services and dep not in self._plugins]
                if missing:
                    raise RuntimeError(f"plugin '{name}' missing dependencies: {', '.join(missing)}")
                scope = EffectScope(f"plugin:{name}")
                self._scopes[name] = scope
                plugin.setup(self, scope)
                self._plugins[name] = plugin
                self._mount_order.append(name)
                mounted.append(name)
        except Exception:
            for name in reversed(mounted):
                self._rollback_sync(name)
            raise
        return tuple(mounted)

    def mount_safe(self, plugins: Iterable[FeaturePlugin], *, source: str = "extension") -> tuple[str, ...]:
        """Mount external plugins with per-plugin fault isolation so one bad extension cannot brick the host."""
        mounted: list[str] = []
        for plugin in plugins:
            name = getattr(plugin, "name", "<unnamed>")
            try:
                self.mount_all((plugin,))
                mounted.append(name)
            except Exception as exc:
                self._rollback_sync(name)
                logger.warning("isolated extension '%s' failed to mount: %s", name, exc)
                self.record_diagnostic(name, status="error", error=str(exc)[:240], source=source)
        return tuple(mounted)

    def _rollback_sync(self, name: str) -> None:
        self._plugins.pop(name, None)
        if name in self._mount_order:
            self._mount_order.remove(name)
        scope = self._scopes.pop(name, None)
        if scope is not None:
            for label, disposer in reversed(scope._disposers):
                try:
                    res = disposer()
                    if inspect.isawaitable(res):
                        res.close()  # type: ignore[union-attr]
                except Exception:
                    logger.exception("sync rollback failed for %s:%s", name, label)
            scope._disposers.clear()
            scope._closed = True

    @property
    def mounted_plugins(self) -> tuple[str, ...]:
        return tuple(self._mount_order)

    async def unmount(self, name: str) -> None:
        scope = self._scopes.pop(name, None)
        self._plugins.pop(name, None)
        if name in self._mount_order:
            self._mount_order.remove(name)
        if scope is not None:
            await scope.close()

    async def close(self) -> None:
        for name in list(reversed(self._mount_order)):
            await self.unmount(name)
        await self.root_scope.close()


def _topo_sort(pending: dict[str, FeaturePlugin], *, available: set[str]) -> list[str]:
    providers: dict[str, str] = {}
    for name, plugin in pending.items():
        for svc in getattr(plugin, "provides", ()):
            if svc in providers:
                raise ValueError(f"duplicate provider for service '{svc}': {providers[svc]} and {name}")
            providers[svc] = name

    state: dict[str, int] = {}  # 1 = visiting, 2 = done
    order: list[str] = []

    def visit(name: str) -> None:
        st = state.get(name, 0)
        if st == 2:
            return
        if st == 1:
            raise ValueError(f"cyclic plugin dependency involving '{name}'")
        state[name] = 1
        for dep in pending[name].requires:
            target = dep if dep in pending else providers.get(dep)
            if target is not None:
                visit(target)
            elif dep not in available and not any(d in pending for d in pending[name].requires):
                raise RuntimeError(f"plugin '{name}' requires unknown service or plugin '{dep}'")
        state[name] = 2
        order.append(name)

    for name in sorted(pending):
        visit(name)
    return order


def _materialize_plugin(obj: Any, source: str) -> FeaturePlugin:
    candidate = obj() if isinstance(obj, type) or (callable(obj) and not isinstance(obj, FeaturePlugin)) else obj
    if not isinstance(candidate, FeaturePlugin):
        raise TypeError(f"feature plugin from '{source}' must implement FeaturePlugin protocol")
    return candidate


def discover_feature_plugins(specs: Iterable[str] = ()) -> tuple[FeaturePlugin, ...]:
    """Load external FeaturePlugins from Python entry_points and declarative module:attr specs."""
    loaded: list[FeaturePlugin] = []
    eps = importlib.metadata.entry_points()
    group = eps.select(group="pivot.feature_plugins") if hasattr(eps, "select") else eps.get("pivot.feature_plugins", ())
    for ep in sorted(group, key=lambda item: item.name):
        loaded.append(_materialize_plugin(ep.load(), f"entry_point:{ep.name}"))

    for raw in (part.strip() for part in specs):
        if not raw:
            continue
        mod_name, sep, attr = raw.partition(":")
        if not sep or not mod_name or not attr:
            raise ValueError(f"invalid feature plugin spec '{raw}': expected 'module:attr'")
        mod = importlib.import_module(mod_name)
        loaded.append(_materialize_plugin(getattr(mod, attr), raw))
    return tuple(loaded)

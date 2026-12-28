from __future__ import annotations
import asyncio
import importlib
import importlib.metadata
import inspect
import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable
logger = logging.getLogger("pivot_app.host")
Disposer = Callable[[], Any]
_MISSING = object()
class _Run1:
    __slots__ = ("h0", "d", "v0", "busy")
    def __init__(self, h0):
        self.h0, self.d, self.v0, self.busy = h0, None, None, False
    def run(self, value, default):
        self.d, self.v0, self.busy = default, value, True
        try: return self.h0(value, self._next)
        finally: self.busy = False
    def _next(self, value=_MISSING):
        return self.d(self.v0 if value is _MISSING else value)
class _Run2:
    __slots__ = ("h0", "h1", "d", "v0", "v1", "busy")
    def __init__(self, h0, h1):
        self.h0, self.h1, self.d, self.v0, self.v1, self.busy = h0, h1, None, None, None, False
    def run(self, value, default):
        self.d, self.v0, self.busy = default, value, True
        try: return self.h0(value, self._next)
        finally: self.busy = False
    def _next(self, value=_MISSING):
        self.v1 = self.v0 if value is _MISSING else value
        return self.h1(self.v1, self._finish)
    def _finish(self, value=_MISSING):
        return self.d(self.v1 if value is _MISSING else value)
def _compile_waterfall(entries):
    handlers = tuple(item.handler for item in entries)
    if not handlers: return None
    fast = _Run1(handlers[0]) if len(handlers) == 1 else _Run2(*handlers) if len(handlers) == 2 else None
    busy = False
    def fallback(index, value, default):
        if index >= len(handlers): return default(value)
        return handlers[index](value, lambda nxt=_MISSING: fallback(index + 1, value if nxt is _MISSING else nxt, default))
    def run(value, default):
        nonlocal busy
        if busy: return fallback(0, value, default)
        if fast is not None:
            busy = True
            try: return fast.run(value, default)
            finally: busy = False
        return fallback(0, value, default)
    return run
async def _invoke_disposer(fn):
    result = fn()
    if inspect.isawaitable(result): await result
class EffectScope:
    def __init__(self, name="root"):
        self.name, self._disposers, self._tasks, self._closed = name, [], {}, False
    @property
    def active_tasks(self):
        return tuple(name for name, task in self._tasks.items() if not task.done())
    def _check_open(self):
        if self._closed: raise RuntimeError(f"EffectScope '{self.name}' is already closed")
    def effect(self, disposer, *, label="effect"):
        self._check_open()
        entry = (label, disposer)
        self._disposers.append(entry)
        def undo():
            if entry not in self._disposers: return
            self._disposers.remove(entry)
            result = disposer()
            if inspect.isawaitable(result): raise RuntimeError(f"Async disposer '{label}' must be unwound via EffectScope.close()")
        return undo
    def spawn(self, name, coro_factory):
        self._check_open()
        if name in self._tasks and not self._tasks[name].done(): raise ValueError(f"duplicate supervised task: {name}")
        task = asyncio.create_task(coro_factory(), name=f"pivot:{self.name}:{name}")
        self._tasks[name] = task
        async def stop():
            if not task.done(): task.cancel()
            try: await task
            except asyncio.CancelledError: pass
            except Exception: logger.exception("supervised task '%s' exited during shutdown", name)
            finally: self._tasks.pop(name, None)
        self._disposers.append((f"task:{name}", stop))
        return task
    async def close(self):
        if self._closed: return
        self._closed = True
        pending, self._disposers = list(reversed(self._disposers)), []
        for label, disposer in pending:
            try: await _invoke_disposer(disposer)
            except Exception: logger.exception("EffectScope '%s' disposer '%s' failed", self.name, label)
    async def __aenter__(self):
        return self
    async def __aexit__(self, _exc_type, _exc, _tb):
        await self.close()
@dataclass(frozen=True)
class _HookEntry:
    plugin: str
    priority: int
    order: int
    handler: Callable[..., Any]
def _compile_event_dispatch(handlers):
    if not handlers: return None
    if len(handlers) == 1: return handlers[0]
    def dispatch(*args, **kwargs):
        for handler in handlers: handler(*args, **kwargs)
    return dispatch
@runtime_checkable
class FeaturePlugin(Protocol):
    name: str
    requires: tuple[str, ...]
    def setup(self, host:
        PluginHost, scope: EffectScope) -> None: ...
class PluginHost:
    def __init__(self):
        self._services, self._events, self._event_handlers, self._emit_fast = {}, {}, {}, {}
        self._waterfalls, self._compiled_waterfalls, self._plugins, self._scopes = {}, {}, {}, {}
        self._mount_order, self._runtime_hooks, self._diagnostics, self._manifests = [], [], [], []
        self._runtime_active = False
        self._seq = 0
        self.root_scope = EffectScope("host")
    def provide(self, name, service, *, scope=None, dispose=None):
        if not name or name in self._services: raise ValueError(f"service already registered or empty: {name}")
        self._services[name] = service
        target = scope or self.root_scope
        if dispose is not None and inspect.iscoroutinefunction(dispose):
            async def remove_async():
                self._services.pop(name, None)
                await dispose()
            target.effect(remove_async, label=f"service:{name}")
        else:
            def remove_sync():
                self._services.pop(name, None)
                return dispose() if dispose else None
            target.effect(remove_sync, label=f"service:{name}")
    def service(self, name):
        if name not in self._services: raise KeyError(f"required service not available: {name}")
        return self._services[name]
    def has_service(self, name):
        return name in self._services
    def services(self):
        return tuple(sorted(self._services))
    def on_runtime(self, starter, *, plugin="host", scope=None):
        entry = (plugin, starter)
        self._runtime_hooks.append(entry)
        target = scope or self.root_scope
        def remove():
            if entry in self._runtime_hooks: self._runtime_hooks.remove(entry)
        target.effect(remove, label=f"runtime:{plugin}")
        if self._runtime_active:
            result = starter(target)
            if inspect.isawaitable(result) and not isinstance(result, asyncio.Task): asyncio.get_running_loop().create_task(result)
        return remove
    async def start_runtime(self, runtime_scope):
        self._runtime_active = True
        runtime_scope.effect(lambda: setattr(self, "_runtime_active", False), label="runtime:active-flag")
        for _plugin, starter in list(self._runtime_hooks):
            result = starter(runtime_scope)
            if inspect.isawaitable(result) and not isinstance(result, asyncio.Task): await result
    def _register(self, buckets, key, entry):
        bucket = buckets.setdefault(key, [])
        if bucket and (entry.priority, entry.order) < (bucket[-1].priority, bucket[-1].order):
            bucket.append(entry)
            bucket.sort(key=lambda item: (item.priority, item.order))
        else:
            bucket.append(entry)
        return bucket
    def on(self, event, handler, *, priority=100, plugin="host", scope=None):
        self._seq += 1
        entry = _HookEntry(plugin, priority, self._seq, handler)
        bucket = self._register(self._events, event, entry)
        self._event_handlers[event] = tuple(item.handler for item in bucket)
        self._emit_fast[event] = _compile_event_dispatch(self._event_handlers[event])
        def remove():
            updated = tuple(item for item in self._events.get(event, ()) if item is not entry)
            self._events[event] = updated
            handlers = tuple(item.handler for item in updated)
            self._event_handlers[event] = handlers
            if handlers: self._emit_fast[event] = _compile_event_dispatch(handlers)
            else: self._emit_fast.pop(event, None)
        (scope or self.root_scope).effect(remove, label=f"on:{event}:{plugin}")
        return remove
    def emit(self, event, *args, **kwargs):
        dispatcher = self._emit_fast.get(event)
        if dispatcher is not None: dispatcher(*args, **kwargs)
    async def emit_async(self, event, *args, **kwargs):
        for entry in self._events.get(event, ()):
            result = entry.handler(*args, **kwargs)
            if inspect.isawaitable(result): await result
    def waterfall(self, hook, handler, *, priority=100, plugin="host", scope=None):
        self._seq += 1
        entry = _HookEntry(plugin, priority, self._seq, handler)
        bucket = self._register(self._waterfalls, hook, entry)
        self._compiled_waterfalls[hook] = _MISSING
        def remove():
            updated = tuple(item for item in self._waterfalls.get(hook, ()) if item is not entry)
            self._waterfalls[hook] = updated
            self._compiled_waterfalls[hook] = _MISSING
        (scope or self.root_scope).effect(remove, label=f"waterfall:{hook}:{plugin}")
        return remove
    def run_waterfall(self, hook, payload, default):
        runner = self._compiled_waterfalls.get(hook)
        if runner is _MISSING:
            runner = _compile_waterfall(tuple(self._waterfalls.get(hook, ())))
            self._compiled_waterfalls[hook] = runner
        return default(payload) if runner is None else runner(payload, default)
    async def run_waterfall_async(self, hook, payload, default):
        chain = self._waterfalls.get(hook, ())
        async def invoke(index, value):
            if index >= len(chain):
                result = default(value)
                return await result if inspect.isawaitable(result) else result
            async def next_value(next_val=_MISSING):
                return await invoke(index + 1, value if next_val is _MISSING else next_val)
            result = chain[index].handler(value, next_value)
            return await result if inspect.isawaitable(result) else result
        return await invoke(0, payload)
    def record_manifest(self, manifest):
        ident = manifest.get("id")
        self._manifests = [item for item in self._manifests if item.get("id") != ident]
        self._manifests.append(dict(manifest))
    def record_diagnostic(self, name, *, status, error="", source="extension"):
        self._diagnostics = [item for item in self._diagnostics if item.get("name") != name]
        self._diagnostics.append({"name": name, "status": status, "error": error, "source": source})
    def clear_diagnostic(self, name):
        self._diagnostics = [item for item in self._diagnostics if item.get("name") != name]
    def introspect(self):
        plugins = [{"name": n, "requires": list(self._plugins[n].requires),
                    "provides": list(getattr(self._plugins[n], "provides", ()))}
                   for n in self._mount_order if n in self._plugins]
        return {"plugins": plugins, "extensions": list(self._manifests),
                "diagnostics": list(self._diagnostics), "services": list(self.services()),
                "events": sorted(k for k, v in self._events.items() if v),
                "waterfalls": sorted(k for k, v in self._waterfalls.items() if v)}
    def mount_all(self, plugins):
        pending = {}
        for plugin in plugins:
            if not plugin.name or plugin.name in self._plugins or plugin.name in pending:
                raise ValueError(f"duplicate or invalid plugin name: {getattr(plugin, 'name', '')}")
            pending[plugin.name] = plugin
        ordered = _topo_sort(pending, available=set(self._services) | set(self._plugins))
        mounted = []
        try:
            for name in ordered:
                plugin = pending[name]
                available = set(self._services) | set(self._plugins) | {getattr(p, "name", "") for p in pending.values()}
                missing = [dep for dep in plugin.requires if dep not in available]
                if missing: raise RuntimeError(f"plugin '{name}' missing dependencies: {', '.join(missing)}")
                scope = EffectScope(f"plugin:{name}")
                self._scopes[name] = scope
                plugin.setup(self, scope)
                self._plugins[name] = plugin
                self._mount_order.append(name)
                mounted.append(name)
        except Exception:
            for name in reversed(mounted): self._rollback_sync(name)
            raise
        return tuple(mounted)
    def mount_safe(self, plugins, *, source="extension"):
        mounted = []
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
    def _rollback_sync(self, name):
        self._plugins.pop(name, None)
        self._mount_order[:] = [item for item in self._mount_order if item != name]
        scope = self._scopes.pop(name, None)
        if scope is None: return
        for label, disposer in reversed(scope._disposers):
            try:
                result = disposer()
                if inspect.isawaitable(result): result.close()
            except Exception: logger.exception("sync rollback failed for %s:%s", name, label)
        scope._disposers.clear()
        scope._closed = True
    @property
    def mounted_plugins(self):
        return tuple(self._mount_order)
    async def unmount(self, name):
        scope = self._scopes.pop(name, None)
        self._plugins.pop(name, None)
        self._mount_order[:] = [item for item in self._mount_order if item != name]
        if scope is not None: await scope.close()
    async def close(self):
        for name in reversed(self._mount_order): await self.unmount(name)
        await self.root_scope.close()
def _topo_sort(pending, *, available):
    providers = {}
    for name, plugin in pending.items():
        for service in getattr(plugin, "provides", ()):
            if service in providers: raise ValueError(f"duplicate provider for service '{service}'")
            providers[service] = name
    state, order = {}, []
    def visit(name):
        if state.get(name) == 2: return
        if state.get(name) == 1: raise ValueError(f"cyclic plugin dependency involving '{name}'")
        state[name] = 1
        for dep in pending[name].requires:
            target = dep if dep in pending else providers.get(dep)
            if target: visit(target)
            elif dep not in available: raise RuntimeError(f"plugin '{name}' requires unknown service or plugin '{dep}'")
        state[name] = 2
        order.append(name)
    for name in sorted(pending): visit(name)
    return order
def _materialize_plugin(obj, source):
    candidate = obj() if isinstance(obj, type) or (callable(obj) and not isinstance(obj, FeaturePlugin)) else obj
    if not isinstance(candidate, FeaturePlugin):
        raise TypeError(f"feature plugin from '{source}' must implement FeaturePlugin protocol")
    return candidate
def discover_feature_plugins(specs=()):
    loaded = []
    eps = importlib.metadata.entry_points()
    group = eps.select(group="pivot.feature_plugins") if hasattr(eps, "select") else eps.get("pivot.feature_plugins", ())
    loaded.extend(_materialize_plugin(ep.load(), f"entry_point:{ep.name}") for ep in sorted(group, key=lambda item: item.name))
    for raw in (part.strip() for part in specs):
        if not raw: continue
        module, sep, attr = raw.partition(":")
        if not sep or not module or not attr: raise ValueError(f"invalid feature plugin spec '{raw}': expected 'module:attr'")
        loaded.append(_materialize_plugin(getattr(importlib.import_module(module), attr), raw))
    return tuple(loaded)

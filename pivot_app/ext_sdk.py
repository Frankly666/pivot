"""Ergonomic Extension SDK for zero-kernel-edit Pivot2 plugins.

Provides `ExtensionContext` and `ExtensionBase` so extension authors can add
HTTP routes, services, supervised background loops, turn/receipt waterfalls,
and custom ExecutorSpecs in ~15 lines with automatic LIFO teardown.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from pivot_app.executor_catalog import ExecutorSpec
from pivot_app.host import Disposer, EffectScope, PluginHost


class ExtensionStorage:
    """Namespace-isolated ACID KV store backed by Ledger's existing `settings` table."""

    def __init__(self, ledger: Any, plugin_name: str) -> None:
        self._ledger = ledger
        self._namespace = f"ext:{plugin_name}"

    def get(self, key: str, default: Any = None) -> Any:
        row = self._ledger.get_setting(self._namespace, key)
        return default if row is None else row.get("value", default)

    def set(self, key: str, value: Any) -> None:
        self._ledger.upsert_setting(self._namespace, key, {"value": value})

    def delete(self, key: str) -> bool:
        return bool(self._ledger.delete_setting(self._namespace, key))

    def all(self) -> dict[str, Any]:
        rows = self._ledger.list_settings(self._namespace)
        return {k: v.get("value") for k, v in rows.items()}


class ExtensionContext:
    """Scoped high-level handle passed to `ExtensionBase.configure(ctx)`."""

    def __init__(self, host: PluginHost, scope: EffectScope, plugin_name: str) -> None:
        self.host = host
        self.scope = scope
        self.plugin = plugin_name

    @property
    def storage(self) -> ExtensionStorage:
        return ExtensionStorage(self.host.service("ledger"), self.plugin)

    # -- Service Access & Registration --

    def service(self, name: str) -> Any:
        return self.host.service(name)

    def provide(self, name: str, service: Any, *, dispose: Disposer | None = None) -> None:
        self.host.provide(name, service, scope=self.scope, dispose=dispose)

    # -- HTTP Route Helpers (mounted onto user_router under /api/v1/user) --

    def get(self, path: str, **kwargs: Any) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        return self.host.service("user_router").get(path, **kwargs)

    def post(self, path: str, **kwargs: Any) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        return self.host.service("user_router").post(path, **kwargs)

    def put(self, path: str, **kwargs: Any) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        return self.host.service("user_router").put(path, **kwargs)

    def delete(self, path: str, **kwargs: Any) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        return self.host.service("user_router").delete(path, **kwargs)

    # -- Scoped Hooks & Waterfalls --

    def on(self, event: str, handler: Callable[..., Any], *, priority: int = 100) -> Disposer:
        return self.host.on(event, handler, priority=priority, plugin=self.plugin, scope=self.scope)

    def waterfall(self, hook: str, handler: Callable[..., Any], *, priority: int = 100) -> Disposer:
        return self.host.waterfall(hook, handler, priority=priority, plugin=self.plugin, scope=self.scope)

    def on_turn_pre_commit(self, handler: Callable[..., Any], *, priority: int = 100) -> Disposer:
        return self.waterfall("turn/pre-commit", handler, priority=priority)

    def on_turn_post_commit(self, handler: Callable[..., Any], *, priority: int = 100) -> Disposer:
        return self.on("turn/post-commit", handler, priority=priority)

    def on_receipt_check(self, handler: Callable[..., Any], *, priority: int = 100) -> Disposer:
        return self.waterfall("receipt/check", handler, priority=priority)

    def on_delivery_evaluate(self, handler: Callable[..., Any], *, priority: int = 100) -> Disposer:
        return self.waterfall("receipt/evaluate-delivery", handler, priority=priority)

    # -- Supervised Background Tasks & Executor Catalog --

    def spawn(self, name: str, coro_factory: Callable[[], Awaitable[Any]]) -> Disposer:
        task_key = f"{self.plugin}:{name}"
        return self.host.on_runtime(
            lambda rt: rt.spawn(task_key, coro_factory),
            plugin=self.plugin,
            scope=self.scope,
        )

    def register_executor(self, spec: ExecutorSpec) -> Disposer:
        catalog = self.host.service("executors")
        catalog.register(spec)
        return self.scope.effect(lambda: catalog.unregister(spec.id), label=f"executor:{spec.id}")


class ExtensionBase:
    """Declarative base class for zero-kernel-edit FeaturePlugins."""

    name: str = ""
    requires: tuple[str, ...] = ("user_router",)
    provides: tuple[str, ...] = ()

    def setup(self, host: PluginHost, scope: EffectScope) -> None:
        self.configure(ExtensionContext(host, scope, self.name))

    def configure(self, ctx: ExtensionContext) -> None:
        raise NotImplementedError("Subclasses of ExtensionBase must implement configure(ctx)")

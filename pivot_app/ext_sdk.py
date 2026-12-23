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


class ExtensionConfig:
    """Typed declarative config reader merging plugin.toml defaults + persisted overrides."""

    def __init__(self, host: PluginHost, plugin_name: str) -> None:
        self._host = host
        self._plugin = plugin_name
        self._namespace = f"ext_cfg:{plugin_name}"

    def _defaults(self) -> dict[str, Any]:
        for item in self._host.introspect().get("extensions", ()):
            if item.get("id") == self._plugin:
                return {f["key"]: f.get("default") for f in item.get("config_schema", ())}
        return {}

    def all(self) -> dict[str, Any]:
        merged = self._defaults()
        if self._host.has_service("ledger"):
            rows = self._host.service("ledger").list_settings(self._namespace)
            for key, rec in rows.items():
                if "value" in rec:
                    merged[key] = rec["value"]
        return merged

    def get(self, key: str, default: Any = None) -> Any:
        return self.all().get(key, default)


class ExtensionContext:
    """Scoped high-level handle passed to `ExtensionBase.configure(ctx)`."""

    def __init__(self, host: PluginHost, scope: EffectScope, plugin_name: str) -> None:
        self.host = host
        self.scope = scope
        self.plugin = plugin_name

    @property
    def storage(self) -> ExtensionStorage:
        return ExtensionStorage(self.host.service("ledger"), self.plugin)

    @property
    def config(self) -> ExtensionConfig:
        return ExtensionConfig(self.host, self.plugin)

    # -- Service Access & Registration --

    def service(self, name: str) -> Any:
        return self.host.service(name)

    def provide(self, name: str, service: Any, *, dispose: Disposer | None = None) -> None:
        self.host.provide(name, service, scope=self.scope, dispose=dispose)

    # -- Dynamic Scoped HTTP Routes (hot-mountable & hot-unmountable on /api/v1/user) --

    def _add_route(self, method: str, path: str, **kwargs: Any) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        user_router = self.host.service("user_router")
        app = self.host.service("app") if self.host.has_service("app") else None

        def _decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
            if app is None:
                user_router.add_api_route(path, fn, methods=[method], **kwargs)
                return fn
            full_path = f"{user_router.prefix}{path}"
            deps = list(user_router.dependencies) + list(kwargs.pop("dependencies", ()))
            tags = list(kwargs.pop("tags", user_router.tags))
            app.router.add_api_route(full_path, fn, methods=[method], dependencies=deps, tags=tags, **kwargs)
            mounted_route = app.router.routes[-1]
            app.openapi_schema = None

            def _remove_route() -> None:
                if mounted_route in app.router.routes:
                    app.router.routes.remove(mounted_route)
                    app.openapi_schema = None

            self.scope.effect(_remove_route, label=f"route:{method}:{full_path}")
            return fn

        return _decorator

    def get(self, path: str, **kwargs: Any) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        return self._add_route("GET", path, **kwargs)

    def post(self, path: str, **kwargs: Any) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        return self._add_route("POST", path, **kwargs)

    def put(self, path: str, **kwargs: Any) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        return self._add_route("PUT", path, **kwargs)

    def delete(self, path: str, **kwargs: Any) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        return self._add_route("DELETE", path, **kwargs)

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

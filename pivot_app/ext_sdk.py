from collections.abc import Awaitable, Callable
from functools import partialmethod
from typing import Any

from pivot_app.executor_catalog import ExecutorSpec
from pivot_app.host import Disposer, EffectScope, PluginHost


class ExtensionStorage:
    def __init__(self, ledger: Any, plugin_name: str) -> None:
        self._ledger, self._namespace = ledger, f"ext:{plugin_name}"

    get, set, delete, all = (
        lambda self, key, default=None: (lambda row: default if row is None else row.get("value", default))(self._ledger.get_setting(self._namespace, key)),
        lambda self, key, value: self._ledger.upsert_setting(self._namespace, key, {"value": value}),
        lambda self, key: bool(self._ledger.delete_setting(self._namespace, key)),
        lambda self: {k: v.get("value") for k, v in self._ledger.list_settings(self._namespace).items()},
    )


class ExtensionConfig:
    def __init__(self, host: PluginHost, plugin_name: str) -> None:
        self._host, self._plugin = host, plugin_name
        self._namespace = f"ext_cfg:{plugin_name}"

    def _defaults(self) -> dict[str, Any]:
        items = self._host.introspect().get("extensions", ())
        item = next((x for x in items if x.get("id") == self._plugin), None)
        return {f["key"]: f.get("default") for f in item.get("config_schema", ())} if item else {}

    def all(self) -> dict[str, Any]:
        merged = self._defaults()
        if self._host.has_service("ledger"):
            merged.update({k: v["value"] for k, v in self._host.service("ledger").list_settings(self._namespace).items() if "value" in v})
        return merged

    get = lambda self, key, default=None: self.all().get(key, default)  # noqa: E731


class ExtensionContext:
    def __init__(self, host: PluginHost, scope: EffectScope, plugin_name: str) -> None:
        self.host, self.scope, self.plugin = host, scope, plugin_name

    @property
    def storage(self) -> ExtensionStorage:
        return ExtensionStorage(self.host.service("ledger"), self.plugin)

    @property
    def config(self) -> ExtensionConfig:
        return ExtensionConfig(self.host, self.plugin)

    service, provide = (
        lambda self, name: self.host.service(name),
        lambda self, name, service, *, dispose=None: self.host.provide(name, service, scope=self.scope, dispose=dispose),
    )

    def _add_route(self, method: str, path: str, **kwargs: Any) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        user_router = self.host.service("user_router")
        app = self.host.service("app") if self.host.has_service("app") else None

        def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
            if app is None:
                user_router.add_api_route(path, fn, methods=[method], **kwargs)
                return fn
            full_path = f"{user_router.prefix}{path}"
            deps = [*user_router.dependencies, *kwargs.pop("dependencies", ())]
            tags = list(kwargs.pop("tags", user_router.tags))
            app.router.add_api_route(full_path, fn, methods=[method], dependencies=deps, tags=tags, **kwargs)
            mounted = app.router.routes[-1]
            app.openapi_schema = None

            def remove() -> None:
                if mounted in app.router.routes:
                    app.router.routes.remove(mounted)
                    app.openapi_schema = None

            self.scope.effect(remove, label=f"route:{method}:{full_path}")
            return fn

        return decorator

    get, post, put, delete = (partialmethod(_add_route, "GET"), partialmethod(_add_route, "POST"),
                              partialmethod(_add_route, "PUT"), partialmethod(_add_route, "DELETE"))

    on, waterfall = (
        lambda self, event, handler, *, priority=100: self.host.on(event, handler, priority=priority, plugin=self.plugin, scope=self.scope),
        lambda self, hook, handler, *, priority=100: self.host.waterfall(hook, handler, priority=priority, plugin=self.plugin, scope=self.scope),
    )

    on_turn_pre_commit = partialmethod(waterfall, "turn/pre-commit")
    on_turn_post_commit = partialmethod(on, "turn/post-commit")
    on_receipt_check = partialmethod(waterfall, "receipt/check")
    on_delivery_evaluate = partialmethod(waterfall, "receipt/evaluate-delivery")

    def spawn(self, name: str, coro_factory: Callable[[], Awaitable[Any]]) -> Disposer:
        key = f"{self.plugin}:{name}"
        return self.host.on_runtime(lambda rt: rt.spawn(key, coro_factory), plugin=self.plugin, scope=self.scope)

    def register_executor(self, spec: ExecutorSpec) -> Disposer:
        catalog = self.host.service("executors")
        catalog.register(spec)
        return self.scope.effect(lambda: catalog.unregister(spec.id), label=f"executor:{spec.id}")


class ExtensionBase:
    name, requires, provides = "", ("user_router",), ()

    def setup(self, host: PluginHost, scope: EffectScope) -> None:
        self.configure(ExtensionContext(host, scope, self.name))

    def configure(self, ctx: ExtensionContext) -> None:
        raise NotImplementedError("Subclasses of ExtensionBase must implement configure(ctx)")

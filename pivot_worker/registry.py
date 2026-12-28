from __future__ import annotations
import importlib.metadata
from collections.abc import Callable
from typing import Any
_RUNTIME_ADAPTERS: dict[str, Any] = {}
def register(mapping: dict[str, Any], name: str, value: Any) -> Any:
    if not name or name in mapping:
        raise ValueError(f"duplicate extension: {name}")
    mapping[name] = value
    return value
def register_executor_plugin(name: str, adapter: Any) -> Callable[[], None]:
    register(_RUNTIME_ADAPTERS, name, adapter)
    active = True
    def _dispose() -> None:
        nonlocal active
        if active:
            active = False
            if _RUNTIME_ADAPTERS.get(name) is adapter:
                _RUNTIME_ADAPTERS.pop(name, None)
    return _dispose
def runtime_executors() -> dict[str, Any]:
    return dict(_RUNTIME_ADAPTERS)
def discover_entry_point_executors() -> dict[str, Any]:
    found: dict[str, Any] = {}
    eps = importlib.metadata.entry_points()
    group = eps.select(group="pivot.worker_executors") if hasattr(eps, "select") else eps.get("pivot.worker_executors", ())
    for ep in sorted(group, key=lambda item: item.name):
        obj = ep.load()
        adapter = obj() if isinstance(obj, type) or callable(obj) else obj
        register(found, getattr(adapter, "name", ep.name), adapter)
    return found
def extend(executors: dict[str, Any], rules: dict[str, Any]) -> None:
    _ = (executors, rules)
    return None

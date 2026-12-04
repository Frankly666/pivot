"""M2-0 typed contract: the runtime user API must equal docs/contracts/openapi.json (ADR-0004 契约)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pivot_app import AppSettings, create_app

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT / "docs" / "contracts" / "openapi.json"
PREFIX = "/api/v1/user/"
METHODS = {"get", "post", "put", "delete"}


def _refs(node: Any, out: set[str]) -> None:
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str) and ref.startswith("#/components/schemas/"):
            out.add(ref.rsplit("/", 1)[-1])
        for value in node.values():
            _refs(value, out)
    elif isinstance(node, list):
        for value in node:
            _refs(value, out)


def _reachable(spec: dict[str, Any], start: Any) -> set[str]:
    """Schema names reachable from `start`, transitively; raises if any reference dangles."""
    schemas, seen, frontier = spec["components"]["schemas"], set(), {None}
    while frontier:
        found: set[str] = set()
        for name in frontier:
            _refs(schemas[name] if name else start, found)
        frontier = found - seen
        seen |= found
    if dangling := seen - set(schemas):
        raise AssertionError(f"dangling schema refs: {sorted(dangling)}")
    return seen


def _pin_multi_method_ids(paths: dict[str, Any]) -> None:
    """FastAPI names a multi-method route after an unordered method set, so the channel proxy's operationId
    flips between processes. Pin it per method; every other field is compared verbatim. OpenAPI drops the
    `:path` converter from the path key, hence the prefix match — and a miss is an error, not a no-op."""
    proxy = [path for path in paths if path.startswith(f"{PREFIX}channels/{{name}}/{{subpath}}")]
    assert len(proxy) == 1, f"channel proxy route not found in contract: {sorted(paths)}"
    for method, operation in paths[proxy[0]].items():
        if method in METHODS:
            operation["operationId"] = f"proxy_channel_{method}"


def user_contract() -> dict[str, Any]:
    """User paths plus every schema they reference; sorted so the snapshot is diff-friendly."""
    spec = create_app(AppSettings.from_env(root_dir=ROOT)).openapi()
    paths = {path: item for path, item in sorted(spec["paths"].items()) if path.startswith(PREFIX)}
    _pin_multi_method_ids(paths)
    schemas = spec["components"]["schemas"]
    return {
        "openapi": spec["openapi"],
        "info": spec["info"],
        "paths": paths,
        "components": {"schemas": {name: schemas[name] for name in sorted(_reachable(spec, paths))}},
    }


def test_case01_runtime_openapi_matches_the_snapshot():
    runtime, snapshot = user_contract(), json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    assert runtime == snapshot, "契约漂移：请重新导出 docs/contracts/openapi.json"
    assert json.dumps(runtime, ensure_ascii=False, sort_keys=True) == json.dumps(snapshot, ensure_ascii=False, sort_keys=True)


def test_case02_every_user_route_declares_its_response():
    contract = user_contract()
    assert contract["paths"], "no user routes found"
    for path, item in contract["paths"].items():
        for method, operation in item.items():
            if method in METHODS:
                assert "content" in operation["responses"]["200"], f"{method.upper()} {path} has no declared 200 body"
                assert operation["operationId"], f"{method.upper()} {path} has no operationId"


def test_case03_action_protocol_is_in_the_contract():
    schemas = user_contract()["components"]["schemas"]
    action = schemas["ActionView"]["properties"]
    assert set(action) == {"id", "kind", "label", "tone", "input", "confirm", "href"}
    assert action["kind"]["enum"] == ["link", "command", "followup"]
    assert action["tone"]["enum"] == ["primary", "default", "danger"]
    assert set(action["input"]["anyOf"][0]["$ref"].rsplit("/", 1)[-1:] or "") <= {"ActionInput"}
    assert schemas["ActionInput"]["required"] == ["placeholder"]
    assert schemas["TaskCard"]["properties"]["actions"]["items"]["$ref"] == "#/components/schemas/ActionView"
    assert schemas["TaskCard"]["properties"]["state"]["enum"] == ["queued", "working", "waiting", "done", "failed", "cancelled"]
    assert {"ActionView", "ActionInput", "TaskCard", "ActionReq", "ActionResult"} <= set(schemas)

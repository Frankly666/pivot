"""The marketplace is an owner workbench feature, including credential changes."""
from types import SimpleNamespace

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from pivot_app.api.marketplace_routes import register_marketplace_routes
from pivot_cloud.routes import USER, browser_route, workbench_route


@pytest.mark.parametrize("method,path", [
    ("GET", "marketplace"), ("GET", "mcp/tools"), ("POST", "marketplace/install"),
    ("POST", "marketplace/sources"), ("POST", "marketplace/publish"),
    ("PUT", "marketplace/policy"), ("PUT", "marketplace/sources/src_abc/token"),
    ("DELETE", "marketplace/sources/src_abc"), ("DELETE", "marketplace/plugins/test-flow"),
    *(("DELETE", f"marketplace/published/src_abc/{kind}/test-item") for kind in ("skill", "mcp", "plugin")),
    ("PUT", "daily/thr_123"), ("DELETE", "daily/thr_123"),
])
def test_owner_workbench_only(method, path):
    assert workbench_route(method, f"{USER}/{path}")
    assert not browser_route(method, f"{USER}/{path}")


@pytest.mark.parametrize("method,path", [
    ("GET", "sources/src_abc/token"), ("POST", "sources/src_abc/token"), ("GET", "publish"),
    ("DELETE", "published/src_abc/tool/test-item"), ("DELETE", "published/src_abc/plugin/test-item/extra"),
])
def test_writes_do_not_open_neighboring_routes(method, path):
    assert not workbench_route(method, f"{USER}/marketplace/{path}")


def test_restricted_cloud_denies_writes_before_accessing_storage():
    router = APIRouter(prefix=USER)
    register_marketplace_routes(router, None, None, SimpleNamespace(cloud_restricted=True))
    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as client:
        prefix = f"{USER}/marketplace"
        assert client.put(f"{prefix}/sources/src_test/token", json={}).status_code == 403
        body = {"source_id": "src_test", "kind": "skill", "slug": "research"}
        assert client.post(f"{prefix}/publish", json=body).status_code == 403
        assert client.delete(f"{prefix}/published/src_test/skill/research").status_code == 403

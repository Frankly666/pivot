"""HTTP preview and private declaration storage with real routing; no database or worker."""
import asyncio
import hashlib
import json
from contextlib import contextmanager
from pathlib import Path
from threading import Lock
from types import SimpleNamespace

import httpx
import pytest
from fastapi import APIRouter, FastAPI
from sqlalchemy.exc import SQLAlchemyError

from pivot_app.api.user import make_user_router
from pivot_app.api.workflow_imports import register_workflow_imports
from pivot_app.plugin import PluginRegistry
from pivot_app.plugin.imports import preview_manifest
from pivot_app.settings import AppSettings
from pivot_app.sse import EventBus
from pivot_ledger import schema as S

ROOT = Path(__file__).resolve().parents[1]
API = "/api/v1/user/plugins"
HOST = "http://127.0.0.1:19761"
SOURCE = """apiVersion: pivot.plugin/v1
name: brief-review
version: "1.0.0"
summary: 依据原文核对一份摘要
when_to_use: 用户同时给出原文和摘要，要求逐项核实事实时
access: readonly
outputs: [report]
runner: {executor: claude-code, model: workbuddy/hy4std, timeout_s: 300}
coordination:
  prompt: 逐条列出原文依据及差异。没有原文时请求补充，不推测结论。
ui: {renderer: report}
"""


class Store:
    def __init__(self):
        self.rows = {}
        self.lock = Lock()
        self.writes = 0
        self.scope = None

    @contextmanager
    def _tx(self):
        with self.lock:
            self.scope = None
            yield self

    readonly = _tx

    def execute(self, stmt, args):
        assert "pg_advisory_xact_lock" in str(stmt)
        self.scope = args["scope"]

    def get(self, cls, key):
        assert cls is S.Setting and self.scope == key[0]
        return self.rows.get(key)

    def add(self, row):
        assert self.scope == row.namespace and isinstance(row, S.Setting)
        assert (row.namespace, row.key) not in self.rows
        self.rows[row.namespace, row.key] = row
        self.writes += 1

    def scalars(self, stmt):
        assert "settings.namespace =" in str(stmt.whereclause)
        ns, = stmt.compile().params.values()
        return SimpleNamespace(all=lambda: [r for (scope, _), r in self.rows.items() if scope == ns])


def client(store, *, registry=None, owner="local-owner-a", full=False, **kwargs):
    settings = AppSettings(ROOT, "", "", "", "", "", True, terminal_cookie=owner, port=19761, **kwargs)
    plugins = registry or PluginRegistry([])
    app = FastAPI()
    if full:
        router = make_user_router(store, plugins, None, EventBus(), settings)
    else:
        router = APIRouter(prefix="/api/v1/user")
        register_workflow_imports(router, store, plugins, settings)
    app.include_router(router)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=HOST,
                             headers={"origin": HOST}, cookies={"pivot_owner": owner})


def confirmation(source=SOURCE):
    return {"manifest": source, "confirm": True, "sha256": hashlib.sha256(source.encode()).hexdigest()}


@pytest.mark.asyncio
async def test_private_library_survives_restart_without_installing_or_exposing_drafts():
    store = Store()
    registry = PluginRegistry([ROOT / "plugins"])
    draft = SOURCE + "# not part of normalized data\n"
    body = confirmation(draft)
    async with client(store, registry=registry, full=True) as api:
        active = (await api.get(API)).json()
        assert active and registry.exists("research")
        preview = await api.post(API + "/preview", json={"manifest": draft})
        assert preview.status_code == 200
        view = preview.json()
        assert view["sha256"] == body["sha256"] and view["coordination"]["prompt"]
        assert not store.rows and (await api.get(API + "/imports")).json() == []
        for _ in range(2):
            result = await api.post(API + "/import", json=body)
            assert result.status_code == 200 and result.json() == view
            assert result.headers["cache-control"] == "private, no-store"
        assert store.writes == 1 and len(store.rows) == 1
        assert not registry.exists(view["name"]) and registry.get_archive(view["name"], view["sha256"]) is None
        assert (await api.get(API)).json() == active
        saved, = store.rows.values()
        assert saved.value == view and "local-owner-a" not in saved.namespace
        assert "not part" not in json.dumps(saved.value)
    async with client(store) as restarted:
        history = await restarted.get(API + "/imports")
        assert history.json() == [view] and history.headers["vary"] == "Cookie"
        assert (await restarted.post(API + "/import", json=body)).status_code == 409
    async with client(store, owner="local-owner-b") as second:
        assert (await second.get(API + "/imports")).json() == []
        assert (await second.post(API + "/import", json=body)).status_code == 409
        assert (await second.post(API + "/preview", json={"manifest": SOURCE})).status_code == 200
        assert (await second.post(API + "/import", json=confirmation())).status_code == 200
        assert len(store.rows) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["cookie", "unset", "external", "remote", "origin", "site", "host"])
async def test_owner_required_for_all_three_operations(reason):
    cfg = {"unset": {"owner": ""}, "external": {"public_origin": "https://example.invalid"},
           "remote": {"host": "0.0.0.0"}}.get(reason, {})
    store = Store()
    async with client(store, **cfg) as api:
        if reason == "cookie":
            api.cookies.clear()
        if reason in ("origin", "site", "host"):
            api.headers.update({"origin": {"origin": "http://127.0.0.1:19762"},
                                "site": {"sec-fetch-site": "cross-site"}, "host": {"host": "example.invalid"}}[reason])
        for path in ("imports", "preview", "import"):
            route = API + "/" + path
            response = await api.get(route) if path == "imports" else await api.post(route, json={})
            assert response.status_code in (403, 404)
        assert not store.rows


@pytest.mark.asyncio
async def test_confirm_needs_prior_preview_exact_digest_and_explicit_boolean(monkeypatch):
    store = Store()
    clock = SimpleNamespace(monotonic=lambda: 100)
    monkeypatch.setattr("pivot_app.api.workflow_imports.time", clock)
    async with client(store) as api:
        body = confirmation()
        assert (await api.post(API + "/import", json=body)).status_code == 409
        assert (await api.post(API + "/preview", json={"manifest": SOURCE})).status_code == 200
        for wrong in (False, 1, "true", None):
            result = await api.post(API + "/import", json={**body, "confirm": wrong})
            assert result.status_code == 422
        for stale in ({**body, "manifest": SOURCE + "\n"}, confirmation(SOURCE + "\n")):
            assert (await api.post(API + "/import", json=stale)).status_code == 409
        clock.monotonic = lambda: 700
        assert (await api.post(API + "/import", json=body)).status_code == 409
        assert not store.rows


@pytest.mark.asyncio
async def test_conflicting_names_create_only_no_overwrite_or_builtin_replacement():
    store = Store()
    async with client(store, registry=PluginRegistry([ROOT / "plugins"])) as api:
        builtin = SOURCE.replace("brief-review", "research")
        assert (await api.post(API + "/preview", json={"manifest": builtin})).status_code == 409
        assert (await api.post(API + "/import", json=confirmation(builtin))).status_code == 409
        variants = [SOURCE, SOURCE.replace("1.0.0", "1.2.0")]
        for source in variants:
            assert (await api.post(API + "/preview", json={"manifest": source})).status_code == 200
        responses = await asyncio.gather(*(api.post(API + "/import", json=confirmation(s)) for s in variants))
        assert sorted(r.status_code for r in responses) == [200, 409]
        winner, = [r.json() for r in responses if r.status_code == 200]
        assert (await api.get(API + "/imports")).json() == [winner]
        assert store.writes == 1


@pytest.mark.asyncio
async def test_invalid_payloads_are_bounded_and_never_echo_user_data():
    store = Store()
    async with client(store) as api:
        url = API + "/preview"
        for body, expected in (({"manifest": "长" * 5500}, 413), ({"manifest": "x" * 99000}, 413),
                               ({"manifest": SOURCE, "install": True}, 422), ({"manifest": 1}, 422),
                               ({"manifest": SOURCE + "# password: do-not-print"}, 422)):
            response = await api.post(url, json=body)
            assert response.status_code == expected and "do-not-print" not in response.text
        assert (await api.post(url, content="not json")).status_code == 415
        for raw in (b'{"manifest":1,"manifest":2}', b"not-json", b'{"manifest":"\\ud800"}'):
            response = await api.post(url, content=raw, headers={"content-type": "application/json"})
            assert response.status_code == 422
        del api.headers["origin"]
        assert (await api.post(url, json={"manifest": SOURCE})).status_code == 403
        assert not store.rows


@pytest.mark.asyncio
async def test_storage_failure_does_not_report_success_or_expose_parameters(monkeypatch):
    store = Store()
    def unavailable(*args):
        raise SQLAlchemyError("do-not-print")
    monkeypatch.setattr(store, "add", unavailable)
    monkeypatch.setattr(store, "scalars", unavailable)
    async with client(store) as api:
        assert (await api.post(API + "/preview", json={"manifest": SOURCE})).status_code == 200
        for resp in (await api.get(API + "/imports"), await api.post(API + "/import", json=confirmation())):
            assert resp.status_code == 503 and "do-not-print" not in resp.text
        assert not store.rows


@pytest.mark.parametrize("source", [
    SOURCE + "name: duplicate", SOURCE + "---\n{}", SOURCE + "command: any",
    SOURCE + "skills: [relative]", SOURCE + "requires: [custom]",
    SOURCE + "inputs: {goal: {type: string, required: 1}}",
    SOURCE + "followups: [{plugin: brief-review, label: 任意}]",
    SOURCE + "unknown: [[[[[[[nested]]]]]]]", SOURCE + "unknown: [" + "x," * 105 + "]",
    SOURCE.replace("apiVersion", "unknown"), SOURCE.replace("1.0.0", "alpha"),
    SOURCE.replace("readonly", "external"), SOURCE.replace("readonly", "worktree"),
    SOURCE.replace("brief-review", "../item"), SOURCE.replace("brief-review", "&named item"),
    SOURCE.replace("brief-review", "!custom item"), SOURCE.replace("brief-review", "*named"),
    SOURCE.replace("claude-code", "other"), SOURCE.replace("workbuddy/hy4std", "other"),
    SOURCE.replace("300", "0"), SOURCE.replace("300", '"300"'),
    SOURCE.replace("renderer: report", "renderer: custom"), SOURCE.replace("outputs: [report]", "outputs: []"),
    SOURCE.replace("  prompt:", "  recommend: [tool:other]\n  prompt:"),
    SOURCE.replace("摘要", "https://example.invalid"), SOURCE.replace("摘要", "目录/文件"),
])
def test_reject_unsupported_declarations(source):
    with pytest.raises(ValueError):
        preview_manifest(source)


def test_supported_alternate_model_and_goal():
    source = SOURCE.replace("hy4std", "hy4flash")
    source += "inputs: {goal: {type: string, required: true}}\nrequires: [os=linux]\n"
    view = preview_manifest(source)
    assert view["runner"]["model"] == "workbuddy/hy4flash" and view["requires"] == ["os=linux"]

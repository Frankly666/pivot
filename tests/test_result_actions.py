"""Owner result actions through the real ASGI route, ledger and dispatch compiler; no external I/O."""
from contextlib import contextmanager
from dataclasses import asdict, replace
from threading import Lock

import httpx
import pytest
from fastapi import APIRouter, FastAPI

from pivot_app.actions import bind
from pivot_app.api.user import _register_task_routes
from pivot_app.decision import Dispatch
from pivot_app.plugin import PluginRegistry
from pivot_app.settings import AppSettings
from pivot_app.sse import EventBus
from pivot_app.turns import make_plan
from pivot_ledger import schema as S
from pivot_ledger.jobs import spawn
from pivot_ledger.types import utcnow
from tests.test_turn_priority import API, MODEL, ROOT, Rows, Store, task

URL = API + "/tasks/source"
ORIGIN = "http://127.0.0.1:19761"
DIGEST = "a" * 64
FLASH = "workbuddy/hy4flash"


class ResultStore(Store):
    """The in-memory rows only replace SQL and the synthetic report blob."""
    def __init__(self):
        super().__init__()
        self.lock = Lock()
        self.info = {"verify_blob": lambda digest: digest == DIGEST}
        self.registered = True
        self.source = task("source", state="done")
        self.source.latest_result = "共找到 8 件。"
        self.plugins = PluginRegistry([ROOT / "plugins"])
        dispatch = Dispatch(plugin="research", title="清点", goal="核对合成清单")
        spec = make_plan("turn", "test", 1, dispatch, self.plugins).effects[0].task
        self.source.dispatch_spec = asdict(spec)
        self.job = S.Job(id="report", task_id="source", state="done", step_id="data", iteration=1,
                         envelope={"plugin": {"name": "research", "sha256": spec.plugin_sha256}},
                         brief_result="已核对 8 件", artifact_refs=[{"kind": "report", "sha256": DIGEST}])
        self.add(self.source)
        self.add(self.job)
        self.bus = EventBus()
        self.cfg = AppSettings(ROOT, "", "", "", "", MODEL, False, terminal_cookie="demo")

    @contextmanager
    def _tx(self):
        with self.lock:
            yield self

    def execute(self, stmt, params=None):
        if "artifact_registered" in str(stmt):
            return Rows([1]) if self.registered and params == {"j": "report", "s": DIGEST, "k": "report"} else Rows()
        if str(stmt).startswith("INSERT INTO events") and "'task_created'" in str(stmt):
            assert self.get(S.Job, params["jid"]).task_id == params["tid"]
            return Rows()
        return super().execute(stmt, params)

    def scalars(self, stmt):
        entity = stmt.column_descriptions[0]["entity"]
        if entity in (S.Job, S.Event, S.Gate):
            params = stmt.compile().params
            return Rows(r for r in self.of(entity) if r.task_id in params.values()
                        and ("iteration_1" not in params or r.iteration == params["iteration_1"]))
        return super().scalars(stmt)

    def client(self, *, owner=True, origin=ORIGIN):
        app, router = FastAPI(), APIRouter(prefix=API)
        projector = bind(self.bus, self, self.plugins)
        _register_task_routes(router, self, self.plugins, self.bus, self.cfg, projector)
        app.include_router(router)
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN,
                                 headers={"origin": origin} if origin else {},
                                 cookies={"pivot_owner": "demo"} if owner else {})


async def action_url(web):
    detail = (await web.get(URL)).json()
    assert [a["id"] for a in detail["task"]["actions"]] == ["followup:0"]
    action, = detail["result_actions"]
    assert action["id"].startswith("followup:dig-deeper:") and len(action["id"].split(":")[2]) == 64
    assert action["label"] == "据此再深挖" and "只读" in action["confirm"]
    return URL + "/actions/" + action["id"]


@pytest.mark.parametrize("model", [MODEL, FLASH])
async def test_verified_result_opens_a_single_managed_child_with_the_normal_dispatch_settings(model):
    import asyncio
    store = ResultStore()
    if model == FLASH:
        store.add(S.Setting(namespace="preference", key="model.worker", value={"value": FLASH}, updated_at=utcnow()))
    async with store.client() as web:
        path = await action_url(web)
        a, b = await asyncio.gather(*(web.post(path, json={"command_id": "once"}) for _ in range(2)))
        assert a.status_code == b.status_code == 200
        child = a.json()["created_task"]
        assert b.json()["created_task"]["id"] == child["id"] and child["after_task_id"] == "source"
        assert child["state"] == "queued" and child["access"] == "readonly"
        assert len(store.of(S.Task)) == 2 and len(store.bus.after(0)) == 1
        assert len(store.of(S.Job)) == 1 and not store.of(S.Gate)
        row = store.get(S.Task, child["id"])
        spec = row.dispatch_spec
        assert spec["coordinated"] and "8 件" in spec["goal"] and spec["plugin"] == "research"
        assert spec["plugin_sha256"] == store.plugins.get("research").sha256
        assert spec["references"][0]["sha256"] == DIGEST
        job = spawn(store, row, {"step_id": "next", "role_label": "校验", "goal": "深挖"}, "t2", 1)
        assert job.envelope["timeout_s"] == 900 and job.envelope["executor"] == "claude-code"
        assert job.envelope["model"] == model and "os=linux|darwin" in job.requires
        assert job.envelope["references"][0]["sha256"] == DIGEST


@pytest.mark.parametrize("change", [
    lambda s: setattr(s.source, "state", "working"),
    lambda s: setattr(s.source, "latest_result", ""),
    lambda s: setattr(s.source, "access", "worktree"),
    lambda s: setattr(s.source, "plugin", "private-draft"),
    lambda s: setattr(s.source, "iteration", 2),
    lambda s: setattr(s.source, "dispatch_spec", {}),
    lambda s: s.source.dispatch_spec.update(plugin_sha256="0" * 64),
    lambda s: s.job.envelope["plugin"].update(sha256="0" * 64),
    lambda s: s.job.envelope["plugin"].update(name="not-research"),
    lambda s: setattr(s.job, "state", "dead"),
    lambda s: setattr(s, "registered", False),
    lambda s: s.info.update(verify_blob=lambda _: False),
    lambda s: s.add(S.Setting(namespace="runtime", key="policy", value={"allowed_access": []})),
    lambda s: s.add(S.Setting(namespace="runtime", key="paused", value={"paused": True})),
])
async def test_no_offer_or_stale_dispatch_when_the_proof_or_scope_changes(change):
    store = ResultStore()
    async with store.client() as web:
        path = await action_url(web)
        change(store)
        assert not (await web.get(URL)).json().get("result_actions")
        assert (await web.post(path, json={"command_id": "bad"})).status_code in (403, 409)
    assert len(store.of(S.Task)) == 1 and not store.bus.cursor


@pytest.mark.parametrize("options", [{"owner": False}, {"origin": "https://other.invalid"}])
async def test_only_owner_same_origin_can_see_or_fire_the_result_action(options):
    store = ResultStore()
    async with store.client() as web:
        path = await action_url(web)
    async with store.client(**options) as other:
        assert not (await other.get(URL)).json().get("result_actions")
        assert (await other.post(path, json={"command_id": "bad"})).status_code == 403
    assert len(store.of(S.Task)) == 1 and not store.bus.cursor


async def test_no_foreign_session_body_substitution_or_stale_replay():
    store = ResultStore()
    command = {"command_id": "command"}
    async with store.client() as web:
        path = await action_url(web)
        assert (await web.post(path + "?channel=im&peer_id=other", json=command)).status_code in (403, 404)
        for extra in [{"text": "换目标"}, {"plugin": "another"}, {"model": FLASH}]:
            assert (await web.post(path, json={**command, **extra})).status_code == 422
        assert (await web.post(path.replace("dig-deeper", "unknown"), json=command)).status_code == 409
        store.source.latest_result = "已更正为 9 件"
        updated = await action_url(web)
        assert updated != path and (await web.post(path, json=command)).status_code == 409
        assert (await web.post(updated, json=command)).status_code == 200
        assert (await web.post(path, json=command)).status_code == 409
        assert (await web.post(URL + "/actions/followup:0", json=command)).status_code == 409
    assert len(store.of(S.Task)) == 2 and store.bus.cursor == 1


async def test_read_without_origin_but_no_click_without_origin_or_for_a_transferred_card():
    store = ResultStore()
    async with store.client(origin=None) as web:
        path = await action_url(web)
        assert (await web.post(path, json={"command_id": "no-origin"})).status_code == 403
    store.source.session_id = "another"
    async with store.client() as web:
        assert (await web.get(URL)).status_code == 404
        assert (await web.post(path, json={"command_id": "transferred"})).status_code == 404
    assert len(store.of(S.Task)) == 1 and not store.bus.cursor


async def test_shadow_plugin_with_the_same_name_and_bytes_cannot_offer_a_trusted_action():
    store = ResultStore()
    async with store.client() as web:
        path = await action_url(web)
        original = store.plugins.get("research")
        store.plugins._by_name["research"] = replace(original, root_dir=ROOT / "private" / "research")
        assert not (await web.get(URL)).json()["result_actions"]
        assert (await web.post(path, json={"command_id": "shadow"})).status_code == 409
    assert len(store.of(S.Task)) == 1 and not store.bus.cursor


async def test_legacy_followup_keeps_the_old_dispatch_and_cannot_replay_a_managed_action():
    store = ResultStore()
    store._plugin_exists = store.plugins.exists
    async with store.client() as owner:
        path = await action_url(owner)
    command = {"command_id": "legacy"}
    async with store.client(owner=False) as web:
        detail = (await web.get(URL)).json()
        assert not detail["result_actions"]
        assert [a["id"] for a in detail["task"]["actions"]] == ["followup:0"]
        legacy = (await web.post(URL + "/actions/followup:0", json=command)).json()["created_task"]
        assert legacy["after_task_id"] == "source" and not store.get(S.Task, legacy["id"]).dispatch_spec
        assert "references" not in store.of(S.Job)[-1].envelope
    async with store.client() as owner:
        assert (await owner.post(path, json=command)).status_code == 409
    assert len(store.of(S.Task)) == 2

"""ADR-0007 Phase 1 settings, equipment, availability and user API."""
from __future__ import annotations

import hashlib
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from time import monotonic

import pytest
from fastapi.testclient import TestClient

from pivot_app import AppSettings, create_app
from pivot_app.worker_templates import (
    evaluate_readiness, upsert_worker_template, upsert_worker_template_in_tx,
)
from pivot_cloud.auth import Device, grant
from pivot_ledger import Ledger, LedgerError, schema as S
from pivot_ledger.equipment import CAPABILITY_NS, EQUIPMENT_NS, resolve_task_equipment
from pivot_ledger.types import utcnow
from pivot_ledger.worker_templates import (
    WORKER_TEMPLATE_NS, builtin_worker_template, get_worker_template, list_worker_templates,
)

ROOT = Path(__file__).resolve().parents[1]
URL = "/api/v1/user/worker-templates"
HEADERS = {"X-Command-Id": "cmd-templates"}
BODY = {"name": "核查", "instructions": "核对需求和结果，列出问题。"}
CODING = "skill:code-change--code-change"
WRITES = [
    ("PUT", "/coder", BODY), ("PATCH", "/coder", {"enabled": False}),
    ("POST", "/coder/reset", None), ("DELETE", "/coder", None),
]


@pytest.fixture
def ledger(database):
    store = Ledger(database)
    try:
        yield store
    finally:
        store.dispose()


@pytest.fixture
def settings(database, tmp_path):
    return replace(
        AppSettings.from_env(root_dir=ROOT, database_url=database), use_fake_router=True,
        artifacts_dir=tmp_path / "artifacts", attachments_dir=tmp_path / "attachments",
    )


@pytest.fixture
def cli(settings):
    with TestClient(create_app(settings)) as client:
        yield client


def test_defaults_are_ordered_and_independent(cli):
    coder, reviewer = cli.get(URL).json()
    assert (coder["slug"], coder["name"], coder["access_tier"]) == ("coder", "写代码", "worktree")
    assert (reviewer["slug"], reviewer["name"], reviewer["access_tier"]) == ("mr-reviewer", "检查 MR", "readonly")
    assert coder["equipment"] == [CODING] and reviewer["equipment"] == []
    assert coder["handoff"] == {"review_template": "mr-reviewer", "auto_rework_on_findings": True, "max_review_rounds": 2}
    assert reviewer["handoff"] is None
    for section in ("阻塞问题", "潜在风险", "优化建议", "结论：通过", "结论：需要返工"):
        assert section in reviewer["instructions"]
    for tpl in (coder, reviewer):
        assert tpl["builtin"] and not tpl["customized"] and tpl["updated_at"] is None
        assert tpl["enabled"] and not tpl["inherit_global_auto_attach"]
        assert all(tpl[k] is None for k in ("executor", "model", "effort", "timeout_s"))
        assert tpl["instructions_sha256"] == hashlib.sha256(tpl["instructions"].encode()).hexdigest()
        assert not tpl["readiness"]["ready"] and any("在线执行机" in i for i in tpl["readiness"]["issues"])
    assert coder["readiness"]["missing_capabilities"] == [CODING]
    assert cli.app.state.ledger.list_settings(WORKER_TEMPLATE_NS) == {}
    copy = builtin_worker_template("coder")
    copy["equipment"].clear()
    copy["handoff"]["max_review_rounds"] = 3
    assert builtin_worker_template("coder")["equipment"] == [CODING]
    assert builtin_worker_template("coder")["handoff"] == coder["handoff"]
    assert builtin_worker_template("absent") is None


def test_partial_overrides_and_transaction_rollback(ledger):
    ledger.upsert_setting(WORKER_TEMPLATE_NS, "coder", {"slug": "other", "builtin": False, "enabled": False})
    with ledger.readonly() as db:
        tpl = get_worker_template(db, "coder")
        assert tpl["slug"] == "coder" and tpl["builtin"] and tpl["customized"]
        assert tpl["equipment"] == [CODING] and datetime.fromisoformat(tpl["updated_at"])
        assert [t["slug"] for t in list_worker_templates(db, enabled_only=True)] == ["mr-reviewer"]
        assert list_worker_templates(db)[0] == tpl
    with pytest.raises(RuntimeError, match="rollback"):
        with ledger._tx() as db:
            result = upsert_worker_template_in_tx(db, "audit", BODY)
            assert get_worker_template(db, "audit")["updated_at"] == result["updated_at"]
            raise RuntimeError("rollback")
    with ledger.readonly() as db:
        assert get_worker_template(db, "audit") is None


def test_builtin_edit_patch_and_reset(cli):
    original = cli.get(URL).json()
    url = f"{URL}/coder"
    edited = cli.put(url, json={**BODY, "slug": "coder"}, headers=HEADERS).json()
    assert edited["builtin"] and edited["customized"] and edited["name"] == BODY["name"]
    assert datetime.fromisoformat(edited["updated_at"])
    assert cli.get(URL).json() == [edited, original[1]]
    assert cli.delete(url, headers=HEADERS).status_code == 409
    disabled = cli.patch(url, json={"enabled": False}, headers=HEADERS).json()
    assert not disabled["enabled"] and disabled["instructions"] == BODY["instructions"]
    assert cli.get(URL, params={"enabled_only": True}).json() == original[1:]
    assert cli.post(f"{url}/reset", headers=HEADERS).json() == original[0]
    assert cli.get(URL).json() == original and cli.app.state.ledger.list_settings(WORKER_TEMPLATE_NS) == {}
    assert cli.post(f"{url}/reset", headers=HEADERS).json() == original[0]


def test_custom_lifecycle(cli):
    url = f"{URL}/audit"
    assert cli.put(f"{URL}/zoom", json=BODY, headers=HEADERS).status_code == 200
    body = {**BODY, "executor": "codex", "model": "example/one", "effort": "high", "timeout_s": 30,
            "equipment": ["tool:jq", "skill:ab", "tool:jq"], "handoff": {"review_template": "mr-reviewer"}}
    first = cli.put(url, json=body, headers=HEADERS).json()
    assert first["slug"] == "audit" and not first["builtin"] and not first["customized"]
    assert first["equipment"] == ["tool:jq", "skill:ab"]
    assert first["handoff"]["max_review_rounds"] == 2 and first["handoff"]["auto_rework_on_findings"]
    assert [t["slug"] for t in cli.get(URL).json()] == ["coder", "mr-reviewer", "audit", "zoom"]
    updated = cli.put(url, json={**body, "name": "新名称"}, headers=HEADERS).json()
    assert updated["name"] == "新名称"
    changes = {"enabled": False, "inherit_global_auto_attach": True}
    patched = cli.patch(url, json=changes, headers=HEADERS).json()
    assert patched == {**updated, **changes, "updated_at": patched["updated_at"]}
    assert cli.get(URL).json()[2] == patched
    assert [t["slug"] for t in cli.get(URL + "?enabled_only=true").json()] == ["coder", "mr-reviewer", "zoom"]
    saved = cli.app.state.ledger.get_setting(WORKER_TEMPLATE_NS, "audit")
    assert saved["name"] == "新名称" and saved["inherit_global_auto_attach"] and not saved["enabled"]
    assert {"builtin", "customized", "readiness", "instructions_sha256"}.isdisjoint(saved)
    assert cli.post(url + "/reset", headers=HEADERS).status_code == 409
    assert cli.delete(url, headers=HEADERS).json() == {"slug": "audit", "deleted": True}
    assert cli.delete(url, headers=HEADERS).status_code == 404
    assert cli.post(url + "/reset", headers=HEADERS).status_code == 404
    assert cli.patch(url, json=changes, headers=HEADERS).status_code == 404


def test_command_header_and_local_access(cli):
    for method, suffix, body in WRITES:
        for headers in ({}, {"X-Command-Id": "  "}):
            assert cli.request(method, URL + suffix, json=body, headers=headers).status_code == 422
        foreign = {**HEADERS, "origin": "https://other.example"}
        assert cli.request(method, URL + suffix, json=body, headers=foreign).status_code == 403
    assert cli.app.state.ledger.list_settings(WORKER_TEMPLATE_NS) == {}


def test_cloud_can_list_but_cannot_mutate(settings):
    cloud = replace(settings, cloud_origin="https://public.pivot.test", terminal_cookie="x" * 40,
                    coding_projects={}, terminal_enabled=False, model_console_mode="", model_console_url="")
    app = create_app(cloud)
    device = Device("test", "test", monotonic() + 300)

    async def owner(scope, receive, send):
        await app(grant(scope, device), receive, send)

    with TestClient(owner, base_url=cloud.cloud_origin, headers={"Origin": cloud.cloud_origin}) as client:
        assert client.get(URL).status_code == 200
        for method, suffix, body in WRITES:
            denied = client.request(method, URL + suffix, json=body, headers=HEADERS)
            assert denied.status_code == 403 and "受限云端" in denied.text
        assert app.state.ledger.list_settings(WORKER_TEMPLATE_NS) == {}


def test_owner_workbench_routes_and_origin_guard(settings):
    from pivot_cloud.routes import browser_route, workbench_route

    cases = [
        ("GET", URL),
        ("PUT", f"{URL}/coder"),
        ("PATCH", f"{URL}/coder"),
        ("POST", f"{URL}/coder/reset"),
        ("DELETE", f"{URL}/audit"),
    ]
    for method, path in cases:
        assert workbench_route(method, path) is True
        assert browser_route(method, path) is False

    owner_cfg = replace(
        settings,
        cloud_origin="https://owner.pivot.test",
        owner_workbench=True,
        terminal_cookie="x" * 40,
        coding_projects={},
        terminal_enabled=False,
        model_console_mode="",
        model_console_url="",
    )
    app = create_app(owner_cfg)
    device = Device("owner", "owner", monotonic() + 300)

    async def owner(scope, receive, send):
        await app(grant(scope, device), receive, send)

    with TestClient(owner, base_url=owner_cfg.cloud_origin, headers={"Origin": owner_cfg.cloud_origin}) as client:
        assert client.get(URL).status_code == 200
        assert client.put(f"{URL}/audit", json=BODY, headers=HEADERS).status_code == 200
        assert client.patch(f"{URL}/audit", json={"enabled": False}, headers=HEADERS).status_code == 200
        assert client.put(f"{URL}/coder", json=BODY, headers=HEADERS).status_code == 200
        assert client.post(f"{URL}/coder/reset", headers=HEADERS).status_code == 200
        assert client.delete(f"{URL}/audit", headers=HEADERS).status_code == 200
        foreign = {**HEADERS, "Origin": "https://other.example"}
        assert client.put(f"{URL}/audit", json=BODY, headers=foreign).status_code == 403


def test_reject_invalid_fields(cli):
    url = URL + "/audit"
    for slug in ("a", "Upper", "-slug", "two_words", "a" * 41):
        assert cli.put(f"{URL}/{slug}", json=BODY, headers=HEADERS).status_code == 422
    for invalid in (
        {"slug": "other"}, {"slug": "A"}, {"name": ""}, {"name": "字" * 41}, {"summary": "x" * 201},
        {"instructions": ""}, {"instructions": "x" * 12001}, {"when_to_use": "x" * 301}, {"builtin": True},
        {"handoff": {"review_template": "audit"}}, {"handoff": {"review_template": "bad_slug"}},
        {"handoff": {"review_template": "coder", "max_review_rounds": 4}},
        {"handoff": {"review_template": "coder", "max_review_rounds": 0}},
        {"equipment": ["skill:bad_name"]}, {"equipment": ["other:foo"]}, {"equipment": ["tool:x"]},
        {"equipment": [f"tool:no{i}" for i in range(25)]}, {"executor": "unknown"}, {"effort": "max"},
        {"access_tier": "root"}, {"timeout_s": 29}, {"timeout_s": 7201}, {"model": ""}, {"model": "-flag"},
        {"model": "two words"}, {"model": "tab\tvalue"}, {"model": "x" * 129},
    ):
        assert cli.put(url, json={**BODY, **invalid}, headers=HEADERS).status_code == 422, invalid.keys()
    assert cli.patch(URL + "/coder", json={"name": "other"}, headers=HEADERS).status_code == 422
    assert cli.app.state.ledger.list_settings(WORKER_TEMPLATE_NS) == {}


def test_text_validation_and_full_length_roundtrip(cli):
    url = URL + "/audit"
    for field in ("name", "summary", "when_to_use", "instructions"):
        for secret in ("Bearer abcdefghijklmnop", "MY_TOKEN=abcdefghijklmnop"):
            body = {**BODY, field: secret}
            response = cli.put(url, json=body, headers=HEADERS)
            assert response.status_code == 422 and secret not in response.text
            with pytest.raises(LedgerError) as caught:
                upsert_worker_template(cli.app.state.ledger, "audit", body)
            assert caught.value.code == "template_secret_like" and caught.value.status == 422
    assert cli.app.state.ledger.list_settings(WORKER_TEMPLATE_NS) == {}
    instructions = "# 示例\n    print('ok')\n".ljust(12000, "文")
    result = cli.put(url, json={**BODY, "instructions": instructions}, headers=HEADERS).json()
    assert result["instructions"] == instructions == cli.get(URL).json()[-1]["instructions"]
    assert result["instructions_sha256"] == hashlib.sha256(instructions.encode()).hexdigest()


def test_runtime_refresh_only_after_success(cli):
    bus = cli.app.state.bus
    for method, suffix, body in [*WRITES[:3], ("PUT", "/audit", BODY), ("DELETE", "/audit", None)]:
        start = bus.cursor
        response = cli.request(method, URL + suffix, json=body, headers=HEADERS)
        assert response.status_code == 200, response.text
        event, = [e for e in bus.after(start) if e.data.get("worker_templates_refresh") is True]
        assert (event.event, event.session_id, event.channel) == ("runtime", "user:primary", "web")
    start = bus.cursor
    assert cli.delete(URL + "/coder", headers=HEADERS).status_code == 409
    assert cli.get(URL).status_code == 200
    assert not any(e.data.get("worker_templates_refresh") for e in bus.after(start))


def _capability(ledger, key, **options):
    kind, slug = key.split(":")
    ledger.upsert_setting(CAPABILITY_NS, key, {
        "kind": kind, "slug": slug, "access_tier": "readonly", "sha256": "a" * 64, **options,
    })


@pytest.fixture
def library(ledger):
    _capability(ledger, "skill:global", auto_attach=True)
    _capability(ledger, "skill:shared")
    _capability(ledger, "skill:manual", auto_attach=False)
    _capability(ledger, "skill:extra", auto_attach=False)
    _capability(ledger, "skill:off", enabled=False)
    _capability(ledger, "skill:write", access_tier="worktree")
    _capability(ledger, "skill:limited", executors=["claude-code"])
    return ledger


def _resolve(ledger, **options):
    with ledger.readonly() as db:
        return resolve_task_equipment(db, access="readonly", executor="codex", **options)


def _sources(refs):
    return [(r["slug"], r["source"]) for r in refs]


def test_strict_and_inherited_equipment(library):
    keys = ["skill:manual", "skill:shared", "skill:write", "skill:limited", "skill:off", "skill:absent"]
    template = {"equipment": keys, "inherit_global_auto_attach": False}
    assert _resolve(library, template={}) == []
    assert _sources(_resolve(library, template=template)) == [("manual", "template"), ("shared", "template")]
    selected = ["skill:extra", "skill:manual", "skill:extra", "skill:off", "skill:limited", "skill:write"]
    strict = _resolve(library, template=template, selected=selected)
    assert _sources(strict) == [("extra", "selected"), ("manual", "selected"), ("shared", "template")]
    template["inherit_global_auto_attach"] = True
    merged = _resolve(library, template=template, selected=selected)
    assert _sources(merged) == [
        ("extra", "selected"), ("global", "auto"), ("manual", "selected"), ("shared", "template"),
    ]


def test_ordinary_jobs_and_previous_round_overrides(library):
    selected = ("skill:manual", "skill:shared")
    ordinary = _resolve(library, selected=selected)
    assert ordinary == _resolve(library, selected=selected, template=None) == [
        {"kind": "skill", "slug": slug, "access_tier": "readonly", "sha256": "a" * 64, "source": source}
        for slug, source in [("global", "auto"), ("manual", "selected"), ("shared", "selected")]
    ]
    library.upsert_setting(EQUIPMENT_NS, "task", {"items": [
        {"op": "remove", "kind": "skill", "slug": "shared"},
        {"op": "add", "kind": "skill", "slug": "extra"},
        {"op": "add", "kind": "skill", "slug": "write"},
    ]})
    template = {"equipment": ["skill:manual", "skill:shared"]}
    assert _sources(_resolve(library, template=template, task_id="task")) == [
        ("manual", "template"), ("extra", "override"),
    ]
    frozen = {**ordinary[0], "sha256": "f" * 64}
    previous = [frozen, ordinary[-1], {**ordinary[1], "slug": "off"}, {**ordinary[1], "access_tier": "worktree"}]
    kept = _resolve(library, previous=previous, template=template, task_id="task")
    assert kept == _resolve(library, previous=previous, task_id="task")
    assert kept[0] == frozen and _sources(kept) == [("global", "auto"), ("extra", "override")]
    assert _resolve(library, previous=[], template=template) == []


def _worker(ledger, name, *, executor="codex", version="1", age=0, paused=False, revoked=False, **labels):
    with ledger._tx() as db:
        db.add(S.Worker(
            id=name, name=name, labels={f"executor:{executor}": version, **labels}, capacity=1,
            secret_hash="s", created_at=utcnow(), last_seen_at=utcnow() - timedelta(seconds=age),
            paused=paused, revoked=revoked,
        ))


def _readiness(ledger, **template):
    with ledger.readonly() as db:
        result = evaluate_readiness(db, template)
    assert result["ready"] == (not result["issues"])
    return result


def test_coder_tracks_live_catalog_and_workers_without_a_template_write(cli):
    ledger = cli.app.state.ledger
    url = "/api/v1/user/capabilities"
    catalog = cli.get(url, params={"catalog_only": True}).json()
    entry = next(item for item in catalog if f"skill:{item['slug']}" == CODING)
    skill = {k: entry[k] for k in ("name", "summary", "access_tier", "content")}
    installed = cli.put(f"{url}/skill/{entry['slug']}", json=skill, headers=HEADERS)
    assert installed.status_code == 200, installed.text
    waiting = cli.get(URL).json()[0]["readiness"]
    assert not waiting["ready"] and waiting["missing_capabilities"] == []
    _worker(ledger, "writer", executor="claude-code")
    assert cli.get(URL).json()[0]["readiness"]["ready"]
    assert ledger.list_settings(WORKER_TEMPLATE_NS) == {}


def test_missing_disabled_and_unsupported_equipment(library):
    _worker(library, "online")
    keys = ["skill:unknown", "skill:off", "skill:write", "skill:limited", "tool:unknown"]
    result = _readiness(library, access_tier="readonly", executor="codex", equipment=keys)
    assert result["missing_capabilities"] == ["skill:unknown", "tool:unknown"]
    assert all(any(key in issue for issue in result["issues"]) for key in keys)
    assert _readiness(library, equipment=["skill:manual"])["ready"]
    assert not _readiness(library, equipment=["skill:limited"])["ready"]
    _worker(library, "second", executor="claude-code")
    assert _readiness(library, equipment=["skill:limited"])["ready"]
    _capability(library, "skill:other", executors=["codex"])
    assert not _readiness(library, equipment=["skill:limited", "skill:other"])["ready"]


def test_live_workers_tiers_and_executor_profiles(ledger):
    template = {"access_tier": "worktree", "executor": "codex"}
    _worker(ledger, "paused", paused=True)
    _worker(ledger, "old", age=120)
    _worker(ledger, "revoked", revoked=True)
    offline = _readiness(ledger, **template)
    assert not offline["ready"] and any("暂无在线执行机" in issue for issue in offline["issues"])
    _worker(ledger, "reader", readonly_only=True)
    _worker(ledger, "no-cli", version="unavailable")
    _worker(ledger, "other", executor="claude-code")
    assert not _readiness(ledger, **template)["ready"]
    assert _readiness(ledger, executor="codex", access_tier="readonly")["ready"]
    _worker(ledger, "writer")
    assert _readiness(ledger, **template)["ready"]
    ledger.upsert_setting("executor", "codex", {"enabled": False, "allowed_access": ["worktree"]})
    assert any("停用" in issue for issue in _readiness(ledger, **template)["issues"])
    ledger.upsert_setting("executor", "codex", {"enabled": True, "allowed_access": ["readonly"]})
    assert any("未开启" in issue for issue in _readiness(ledger, **template)["issues"])
    ledger.upsert_setting("executor", "codex", {"enabled": True, "allowed_access": ["worktree"]})
    assert _readiness(ledger, **template)["ready"]
    assert not _readiness(ledger, executor="codex", access_tier="external")["ready"]


def test_mcp_requires_all_env_names_on_one_eligible_worker(ledger):
    env = {"STORE_USER": "", "STORE_URL": ""}
    full = dict.fromkeys(env, True)
    _capability(ledger, "mcp:store", mcp={"store": {"command": "store", "env": env}})
    template = {"equipment": ["mcp:store"], "executor": "codex", "access_tier": "worktree"}
    _worker(ledger, "old", age=120, capability_env=full)
    _worker(ledger, "reader", readonly_only=True, capability_env=full)
    _worker(ledger, "other", executor="claude-code", capability_env=full)
    _worker(ledger, "none", capability_env={"STORE_USER": "yes"})
    assert _readiness(ledger, **template)["missing_env_keys"] == sorted(env)
    _worker(ledger, "first", capability_env={"STORE_USER": True, "STORE_URL": False})
    partial = _readiness(ledger, **template)
    assert partial["missing_env_keys"] == ["STORE_URL"] and any("STORE_URL" in i for i in partial["issues"])
    _worker(ledger, "second", capability_env={"STORE_URL": True})
    assert not _readiness(ledger, **template)["ready"]
    _worker(ledger, "complete", capability_env=full)
    assert _readiness(ledger, **template) == {
        "ready": True, "issues": [], "missing_capabilities": [], "missing_env_keys": [],
    }
    assert not _readiness(ledger, equipment=["mcp:store"], access_tier="readonly")["ready"]

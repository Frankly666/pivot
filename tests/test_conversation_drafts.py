"""Real FastAPI and isolated PostgreSQL; authenticated local owner and private drafts."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from time import monotonic
from types import SimpleNamespace
from uuid import uuid4
import json
import os
import secrets

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import event, select

from pivot_app import AppSettings, create_app
from pivot_app.api import conversation_drafts as conversation_drafts_api
from pivot_app.api.capability_drafts import CAPABILITY_VERSION_NS, _publish, _save
from pivot_app.api.draft_input import DraftRequest, PublishSkill, parse_draft
from pivot_app.cloud_business import register_cloud_business
from pivot_app.prompt import build_router_prompt
from pivot_cloud.auth import Device, grant
from pivot_cloud.peer import _MARK
from pivot_ledger import schema as S
from pivot_ledger.equipment import CAPABILITY_NS, capability_key
from pivot_ledger.types import Projection, utcnow
from tests.cloud_auth.conftest import pg_server  # noqa: F401  isolated TCP/SCRAM, same as intranet coverage

BASE = "/api/v1/user/capability-drafts/"
SKILL = {"kind": "skill", "name": "weekly-note", "spec": {"content": "按日期整理已提供的事实。"}}
MCP = {"kind": "mcp", "name": "docs", "spec": {"url": "https://docs.example.org/mcp"}}
TOOL = {"kind": "tool", "name": "digest", "spec": {"summary": "只读摘要"}}
ORIGIN = "http://testserver"
CLOUD_ORIGIN = "http://private.pivot.test"
CLOUD_UID = os.geteuid() + 43021
CLOUD_CONFIG = {"instance_id": "ef" * 16}
CLOUD_DRAFTS = ("toolbox_cloud_test", "designs_cloud_test")


@pytest.fixture
def owner(database, tmp_path):
    cfg = replace(AppSettings.from_env(database_url=database), host="127.0.0.1", public_origin="",
                  terminal_cookie=secrets.token_hex(32), artifacts_dir=tmp_path / "blobs")
    with TestClient(create_app(cfg), headers={"Origin": ORIGIN, "Sec-Fetch-Site": "same-origin"},
                    cookies={"pivot_owner": cfg.terminal_cookie}) as client:
        yield client


def preview(client, body):
    result = client.post(BASE + "preview", json=body)
    assert result.status_code == 200 and result.headers["cache-control"] == "private, no-store"
    payload = result.json()
    assert payload["state"] == "preview"
    assert payload["draft"] == {**body, "enabled": False, "auto_attach": False, "access_tier": "readonly"}
    return {"id": payload["id"], "sha256": payload["sha256"]}


def drafts(client):
    return client.post(BASE + "list", json={}).json()["drafts"]


@pytest.fixture
async def cloud_drafts(database, tmp_path):
    settings = replace(
        AppSettings.from_env(database_url=database),
        host="127.0.0.1", public_origin="", terminal_cookie=secrets.token_hex(32),
        artifacts_dir=tmp_path / "blobs", attachments_dir=tmp_path / "files",
        coding_projects={}, cloud_origin=CLOUD_ORIGIN, intranet_ingress_uid=CLOUD_UID,
    )
    app = create_app(settings)
    register_cloud_business(app, settings=settings, state=tmp_path, config=CLOUD_CONFIG,
                            catalog=app.state.model_catalog)
    device = Device("cloud-drafts", "test", monotonic() + 300)

    async def wrapped(scope, receive, send):
        child = dict(scope)
        child["pivot.intranet_peer"] = (_MARK, CLOUD_UID)
        child["pivot.intranet_drafts"] = CLOUD_DRAFTS
        await app(grant(child, device), receive, send)

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=wrapped), base_url=CLOUD_ORIGIN,
            headers={"Origin": CLOUD_ORIGIN}, trust_env=False,
        ) as client:
            yield SimpleNamespace(app=app, client=client, device=device,
                                  ledger=app.state.ledger, settings=settings)
    finally:
        app.state.ledger.dispose()


def cloud_headers(command=None):
    return {"X-Pivot-Intent": "cloud", "X-Command-Id": command or str(uuid4())}


async def save_cloud_skill(api, name="weekly-note", content="按日期整理已提供的事实。"):
    headers = cloud_headers()
    response = await api.post(BASE + "preview", headers=headers,
                              json={"kind": "skill", "name": name, "spec": {"content": content}})
    assert response.status_code == 200, response.text
    preview = response.json()
    ticket = {key: preview[key] for key in ("id", "sha256")}
    confirmed = await api.post(BASE + "confirm", headers=headers, json=ticket)
    assert confirmed.status_code == 200, confirmed.text
    return headers, preview


async def cloud_publish_ticket(api, name="weekly-note"):
    pair = cloud_headers()
    listing = await api.post(BASE + "list", headers=pair, json={})
    assert listing.status_code == 200, listing.text
    body = listing.json()
    row = next(item for item in body["drafts"] if item["kind"] == "skill" and item["name"] == name)
    return pair, body["id"], {"name": name, "sha256": row["sha256"], "confirm": True, "id": body["id"]}


def seed_private_skill(ledger, slug, namespace=CLOUD_DRAFTS[0]):
    content = f"---\nname: {slug}\ndescription: 核对原文\n---\n按日期核对 {slug}。"
    draft = parse_draft(DraftRequest(kind="skill", slug=slug, name=slug, content=content))
    with ledger._tx() as db:
        db.add(S.Setting(namespace=namespace, key=capability_key("skill", slug),
                         value=draft.model_dump(mode="json"), updated_at=utcnow()))
    return draft


def test_dialogue_does_not_persist_private_commands_in_shared_messages(owner):
    for cmd in ["/安装 " + json.dumps(SKILL), "/确认安装 invalid", "/安装到工作区 weekly-note"]:
        response = owner.post("/api/v1/user/messages", json={"client_message_id": "c01", "text": cmd})
        assert response.status_code == 422
    assert owner.get("/api/v1/user/snapshot").json()["messages"] == []
    assert drafts(owner) == []


def test_inactive_create_only_then_explicit_skill_promotion(owner):
    for payload in (SKILL, TOOL, MCP):
        ticket = preview(owner, payload)
        assert owner.post(BASE + "confirm", json=ticket).json()["state"] == "private"
        assert owner.post(BASE + "confirm", json=ticket).status_code == 409
        assert owner.post(BASE + "preview", json=payload).status_code == 409
    library = drafts(owner)
    assert len(library) == 3 and all(not r["enabled"] and not r["auto_attach"] for r in library)
    assert "weekly-note" not in owner.get("/api/v1/user/snapshot").text
    ledger = owner.app.state.ledger
    with ledger.readonly() as db:
        assert db.scalar(select(S.Setting).where(S.Setting.namespace == "capability")) is None
    row = next(r for r in library if r["kind"] == "skill")
    publish = {"name": row["name"], "sha256": row["sha256"], "confirm": False}
    assert owner.post(BASE + "publish-skill", json=publish).status_code == 422
    publish["confirm"] = True
    assert owner.post(BASE + "publish-skill", json={**publish, "sha256": "a" * 64}).status_code == 409
    assert owner.post(BASE + "publish-skill", json=publish).json()["state"] == "workspace"
    assert owner.post(BASE + "publish-skill", json=publish).status_code == 409
    with ledger.readonly() as db:
        saved = db.get(S.Setting, ("capability", "skill:weekly-note")).value
        assert saved["slug"] == "weekly-note" and not saved["enabled"] and not saved["auto_attach"]
        assert saved["access_tier"] == "readonly" and saved["source"] == "user"
        assert (owner.app.state.settings.artifacts_dir / (saved["sha256"] + ".blob")).read_text() == SKILL["spec"]["content"]
        assert db.get(S.Setting, ("capability", "mcp:docs")) is None
    assert owner.app.state.plugins.get("weekly-note") is None


def test_previews_expire_and_are_bound_to_authenticated_session_and_hash(owner, monkeypatch):
    from pivot_app.api import conversation_drafts as capability_drafts
    for headers in [{"Origin": "http://other"}, {"Host": "other"}, {"Sec-Fetch-Site": "cross-site"},
                    {"Cookie": "pivot_owner=unknown"}, {"Cookie": ""}]:
        assert owner.post(BASE + "preview", json=SKILL, headers=headers).status_code in (401, 403, 404)
    ticket = preview(owner, SKILL)
    assert drafts(owner) == []
    assert owner.post(BASE + "confirm", json=ticket, headers={"Cookie": "pivot_owner=unknown"}).status_code == 403
    assert owner.post(BASE + "confirm", json={**ticket, "sha256": "f" * 64}).status_code == 409
    assert owner.post(BASE + "confirm", json={**ticket, "spec": {"content": "changed"}}).status_code == 422
    now = capability_drafts.time.monotonic()
    monkeypatch.setattr(capability_drafts, "time", type("Clock", (), {"monotonic": staticmethod(lambda: now + 310)}))
    assert owner.post(BASE + "confirm", json=ticket).status_code == 409
    assert drafts(owner) == []


def test_malformed_unsafe_and_conflicting_input(owner):
    for payload in [
        {**SKILL, "name": "../x"}, {**SKILL, "name": "plugin-author"},
        {**SKILL, "spec": {"content": "password: do-not-store"}}, {**SKILL, "enabled": True},
        {**MCP, "spec": {"url": "http://127.0.0.1"}}, {**MCP, "spec": {"url": "https://example.org/api?secret=abc"}},
        {**MCP, "spec": {"url": "https://u:p@example.org/"}}, {**MCP, "spec": {"command": "shell"}},
        {**MCP, "spec": {"url": "https://m.example.org", "headers": {}}}, {**TOOL, "spec": {"command": "run"}},
    ]:
        response = owner.post(BASE + "preview", json=payload)
        assert response.status_code in (409, 422)
        assert "do-not-store" not in response.text
    assert owner.post(BASE + "preview", headers={"Content-Type": "application/json"},
                      content='{"kind":"tool","kind":"mcp","name":"docs","spec":{"url":"https://docs.example.org"}}').status_code == 422
    assert drafts(owner) == []


def test_two_tickets_racing_same_key_never_overwrite(owner):
    tickets = [preview(owner, SKILL), preview(owner, {**SKILL, "spec": {"content": "另一个版本。"}})]
    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(lambda t: owner.post(BASE + "confirm", json=t), tickets))
    assert sorted(r.status_code for r in responses) == [200, 409]
    assert len(drafts(owner)) == 1
    assert drafts(owner)[0]["sha256"] == tickets[[r.status_code for r in responses].index(200)]["sha256"]


def test_packaged_super_agent_skill_is_discoverable_not_global():
    def prompt(text):
        return build_router_prompt(
            agent_dir=Path(__file__).resolve().parents[1] / "agent", catalog_lines=[], preferences={},
            projection=Projection(session_id="user:primary", text="", active_count=0, done_count=0, message_count=0),
            current_text=text,
        )[0]
    assert "/安装 " in prompt("帮我添加 MCP")
    assert "capability-install" not in prompt("列出今天的待办")


@pytest.mark.asyncio
async def test_cloud_drafts_recheck_owner_after_slow_body_and_thread_queue(cloud_drafts, monkeypatch):
    api, device = cloud_drafts.client, cloud_drafts.device
    body = json.dumps({"kind": "skill", "name": "slow-cloud",
                       "spec": {"content": "慢请求正文。"}}).encode()
    started, release = asyncio.Event(), asyncio.Event()

    async def chunks():
        yield body[:24]
        started.set()
        await release.wait()
        yield body[24:]

    request = asyncio.create_task(api.post(
        BASE + "preview", content=chunks(),
        headers={"Content-Type": "application/json", "X-Pivot-Intent": "cloud",
                 "X-Command-Id": str(uuid4())},
    ))
    await started.wait()
    await asyncio.sleep(.05)
    device.revoked.set()
    release.set()
    response = await request
    assert response.status_code == 403

    device.revoked.clear()
    listing = await api.post(BASE + "list", headers=cloud_headers(), json={})
    assert listing.status_code == 200 and listing.json() == {"drafts": []}

    queued, proceed = asyncio.Event(), asyncio.Event()
    original = conversation_drafts_api.run_in_threadpool

    async def delayed(function, *args, **kwargs):
        queued.set()
        await proceed.wait()
        return await original(function, *args, **kwargs)

    monkeypatch.setattr(conversation_drafts_api, "run_in_threadpool", delayed)
    request = asyncio.create_task(api.post(BASE + "list", headers=cloud_headers(), json={}))
    await queued.wait()
    device.until = monotonic() - 1
    proceed.set()
    response = await request
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_cloud_drafts_recheck_owner_on_reads_writes_and_returns(cloud_drafts, monkeypatch):
    api, device, ledger = cloud_drafts.client, cloud_drafts.device, cloud_drafts.ledger
    original_check_name = conversation_drafts_api._check_name

    def expire_after_check(*args, **kwargs):
        result = original_check_name(*args, **kwargs)
        device.until = monotonic() - 1
        return result

    monkeypatch.setattr(conversation_drafts_api, "_check_name", expire_after_check)
    response = await api.post(BASE + "preview", headers=cloud_headers(), json=SKILL)
    assert response.status_code == 403
    monkeypatch.setattr(conversation_drafts_api, "_check_name", original_check_name)
    device.until = monotonic() + 300

    await save_cloud_skill(api, name="listed-note", content="列表隔离正文。")
    original_stored = conversation_drafts_api._stored

    def revoke_while_reading(*args, **kwargs):
        result = original_stored(*args, **kwargs)
        device.revoked.set()
        return result

    monkeypatch.setattr(conversation_drafts_api, "_stored", revoke_while_reading)
    response = await api.post(BASE + "list", headers=cloud_headers(), json={})
    assert response.status_code == 403 and "listed-note" not in response.text
    monkeypatch.setattr(conversation_drafts_api, "_stored", original_stored)
    device.revoked.clear()

    headers = cloud_headers()
    preview = (await api.post(BASE + "preview", headers=headers, json={
        "kind": "skill", "name": "confirm-barrier", "spec": {"content": "确认隔离正文。"},
    })).json()
    original_save = conversation_drafts_api._save

    def revoke_before_save(*args, **kwargs):
        device.revoked.set()
        return original_save(*args, **kwargs)

    monkeypatch.setattr(conversation_drafts_api, "_save", revoke_before_save)
    response = await api.post(BASE + "confirm", headers=headers,
                              json={"id": preview["id"], "sha256": preview["sha256"]})
    assert response.status_code == 403
    monkeypatch.setattr(conversation_drafts_api, "_save", original_save)
    with ledger.readonly() as db:
        assert db.get(S.Setting, (CLOUD_DRAFTS[0], capability_key("skill", "confirm-barrier"))) is None
    device.revoked.clear()

    headers = cloud_headers()
    preview = (await api.post(BASE + "preview", headers=headers, json=TOOL)).json()
    original_available = conversation_drafts_api._available

    def revoke_after_available(*args, **kwargs):
        key = original_available(*args, **kwargs)
        device.revoked.set()
        return key

    monkeypatch.setattr(conversation_drafts_api, "_available", revoke_after_available)
    response = await api.post(BASE + "confirm", headers=headers,
                              json={"id": preview["id"], "sha256": preview["sha256"]})
    assert response.status_code == 403
    monkeypatch.setattr(conversation_drafts_api, "_available", original_available)
    with ledger.readonly() as db:
        assert db.get(S.Setting, (CLOUD_DRAFTS[1], capability_key("tool", "digest"))) is None
    device.revoked.clear()

    await save_cloud_skill(api, name="publish-barrier", content="发布隔离正文。")
    pair, _, publish = await cloud_publish_ticket(api, "publish-barrier")
    original_publish = conversation_drafts_api._publish

    def revoke_before_publish(*args, **kwargs):
        device.revoked.set()
        return original_publish(*args, **kwargs)

    monkeypatch.setattr(conversation_drafts_api, "_publish", revoke_before_publish)
    response = await api.post(BASE + "publish-skill", headers=pair, json=publish)
    assert response.status_code == 403
    monkeypatch.setattr(conversation_drafts_api, "_publish", original_publish)
    with ledger.readonly() as db:
        assert db.get(S.Setting, (CAPABILITY_NS, capability_key("skill", "publish-barrier"))) is None
        assert db.get(S.Setting, (CAPABILITY_VERSION_NS,
                                  capability_key("skill", "publish-barrier"))) is None


@pytest.mark.asyncio
async def test_cloud_drafts_republish_after_delete_advances_version_and_replays_safely(cloud_drafts):
    api, ledger = cloud_drafts.client, cloud_drafts.ledger
    slug = "roundtrip-note"
    await save_cloud_skill(api, name=slug, content="跨删除保持版本单调。")
    pair, _, publish = await cloud_publish_ticket(api, slug)
    response = await api.post(BASE + "publish-skill", headers=pair, json=publish)
    assert response.status_code == 200 and response.json()["state"] == "workspace"
    with ledger.readonly() as db:
        saved = db.get(S.Setting, (CAPABILITY_NS, capability_key("skill", slug))).value
        assert saved["version"] == 1 and saved["source"] == "intranet-http"
        assert db.get(S.Setting, (CAPABILITY_VERSION_NS,
                                  capability_key("skill", slug))).value == {"last_version": 1}

    delete_headers = cloud_headers()
    delete_body = {"action": "delete", "kind": "skill", "slug": slug, "version": "1", "confirm": True}
    deleted = await api.post("/api/v1/user/cloud/capabilities/manage",
                             headers=delete_headers, json=delete_body)
    assert deleted.status_code == 200 and deleted.json()["version"] == "2"
    assert deleted.json()["state"] == "deleted"

    pair, _, publish = await cloud_publish_ticket(api, slug)
    repeated = await api.post(BASE + "publish-skill", headers=pair, json=publish)
    assert repeated.status_code == 200 and repeated.json()["state"] == "workspace"
    with ledger.readonly() as db:
        saved = db.get(S.Setting, (CAPABILITY_NS, capability_key("skill", slug))).value
        assert saved["version"] == 3 and saved["source"] == "intranet-http"
        assert db.get(S.Setting, (CAPABILITY_VERSION_NS,
                                  capability_key("skill", slug))).value == {"last_version": 3}

    replay = await api.post("/api/v1/user/cloud/capabilities/manage",
                            headers=delete_headers, json=delete_body)
    assert replay.status_code == 200 and replay.json() == deleted.json()
    with ledger.readonly() as db:
        assert db.get(S.Setting, (CAPABILITY_NS, capability_key("skill", slug))).value["version"] == 3


@pytest.mark.asyncio
async def test_publish_and_save_before_write_guard_every_write_boundary(cloud_drafts):
    plugins, ledger = cloud_drafts.app.state.plugins, cloud_drafts.ledger
    for fail_at in (1, 2, 3):
        slug = f"save-boundary-{fail_at}"
        draft = parse_draft(DraftRequest(
            kind="skill", slug=slug, name=slug,
            content=f"---\nname: {slug}\ndescription: 边界核对\n---\n核对 {slug}。",
        ))
        calls = 0

        def stop():
            nonlocal calls
            calls += 1
            if calls == fail_at:
                raise HTTPException(403, "主人会话已失效。")

        with pytest.raises(HTTPException) as error:
            _save(ledger, CLOUD_DRAFTS[0], plugins, draft, create_only=True, before_write=stop)
        assert error.value.status_code == 403 and calls == fail_at
        with ledger.readonly() as db:
            assert db.get(S.Setting, (CLOUD_DRAFTS[0], capability_key("skill", slug))) is None

    for fail_at in (1, 2, 3, 4):
        slug = f"publish-boundary-{fail_at}"
        draft = seed_private_skill(ledger, slug)
        body = PublishSkill(slug=slug, sha256=draft.sha256, confirm=True)
        calls = 0

        def stop():
            nonlocal calls
            calls += 1
            if calls == fail_at:
                raise HTTPException(403, "主人会话已失效。")

        with pytest.raises(HTTPException) as error:
            _publish(ledger, cloud_drafts.settings, plugins, CLOUD_DRAFTS[0], body,
                     source="intranet-http", before_write=stop)
        assert error.value.status_code == 403 and calls == fail_at
        with ledger.readonly() as db:
            assert db.get(S.Setting, (CAPABILITY_NS, capability_key("skill", slug))) is None
            assert db.get(S.Setting, (CAPABILITY_VERSION_NS, capability_key("skill", slug))) is None


@pytest.mark.asyncio
async def test_cloud_draft_writes_flush_before_final_owner_check_and_roll_back(cloud_drafts):
    api, device, ledger = cloud_drafts.client, cloud_drafts.device, cloud_drafts.ledger
    expire = {"armed": False, "fired": 0}

    def expire_after_flush(session, flush_context):
        if expire["armed"]:
            expire["fired"] += 1
            device.until = monotonic() - 1

    event.listen(ledger._Session, "after_flush", expire_after_flush)
    try:
        headers = cloud_headers()
        preview = (await api.post(BASE + "preview", headers=headers, json=SKILL)).json()
        expire.update(armed=True, fired=0)
        denied = await api.post(BASE + "confirm", headers=headers,
                                json={"id": preview["id"], "sha256": preview["sha256"]})
        expire["armed"] = False
        assert denied.status_code == 403 and expire["fired"] == 1
        device.until = monotonic() + 300
        with ledger.readonly() as db:
            assert db.get(S.Setting, (CLOUD_DRAFTS[0],
                                      capability_key("skill", "weekly-note"))) is None
        preview = (await api.post(BASE + "preview", headers=headers, json=SKILL)).json()
        allowed = await api.post(BASE + "confirm", headers=headers,
                                 json={"id": preview["id"], "sha256": preview["sha256"]})
        assert allowed.status_code == 200

        headers = cloud_headers()
        preview = (await api.post(BASE + "preview", headers=headers, json=TOOL)).json()
        expire.update(armed=True, fired=0)
        denied = await api.post(BASE + "confirm", headers=headers,
                                json={"id": preview["id"], "sha256": preview["sha256"]})
        expire["armed"] = False
        assert denied.status_code == 403 and expire["fired"] == 1
        device.until = monotonic() + 300
        with ledger.readonly() as db:
            assert db.get(S.Setting, (CLOUD_DRAFTS[1], "tool:digest")) is None
        preview = (await api.post(BASE + "preview", headers=headers, json=TOOL)).json()
        allowed = await api.post(BASE + "confirm", headers=headers,
                                 json={"id": preview["id"], "sha256": preview["sha256"]})
        assert allowed.status_code == 200

        slug = "flush-publish"
        await save_cloud_skill(api, name=slug, content="发布核对正文。")
        pair, _, publish = await cloud_publish_ticket(api, slug)
        published = await api.post(BASE + "publish-skill", headers=pair, json=publish)
        assert published.status_code == 200 and published.json()["state"] == "workspace"
        deleted = await api.post(
            "/api/v1/user/cloud/capabilities/manage",
            headers=cloud_headers(),
            json={"action": "delete", "kind": "skill", "slug": slug, "version": "1", "confirm": True},
        )
        assert deleted.status_code == 200 and deleted.json()["version"] == "2"
        pair, _, publish = await cloud_publish_ticket(api, slug)
        expire.update(armed=True, fired=0)
        denied = await api.post(BASE + "publish-skill", headers=pair, json=publish)
        expire["armed"] = False
        assert denied.status_code == 403 and expire["fired"] == 1
        device.until = monotonic() + 300
        with ledger.readonly() as db:
            assert db.get(S.Setting, (CAPABILITY_NS, capability_key("skill", slug))) is None
            assert db.get(S.Setting, (CAPABILITY_VERSION_NS,
                                      capability_key("skill", slug))).value == {"last_version": 2}
        pair, _, publish = await cloud_publish_ticket(api, slug)
        published = await api.post(BASE + "publish-skill", headers=pair, json=publish)
        assert published.status_code == 200 and published.json()["state"] == "workspace"
        with ledger.readonly() as db:
            saved = db.get(S.Setting, (CAPABILITY_NS, capability_key("skill", slug))).value
            assert saved["version"] == 3
            assert db.get(S.Setting, (CAPABILITY_VERSION_NS,
                                      capability_key("skill", slug))).value == {"last_version": 3}
    finally:
        expire["armed"] = False
        device.until = monotonic() + 300
        event.remove(ledger._Session, "after_flush", expire_after_flush)

"""Real ASGI routes. Only Settings and blob storage are simulated."""
import asyncio
import hashlib
import json

import pytest

from pivot_app.capabilities import CapabilityStore
from pivot_app.plugin import PluginRegistry
from pivot_ledger import schema as S
from pivot_ledger.equipment import library_entries, resolve_task_equipment
from pivot_ledger.types import utcnow
from tests.test_workflow_imports import HOST, ROOT, Store, client

API = "/api/v1/user/capabilities/drafts"
PREVIEW = API + "/preview"
PUBLISH = API + "/publish"
BODY = {"kind": "skill", "content": "---\r\nname: stock-check\r\ndescription: 核对数量\r\n---\r\n缺数据就询问。"}
MCP = {"kind": "mcp", "content": '{"mcpServers":{"docs":{"url":"https://docs.example.com/mcp"}}}'}


class PrivateStore(Store):
    def get(self, cls, key):
        assert cls is S.Setting
        return self.rows.get(key)

    def add(self, row):
        assert isinstance(row, S.Setting)
        assert (row.namespace, row.key) not in self.rows
        self.rows[row.namespace, row.key] = row
        self.writes += 1

    def flush(self):
        pass

    def scalars(self, stmt):
        # Reuse the Settings simulator while ignoring its SQL limit parameter.
        return super().scalars(stmt.limit(None))


def console(store, **kwargs):
    return client(store, full=True, registry=PluginRegistry([ROOT / "plugins"]), **kwargs)


async def preview(web, body=BODY):
    response = await web.post(PREVIEW, json=body)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "private, no-store"
    result = response.json()
    assert result["content"] == body["content"] and result["kind"] == body["kind"]
    return result, {**body, "sha256": result["sha256"], "confirm": True}


@pytest.mark.asyncio
async def test_private_then_explicit_create_only_disabled_skill(monkeypatch):
    store, blobs = PrivateStore(), {}

    def put(self, content):
        digest = hashlib.sha256(content.encode()).hexdigest()
        blobs[digest] = content.encode()
        return digest

    monkeypatch.setattr(CapabilityStore, "put", put)
    monkeypatch.setattr(CapabilityStore, "read", lambda self, key: blobs[key])
    async with console(store) as web:
        view, body = await preview(web)
        assert view["slug"] == "stock-check" and view["summary"] == "核对数量"
        assert not store.rows
        copies = await asyncio.gather(*(web.post(API, json=body) for _ in range(2)))
        assert all(r.status_code == 200 and r.json() == view for r in copies)
        assert store.writes == 1 and not library_entries(store) and not blobs
    publish = {"slug": view["slug"], "sha256": view["sha256"], "confirm": True}
    async with console(store, owner="another-owner") as stranger:
        assert (await stranger.get(API)).json() == []
        assert (await stranger.post(API, json=body)).status_code == 409
        assert (await stranger.post(PUBLISH, json=publish)).status_code in (404, 409)
    async with console(store) as web:
        assert (await web.get(API)).json() == [view]
        for extra in ({"confirm": False}, {"confirm": 1}, {"enabled": True}, {"auto_attach": True}, {"access_tier": "external"}):
            assert (await web.post(PUBLISH, json={**publish, **extra})).status_code == 422
        assert (await web.post(PUBLISH, json={**publish, "sha256": "0"*64})).status_code == 409
        assert not blobs and not library_entries(store)
        replies = await asyncio.gather(*(web.post(PUBLISH, json=publish) for _ in range(2)))
        assert sorted(r.status_code for r in replies) == [200, 409]
        installed = next(r.json() for r in replies if r.status_code == 200)
        assert not installed["enabled"] and not installed["auto_attach"] and installed["access_tier"] == "readonly"
        assert installed.get("content") is None and blobs[installed["sha256"]] == BODY["content"].encode()
        saved = store.rows[("capability", "skill:stock-check")].value
        assert saved["source"] == "user" and saved["version"] == 1
        assert saved["enabled"] is False and saved["auto_attach"] is False and saved["access_tier"] == "readonly"
        assert store.rows[("capability_version", "skill:stock-check")].value == {"last_version": 1}
        assert list(library_entries(store)) == ["skill:stock-check"] and store.writes == 3
        assert not resolve_task_equipment(store, access="readonly", executor="claude-code",
                                          selected=["skill:stock-check"])
        assert (await web.post(PREVIEW, json=BODY)).status_code == 409


@pytest.mark.asyncio
async def test_mcp_is_one_private_declaration_never_a_workspace_server():
    store = PrivateStore()
    async with console(store) as web:
        view, body = await preview(web, MCP)
        assert view["slug"] == "docs"
        assert (await web.post(API, json=body)).json() == view
        assert (await web.get(API)).json() == [view]
        publish = {"slug": "docs", "sha256": view["sha256"], "confirm": True}
        assert (await web.post(PUBLISH, json=publish)).status_code in (404, 409)
        assert not library_entries(store)


@pytest.mark.asyncio
async def test_confirmation_digest_origin_and_unknown_fields():
    store = PrivateStore()
    async with console(store) as web:
        _, body = await preview(web)
        for key, value, status in [("confirm", "true", 422), ("confirm", False, 422),
                                   ("content", "changed", 409), ("name", "changed", 409), ("slug", "changed", 409)]:
            assert (await web.post(API, json={**body, key: value})).status_code == status
        for url in (PREVIEW, API, PUBLISH):
            assert (await web.post(url, json=body, headers={"origin": "https://other.invalid"})).status_code == 403
        web.headers.pop("origin")
        assert (await web.post(API, json=body)).status_code == 403
        web.headers["origin"] = HOST
        web.cookies.clear()
        assert (await web.get(API)).status_code == 403
        assert (await web.post(API, json=body)).status_code == 403
    assert not store.rows


@pytest.mark.asyncio
@pytest.mark.parametrize("fields", [
    {"content": "### 流程\nuser: 原始对话\nassistant: 照做"}, {"content": "用户：原文\n助手：处理"},
    {"content": "Authorization: demo"}, {"content": "token=abc"}, {"content": "-----BEGIN PRIVATE KEY-----"},
    {"content": "令牌：合成文本"}, {"content": "command: sample"}, {"name": "令牌=sample"},
    {"content": "---\nname: task\n---\ncommand: sample"}, {"content": '  {"note":"example"}'},
    {"content": "步骤\n env: sample"}, {"content": "步骤\r\n\tHEADERS : sample"},
    {"content": "步骤\n  mcpServers: sample"}, {"content": "步骤\nAllowed-Tools: sample"},
    {"content": "---\nname: sneaky\nallowed-tools: all\n---\ntext"}, {"content": "---\nname: bad\nname: good\n---\ntext"},
    {"content": "<img src='https://other.invalid'>"}, {"content": "   "}, {"content": "执行步骤\0"},
    {"slug": "../unsafe"}, {"name": "password=hello"}, {"role": "user"},
    {"messages": []}, {"task_id": "foreign"}, {"kind": "tool"},
])
async def test_untrusted_content_is_neither_echoed_nor_saved(fields):
    store = PrivateStore()
    async with console(store) as web:
        response = await web.post(PREVIEW, json={**BODY, **fields})
        assert response.status_code == 422
        assert all(value not in response.text for value in ("demo", "hello", "sample", "合成文本"))
    assert not store.rows


@pytest.mark.asyncio
@pytest.mark.parametrize("server", [
    {"command": "fake", "args": []}, {"url": "https://docs.example.com", "headers": {}},
    {"url": "https://docs.example.com", "env": {"API_KEY": "do-not-echo"}},
    *[{"url": url} for url in ("http://docs.example.com", "https://127.0.0.1/mcp", "https://[::1]/mcp",
        "https://service.local/mcp", "https://internal/mcp", "https://service.internal/mcp",
        "https://docs.example.com?token=do-not-echo", "https://docs.example.com/#fragment",
        "https://user:do-not-echo@docs.example.com/mcp", "https://docs.example.com:4444/mcp",
        "https://docs.example.com/%2e%2e", "https://service.localhost", "https://127.0.0.1.nip.io/mcp")],
])
async def test_mcp_rejects_unsafe_or_executable_input(server):
    store = PrivateStore()
    async with console(store) as web:
        response = await web.post(PREVIEW, json={"kind": "mcp", "content": json.dumps({"mcpServers": {"docs": server}})})
        assert response.status_code == 422 and "do-not-echo" not in response.text
    assert not store.rows


@pytest.mark.asyncio
async def test_limits_duplicate_fields_collision_and_native_template():
    store = PrivateStore()
    async with console(store) as web:
        assert (await web.post(PREVIEW, json={**BODY, "content": "a" * 16385})).status_code == 413
        assert (await web.post(PREVIEW, content=b'{"kind":"mcp","kind":"skill","content":"xx"}',
                               headers={"content-type":"application/json"})).status_code == 422
        assert (await web.post(PREVIEW, content=b"{}")).status_code == 415
        for slug in ("research", "research--research"):
            assert (await web.post(PREVIEW, json={**BODY, "slug": slug})).status_code == 409
        for content in ('{"mcpServers":{"ab":{},"ab":{}}}', '{"mcpServers":{"ab":{},"cd":{}}}'):
            assert (await web.post(PREVIEW, json={"kind":"mcp","content":content})).status_code == 422
        template = (ROOT / "plugins/research/skills/research/SKILL.md").read_text()
        native, _ = await preview(web, {"kind": "skill", "content": template})
        assert native["slug"] == "research-skill"
        item, body = await preview(web, {"kind": "skill", "content": "# 我的小流程\n先核对日期，再按序清点。"})
        assert item["slug"].startswith("skill-")
        assert (await web.post(API, json=body)).status_code == 200
        changed = {"kind": "skill", "slug": item["slug"], "content": "新版本"}
        assert (await web.post(PREVIEW, json=changed)).status_code == 409
        assert (await web.get(API)).json() == [item]


@pytest.mark.asyncio
async def test_expired_preview_and_collisions_after_preview_never_replace_existing_values(monkeypatch):
    from types import SimpleNamespace
    now = SimpleNamespace(monotonic=lambda: 0)
    monkeypatch.setattr("pivot_app.api.capability_drafts.time", now)
    store = PrivateStore()
    async with console(store) as web:
        view, body = await preview(web)
        now.monotonic = lambda: 601
        assert (await web.post(API, json=body)).status_code == 409 and not store.writes
        await preview(web)
        assert (await web.post(API, json=body)).json() == view
        assert not resolve_task_equipment(store, access="readonly", executor="claude-code",
                                          selected=["skill:stock-check"])
        assert (await web.patch("/api/v1/user/capabilities/skill/stock-check", json={"enabled": True},
                                headers={"X-Command-Id":"no-draft"})).status_code == 404
        current = S.Setting(namespace="capability", key="skill:stock-check", value={"enabled": True})
        store.rows[current.namespace, current.key] = current
        handoff = {"slug": view["slug"], "sha256": view["sha256"], "confirm": True}
        assert (await web.post(PUBLISH, json=handoff)).status_code == 409
        assert current.value == {"enabled": True} and store.writes == 1


@pytest.mark.asyncio
async def test_storage_error_is_not_reported_as_success_and_does_not_echo_private_text(monkeypatch):
    from sqlalchemy.exc import SQLAlchemyError

    def broken(*args):
        raise SQLAlchemyError("private-text")

    store = PrivateStore()
    async with console(store) as web:
        _, body = await preview(web)
        monkeypatch.setattr(store, "add", broken)
        response = await web.post(API, json=body)
        assert response.status_code == 503 and "private-text" not in response.text and not store.writes
        monkeypatch.setattr(store, "scalars", broken)
        response = await web.get(API)
        assert response.status_code == 503 and "private-text" not in response.text


def test_save_and_publish_flush_before_final_guard(monkeypatch):
    from types import SimpleNamespace

    from pivot_app.api.capability_drafts import _publish, _save
    from pivot_app.api.draft_input import DraftRequest, PublishSkill, parse_draft

    store, events, blobs = PrivateStore(), [], {}
    plugins = PluginRegistry([])
    draft = parse_draft(DraftRequest(kind="skill", slug="flush-order", name="flush-order",
                                     content=BODY["content"]))

    def put(self, content):
        digest = hashlib.sha256(content.encode()).hexdigest()
        blobs[digest] = content.encode()
        return digest

    monkeypatch.setattr(CapabilityStore, "put", put)
    monkeypatch.setattr(CapabilityStore, "read", lambda self, key: blobs[key])
    original_add, original_flush = store.add, store.flush

    def add(row):
        events.append("add")
        original_add(row)

    def flush():
        events.append("flush")
        original_flush()

    monkeypatch.setattr(store, "add", add)
    monkeypatch.setattr(store, "flush", flush)

    def check():
        events.append("check")

    _save(store, "local-owner-a", plugins, draft, create_only=True, before_write=check)
    assert events == ["check", "check", "add", "flush", "check"]

    events.clear()
    store.rows[("toolbox_versions", "skill:flush-order")] = S.Setting(
        namespace="toolbox_versions", key="skill:flush-order",
        value=draft.model_dump(mode="json"), updated_at=utcnow(),
    )
    settings = SimpleNamespace(root_dir=ROOT, artifacts_dir=None)
    body = PublishSkill(slug="flush-order", sha256=draft.sha256, confirm=True)
    _publish(store, settings, plugins, "toolbox_versions", body, before_write=check)
    assert events == ["check", "check", "check", "add", "add", "flush", "check"]

"""Real FastAPI and isolated PostgreSQL; authenticated local owner and private drafts."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
import json
import secrets

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from pivot_app import AppSettings, create_app
from pivot_app.prompt import build_router_prompt
from pivot_ledger import schema as S
from pivot_ledger.types import Projection
from tests.cloud_auth.conftest import pg_server  # noqa: F401  isolated TCP/SCRAM, same as intranet coverage

BASE = "/api/v1/user/capability-drafts/"
SKILL = {"kind": "skill", "name": "weekly-note", "spec": {"content": "按日期整理已提供的事实。"}}
MCP = {"kind": "mcp", "name": "docs", "spec": {"url": "https://docs.example.org/mcp"}}
TOOL = {"kind": "tool", "name": "digest", "spec": {"summary": "只读摘要"}}
ORIGIN = "http://testserver"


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

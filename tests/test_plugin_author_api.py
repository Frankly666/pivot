"""End-to-end API checks for the bundled plugin authoring Skill; no model or Worker needed."""

from __future__ import annotations

import json
import secrets
from dataclasses import replace
from pathlib import Path

from fastapi.testclient import TestClient

from pivot_app import AppSettings, create_app
from pivot_app.prompt import build_router_prompt
from pivot_ledger import Projection

ROOT = Path(__file__).resolve().parents[1]
DRAFTS = "/api/v1/user/capability-drafts/"


def _examples():
    system, _ = build_router_prompt(
        agent_dir=ROOT / "agent", catalog_lines=[], preferences={},
        projection=Projection(session_id="user:primary", text="", active_count=0, done_count=0, message_count=0),
        current_text="帮我开发一个只读插件，按本周进度生成周报。",
    )
    commands = [line.removeprefix("/安装 ") for line in system.splitlines() if line.startswith("/安装 ")]
    return [data for data in map(json.loads, commands) if data.get("kind") == "plugin"]


def test_owner_can_review_plugin_skill_examples_without_activation(database):
    settings = replace(
        AppSettings.from_env(root_dir=ROOT, database_url=database),
        admin_token=secrets.token_hex(32), public_origin="http://testserver", plugin_paths=(),
    )
    app = create_app(settings)
    commands = _examples()
    assert len(commands) == 2
    headers = {
        "Origin": settings.public_origin, "Sec-Fetch-Site": "same-origin",
        "X-Admin-Token": settings.admin_token, "X-Pivot-Owner-Session": "owner-session-001",
    }
    other = {**headers, "X-Pivot-Owner-Session": "owner-session-002"}
    with TestClient(app) as client:
        initial = app.state.plugins.names()
        for command in commands:
            preview = client.post(DRAFTS + "preview", json=command, headers=headers)
            assert preview.status_code == 200
            payload = preview.json()
            if command["spec"].get("target") == "panel":
                assert payload["draft"]["spec"]["panel"]["binding"] == "view.items.length"
            else:
                files = payload["draft"]["spec"]["files"]
                assert "plugin.yaml" in files and f"skills/{command['name']}/SKILL.md" in files
            confirmation = {key: payload[key] for key in ("id", "sha256")}
            wrong = {**confirmation, "sha256": "0" * 64}
            assert client.post(DRAFTS + "confirm", json=wrong, headers=headers).status_code in (409, 422)
            assert client.post(DRAFTS + "confirm", json=confirmation, headers=other).status_code in (403, 404, 409)
            assert client.post(DRAFTS + "confirm", json=confirmation, headers=headers).status_code == 200
            assert client.post(DRAFTS + "confirm", json=confirmation, headers=headers).status_code == 409
        listed = client.post(DRAFTS + "list", json={}, headers=headers).json()["drafts"]
        assert {d["name"] for d in listed} == {c["name"] for c in commands}
        assert all(not d["enabled"] and not d["auto_attach"] for d in listed)
        assert all(d["access_tier"] == "readonly" for d in listed)
        assert client.post(DRAFTS + "list", json={}).status_code in (401, 403)
        assert app.state.plugins.names() == initial
        assert client.get("/api/v1/user/snapshot").json()["tasks"] == []
        collision = {**commands[0], "name": "research"}
        assert client.post(DRAFTS + "preview", json=collision, headers=headers).status_code == 409
        assert "weekly-summary" not in client.get("/api/v1/user/snapshot").text
    different_owner = replace(settings, admin_token=secrets.token_hex(32))
    with TestClient(create_app(different_owner)) as client:
        changed = {**headers, "X-Admin-Token": different_owner.admin_token}
        assert client.post(DRAFTS + "list", json={}, headers=changed).json()["drafts"] == []

"""Native user endpoints + isolated PostgreSQL. No Worker or model."""
from datetime import timedelta
from types import SimpleNamespace

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from pivot_app.api.user import _register_attachment_routes, _register_chat_routes
from pivot_app.sse import EventBus
from pivot_app.turns import publish_turn
from pivot_ledger import Ledger, schema as S
from pivot_ledger.turn_commit import TurnCommit
from pivot_ledger.types import utcnow
from pivot_ledger.views import snapshot
from tests.test_card_presentation import seed, snapshot as card_snapshot
from tests.test_turn_priority import API, MODEL, REGISTRY, SID


@pytest.fixture
def routes(database, tmp_path):
    ledger, bus = Ledger(database), EventBus()
    app, router = FastAPI(), APIRouter(prefix=API)
    settings = SimpleNamespace(router_model=MODEL, cloud_origin="", attachments_dir=tmp_path / "files", attachment_ttl_s=300)
    runner = SimpleNamespace(schedule=lambda *a, **kw: None, request_stop=lambda t: None, claim_next=lambda s: None)
    _register_chat_routes(router, ledger, REGISTRY, runner, bus, settings)
    _register_attachment_routes(router, ledger, settings)
    app.include_router(router)
    try:
        with TestClient(app) as client:
            yield client, ledger, bus
    finally:
        ledger.dispose()


@pytest.mark.parametrize("stop", [True, False])
def test_retry_is_a_scoped_ui_projection_not_a_new_turn_or_model_input(routes, stop):
    client, ledger, bus = routes
    task = seed(ledger)
    before = card_snapshot(ledger, task)
    request = dict(task_ref=task, text="请核实更正后的新事实", client_message_id="followup")
    receipt = client.post(API + "/messages", json=request).json()
    turn = receipt["turn_id"]
    for i in range(1, 4):
        if i > 1:
            with ledger._tx() as db:
                meta = db.get(S.Setting, ("turn_owner", turn))
                meta.value = {**meta.value, "lease_until": (utcnow() - timedelta(seconds=1)).isoformat()}
        claim = ledger.claim_turn(turn, "private-owner")
        assert not any(b["kind"] == "card_retry" for b in claim.message.blocks)
        if i > 1:
            running, = client.get(API + "/messages").json()
            assert running["status"] == "processing"
            assert running["blocks"][-1] == {"kind": "card_retry", "failures": i - 1}
        commit = TurnCommit(turn, "private-owner", claim.attempt, "private error", version=claim.version,
                            failed=True, failure_kind="timeout")
        pub = ledger.commit_turn(commit)
        publish_turn(bus, SID, "web", turn, pub)
        assert card_snapshot(ledger, task) == before
        assert not pub.tasks and not pub.gates
        if i == 3:
            break
        assert pub.status == "pending"
        msg, = pub.messages
        assert msg["id"] == receipt["message_id"] and msg["turn_id"] == turn
        assert msg["role"] == "user" and msg["status"] == "pending" and msg["text"] == request["text"]
        assert msg["blocks"][-1] == {"kind": "card_retry", "failures": i}
        assert "private" not in str(msg)
        assert client.get(API + "/messages").json() == [msg]
        assert client.get(API + "/snapshot").json()["messages"] == [msg]
        assert client.get(API + "/messages?channel=probe&peer_id=other").json() == []
        assert client.post(API + "/messages", json=request).json()["duplicate"]
        assert "card_retry" in client.get(API + "/stream?once=true").text
        with ledger.readonly() as db:
            assert "card_retry" not in str(snapshot(db, SID)["messages"])
            assert "card_retry" not in str(db.get(S.Message, msg["id"]).blocks)
        if stop:
            assert client.post(API + "/turns/abort", params={"turn_id": turn}).json()["aborted"]
            break
    rows = client.get(API + "/messages").json()
    assert rows[0]["status"] == ("aborted" if stop else "failed")
    assert "card_retry" not in str(rows)
    assert len(rows) == (1 if stop else 2)
    if not stop:
        assert rows[-1]["role"] == "assistant" and "未生效" in rows[-1]["text"]
        assert rows[-1]["turn_id"] == turn
    assert card_snapshot(ledger, task) == before


def test_two_uploads_same_title_only_handle_may_be_bound(routes):
    client, _, _ = routes
    uploads = []
    for i, marker in enumerate([b"one-431", b"two-952"]):
        up = client.post(API + "/attachments", content=marker,
                         headers={"X-Attachment-Name": "note.txt", "Content-Type": "application/octet-stream"})
        assert up.status_code == 200
        file = up.json()
        assert file["title"] == "note.txt"
        handle = file["handle"]
        body = dict(client_message_id=f"read{i}", text="只读附件", channel="web")
        rejected = client.post(API + "/messages", json={**body, "attachments": [file]})
        assert rejected.status_code == 422
        assert {e["loc"][-1] for e in rejected.json()["detail"]} == {"title", "media_type", "size"}
        body["attachments"] = [{"handle": handle}]
        accepted = client.post(API + "/messages", json=body)
        assert accepted.status_code == 200 and not accepted.json()["duplicate"]
        assert client.post(API + "/messages", json=body).json()["duplicate"]
        assert client.get(API + "/attachments/" + handle).content == marker
        assert client.get(API + "/attachments/" + handle + "?channel=probe&peer_id=other").status_code == 404
        uploads.append(file)
    assert uploads[0]["handle"] != uploads[1]["handle"]
    rows = client.get(API + "/messages").json()
    assert len(rows) == 2
    for m, upload in zip(rows, uploads):
        assert [b["items"] for b in m["blocks"] if b["kind"] == "attachments"] == [[upload]]


def test_card_history_survives_session_traffic_and_respects_scope(routes):
    client, ledger, _ = routes
    task = seed(ledger)
    url = API + "/messages"
    scoped = {"task_id": task}
    req = dict(task_ref=task, text="请核对新证据", client_message_id="follow")
    receipt = client.post(url, json=req).json()
    turn = receipt["turn_id"]
    claim = ledger.claim_turn(turn, "test-owner")
    pub = ledger.commit_turn(TurnCommit(turn, "test-owner", claim.attempt, "", version=claim.version,
                                       failed=True, failure_kind="timeout"))
    retry, = pub.messages
    assert retry["blocks"][-1] == {"kind": "card_retry", "failures": 1}
    assert client.get(url, params=scoped).json() == [retry]

    for i in range(1, 42):
        ledger.accept_message(SID, f"other-{i}", "其他话题", channel="web")
        if i in (39, 40, 41):
            rows = client.get(url).json()
            assert len(rows) == 40 and (retry in rows) == (i == 39)
            assert client.get(API + "/snapshot").json()["messages"] == rows
            history = client.get(url, params=scoped)
            assert history.headers["cache-control"] == "no-store"
            assert history.json() == [retry]
    assert client.get(url, params={**scoped, "before": retry["id"]}).json() == []
    denied = client.get(url, params={**scoped, "channel": "probe", "peer_id": "other"})
    missing = client.get(url, params={"task_id": "not-found"})
    assert denied.status_code == missing.status_code == 404 and denied.json() == missing.json()
    assert client.get(url, params={"task_id": ""}).status_code == 422
    assert client.post(API + "/turns/abort", params={"turn_id": turn}).json()["aborted"]
    stopped, = client.get(url, params=scoped).json()
    assert stopped["id"] == retry["id"] and stopped["status"] == "aborted"
    assert "card_retry" not in str(stopped)


def test_card_window_filters_before_limit_orders_ties_and_excludes_wakes(routes):
    client, ledger, _ = routes
    task = seed(ledger)
    stamp = utcnow()
    with ledger._tx() as db:
        for i in range(44):
            db.add(S.Message(id=f"m{i:02}", session_id=SID, task_id=task, channel="web",
                             client_message_id=f"client-{i}", role="wake" if i == 43 else "user",
                             text="样本", blocks=[], status="done", created_at=stamp))
    rows = client.get(API + "/messages", params={"task_id": task}).json()
    assert [m["id"] for m in rows] == [f"m{i:02}" for i in range(3, 43)]

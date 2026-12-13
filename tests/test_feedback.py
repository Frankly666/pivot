import base64
import json
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text

from pivot_ai.types import StreamEvent
from pivot_app.feedback.analysis import analyze
from pivot_app.feedback.github import sync
from pivot_app.feedback.runtime import Feedback
from pivot_app.main import create_app
from pivot_app.settings import AppSettings
from pivot_ledger import Ledger
from pivot_ledger.feedback import FeedbackStore

URL = "/api/v1/user/feedback"
PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
RESULT = dict(title="保存无响应", category="功能异常", summary="点击保存无响应", actual="无响应",
              expected="未说明", investigation="建议检查保存按钮事件")


@pytest.fixture()
def ledger(database):
    instance = Ledger(database)
    yield instance
    instance.dispose()


def runtime(ledger, repo=""):
    settings = SimpleNamespace(feedback_repository=repo, feedback_publish=bool(repo), use_fake_router=True)
    return Feedback(ledger, settings, SimpleNamespace(capability=lambda _: None))


def device():
    return {"X-Feedback-Device": str(uuid4())}


def due_now(ledger):
    with ledger._tx() as db:
        db.execute(text("UPDATE feedback_inbox SET due=now()"))


def test_inbox_originals_privacy_and_replay(ledger):
    app = FastAPI()
    app.include_router(runtime(ledger).router)
    client = TestClient(app)
    headers = device()
    assert client.get(URL).status_code == 403
    assert client.get(URL, headers=headers).json() == []
    payload = dict(command=str(uuid4()), description="  原文\n多行 ", images=[PNG, PNG])
    first = client.post(URL, headers=headers, json=payload)
    assert first.status_code == 200
    assert client.post(URL, headers=headers, json=payload).json() == first.json()
    payload["description"] = "不同"
    assert client.post(URL, headers=headers, json=payload).status_code == 409
    row, = client.get(URL, headers=headers).json()
    assert (row["description"], row["count"], row["status"]) == ("  原文\n多行 ", 2, "pending")
    assert client.get(URL, headers=device()).json() == []
    path = f"{URL}/{row['id']}/images/"
    image = client.get(path + "1", headers=headers)
    assert image.content == base64.b64decode(PNG)
    assert "no-store" in image.headers["cache-control"]
    assert client.get(path + "1", headers=device()).status_code == 404
    assert client.get(path + "2", headers=headers).status_code == 404
    assert client.post(URL, headers=headers, json=dict(command=str(uuid4()), images=[PNG])).is_success


def test_no_implicit_context_or_secrets(ledger):
    app = FastAPI()
    app.include_router(runtime(ledger).router)
    client = TestClient(app)
    headers = device()
    for bad in [dict(description=" "), dict(images=[PNG] * 7), dict(images=["bm90LWFuLWltYWdl"]),
                dict(description="password=private-test"), dict(description="hi", logs="private-test"),
                dict(description="hi", messages=["private-test"])]:
        response = client.post(URL, headers=headers, json=dict(command=str(uuid4()), **bad))
        assert response.status_code == 422 and "private-test" not in response.text
    assert client.get(URL, headers=headers).json() == []


def test_racing_submissions_and_recovery(ledger):
    store = FeedbackStore(ledger)
    key = uuid4()
    with ThreadPoolExecutor(4) as pool:
        ids = list(pool.map(lambda _: store.accept("a", key, "test", [], []), range(4)))
    assert len(set(ids)) == 1
    first = store.claim(None)
    assert not store.claim(None)
    due_now(ledger)
    second = FeedbackStore(ledger).claim(None)
    assert second["id"] == first["id"] and second["lease"] != first["lease"]
    assert not store.finish(first, failed=True)
    assert store.finish(second, analysis=RESULT, status="processing")
    assert store.claim(None) is None
    assert store.claim("team/pivot")["analysis"] == RESULT
    due_now(ledger)
    assert not store.claim("team/different")


async def test_analysis_respects_image_capability():
    job = dict(images=[base64.b64decode(PNG)], media=["image/png"], description="")
    seen = []

    async def stream(system, messages, tools):
        assert not tools and len(messages) == 1
        seen.append(messages[0]["content"])
        yield StreamEvent(kind="text_delta", text=json.dumps(RESULT))
        yield StreamEvent(kind="message_end", stop_reason="end_turn")

    assert (await analyze(job, stream, False)).actual == "未说明"
    assert not seen
    job["description"] = "保存"
    await analyze(job, stream, False)
    assert PNG not in str(seen)
    await analyze(job, stream, True)
    assert seen[-1][-1]["source"]["data"] == PNG


async def test_ai_retry_and_lost_post_response(ledger, caplog):
    worker = runtime(ledger, "team/pivot")
    worker.store.accept("a", uuid4(), "保存\n![test](https://example.invalid)", [base64.b64decode(PNG)], ["image/png"])
    calls = []
    remote = []

    async def stream(*args):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("private-test")
        yield StreamEvent(kind="text_delta", text=json.dumps(RESULT))
        yield StreamEvent(kind="message_end", stop_reason="end_turn")

    async def request(path, payload=None):
        if path == "repos/team/pivot":
            return dict(private=True, visibility="private", has_issues=True, full_name="team/pivot")
        if payload:
            assert PNG not in str(payload) and "    ![test]" in payload["body"]
            remote.append(dict(number=8, labels=[], state="open", **payload))
            raise TimeoutError
        return remote if "?" in path else remote[0]

    worker.stream = stream
    assert await worker.step()
    assert not await worker.step()
    assert worker.store.history("a", 0)[0]["retrying"]
    assert "private-test" not in caplog.text
    due_now(ledger)
    assert await worker.step()
    assert worker.store.history("a", 0)[0]["title"] == RESULT["title"]
    for expected, state, labels in [
        ("processing", "open", []), ("verifying", "open", [{"name": "待验证"}]),
        ("resolved", "closed", []), ("processing", "open", []),
    ]:
        if remote:
            remote[0].update(state=state, labels=labels)
        due_now(ledger)
        assert await worker.step(lambda j: sync(j, request))
        assert worker.store.history("a", 0)[0]["status"] == expected
    assert worker.store.history("a", 0)[0]["issue"] == 8
    assert len(calls) == 2 and len(remote) == 1


async def test_public_destination_refused():
    async def request(path):
        assert path == "repos/team/pivot"
        return dict(private=False, visibility="public")
    with pytest.raises(ValueError):
        await sync(dict(destination="team/pivot"), request)


def test_composition_and_immediate_receipt(database, tmp_path):
    cfg = AppSettings(tmp_path, database, "", "", "", "", True)
    app = create_app(cfg)
    headers = device()
    with TestClient(app) as client:
        result = client.post(URL, headers=headers, json=dict(command=str(uuid4()), description="保存卡住"))
        assert result.status_code == 200
    with TestClient(create_app(cfg)) as client:
        row, = client.get(URL, headers=headers).json()
        assert row["id"] == result.json()["id"]

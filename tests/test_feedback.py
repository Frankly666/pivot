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
from pivot_app.feedback.github import render, sync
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
    with pytest.raises(ValueError):
        render(dict(id=uuid4(), description="password=private-test", media=[], analysis=None))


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


async def test_publish_bypasses_ai_and_recovers_lost_post(ledger, caplog):
    worker = runtime(ledger, "team/pivot")
    feedback_id = worker.store.accept(
        "a", uuid4(), "保存\n![test](https://example.invalid)", [base64.b64decode(PNG)], ["image/png"])
    calls = []
    remote = []

    async def stream(*args):
        calls.append(1)
        raise AssertionError("model must not block publishing")

    async def request(path, payload=None):
        if path == "repos/team/pivot":
            return dict(private=True, visibility="private", has_issues=True, full_name="team/pivot")
        if payload:
            body = payload["body"]
            assert payload["title"] == "[Pivot2] 用户反馈"
            assert body.startswith(f"<!-- pivot-feedback:{feedback_id} -->")
            assert "## 混元整理" not in body
            assert "    保存\n    ![test](https://example.invalid)" in body
            assert f"本地反馈编号 `{feedback_id}`" in body and "原图 1 张" in body
            assert PNG not in str(payload)
            remote.append(dict(number=8, labels=[], state="open", **payload))
            raise TimeoutError("private-test")
        return remote if "?" in path else remote[0]

    publish = lambda job: sync(job, request)
    worker.stream = stream
    assert await worker.step(publish)
    assert not await worker.step(publish)
    assert worker.store.history("a", 0)[0]["retrying"]
    assert "private-test" not in caplog.text
    due_now(ledger)
    assert await worker.step(publish)
    row = worker.store.history("a", 0)[0]
    assert row["title"] is None and row["issue"] == 8 and row["status"] == "processing"
    for expected, state, labels in [
        ("processing", "open", []), ("verifying", "open", [{"name": "待验证"}]),
        ("resolved", "closed", []), ("processing", "open", []),
    ]:
        if remote:
            remote[0].update(state=state, labels=labels)
        due_now(ledger)
        assert await worker.step(publish)
        assert worker.store.history("a", 0)[0]["status"] == expected
    assert worker.store.history("a", 0)[0]["issue"] == 8
    assert calls == [] and len(remote) == 1


async def test_ai_analysis_retries_when_publishing_is_disabled(ledger, caplog):
    worker = runtime(ledger)
    worker.store.accept("a", uuid4(), "保存", [], [])
    calls = []

    async def stream(*args):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("private-test")
        yield StreamEvent(kind="text_delta", text=json.dumps(RESULT))
        yield StreamEvent(kind="message_end", stop_reason="end_turn")

    worker.stream = stream
    assert await worker.step()
    assert worker.store.history("a", 0)[0]["retrying"]
    assert "private-test" not in caplog.text
    due_now(ledger)
    assert await worker.step()
    assert worker.store.history("a", 0)[0]["title"] == RESULT["title"]
    assert len(calls) == 2


async def test_existing_analysis_keeps_full_issue_format(ledger):
    analyzer = runtime(ledger)
    feedback_id = analyzer.store.accept("a", uuid4(), "保存后无响应", [], [])

    async def stream(*args):
        yield StreamEvent(kind="text_delta", text=json.dumps(RESULT))
        yield StreamEvent(kind="message_end", stop_reason="end_turn")

    analyzer.stream = stream
    assert await analyzer.step()
    due_now(ledger)
    publisher = runtime(ledger, "team/pivot")
    remote = []
    posted = []

    async def request(path, payload=None):
        if path == "repos/team/pivot":
            return dict(private=True, visibility="private", has_issues=True, full_name="team/pivot")
        if payload:
            posted.append(payload)
            remote.append(dict(number=9, labels=[], state="open", **payload))
            return remote[0]
        return remote if "?" in path else remote[0]

    assert await publisher.step(lambda job: sync(job, request))
    assert len(posted) == 1
    payload = posted[0]
    assert payload["title"] == "[Pivot2] 保存无响应"
    assert payload["body"].startswith(f"<!-- pivot-feedback:{feedback_id} -->")
    assert "## 混元整理（待核实）" in payload["body"] and "### 分类" in payload["body"]
    assert "## 原始描述" in payload["body"]
    assert publisher.store.history("a", 0)[0]["issue"] == 9


async def test_published_feedback_locks_destination_before_creating_issue(ledger):
    worker = runtime(ledger, "team/pivot")
    worker.store.accept("a", uuid4(), "原文", [], [])
    remote = []

    async def request(path, payload=None):
        if path == "repos/team/pivot":
            return dict(private=True, visibility="private", has_issues=True, full_name="team/pivot")
        if payload:
            remote.append(dict(number=7, labels=[], state="open", **payload))
            return remote[0]
        return remote if "?" in path else remote[0]

    assert await worker.step(lambda job: sync(job, request))
    with ledger.readonly() as db:
        assert db.scalar(text("SELECT destination FROM feedback_inbox")) == "team/pivot"
    assert len(remote) == 1
    due_now(ledger)
    other = runtime(ledger, "team/other")

    async def unexpected(*args, **kwargs):
        raise AssertionError("locked destination was redirected")

    assert not await other.step(unexpected)


async def test_failed_publish_keeps_claimed_destination(ledger):
    worker = runtime(ledger, "team/pivot")
    worker.store.accept("a", uuid4(), "原文", [], [])

    async def unavailable(job):
        raise RuntimeError("unavailable")

    assert await worker.step(unavailable)
    with ledger.readonly() as db:
        row = db.execute(text(
            "SELECT destination, issue, failures FROM feedback_inbox"
        )).mappings().one()
    assert (row["destination"], row["issue"], row["failures"]) == ("team/pivot", None, 1)
    due_now(ledger)
    other = runtime(ledger, "team/other")

    async def unexpected(*args, **kwargs):
        raise AssertionError("locked destination was redirected")

    assert not await other.step(unexpected)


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

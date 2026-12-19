import asyncio
import base64
import json
import threading
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from time import monotonic, sleep
from types import SimpleNamespace
from uuid import UUID, uuid4

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text

import pivot_app.feedback.github as feedback_github
import pivot_app.feedback.runtime as feedback_runtime
from pivot_ai.types import StreamEvent
from pivot_app.feedback.analysis import analyze
from pivot_app.feedback.github import GitHubError, LeaseLost, render, sync
from pivot_app.feedback.runtime import Feedback, retry_delay
from pivot_app.main import create_app
from pivot_app.settings import AppSettings
from pivot_ledger import Ledger
from pivot_ledger.feedback import FeedbackStore
from pivot_ledger.feedback_schema import ensure_inbox

URL = "/api/v1/user/feedback"
PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
RESULT = dict(title="保存无响应", category="功能异常", summary="点击保存无响应", actual="无响应",
              expected="未说明", investigation="建议检查保存按钮事件")
OLD_SCHEMA = """
CREATE TABLE feedback_inbox (
    id uuid PRIMARY KEY, owner varchar(64) NOT NULL, command uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(), fingerprint varchar(64) NOT NULL,
    description text NOT NULL, images bytea[] NOT NULL, media text[] NOT NULL,
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending','processing','verifying','resolved')),
    analysis jsonb, destination text, issue bigint,
    due timestamptz NOT NULL DEFAULT now(), lease uuid, failures int NOT NULL DEFAULT 0,
    UNIQUE (owner, command), UNIQUE (destination, issue),
    CHECK (cardinality(images)=cardinality(media) AND cardinality(media)<=6)
)
"""


@pytest.fixture()
def ledger(database):
    instance = Ledger(database)
    yield instance
    instance.dispose()


def runtime(ledger, repo=""):
    settings = SimpleNamespace(feedback_repository=repo, feedback_publish=bool(repo), use_fake_router=True)
    return Feedback(ledger, settings, SimpleNamespace(capability=lambda _: None))


def disabled_runtime(ledger):
    settings = SimpleNamespace(feedback_repository="team/pivot", feedback_publish=False, use_fake_router=True)
    return Feedback(ledger, settings, SimpleNamespace(capability=lambda _: None))


def device():
    return {"X-Feedback-Device": str(uuid4())}


def due_now(ledger):
    with ledger._tx() as db:
        db.execute(text("UPDATE feedback_inbox SET due=now()"))


def stream_ok(calls=None):
    async def stream(*args):
        if calls is not None:
            calls.append(1)
        yield StreamEvent(kind="text_delta", text=json.dumps(RESULT))
        yield StreamEvent(kind="message_end", stop_reason="end_turn")
    return stream


def repo_info(repo="team/pivot"):
    return dict(private=True, visibility="private", has_issues=True, full_name=repo)


async def make_analyzed(worker, ledger, description="保存后无响应", images=None, types=None):
    worker.store.accept("a", uuid4(), description, images or [], types or [])
    worker.stream = stream_ok()
    assert await worker.step()
    due_now(ledger)


async def wait_pending(worker, timeout=2.0):
    deadline = asyncio.get_running_loop().time() + timeout
    while worker._pending_tasks and asyncio.get_running_loop().time() < deadline:
        await asyncio.sleep(0.01)
    assert not worker._pending_tasks


async def wait_thread_event(event, timeout=1.0):
    deadline = asyncio.get_running_loop().time() + timeout
    while not event.is_set() and asyncio.get_running_loop().time() < deadline:
        await asyncio.sleep(0.01)
    assert event.is_set()


def record_release(worker):
    calls = []
    original = worker.store.release

    def release(job):
        calls.append(dict(job))
        return original(job)

    worker.store.release = release
    return calls


def record_release_claim(worker):
    calls = []
    original = worker.store.release_claim

    def release_claim(token):
        calls.append(token)
        return original(token)

    worker.store.release_claim = release_claim
    return calls


def feedback_row(ledger):
    with ledger.readonly() as db:
        return db.execute(text("""
            SELECT id, lease, analysis, destination, post_uncertain, issue, status,
                failures, reason_code
            FROM feedback_inbox
        """)).mappings().one()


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
    assert (row["reason_code"], row["publish_stage"], row["post_uncertain"]) == (None, "analysis", False)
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
    with ledger.readonly() as db:
        assert db.scalar(text("SELECT migration_version FROM feedback_inbox")) == 2
    first = store.claim(None)
    assert not store.claim(None)
    due_now(ledger)
    assert FeedbackStore(ledger).claim(None) is None
    stale = dict(first)
    assert store.finish(first, failed=True) == 1
    due_now(ledger)
    second = FeedbackStore(ledger).claim(None)
    assert second["id"] == first["id"] and second["lease"] != first["lease"]
    assert not store.finish(stale, analysis=RESULT, status="processing")
    assert store.finish(second, analysis=RESULT, status="processing") == 1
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


async def test_publish_requires_analysis_then_recovers_lost_post(ledger, caplog):
    worker = runtime(ledger, "team/pivot")
    feedback_id = worker.store.accept(
        "a", uuid4(), "保存\n![test](https://example.invalid)", [base64.b64decode(PNG)], ["image/png"])
    calls = []
    worker.stream = stream_ok(calls)
    remote, posted = [], []

    async def request(path, payload=None):
        if path == "repos/team/pivot":
            return repo_info()
        if payload:
            posted.append(1)
            body = payload["body"]
            assert payload["title"] == f"[Pivot2] {RESULT['title']}"
            assert body.startswith(f"<!-- pivot-feedback:{feedback_id} -->")
            assert "## 混元整理（待核实）" in body
            assert "    保存\n    ![test](https://example.invalid)" in body
            assert f"本地反馈编号 `{feedback_id}`" in body and "原图 1 张" in body
            assert PNG not in str(payload)
            remote.append(dict(number=8, labels=[], state="open", **payload))
            raise TimeoutError("private-test")
        return list(remote) if "?" in path else remote[0]

    publish = lambda job: sync(job, request)
    assert await worker.step(publish)
    row = worker.store.history("a", 0)[0]
    assert row["title"] == RESULT["title"] and row["issue"] is None and posted == []
    due_now(ledger)
    assert await worker.step(publish)
    assert posted == [1]
    row = worker.store.history("a", 0)[0]
    assert row["issue"] is None and row["post_uncertain"] is True
    assert row["reason_code"] == "github_timeout" and row["title"] == RESULT["title"]
    assert "private-test" not in caplog.text
    assert not await worker.step(publish)
    due_now(ledger)
    later = runtime(ledger, "team/pivot")
    later_calls = []

    async def later_stream(*args):
        later_calls.append(1)
        raise AssertionError("analysis must not rerun")
        yield StreamEvent(kind="text_delta", text="")

    later.stream = later_stream
    assert await later.step(lambda job: sync(job, request))
    row = later.store.history("a", 0)[0]
    assert row["title"] == RESULT["title"] and row["issue"] == 8
    assert row["status"] == "processing" and row["post_uncertain"] is False
    assert row["reason_code"] is None and later_calls == []
    assert posted == [1] and len(remote) == 1 and calls == [1]
    for expected, state, labels in [
        ("verifying", "open", [{"name": "待验证"}]),
        ("resolved", "closed", []),
        ("processing", "open", []),
    ]:
        remote[0].update(state=state, labels=labels)
        due_now(ledger)
        assert await later.step(lambda job: sync(job, request))
        assert later.store.history("a", 0)[0]["status"] == expected
    assert later.store.history("a", 0)[0]["issue"] == 8
    assert posted == [1] and len(remote) == 1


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
    with ledger.readonly() as db:
        assert db.scalar(text("SELECT analysis->>'analysis_source' FROM feedback_inbox")) == "model"


async def test_publish_disabled_analysis_makes_zero_remote_calls(ledger):
    worker = disabled_runtime(ledger)
    calls = []
    worker.stream = stream_ok(calls)
    worker.store.accept("a", uuid4(), "保存", [], [])

    async def unexpected(*args, **kwargs):
        raise AssertionError("no remote GitHub call while publishing is disabled")

    assert await worker.step(unexpected)
    row = worker.store.history("a", 0)[0]
    assert row["title"] == RESULT["title"] and row["status"] == "processing"
    assert row["publish_stage"] == "local" and row["issue"] is None
    assert not await worker.step(unexpected)
    assert len(calls) == 1


async def test_publish_enabled_without_login_still_forms_analysis(ledger, caplog):
    worker = runtime(ledger, "team/pivot")
    calls = []
    worker.stream = stream_ok(calls)
    worker.store.accept("a", uuid4(), "保存", [], [])

    async def unexpected(*args, **kwargs):
        raise AssertionError("analysis must not wait for GitHub")

    assert await worker.step(unexpected)
    that = worker.store.history("a", 0)[0]
    assert that["title"] == RESULT["title"] and that["issue"] is None
    due_now(ledger)

    async def unauthorized(path, payload=None):
        raise GitHubError("github_auth")

    assert await worker.step(lambda job: sync(job, unauthorized))
    row = worker.store.history("a", 0)[0]
    assert row["title"] == RESULT["title"] and row["issue"] is None
    assert row["status"] == "processing" and row["reason_code"] == "github_auth"
    assert row["publish_stage"] == "local" and row["post_uncertain"] is False
    with ledger.readonly() as db:
        wait = db.scalar(text("SELECT extract(epoch from (due-now())) FROM feedback_inbox"))
    assert 3500 <= wait <= 3610
    assert "private-test" not in caplog.text
    due_now(ledger)
    assert await worker.step(lambda job: sync(job, unauthorized))
    assert len(calls) == 1


async def test_model_failure_falls_back_to_explicit_local_summary(ledger, caplog):
    worker = runtime(ledger)
    worker.store.accept("a", uuid4(), "原文内容", [], [])
    calls = []

    async def failing(*args):
        calls.append(1)
        raise RuntimeError("private-test")
        yield StreamEvent(kind="text_delta", text="")

    worker.stream = failing
    for _ in range(2):
        assert await worker.step()
        assert worker.store.history("a", 0)[0]["retrying"] is True
        due_now(ledger)
    assert await worker.step()
    assert len(calls) == 3
    row = worker.store.history("a", 0)[0]
    assert row["title"] == "非模型整理（待核实）"
    assert row["retrying"] is False and row["reason_code"] == "analysis_fallback"
    assert row["publish_stage"] == "local"
    with ledger.readonly() as db:
        analysis = db.scalar(text("SELECT analysis FROM feedback_inbox"))
    assert "原文内容" in analysis["summary"] and "截图 0 张" in analysis["summary"]
    assert "待人工核实" in analysis["summary"]
    assert "private-test" not in caplog.text
    assert not await worker.step()


async def test_analysis_timeout_falls_back_on_third_attempt(ledger, monkeypatch):
    monkeypatch.setattr(feedback_runtime, "ANALYSIS_TIMEOUT", 0.02)
    worker = runtime(ledger)
    worker.store.accept("a", uuid4(), "超时原文", [], [])
    calls = []

    async def hanging(*args):
        calls.append(1)
        await asyncio.Event().wait()
        yield StreamEvent(kind="text_delta", text="")

    worker.stream = hanging
    for expected in (1, 2):
        assert await worker.step()
        row = worker.store.history("a", 0)[0]
        assert row["retrying"] is True and row["title"] is None
        with ledger.readonly() as db:
            assert db.scalar(text("SELECT failures FROM feedback_inbox")) == expected
        due_now(ledger)
    assert await worker.step()
    assert len(calls) == 3
    row = worker.store.history("a", 0)[0]
    assert row["title"] == "非模型整理（待核实）"
    assert row["retrying"] is False and row["reason_code"] == "analysis_fallback"
    with ledger.readonly() as db:
        analysis = db.scalar(text("SELECT analysis FROM feedback_inbox"))
    assert analysis["analysis_source"] == "fallback"
    assert "超时原文" in analysis["summary"] and "截图 0 张" in analysis["summary"]


async def test_explicit_timeout_and_model_errors_share_fallback_counter(ledger, monkeypatch):
    monkeypatch.setattr(feedback_runtime, "ANALYSIS_TIMEOUT", 0.02)
    worker = runtime(ledger)
    worker.store.accept("a", uuid4(), "混合失败原文", [], [])
    calls = []

    async def mixed(*args):
        calls.append(1)
        if len(calls) == 1:
            raise TimeoutError("private-test")
        if len(calls) == 2:
            raise RuntimeError("private-test")
        await asyncio.Event().wait()
        yield StreamEvent(kind="text_delta", text="")

    worker.stream = mixed
    for _ in range(2):
        assert await worker.step()
        due_now(ledger)
    assert await worker.step()
    assert len(calls) == 3
    row = worker.store.history("a", 0)[0]
    assert row["title"] == "非模型整理（待核实）"
    assert row["reason_code"] == "analysis_fallback" and row["retrying"] is False


async def test_analysis_cancellation_does_not_trigger_fallback(ledger):
    worker = runtime(ledger)
    worker.store.accept("a", uuid4(), "取消原文", [], [])

    async def failing(*args):
        raise RuntimeError("private-test")
        yield StreamEvent(kind="text_delta", text="")

    worker.stream = failing
    for _ in range(2):
        assert await worker.step()
        due_now(ledger)
    started = asyncio.Event()
    cleaned = asyncio.Event()

    async def hanging(*args):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            await asyncio.sleep(0.02)
            cleaned.set()
        yield StreamEvent(kind="text_delta", text="")

    worker.stream = hanging
    task = asyncio.create_task(worker.step())
    await asyncio.wait_for(started.wait(), timeout=1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert cleaned.is_set()
    with ledger.readonly() as db:
        row = db.execute(text("""
            SELECT analysis, failures, status, lease FROM feedback_inbox
        """)).mappings().one()
    assert row["analysis"] is None and row["failures"] == 2 and row["status"] == "pending"
    assert row["lease"] is None
    due_now(ledger)
    worker.stream = failing
    assert await worker.step()
    row = worker.store.history("a", 0)[0]
    assert row["title"] == "非模型整理（待核实）"
    assert row["reason_code"] == "analysis_fallback"


async def test_rate_limit_and_timeout_backoff_are_safe(ledger, caplog):
    worker = runtime(ledger, "team/pivot")
    await make_analyzed(worker, ledger)

    async def limited(path, payload=None):
        raise GitHubError("github_rate_limit", retry_after=120)

    assert await worker.step(lambda job: sync(job, limited))
    with ledger.readonly() as db:
        row = db.execute(text("""
            SELECT reason_code, post_uncertain, failures, extract(epoch from (due-now())) AS wait
            FROM feedback_inbox
        """)).mappings().one()
    assert row["reason_code"] == "github_rate_limit" and row["post_uncertain"] is False
    assert row["failures"] == 1 and 115 <= row["wait"] <= 125
    due_now(ledger)

    async def timed_out(path, payload=None):
        if path == "repos/team/pivot":
            return repo_info()
        if payload:
            raise TimeoutError("private-test")
        return []

    assert await worker.step(lambda job: sync(job, timed_out))
    with ledger.readonly() as db:
        row = db.execute(text("""
            SELECT reason_code, post_uncertain, failures, extract(epoch from (due-now())) AS wait
            FROM feedback_inbox
        """)).mappings().one()
    assert row["reason_code"] == "github_timeout" and row["post_uncertain"] is True
    assert row["failures"] == 2
    assert 29 <= row["wait"] <= 40
    assert "private-test" not in caplog.text
    assert 15 <= retry_delay(0) <= 19
    for _ in range(20):
        assert 15 <= retry_delay(8) <= 3600


async def test_unknown_error_is_not_labeled_as_not_logged_in(ledger, caplog):
    worker = runtime(ledger, "team/pivot")
    await make_analyzed(worker, ledger)

    async def broken(path, payload=None):
        raise RuntimeError("stderr token=private-test")

    assert await worker.step(lambda job: sync(job, broken))
    row = worker.store.history("a", 0)[0]
    assert row["reason_code"] == "github_unknown"
    assert row["post_uncertain"] is False and row["issue"] is None
    assert "private-test" not in caplog.text and "private-test" not in str(row)


async def test_public_repository_is_refused_and_paused(ledger):
    worker = runtime(ledger, "team/pivot")
    await make_analyzed(worker, ledger)

    async def public(path, payload=None):
        assert path == "repos/team/pivot"
        return dict(private=False, visibility="public")

    assert await worker.step(lambda job: sync(job, public))
    row = worker.store.history("a", 0)[0]
    assert row["reason_code"] == "github_repo"
    assert row["post_uncertain"] is False and row["issue"] is None


async def test_concurrent_claims_and_expired_lease_cannot_double_post(ledger):
    worker = runtime(ledger, "team/pivot")
    await make_analyzed(worker, ledger)
    with ThreadPoolExecutor(4) as pool:
        jobs = list(pool.map(lambda _: FeedbackStore(ledger).claim("team/pivot"), range(4)))
    claimed = [job for job in jobs if job]
    assert len(claimed) == 1
    first = claimed[0]
    due_now(ledger)
    assert FeedbackStore(ledger).claim("team/pivot") is None
    assert worker.store.finish(first, failed=True) == 1
    due_now(ledger)
    posts = []

    async def request(path, payload=None):
        if path == "repos/team/pivot":
            return repo_info()
        if payload:
            posts.append(payload)
            return dict(number=5, labels=[], state="open", **payload)
        return []

    assert await worker.step(lambda job: sync(job, request))
    assert len(posts) == 1
    row = worker.store.history("a", 0)[0]
    assert row["issue"] == 5 and row["post_uncertain"] is False


@pytest.mark.parametrize(
    ("post_error", "reason_code"),
    [
        (TimeoutError("private-test"), "github_timeout"),
        (GitHubError("github_auth"), "github_auth"),
        (GitHubError("github_repo"), "github_repo"),
        (GitHubError("github_rate_limit", retry_after=120), "github_rate_limit"),
    ],
)
async def test_uncertain_issue_reconciles_only_without_reposting(ledger, post_error, reason_code):
    worker = runtime(ledger, "team/pivot")
    feedback_id = worker.store.accept("a", uuid4(), "原文", [], [])
    worker.stream = stream_ok()
    posts, visible = [], []

    async def request(path, payload=None):
        if path == "repos/team/pivot":
            return repo_info()
        if payload:
            posts.append(payload)
            raise post_error
        return list(visible) if "?" in path else visible[0]

    publish = lambda job: sync(job, request)
    assert await worker.step(publish)
    due_now(ledger)
    assert await worker.step(publish)
    assert len(posts) == 1
    row = worker.store.history("a", 0)[0]
    assert row["post_uncertain"] is True and row["issue"] is None
    assert row["reason_code"] == reason_code
    due_now(ledger)
    assert await worker.step(publish)
    row = worker.store.history("a", 0)[0]
    assert row["post_uncertain"] is True and row["issue"] is None
    assert row["reason_code"] == "reconcile_pending" and row["publish_stage"] == "reconcile"
    assert len(posts) == 1
    marker = f"<!-- pivot-feedback:{feedback_id} -->"
    body = f"{marker}\n\nold body"
    visible[:] = [dict(number=1, labels=[], state="closed", body=body),
                  dict(number=2, labels=[], state="open", body=body)]
    due_now(ledger)
    assert await worker.step(publish)
    row = worker.store.history("a", 0)[0]
    assert row["issue"] is None and row["post_uncertain"] is True and len(posts) == 1
    assert row["reason_code"] == "reconcile_pending"
    visible[:] = [dict(number=2, labels=[], state="closed", state_reason="completed", body=body)]
    due_now(ledger)
    assert await worker.step(publish)
    row = worker.store.history("a", 0)[0]
    assert row["issue"] == 2 and row["status"] == "resolved"
    assert row["post_uncertain"] is False and row["reason_code"] is None
    assert len(posts) == 1


@pytest.mark.parametrize(
    ("error", "reason_code"),
    [
        (GitHubError("github_auth"), "github_auth"),
        (GitHubError("github_repo"), "github_repo"),
        (GitHubError("github_rate_limit", retry_after=120), "github_rate_limit"),
        (GitHubError("github_unknown"), "github_unknown"),
        (GitHubError("github_timeout"), "github_timeout"),
        (TimeoutError("private-test"), "github_timeout"),
        (RuntimeError("private-test"), "github_unknown"),
    ],
)
async def test_failure_before_post_mark_does_not_set_uncertain(ledger, error, reason_code):
    worker = runtime(ledger, "team/pivot")
    await make_analyzed(worker, ledger)
    requests = []

    async def request(path, payload=None):
        requests.append((path, payload))
        raise error

    assert await worker.step(lambda job: sync(job, request))
    row = worker.store.history("a", 0)[0]
    assert row["post_uncertain"] is False and row["issue"] is None
    assert row["status"] == "processing" and row["reason_code"] == reason_code
    assert row["retrying"] is True
    assert requests == [("repos/team/pivot", None)]


@pytest.mark.parametrize(
    ("error", "reason_code", "failures", "delay"),
    [
        (GitHubError("github_auth"), "github_auth", 1, 3600),
        (GitHubError("github_repo"), "github_repo", 1, 3600),
        (GitHubError("github_rate_limit", retry_after=120), "github_rate_limit", 1, 120),
        (GitHubError("github_unknown"), "github_unknown", 1, None),
        (GitHubError("github_timeout"), "github_timeout", 1, None),
        (TimeoutError("private-test"), "github_timeout", 1, None),
        (RuntimeError("private-test"), "github_unknown", 1, None),
        (GitHubError("reconcile_pending"), "reconcile_pending", 0, 300),
    ],
)
async def test_post_mark_errors_preserve_uncertain_and_reconcile_only(
    ledger, error, reason_code, failures, delay
):
    worker = runtime(ledger, "team/pivot")
    await make_analyzed(worker, ledger)
    posts = []

    async def request(path, payload=None):
        if path == "repos/team/pivot":
            return repo_info()
        if payload:
            posts.append(payload)
            raise error
        return []

    publish = lambda job: sync(job, request)
    assert await worker.step(publish)
    with ledger.readonly() as db:
        saved = db.execute(text("""
            SELECT reason_code, post_uncertain, failures, issue, status,
                extract(epoch from (due-now())) AS wait
            FROM feedback_inbox
        """)).mappings().one()
    assert saved["post_uncertain"] is True and saved["issue"] is None
    assert saved["status"] == "processing" and saved["reason_code"] == reason_code
    assert saved["failures"] == failures
    if delay is None:
        assert 14 <= saved["wait"] <= 20
    else:
        assert delay - 5 <= saved["wait"] <= delay + 5
    assert len(posts) == 1

    due_now(ledger)
    assert await worker.step(publish)
    row = worker.store.history("a", 0)[0]
    assert row["post_uncertain"] is True and row["issue"] is None
    assert row["reason_code"] == "reconcile_pending" and len(posts) == 1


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
            return repo_info()
        if payload:
            posted.append(payload)
            remote.append(dict(number=9, labels=[], state="open", **payload))
            return remote[0]
        return list(remote) if "?" in path else remote[0]

    assert await publisher.step(lambda job: sync(job, request))
    assert len(posted) == 1
    payload = posted[0]
    assert payload["title"] == "[Pivot2] 保存无响应"
    assert payload["body"].startswith(f"<!-- pivot-feedback:{feedback_id} -->")
    assert "## 混元整理（待核实）" in payload["body"] and "### 分类" in payload["body"]
    assert "## 原始描述" in payload["body"]
    assert publisher.store.history("a", 0)[0]["issue"] == 9


async def test_fallback_analysis_issue_heading_is_not_labeled_model(ledger):
    worker = runtime(ledger, "team/pivot")
    worker.store.accept("a", uuid4(), "原文内容", [], [])

    async def failing(*args):
        raise RuntimeError("private-test")
        yield StreamEvent(kind="text_delta", text="")

    worker.stream = failing
    for _ in range(2):
        assert await worker.step()
        due_now(ledger)
    assert await worker.step()
    row = worker.store.history("a", 0)[0]
    assert row["title"] == "非模型整理（待核实）"
    assert row["reason_code"] == "analysis_fallback"
    remote, posted = [], []

    async def request(path, payload=None):
        if path == "repos/team/pivot":
            return repo_info()
        if payload:
            posted.append(payload)
            remote.append(dict(number=16, labels=[], state="open", **payload))
            return remote[0]
        return list(remote) if "?" in path else remote[0]

    assert await worker.step(lambda job: sync(job, request))
    assert len(posted) == 1
    assert posted[0]["title"] == "[Pivot2] 非模型整理（待核实）"
    assert "## 非模型整理（待核实）" in posted[0]["body"]
    assert "## 混元整理（待核实）" not in posted[0]["body"]
    assert worker.store.history("a", 0)[0]["issue"] == 16


def test_render_heading_reflects_analysis_source():
    job = dict(id=uuid4(), description="原文", media=[])
    model = dict(RESULT, analysis_source="model")
    rendered = render({**job, "analysis": model})
    assert "## 混元整理（待核实）" in rendered["body"]
    assert "## 非模型整理（待核实）" not in rendered["body"]
    legacy = render({**job, "analysis": RESULT})
    assert "## 混元整理（待核实）" in legacy["body"]
    fallback = dict(
        title="非模型整理（待核实）", category="其他",
        summary="模型整理未完成，以下仅据原文与图数待人工核实：原文：原文；截图 0 张。",
        actual="未说明", expected="未说明", investigation="请人工查看本地原文与原图。",
        analysis_source="fallback",
    )
    rendered = render({**job, "analysis": fallback})
    assert rendered["title"] == "[Pivot2] 非模型整理（待核实）"
    assert "## 非模型整理（待核实）" in rendered["body"]
    assert "## 混元整理（待核实）" not in rendered["body"]


async def test_backfill_analysis_preserves_existing_issue_status(ledger):
    worker = disabled_runtime(ledger)
    resolved_id = worker.store.accept("a", uuid4(), "已解决旧反馈", [], [])
    verifying_id = worker.store.accept("a", uuid4(), "待验证旧反馈", [], [])
    fresh_id = worker.store.accept("a", uuid4(), "新提交反馈", [], [])
    with ledger._tx() as db:
        db.execute(text("""
            UPDATE feedback_inbox SET status='resolved', issue=21, destination='team/pivot', due=now()
            WHERE id=:id
        """), dict(id=resolved_id))
        db.execute(text("""
            UPDATE feedback_inbox SET status='verifying', issue=22, destination='team/pivot', due=now()
            WHERE id=:id
        """), dict(id=verifying_id))
    worker.stream = stream_ok()
    while await worker.step():
        pass
    with ledger.readonly() as db:
        rows = {
            row["id"]: row for row in db.execute(text("""
                SELECT id, status, analysis, failures, reason_code, post_uncertain
                FROM feedback_inbox
            """)).mappings().all()
        }
    assert rows[resolved_id]["status"] == "resolved"
    assert rows[verifying_id]["status"] == "verifying"
    assert rows[fresh_id]["status"] == "processing"
    for row in rows.values():
        assert row["analysis"]["title"] == RESULT["title"]
        assert row["analysis"]["analysis_source"] == "model"
        assert row["failures"] == 0 and row["reason_code"] is None
        assert row["post_uncertain"] is False


async def test_backfill_fallback_analysis_preserves_resolved_status(ledger):
    worker = disabled_runtime(ledger)
    resolved_id = worker.store.accept("a", uuid4(), "已解决旧反馈", [], [])
    with ledger._tx() as db:
        db.execute(text("""
            UPDATE feedback_inbox SET status='resolved', issue=23, destination='team/pivot',
                post_uncertain=true, due=now()
            WHERE id=:id
        """), dict(id=resolved_id))

    async def failing(*args):
        raise RuntimeError("private-test")
        yield StreamEvent(kind="text_delta", text="")

    worker.stream = failing
    for _ in range(2):
        assert await worker.step()
        due_now(ledger)
    assert await worker.step()
    row = worker.store.history("a", 0)[0]
    assert row["id"] == resolved_id and row["status"] == "resolved"
    assert row["title"] == "非模型整理（待核实）"
    assert row["post_uncertain"] is True
    assert row["reason_code"] == "analysis_fallback" and row["retrying"] is False


async def test_backfill_analysis_preserves_uncertain_state_and_reason(ledger):
    worker = disabled_runtime(ledger)
    resolved_id = worker.store.accept("a", uuid4(), "待对账已解决旧反馈", [], [])
    verifying_id = worker.store.accept("a", uuid4(), "待验证旧反馈", [], [])
    with ledger._tx() as db:
        db.execute(text("""
            UPDATE feedback_inbox
            SET status='resolved', issue=24, destination='team/pivot',
                post_uncertain=true, reason_code='reconcile_pending', due=now()
            WHERE id=:id
        """), dict(id=resolved_id))
        db.execute(text("""
            UPDATE feedback_inbox
            SET status='verifying', issue=25, destination='team/pivot',
                post_uncertain=false, reason_code='github_timeout', due=now()
            WHERE id=:id
        """), dict(id=verifying_id))
    worker.stream = stream_ok()
    while await worker.step():
        pass
    with ledger.readonly() as db:
        rows = {
            row["id"]: row for row in db.execute(text("""
                SELECT id, status, post_uncertain, reason_code, analysis
                FROM feedback_inbox
            """)).mappings().all()
        }
    assert rows[resolved_id]["status"] == "resolved"
    assert rows[resolved_id]["post_uncertain"] is True
    assert rows[resolved_id]["reason_code"] == "reconcile_pending"
    assert rows[verifying_id]["status"] == "verifying"
    assert rows[verifying_id]["post_uncertain"] is False
    assert rows[verifying_id]["reason_code"] == "github_timeout"
    assert rows[resolved_id]["analysis"]["title"] == RESULT["title"]
    assert rows[verifying_id]["analysis"]["title"] == RESULT["title"]


async def test_existing_issue_without_destination_never_binds_or_publishes(ledger):
    worker = runtime(ledger, "team/pivot")
    row_id = worker.store.accept("a", uuid4(), "旧无目的仓反馈", [], [])
    with ledger._tx() as db:
        db.execute(text("""
            UPDATE feedback_inbox
            SET analysis=CAST(:analysis AS jsonb), issue=77, destination=NULL,
                status='verifying', due=now()
            WHERE id=:id
        """), dict(id=row_id, analysis=json.dumps(RESULT)))
    publish_calls, request_calls = [], []

    async def publish(job):
        publish_calls.append(job)
        return await sync(job, request)

    async def request(path, payload=None):
        request_calls.append((path, payload))
        raise AssertionError("unexpected GitHub call for unbound issue")

    assert not await worker.step(publish)
    due_now(ledger)
    assert not await worker.step(publish)
    assert publish_calls == [] and request_calls == []
    with ledger.readonly() as db:
        row = db.execute(text("""
            SELECT destination, issue, status, analysis, failures, lease
            FROM feedback_inbox WHERE id=:id
        """), dict(id=row_id)).mappings().one()
    assert row["destination"] is None and row["issue"] == 77
    assert row["status"] == "verifying" and row["analysis"] == RESULT
    assert row["failures"] == 0 and row["lease"] is None
    assert worker.store.claim("team/pivot") is None


async def test_existing_issue_without_destination_backfills_analysis_only(ledger):
    worker = runtime(ledger, "team/pivot")
    row_id = worker.store.accept("a", uuid4(), "待补分析旧反馈", [], [])
    with ledger._tx() as db:
        db.execute(text("""
            UPDATE feedback_inbox
            SET issue=78, destination=NULL, status='resolved', due=now()
            WHERE id=:id
        """), dict(id=row_id))
    worker.stream = stream_ok()
    publish_calls, request_calls = [], []

    async def publish(job):
        publish_calls.append(job)
        return await sync(job, request)

    async def request(path, payload=None):
        request_calls.append((path, payload))
        raise AssertionError("unexpected GitHub call for unbound issue")

    assert await worker.step(publish)
    with ledger.readonly() as db:
        row = db.execute(text("""
            SELECT destination, issue, status, analysis, failures, lease
            FROM feedback_inbox WHERE id=:id
        """), dict(id=row_id)).mappings().one()
    assert row["destination"] is None and row["issue"] == 78
    assert row["status"] == "resolved"
    assert row["analysis"]["title"] == RESULT["title"]
    assert row["failures"] == 0 and row["lease"] is None
    assert publish_calls == [] and request_calls == []
    due_now(ledger)
    assert not await worker.step(publish)
    assert publish_calls == [] and request_calls == []
    with ledger.readonly() as db:
        after = db.execute(text("""
            SELECT destination, issue, status FROM feedback_inbox WHERE id=:id
        """), dict(id=row_id)).mappings().one()
    assert (after["destination"], after["issue"], after["status"]) == (None, 78, "resolved")


async def test_bound_existing_issue_still_refreshes_status(ledger):
    worker = runtime(ledger, "team/pivot")
    row_id = worker.store.accept("a", uuid4(), "已绑定旧反馈", [], [])
    with ledger._tx() as db:
        db.execute(text("""
            UPDATE feedback_inbox
            SET analysis=CAST(:analysis AS jsonb), issue=79, destination='team/pivot',
                status='processing', due=now()
            WHERE id=:id
        """), dict(id=row_id, analysis=json.dumps(RESULT)))
    requests = []

    async def request(path, payload=None):
        requests.append((path, payload))
        if path == "repos/team/pivot":
            return repo_info()
        if path == "repos/team/pivot/issues/79":
            return dict(number=79, labels=[{"name": "待验证"}], state="open")
        raise AssertionError("unexpected GitHub request")

    assert await worker.step(lambda job: sync(job, request))
    assert [path for path, _ in requests] == ["repos/team/pivot", "repos/team/pivot/issues/79"]
    assert all(payload is None for _, payload in requests)
    row = worker.store.history("a", 0)[0]
    assert row["id"] == row_id and row["issue"] == 79 and row["status"] == "verifying"
    with ledger.readonly() as db:
        assert db.scalar(text("SELECT destination FROM feedback_inbox")) == "team/pivot"


async def test_published_feedback_locks_destination_before_creating_issue(ledger):
    worker = runtime(ledger, "team/pivot")
    await make_analyzed(worker, ledger, "原文")
    remote = []

    async def request(path, payload=None):
        if path == "repos/team/pivot":
            return repo_info()
        if payload:
            remote.append(dict(number=7, labels=[], state="open", **payload))
            return remote[0]
        return list(remote) if "?" in path else remote[0]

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
    await make_analyzed(worker, ledger, "原文")

    async def unavailable(job):
        raise RuntimeError("unavailable")

    assert await worker.step(unavailable)
    with ledger.readonly() as db:
        row = db.execute(text("""
            SELECT destination, issue, failures, analysis, reason_code, post_uncertain
            FROM feedback_inbox
        """)).mappings().one()
    assert (row["destination"], row["issue"], row["failures"]) == ("team/pivot", None, 1)
    assert row["analysis"]["title"] == RESULT["title"]
    assert row["reason_code"] == "github_unknown" and row["post_uncertain"] is False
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


async def test_mark_uncertain_requires_original_destination_and_live_lease(ledger):
    worker = runtime(ledger, "team/pivot")
    await make_analyzed(worker, ledger)
    first = worker.store.claim("team/pivot")
    assert first["destination"] == "team/pivot"
    due_now(ledger)
    assert not worker.store.mark_uncertain(dict(first, destination="team/other"))
    assert not worker.store.mark_uncertain(dict(first, lease=uuid4()))
    with ledger.readonly() as db:
        assert db.scalar(text("SELECT post_uncertain FROM feedback_inbox")) is False
    assert worker.store.mark_uncertain(first) is True
    assert worker.store.mark_uncertain(first) is False
    with ledger.readonly() as db:
        row = db.execute(text("""
            SELECT lease, post_uncertain, reason_code, destination
            FROM feedback_inbox
        """)).mappings().one()
    assert row["lease"] == first["lease"] and row["post_uncertain"] is True
    assert row["reason_code"] is None and row["destination"] == "team/pivot"
    assert worker.store.claim("team/pivot") is None
    assert worker.store.release(first) == 1
    with ledger._tx() as db:
        db.execute(text("""
            UPDATE feedback_inbox SET due=now()+interval '1 hour' WHERE id=:id
        """), dict(id=first["id"]))

    unanalyzed_id = worker.store.accept("a", uuid4(), "未分析", [], [])
    unanalyzed = worker.store.claim(None)
    assert unanalyzed["id"] == unanalyzed_id
    assert worker.store.mark_uncertain(unanalyzed) is False
    with ledger._tx() as db:
        db.execute(text("""
            UPDATE feedback_inbox SET analysis=CAST(:analysis AS jsonb), issue=55,
                destination='team/pivot', due=now()
            WHERE id=:id
        """), dict(id=unanalyzed_id, analysis=json.dumps(RESULT)))
    assert worker.store.release(unanalyzed) == 1
    bound = worker.store.claim("team/pivot")
    assert bound["id"] == unanalyzed_id and bound["issue"] == 55
    assert worker.store.mark_uncertain(bound) is False
    assert worker.store.release(bound) == 1


async def test_expired_original_lease_can_release_only_and_stale_token_cannot_overwrite(ledger):
    worker = runtime(ledger, "team/pivot")
    await make_analyzed(worker, ledger, "原文")
    first = worker.store.claim("team/pivot")
    due_now(ledger)
    assert worker.store.mark_uncertain(first) is True
    assert worker.store.claim("team/pivot") is None
    assert worker.store.release(first) == 1
    with ledger.readonly() as db:
        row = db.execute(text("""
            SELECT lease, analysis, destination, post_uncertain, status, failures, issue
            FROM feedback_inbox
        """)).mappings().one()
    assert row["lease"] is None and row["post_uncertain"] is True
    assert row["analysis"] == {**RESULT, "analysis_source": "model"}
    assert row["destination"] == "team/pivot"
    assert row["status"] == "processing" and row["failures"] == 0 and row["issue"] is None

    due_now(ledger)
    second = worker.store.claim("team/pivot")
    assert second["id"] == first["id"] and second["lease"] != first["lease"]
    assert second["post_uncertain"] is True
    assert worker.store.mark_uncertain(first) is False
    assert worker.store.finish(first, issue=88, status="resolved",
                               post_uncertain=False, failed=True) == 0
    assert worker.store.release(first) == 0
    with ledger.readonly() as db:
        row = db.execute(text("""
            SELECT lease, issue, status, post_uncertain, failures
            FROM feedback_inbox
        """)).mappings().one()
    assert row["lease"] == second["lease"] and row["issue"] is None
    assert row["status"] == "processing" and row["post_uncertain"] is True
    assert row["failures"] == 0

    due_now(ledger)
    assert worker.store.finish(second, issue=88, status="processing",
                               post_uncertain=False) == 1
    with ledger.readonly() as db:
        row = db.execute(text("""
            SELECT lease, issue, status, post_uncertain
            FROM feedback_inbox
        """)).mappings().one()
    assert row["lease"] is None and row["issue"] == 88
    assert row["status"] == "processing" and row["post_uncertain"] is False


async def test_proven_release_after_repo_switch_only_clears_lease(ledger):
    worker = runtime(ledger, "team/pivot")
    await make_analyzed(worker, ledger, "原文")
    job = worker.store.claim("team/pivot")
    assert job["destination"] == "team/pivot"
    with ledger._tx() as db:
        db.execute(text("""
            UPDATE feedback_inbox
            SET due=now()-interval '1 hour', failures=2, status='verifying'
            WHERE id=:id
        """), dict(id=job["id"]))
    assert worker.store.mark_uncertain(job) is True
    replacement = runtime(ledger, "team/other")
    assert worker.store.release(job) == 1
    with ledger.readonly() as db:
        row = db.execute(text("""
            SELECT lease, destination, analysis, post_uncertain, status, failures, issue, reason_code
            FROM feedback_inbox
        """)).mappings().one()
    assert row["lease"] is None and row["destination"] == "team/pivot"
    assert row["analysis"] == {**RESULT, "analysis_source": "model"}
    assert row["post_uncertain"] is True and row["status"] == "verifying"
    assert row["failures"] == 2 and row["issue"] is None and row["reason_code"] is None
    assert replacement.store.claim("team/other") is None


async def test_github_create_requires_guard_and_posts_once():
    job = dict(
        id=uuid4(), description="原文", media=[], analysis=RESULT,
        destination="team/pivot", created_at=datetime.now(timezone.utc),
        issue=None, post_uncertain=False,
    )
    calls = []

    async def request(path, payload=None):
        calls.append((path, payload))
        if path == "repos/team/pivot":
            return repo_info()
        if payload is not None:
            return dict(number=17, labels=[], state="open", **payload)
        return []

    with pytest.raises(LeaseLost):
        await sync(dict(job), request)
    assert not any(payload is not None for _, payload in calls)

    calls.clear()
    with pytest.raises(LeaseLost):
        await sync({**job, "_before_post": lambda: False}, request)
    assert not any(payload is not None for _, payload in calls)

    calls.clear()

    def broken():
        raise RuntimeError("guard failed")

    with pytest.raises(RuntimeError, match="guard failed"):
        await sync({**job, "_before_post": broken}, request)
    assert not any(payload is not None for _, payload in calls)

    calls.clear()
    confirmed = []

    async def confirm():
        confirmed.append(1)
        return True

    async def guarded_request(path, payload=None):
        if payload is not None:
            assert confirmed == [1]
        return await request(path, payload)

    issue, status = await sync({**job, "_before_post": confirm}, guarded_request)
    assert issue == 17 and status == "processing"
    assert confirmed == [1]
    assert len([payload for _, payload in calls if payload is not None]) == 1


async def test_uncertain_bound_issue_requires_original_marker():
    job = dict(
        id=uuid4(), description="原文", media=[], analysis=RESULT,
        destination="team/pivot", created_at=datetime.now(timezone.utc),
        issue=44, post_uncertain=True,
    )
    marker = f"<!-- pivot-feedback:{job['id']} -->"
    attempts = []

    async def request(path, payload=None):
        assert payload is None
        if path == "repos/team/pivot":
            return repo_info()
        return dict(number=44, labels=[], state="open", **attempts[-1])

    for body in (None, f"<!-- pivot-feedback:{uuid4()} -->"):
        attempts.append({} if body is None else {"body": body})
        with pytest.raises(GitHubError) as captured:
            await sync(dict(job), request)
        assert captured.value.code == "reconcile_pending"
    attempts.append({"body": f"{marker}\n\n正文"})
    issue, status = await sync(dict(job), request)
    assert issue == 44 and status == "processing"


async def test_gh_timeout_and_cancel_reap_process_without_retry(monkeypatch):
    class FakeProcess:
        def __init__(self, kill_error=None):
            self.returncode = None
            self.killed = 0
            self.waited = 0
            self.kill_error = kill_error

        async def communicate(self, _data):
            await asyncio.Event().wait()

        def kill(self):
            self.killed += 1
            if self.kill_error is not None:
                raise self.kill_error
            self.returncode = -9

        async def wait(self):
            await asyncio.sleep(0.01)
            self.waited += 1
            return self.returncode

    created = []
    proc = FakeProcess()

    async def spawn(*args, **kwargs):
        created.append(args)
        return proc

    monkeypatch.setattr(feedback_github.asyncio, "create_subprocess_exec", spawn)
    monkeypatch.setattr(feedback_github, "GH_TIMEOUT", 0.01)
    with pytest.raises(GitHubError) as captured:
        await feedback_github.gh("repos/team/pivot/issues", {"title": "x", "body": "y"})
    assert captured.value.code == "github_timeout"
    assert len(created) == 1 and proc.killed == 1 and proc.waited == 1

    created.clear()
    proc2 = FakeProcess()

    async def spawn2(*args, **kwargs):
        created.append(args)
        return proc2

    monkeypatch.setattr(feedback_github.asyncio, "create_subprocess_exec", spawn2)
    monkeypatch.setattr(feedback_github, "GH_TIMEOUT", 25)
    task = asyncio.create_task(
        feedback_github.gh("repos/team/pivot/issues", {"title": "x", "body": "y"})
    )
    await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert len(created) == 1 and proc2.killed == 1 and proc2.waited == 1

    created.clear()
    proc3 = FakeProcess(PermissionError("kill failed"))

    async def spawn3(*args, **kwargs):
        created.append(args)
        return proc3

    monkeypatch.setattr(feedback_github.asyncio, "create_subprocess_exec", spawn3)
    monkeypatch.setattr(feedback_github, "GH_TIMEOUT", 0.01)
    with pytest.raises(GitHubError) as captured:
        await feedback_github.gh("repos/team/pivot/issues", {"title": "x", "body": "y"})
    assert captured.value.code == "github_timeout"
    assert len(created) == 1 and proc3.killed == 1 and proc3.waited == 1


async def test_publish_timeout_preserves_uncertain_and_reconciles_only(ledger, monkeypatch):
    monkeypatch.setattr(feedback_runtime, "PUBLISH_TIMEOUT", 0.05)
    monkeypatch.setattr(feedback_runtime, "CLEANUP_TIMEOUT", 0.5)
    worker = runtime(ledger, "team/pivot")
    await make_analyzed(worker, ledger, "原文")
    posts = []

    async def request(path, payload=None):
        if path == "repos/team/pivot":
            return repo_info()
        if payload is not None:
            posts.append(payload)
            await asyncio.Event().wait()
        return []

    assert await worker.step(lambda job: sync(job, request))
    row = worker.store.history("a", 0)[0]
    assert row["issue"] is None and row["post_uncertain"] is True
    assert row["reason_code"] == "github_timeout" and row["retrying"] is True
    assert len(posts) == 1
    with ledger.readonly() as db:
        saved = db.execute(text("""
            SELECT lease, failures, destination FROM feedback_inbox
        """)).mappings().one()
    assert saved["lease"] is None and saved["failures"] == 1
    assert saved["destination"] == "team/pivot"

    due_now(ledger)
    other = runtime(ledger, "team/other")
    assert not await other.step(lambda job: sync(job, request))
    assert worker.store.history("a", 0)[0]["reason_code"] == "github_timeout"
    assert await worker.step(lambda job: sync(job, request))
    row = worker.store.history("a", 0)[0]
    assert row["issue"] is None and row["post_uncertain"] is True
    assert row["reason_code"] == "reconcile_pending" and row["publish_stage"] == "reconcile"
    assert len(posts) == 1


async def test_timeout_with_live_transport_keeps_lease_and_uncertain(ledger, monkeypatch):
    monkeypatch.setattr(feedback_runtime, "PUBLISH_TIMEOUT", 0.05)
    monkeypatch.setattr(feedback_runtime, "CLEANUP_TIMEOUT", 0.05)
    worker = runtime(ledger, "team/pivot")
    await make_analyzed(worker, ledger, "原文")
    releases = record_release(worker)
    live = asyncio.Event()
    release = asyncio.Event()
    posts = []

    async def request(path, payload=None):
        if path == "repos/team/pivot":
            return repo_info()
        if payload is not None:
            posts.append(payload)
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                live.set()
                await release.wait()
                return dict(number=9, labels=[], state="open", **payload)
        return []

    try:
        assert await worker.step(lambda job: sync(job, request))
        assert live.is_set() and len(posts) == 1
        row = feedback_row(ledger)
        assert row["lease"] is not None
        assert row["post_uncertain"] is True and row["issue"] is None
        assert row["status"] == "processing" and row["failures"] == 0
        assert row["destination"] == "team/pivot"
        await asyncio.sleep(0.03)
        assert feedback_row(ledger)["lease"] == row["lease"]
        release.set()
        await wait_pending(worker)
        after = feedback_row(ledger)
        assert after["lease"] is None
        assert after["post_uncertain"] is True and after["issue"] is None
        assert after["analysis"] == row["analysis"]
        assert after["status"] == "processing" and after["failures"] == 0
        assert after["destination"] == "team/pivot" and after["reason_code"] is None
        assert releases == [{"id": row["id"], "lease": row["lease"]}]
    finally:
        release.set()
        await wait_pending(worker)


async def test_cancel_after_mark_releases_only_lease_and_preserves_uncertain(ledger):
    worker = runtime(ledger, "team/pivot")
    await make_analyzed(worker, ledger, "原文")
    started = asyncio.Event()

    async def publish(job):
        await job["_before_post"]()
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            await asyncio.sleep(0.02)
            raise

    task = asyncio.create_task(worker.step(publish))
    await asyncio.wait_for(started.wait(), timeout=1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    with ledger.readonly() as db:
        row = db.execute(text("""
            SELECT lease, analysis, destination, post_uncertain, status, failures, issue
            FROM feedback_inbox
        """)).mappings().one()
    assert row["lease"] is None and row["post_uncertain"] is True
    assert row["analysis"] == {**RESULT, "analysis_source": "model"}
    assert row["destination"] == "team/pivot"
    assert row["status"] == "processing" and row["failures"] == 0 and row["issue"] is None

    due_now(ledger)
    posts = []

    async def request(path, payload=None):
        if path == "repos/team/pivot":
            return repo_info()
        if payload is not None:
            posts.append(payload)
        return []

    assert await worker.step(lambda job: sync(job, request))
    row = worker.store.history("a", 0)[0]
    assert row["post_uncertain"] is True and row["issue"] is None
    assert row["reason_code"] == "reconcile_pending" and posts == []


async def test_cancel_keeps_lease_when_analysis_stream_cleanup_pending(ledger, monkeypatch):
    monkeypatch.setattr(feedback_runtime, "CLEANUP_TIMEOUT", 0.05)
    worker = runtime(ledger)
    worker.store.accept("a", uuid4(), "悬挂原文", [], [])
    started = asyncio.Event()
    release = asyncio.Event()

    async def stuck(*args):
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            await release.wait()
        yield StreamEvent(kind="text_delta", text="")

    worker.stream = stuck
    task = asyncio.create_task(worker.step())
    await asyncio.wait_for(started.wait(), timeout=1)
    task.cancel()
    try:
        with pytest.raises(asyncio.CancelledError):
            await task
        with ledger.readonly() as db:
            row = db.execute(text("""
                SELECT lease, analysis, status, failures, post_uncertain
                FROM feedback_inbox
            """)).mappings().one()
        assert row["lease"] is not None
        assert row["analysis"] is None and row["status"] == "pending"
        assert row["failures"] == 0 and row["post_uncertain"] is False
    finally:
        release.set()
        await wait_pending(worker)
    row = feedback_row(ledger)
    assert row["lease"] is None
    assert row["analysis"] is None and row["status"] == "pending"
    assert row["failures"] == 0 and row["post_uncertain"] is False
    assert row["destination"] is None and row["issue"] is None


async def test_cancel_waits_for_stream_aclose_before_release(ledger, monkeypatch):
    monkeypatch.setattr(feedback_runtime, "CLEANUP_TIMEOUT", 0.05)
    worker = runtime(ledger)
    worker.store.accept("a", uuid4(), "收尾原文", [], [])
    closing = asyncio.Event()
    release = asyncio.Event()

    async def closing_stream(*args):
        try:
            yield StreamEvent(kind="error", error="stop")
        finally:
            closing.set()
            await release.wait()

    worker.stream = closing_stream
    task = asyncio.create_task(worker.step())
    await asyncio.wait_for(closing.wait(), timeout=1)
    task.cancel()
    try:
        with pytest.raises(asyncio.CancelledError):
            await task
        with ledger.readonly() as db:
            assert db.scalar(text("SELECT lease FROM feedback_inbox")) is not None
    finally:
        release.set()
        await wait_pending(worker)
    row = feedback_row(ledger)
    assert row["lease"] is None
    assert row["analysis"] is None and row["status"] == "pending"
    assert row["failures"] == 0 and row["post_uncertain"] is False
    assert row["destination"] is None and row["issue"] is None


async def test_late_claim_after_short_wait_releases_returned_lease(ledger, monkeypatch):
    monkeypatch.setattr(feedback_runtime, "CLEANUP_TIMEOUT", 0.02)
    worker = runtime(ledger, "team/pivot")
    worker.store.accept("a", uuid4(), "迟到领取原文", [], [])
    original_claim = worker.store.claim
    started, proceed = threading.Event(), threading.Event()
    claimed = []

    def delayed_claim(repo, token=None):
        started.set()
        assert proceed.wait(5)
        job = original_claim(repo, token)
        claimed.append(dict(job) if job else None)
        return job

    worker.store.claim = delayed_claim
    releases = record_release(worker)
    cleaned = record_release_claim(worker)
    task = asyncio.create_task(worker.step())
    await wait_thread_event(started)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, 1)
    assert worker._pending_tasks
    assert feedback_row(ledger)["lease"] is None
    proceed.set()
    await wait_pending(worker)
    job = claimed[0]
    assert job is not None
    assert releases == []
    assert cleaned == [job["lease"]]
    row = feedback_row(ledger)
    assert row["lease"] is None
    assert row["analysis"] is None and row["status"] == "pending"
    assert row["failures"] == 0 and row["post_uncertain"] is False
    assert row["destination"] is None and row["issue"] is None


@pytest.mark.parametrize("outcome", ["none", "error"])
async def test_late_claim_none_or_error_never_releases(ledger, monkeypatch, outcome):
    monkeypatch.setattr(feedback_runtime, "CLEANUP_TIMEOUT", 0.02)
    worker = runtime(ledger, "team/pivot")
    worker.store.accept("a", uuid4(), "迟到领取边界原文", [], [])
    if outcome == "none":
        with ledger._tx() as db:
            db.execute(text("UPDATE feedback_inbox SET due=now()+interval '1 hour'"))
    original_claim = worker.store.claim
    started, proceed = threading.Event(), threading.Event()
    tokens = []

    def delayed_claim(repo, token=None):
        started.set()
        assert proceed.wait(5)
        tokens.append(token)
        if outcome == "error":
            raise RuntimeError("private-test")
        return original_claim(repo, token)

    worker.store.claim = delayed_claim
    releases = record_release(worker)
    cleaned = record_release_claim(worker)
    task = asyncio.create_task(worker.step())
    await wait_thread_event(started)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, 1)
    assert worker._pending_tasks
    proceed.set()
    await wait_pending(worker)
    assert releases == []
    assert cleaned == ([tokens[0]] if outcome == "error" else [])
    row = feedback_row(ledger)
    assert row["lease"] is None
    assert row["analysis"] is None and row["status"] == "pending"
    assert row["failures"] == 0 and row["post_uncertain"] is False
    assert row["destination"] is None and row["issue"] is None


def test_claim_accepts_caller_token_and_keeps_default_compatibility(ledger):
    worker = runtime(ledger)
    worker.store.accept("a", uuid4(), "令牌原文", [], [])
    token = uuid4()
    job = worker.store.claim(None, token)
    assert job["lease"] == token
    assert worker.store.release(job) == 1
    due_now(ledger)
    default = FeedbackStore(ledger).claim(None)
    assert isinstance(default["lease"], UUID) and default["lease"] != token
    assert FeedbackStore(ledger).find_claim(token) is None


async def test_claim_receipt_lost_after_commit_releases_only_original_token(ledger):
    worker = runtime(ledger, "team/pivot")
    row_id = worker.store.accept("a", uuid4(), "丢失回执原文", [], [])
    with ledger._tx() as db:
        db.execute(text("""
            UPDATE feedback_inbox SET analysis=CAST(:analysis AS jsonb),
                destination='team/pivot', status='processing', failures=2,
                post_uncertain=true
            WHERE id=:id
        """), dict(id=row_id, analysis=json.dumps(RESULT)))
    before = feedback_row(ledger)
    tokens, claimed_leases, finish_calls, posts = [], [], [], []
    original_claim = worker.store.claim
    original_finish = worker.store.finish

    def lossy_claim(repo, token=None):
        tokens.append(token)
        job = original_claim(repo, token)
        assert job is not None and job["id"] == row_id and job["lease"] == token
        claimed_leases.append(job["lease"])
        raise RuntimeError("receipt lost")

    def record_finish(job, **result):
        finish_calls.append((dict(job), dict(result)))
        return original_finish(job, **result)

    worker.store.claim = lossy_claim
    worker.store.finish = record_finish
    releases = record_release(worker)
    cleaned = record_release_claim(worker)

    async def unexpected(*args):
        raise AssertionError("no analysis or publication after a lost claim receipt")
        yield StreamEvent(kind="text_delta", text="")

    worker.stream = unexpected
    with pytest.raises(RuntimeError, match="receipt lost"):
        await worker.step(lambda job: posts.append(job))
    await wait_pending(worker)
    assert len(tokens) == 1 and tokens[0] == claimed_leases[0]
    assert releases == []
    assert cleaned == [tokens[0]]
    assert finish_calls == [] and posts == []
    after = feedback_row(ledger)
    assert after["lease"] is None
    for field in ("id", "analysis", "destination", "post_uncertain", "issue",
                  "status", "failures", "reason_code"):
        assert after[field] == before[field]


async def test_claim_receipt_lost_retries_token_cleanup_after_db_error(ledger, monkeypatch):
    monkeypatch.setattr(feedback_runtime, "CLEANUP_TIMEOUT", 0.01)
    monkeypatch.setattr(feedback_runtime, "RELEASE_RETRY_INITIAL", 0.2)
    worker = runtime(ledger, "team/pivot")
    first_id = worker.store.accept("a", uuid4(), "第一条丢失回执", [], [])
    second_id = worker.store.accept("a", uuid4(), "第二条不得重试领取", [], [])
    with ledger._tx() as db:
        db.execute(text("""
            UPDATE feedback_inbox SET due=now()-interval '1 minute', failures=1,
                status='processing', destination='team/pivot',
                analysis=CAST(:analysis AS jsonb), post_uncertain=true WHERE id=:id
        """), dict(id=first_id, analysis=json.dumps(RESULT)))
        db.execute(text("""
            UPDATE feedback_inbox SET due=now()+interval '1 hour' WHERE id=:id
        """), dict(id=second_id))
    query = """
        SELECT id, lease, analysis, destination, post_uncertain, issue, status,
            failures, reason_code
        FROM feedback_inbox WHERE id=:id
    """
    with ledger.readonly() as db:
        before = db.execute(text(query), {"id": first_id}).mappings().one()
    tokens = []
    original_claim = worker.store.claim

    def lossy_claim(repo, token=None):
        tokens.append(token)
        job = original_claim(repo, token)
        assert job is not None and job["id"] == first_id
        raise RuntimeError("receipt lost")

    worker.store.claim = lossy_claim
    original_release_claim = worker.store.release_claim
    release_calls = []

    def flaky_release_claim(token):
        release_calls.append(token)
        if len(release_calls) == 1:
            raise RuntimeError("db temporarily unavailable")
        return original_release_claim(token)

    worker.store.release_claim = flaky_release_claim
    with pytest.raises(RuntimeError, match="receipt lost"):
        await worker.step()
    credential = tokens[0]
    assert release_calls == [credential]
    with ledger.readonly() as db:
        assert db.scalar(text("SELECT lease FROM feedback_inbox WHERE id=:id"),
                         {"id": first_id}) == tokens[0]
    with ledger._tx() as db:
        db.execute(text("UPDATE feedback_inbox SET due=now() WHERE id=:id"),
                   dict(id=second_id))
    assert not await worker.step()
    assert len(tokens) == 1
    with ledger.readonly() as db:
        assert db.scalar(text("SELECT lease FROM feedback_inbox WHERE id=:id"),
                         {"id": second_id}) is None
    await wait_pending(worker)
    assert release_calls == [credential, credential]
    with ledger.readonly() as db:
        after = db.execute(text(query), {"id": first_id}).mappings().one()
    assert after["lease"] is None
    for field in ("id", "analysis", "destination", "post_uncertain", "issue",
                  "status", "failures", "reason_code"):
        assert after[field] == before[field]


@pytest.mark.parametrize("late_outcome", ["job", "error"])
async def test_cancelled_late_claim_commit_cleans_token_with_db_retry(
    ledger, monkeypatch, late_outcome
):
    monkeypatch.setattr(feedback_runtime, "CLEANUP_TIMEOUT", 0.02)
    monkeypatch.setattr(feedback_runtime, "RELEASE_RETRY_INITIAL", 0.01)
    worker = runtime(ledger, "team/pivot")
    row_id = worker.store.accept("a", uuid4(), "迟到提交原文", [], [])
    with ledger._tx() as db:
        db.execute(text("""
            UPDATE feedback_inbox SET failures=2, status='processing',
                destination='team/pivot', analysis=CAST(:analysis AS jsonb),
                post_uncertain=true WHERE id=:id
        """), dict(id=row_id, analysis=json.dumps(RESULT)))
    before = feedback_row(ledger)
    original_claim = worker.store.claim
    started, proceed = threading.Event(), threading.Event()
    tokens = []

    def delayed_claim(repo, token=None):
        started.set()
        assert proceed.wait(5)
        tokens.append(token)
        job = original_claim(repo, token)
        assert job is not None and job["id"] == row_id and job["lease"] == token
        if late_outcome == "error":
            raise RuntimeError("late receipt lost")
        return job

    worker.store.claim = delayed_claim
    original_release_claim = worker.store.release_claim
    release_calls = []

    def flaky_release_claim(token):
        release_calls.append(token)
        if len(release_calls) == 1:
            raise RuntimeError("db temporarily unavailable")
        return original_release_claim(token)

    worker.store.release_claim = flaky_release_claim
    task = asyncio.create_task(worker.step())
    await wait_thread_event(started)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, 1)
    assert feedback_row(ledger)["lease"] is None
    proceed.set()
    await wait_pending(worker)
    credential = tokens[0]
    assert release_calls == [credential, credential]
    after = feedback_row(ledger)
    assert after["lease"] is None
    for field in ("id", "analysis", "destination", "post_uncertain", "issue",
                  "status", "failures", "reason_code"):
        assert after[field] == before[field]


@pytest.mark.parametrize("mode", ["receipt_error", "late_job"])
async def test_claim_cleanup_gate_blocks_second_due_row_until_db_cleanup_settles(
    ledger, monkeypatch, mode
):
    monkeypatch.setattr(feedback_runtime, "CLEANUP_TIMEOUT", 0.02)
    monkeypatch.setattr(feedback_runtime, "RELEASE_RETRY_INITIAL", 0.02)
    worker = runtime(ledger)
    worker.stream = stream_ok()
    first_id = worker.store.accept("a", uuid4(), "第一条清理门禁", [], [])
    second_id = worker.store.accept("a", uuid4(), "第二条已经到期", [], [])
    with ledger._tx() as db:
        db.execute(text("""
            UPDATE feedback_inbox SET due=now()-interval '2 minutes', failures=2,
                status='processing', destination='team/pivot', post_uncertain=true,
                reason_code='github_unknown'
            WHERE id=:id
        """), dict(id=first_id))
        db.execute(text("""
            UPDATE feedback_inbox SET due=now()-interval '1 minute' WHERE id=:id
        """), dict(id=second_id))
    query = """
        SELECT id, lease, analysis, destination, post_uncertain, issue, status,
            failures, reason_code
        FROM feedback_inbox WHERE id=:id
    """
    with ledger.readonly() as db:
        first_before = db.execute(text(query), {"id": first_id}).mappings().one()
        second_before = db.execute(text(query), {"id": second_id}).mappings().one()
    claimed_ids = []
    calls, first_tokens = [], []
    original_claim = worker.store.claim
    started, proceed = threading.Event(), threading.Event()

    def wrapped_claim(repo, token=None):
        call_index = len(calls) + 1
        calls.append(token)
        if call_index == 1 and mode == "late_job":
            started.set()
            assert proceed.wait(5)
        job = original_claim(repo, token)
        if job:
            claimed_ids.append(job["id"])
        if call_index == 1:
            assert job is not None and job["id"] == first_id
            first_tokens.append(token)
            if mode == "receipt_error":
                raise RuntimeError("receipt lost")
        return job

    attempted, allow_cleanup = threading.Event(), threading.Event()
    original_release_claim = worker.store.release_claim
    cleanup_calls = []

    def flaky_release_claim(token):
        cleanup_calls.append(token)
        attempted.set()
        if not allow_cleanup.is_set():
            raise RuntimeError("db temporarily unavailable")
        return original_release_claim(token)

    worker.store.claim = wrapped_claim
    worker.store.release_claim = flaky_release_claim
    try:
        if mode == "receipt_error":
            with pytest.raises(RuntimeError, match="receipt lost"):
                await worker.step()
        else:
            task = asyncio.create_task(worker.step())
            await wait_thread_event(started)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(task, 1)
            proceed.set()
        await wait_thread_event(attempted)
        assert worker._claim_cleanups
        credential = first_tokens[0]
        assert cleanup_calls and set(cleanup_calls) == {credential}
        with ledger.readonly() as db:
            claimed_first = db.execute(text(query), {"id": first_id}).mappings().one()
        assert claimed_first["lease"] == credential
        assert not await worker.step()
        assert len(calls) == 1 and len(cleanup_calls) >= 1
        with ledger.readonly() as db:
            still_first = db.execute(text(query), {"id": first_id}).mappings().one()
            second = db.execute(text(query), {"id": second_id}).mappings().one()
        assert still_first["lease"] == credential
        for field in ("id", "analysis", "destination", "post_uncertain", "issue",
                      "status", "failures", "reason_code"):
            assert still_first[field] == first_before[field]
        assert second["lease"] is None
        for field in ("id", "analysis", "destination", "post_uncertain", "issue",
                      "status", "failures", "reason_code"):
            assert second[field] == second_before[field]
        allow_cleanup.set()
        await wait_pending(worker)
        assert not worker._claim_cleanups
        assert len(cleanup_calls) >= 2 and set(cleanup_calls) == {credential}
        with ledger.readonly() as db:
            cleaned_first = db.execute(text(query), {"id": first_id}).mappings().one()
        assert cleaned_first["lease"] is None
        for field in ("id", "analysis", "destination", "post_uncertain", "issue",
                      "status", "failures", "reason_code"):
            assert cleaned_first[field] == first_before[field]
        assert await worker.step()
        assert len(calls) == 2 and claimed_ids == [first_id, second_id]
        with ledger.readonly() as db:
            second_after = db.execute(text(query), {"id": second_id}).mappings().one()
        assert second_after["lease"] is None
        assert second_after["analysis"] == {**RESULT, "analysis_source": "model"}
        with ledger.readonly() as db:
            final_first = db.execute(text(query), {"id": first_id}).mappings().one()
        assert final_first == cleaned_first
    finally:
        proceed.set()
        allow_cleanup.set()
        await wait_pending(worker)


@pytest.mark.parametrize("rollback_claim", [False, True])
def test_release_claim_waits_for_uncommitted_claim_token_transaction(
    ledger, database, monkeypatch, rollback_claim
):
    store = FeedbackStore(ledger)
    row_id = store.accept("a", uuid4(), "未提交令牌事务原文", [], [])
    with ledger._tx() as db:
        db.execute(text("""
            UPDATE feedback_inbox SET failures=2, status='processing',
                destination='team/pivot', post_uncertain=true,
                reason_code='github_unknown'
            WHERE id=:id
        """), dict(id=row_id))
    before = feedback_row(ledger)
    raw_dsn = database.replace("postgresql+psycopg://", "postgresql://", 1)
    token = uuid4()
    written, proceed = threading.Event(), threading.Event()
    local = threading.local()
    original_tx = ledger._tx

    @contextmanager
    def paused_tx():
        if not getattr(local, "pause", False):
            with original_tx() as db:
                yield db
            return
        db = ledger._Session()
        try:
            yield db
            written.set()
            if not proceed.wait(5):
                raise RuntimeError("claim transaction wait timeout")
            if rollback_claim:
                raise RuntimeError("claim transaction rolled back")
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    monkeypatch.setattr(ledger, "_tx", paused_tx)
    claim_result = {}

    def do_claim():
        local.pause = True
        try:
            claim_result["job"] = store.claim("team/pivot", token)
        except BaseException as error:
            claim_result["error"] = error
        finally:
            local.pause = False

    claim_thread = threading.Thread(target=do_claim, daemon=True)
    claim_thread.start()
    try:
        assert written.wait(5)
        release_result = {}
        release_started, release_done = threading.Event(), threading.Event()

        def do_release():
            release_started.set()
            try:
                release_result["count"] = store.release_claim(token)
            except BaseException as error:
                release_result["error"] = error
            finally:
                release_done.set()

        release_thread = threading.Thread(target=do_release, daemon=True)
        release_thread.start()
        assert release_started.wait(5)
        with psycopg.connect(raw_dsn, autocommit=True) as observer:
            def waiting_on_token_lock():
                return observer.execute("""
                    SELECT count(*) FROM pg_locks l
                    JOIN pg_stat_activity a ON a.pid = l.pid
                    WHERE l.locktype='advisory' AND NOT l.granted
                      AND a.datname = current_database()
                """).fetchone()[0] == 1
            deadline = monotonic() + 5
            while not waiting_on_token_lock() and monotonic() < deadline:
                sleep(0.005)
            assert waiting_on_token_lock()
        assert not release_done.is_set()
        proceed.set()
        claim_thread.join(5)
        release_thread.join(5)
        assert not claim_thread.is_alive() and not release_thread.is_alive()
        if rollback_claim:
            assert isinstance(claim_result.get("error"), RuntimeError)
            assert release_result == {"count": 0}
        else:
            job = claim_result["job"]
            assert job["id"] == row_id and job["lease"] == token
            assert release_result == {"count": 1}
        after = feedback_row(ledger)
        assert after["lease"] is None
        for field in ("id", "analysis", "destination", "post_uncertain", "issue",
                      "status", "failures", "reason_code"):
            assert after[field] == before[field]
        assert store.find_claim(token) is None
    finally:
        proceed.set()
        claim_thread.join(5)


class _ScriptedStream:
    def __init__(self, events, *, close_error=None, wait_close=None, closing=None,
                 hang_next=None):
        self.events = list(events)
        self.close_error = close_error
        self.wait_close = wait_close
        self.closing = closing
        self.hang_next = hang_next
        self.closed = 0

    def __aiter__(self):
        return self

    async def __anext__(self):
        if self.events:
            return self.events.pop(0)
        if self.hang_next is not None:
            await self.hang_next.wait()
        raise StopAsyncIteration

    async def aclose(self):
        self.closed += 1
        if self.closing is not None:
            self.closing.set()
        if self.wait_close is not None:
            await self.wait_close.wait()
        if self.close_error is not None:
            raise self.close_error


class _NoCloseStream:
    def __init__(self, events):
        self.events = list(events)

    def __aiter__(self):
        return self

    async def __anext__(self):
        if not self.events:
            raise StopAsyncIteration
        return self.events.pop(0)


def _analysis_events():
    return [
        StreamEvent(kind="text_delta", text=json.dumps(RESULT)),
        StreamEvent(kind="message_end", stop_reason="end_turn"),
    ]


def _record_finish(worker):
    calls = []
    original = worker.store.finish

    def finish(job, **result):
        calls.append((dict(job), dict(result)))
        return original(job, **result)

    worker.store.finish = finish
    return calls


async def test_analysis_success_close_error_keeps_lease_without_finish_or_release(ledger):
    worker = runtime(ledger)
    row_id = worker.store.accept("a", uuid4(), "成功但关闭失败", [], [])
    before = feedback_row(ledger)
    streams = []

    def stream(*args):
        item = _ScriptedStream(_analysis_events(), close_error=RuntimeError("private-test"))
        streams.append(item)
        return item

    worker.stream = stream
    finishes = _record_finish(worker)
    releases = record_release(worker)
    assert await worker.step()
    await wait_pending(worker)
    assert streams[0].closed == 1
    assert finishes == [] and releases == []
    after = feedback_row(ledger)
    assert after["lease"] is not None
    for field in ("id", "analysis", "destination", "post_uncertain", "issue",
                  "status", "failures", "reason_code"):
        assert after[field] == before[field]


async def test_analysis_no_aclose_keeps_lease_without_finish_or_release(ledger):
    worker = runtime(ledger)
    row_id = worker.store.accept("a", uuid4(), "缺少关闭原文", [], [])
    with ledger._tx() as db:
        db.execute(text("""
            UPDATE feedback_inbox SET failures=2, status='processing',
                destination='team/pivot', post_uncertain=true,
                reason_code='github_unknown'
            WHERE id=:id
        """), dict(id=row_id))
    before = feedback_row(ledger)
    streams = []

    def stream(*args):
        item = _NoCloseStream(_analysis_events())
        streams.append(item)
        return item

    worker.stream = stream
    finishes = _record_finish(worker)
    releases = record_release(worker)
    claimed = []
    original_claim = worker.store.claim

    def record_claim(repo, token=None):
        job = original_claim(repo, token)
        if job:
            claimed.append(dict(job))
        return job

    worker.store.claim = record_claim
    assert await worker.step()
    await wait_pending(worker)
    assert len(claimed) == 1 and claimed[0]["id"] == row_id
    assert streams[0].events == []
    assert finishes == [] and releases == []
    after = feedback_row(ledger)
    assert after["lease"] == claimed[0]["lease"]
    for field in ("id", "analysis", "destination", "post_uncertain", "issue",
                  "status", "failures", "reason_code"):
        assert after[field] == before[field]


@pytest.mark.parametrize("failures", [0, 2])
async def test_analysis_error_and_close_error_keeps_lease_including_fallback(ledger, failures):
    worker = runtime(ledger)
    row_id = worker.store.accept("a", uuid4(), "分析与关闭都失败", [], [])
    with ledger._tx() as db:
        db.execute(text("UPDATE feedback_inbox SET failures=:failures WHERE id=:id"),
                   dict(id=row_id, failures=failures))
    before = feedback_row(ledger)

    def stream(*args):
        return _ScriptedStream(
            [StreamEvent(kind="error", error="stop")],
            close_error=RuntimeError("private-test"),
        )

    worker.stream = stream
    finishes = _record_finish(worker)
    releases = record_release(worker)
    assert await worker.step()
    await wait_pending(worker)
    assert finishes == [] and releases == []
    after = feedback_row(ledger)
    assert after["lease"] is not None
    for field in ("id", "analysis", "destination", "post_uncertain", "issue",
                  "status", "failures", "reason_code"):
        assert after[field] == before[field]


async def test_cancelled_close_task_keeps_lease_without_finish_or_release(ledger):
    worker = runtime(ledger)
    row_id = worker.store.accept("a", uuid4(), "关闭被取消原文", [], [])
    before = feedback_row(ledger)

    def stream(*args):
        return _ScriptedStream(_analysis_events(), close_error=asyncio.CancelledError())

    worker.stream = stream
    finishes = _record_finish(worker)
    releases = record_release(worker)
    assert await worker.step()
    await wait_pending(worker)
    assert finishes == [] and releases == []
    after = feedback_row(ledger)
    assert after["lease"] is not None
    for field in ("id", "analysis", "destination", "post_uncertain", "issue",
                  "status", "failures", "reason_code"):
        assert after[field] == before[field]


async def test_cancel_then_late_close_failure_keeps_lease_without_release(ledger, monkeypatch):
    monkeypatch.setattr(feedback_runtime, "CLEANUP_TIMEOUT", 0.02)
    worker = runtime(ledger)
    row_id = worker.store.accept("a", uuid4(), "取消后关闭失败", [], [])
    before = feedback_row(ledger)
    closing, fail_close = asyncio.Event(), asyncio.Event()

    def stream(*args):
        return _ScriptedStream(
            _analysis_events(), close_error=RuntimeError("private-test"),
            wait_close=fail_close, closing=closing,
        )

    worker.stream = stream
    finishes = _record_finish(worker)
    releases = record_release(worker)
    task = asyncio.create_task(worker.step())
    await asyncio.wait_for(closing.wait(), timeout=1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, 1)
    assert feedback_row(ledger)["lease"] is not None
    assert releases == [] and finishes == []
    fail_close.set()
    await wait_pending(worker)
    assert releases == [] and finishes == []
    after = feedback_row(ledger)
    assert after["lease"] is not None
    for field in ("id", "analysis", "destination", "post_uncertain", "issue",
                  "status", "failures", "reason_code"):
        assert after[field] == before[field]


async def test_timeout_then_late_close_failure_keeps_lease_without_release(ledger, monkeypatch):
    monkeypatch.setattr(feedback_runtime, "ANALYSIS_TIMEOUT", 0.05)
    monkeypatch.setattr(feedback_runtime, "CLEANUP_TIMEOUT", 0.02)
    worker = runtime(ledger)
    row_id = worker.store.accept("a", uuid4(), "超时后关闭失败", [], [])
    before = feedback_row(ledger)
    closing, fail_close = asyncio.Event(), asyncio.Event()

    def stream(*args):
        return _ScriptedStream(
            [StreamEvent(kind="text_delta", text='{"title":')],
            close_error=RuntimeError("private-test"), wait_close=fail_close,
            closing=closing, hang_next=asyncio.Event(),
        )

    worker.stream = stream
    finishes = _record_finish(worker)
    releases = record_release(worker)
    assert await asyncio.wait_for(worker.step(), timeout=2)
    assert closing.is_set()
    assert feedback_row(ledger)["lease"] is not None
    assert releases == [] and finishes == []
    fail_close.set()
    await wait_pending(worker)
    assert releases == [] and finishes == []
    after = feedback_row(ledger)
    assert after["lease"] is not None
    for field in ("id", "analysis", "destination", "post_uncertain", "issue",
                  "status", "failures", "reason_code"):
        assert after[field] == before[field]


async def test_timeout_keeps_lease_until_blocking_mark_uncertain_finishes(ledger, monkeypatch):
    monkeypatch.setattr(feedback_runtime, "PUBLISH_TIMEOUT", 0.03)
    monkeypatch.setattr(feedback_runtime, "CLEANUP_TIMEOUT", 0.03)
    worker = runtime(ledger, "team/pivot")
    await make_analyzed(worker, ledger, "阻塞原文")
    releases = record_release(worker)
    original_mark = worker.store.mark_uncertain
    entered, proceed = threading.Event(), threading.Event()

    def blocked_mark(job):
        entered.set()
        assert proceed.wait(5)
        return original_mark(job)

    worker.store.mark_uncertain = blocked_mark
    posts = []

    async def request(path, payload=None):
        if path == "repos/team/pivot":
            return repo_info()
        if payload is not None:
            posts.append(payload)
            return dict(number=21, labels=[], state="open", **payload)
        return []

    try:
        assert await worker.step(lambda job: sync(job, request))
        assert entered.is_set() and posts == []
        active = feedback_row(ledger)
        assert active["lease"] is not None
        assert active["post_uncertain"] is False and active["issue"] is None
        await asyncio.sleep(0.05)
        assert feedback_row(ledger)["lease"] == active["lease"]
        proceed.set()
        await wait_pending(worker)
        assert posts == []
        assert releases == [{"id": active["id"], "lease": active["lease"]}]
        row = feedback_row(ledger)
        assert row["lease"] is None
        assert row["post_uncertain"] is True and row["issue"] is None
        assert row["analysis"] == active["analysis"]
        assert row["status"] == "processing" and row["failures"] == 0
        assert row["destination"] == "team/pivot" and row["reason_code"] is None
    finally:
        proceed.set()
        await wait_pending(worker)


async def test_finish_db_error_retries_lease_only_cleanup_without_repost(ledger, monkeypatch):
    monkeypatch.setattr(feedback_runtime, "CLEANUP_TIMEOUT", 0.02)
    monkeypatch.setattr(feedback_runtime, "RELEASE_RETRY_INITIAL", 0.01)
    worker = runtime(ledger, "team/pivot")
    await make_analyzed(worker, ledger, "完成失败原文")
    finish_calls, release_calls, posts = [], [], []
    original_finish = worker.store.finish

    def flaky_finish(job, **result):
        finish_calls.append((dict(job), dict(result)))
        if len(finish_calls) == 1:
            raise RuntimeError("private-test")
        return original_finish(job, **result)

    worker.store.finish = flaky_finish
    original_release = worker.store.release
    attempts = 0

    def flaky_release(job):
        nonlocal attempts
        attempts += 1
        release_calls.append(dict(job))
        if attempts == 1:
            raise RuntimeError("private-test")
        return original_release(job)

    worker.store.release = flaky_release
    original_claim = worker.store.claim
    claimed = []

    def record_claim(repo, token=None):
        job = original_claim(repo, token)
        if job:
            claimed.append(dict(job))
        return job

    worker.store.claim = record_claim

    async def request(path, payload=None):
        if path == "repos/team/pivot":
            return repo_info()
        if payload is not None:
            posts.append(payload)
            return dict(number=31, labels=[], state="open", **payload)
        return []

    try:
        assert await worker.step(lambda job: sync(job, request))
        await wait_pending(worker)
        credential = {"id": claimed[0]["id"], "lease": claimed[0]["lease"]}
        assert len(finish_calls) == 1 and finish_calls[0][0]["lease"] == credential["lease"]
        assert len(posts) == 1 and release_calls == [credential, credential]
        row = feedback_row(ledger)
        assert row["lease"] is None
        assert row["post_uncertain"] is True and row["issue"] is None
        assert row["analysis"] == {**RESULT, "analysis_source": "model"}
        assert row["status"] == "processing" and row["failures"] == 0
        assert row["destination"] == "team/pivot" and row["reason_code"] is None
        due_now(ledger)
        assert await worker.step(lambda job: sync(job, request))
        row = feedback_row(ledger)
        assert row["lease"] is None
        assert row["post_uncertain"] is True and row["issue"] is None
        assert row["reason_code"] == "reconcile_pending" and len(posts) == 1
    finally:
        worker.store.finish = original_finish
        await wait_pending(worker)


async def test_cancelled_step_keeps_credential_until_late_finish_error_cleans_lease(ledger, monkeypatch):
    monkeypatch.setattr(feedback_runtime, "CLEANUP_TIMEOUT", 0.02)
    monkeypatch.setattr(feedback_runtime, "RELEASE_RETRY_INITIAL", 0.01)
    worker = runtime(ledger, "team/pivot")
    await make_analyzed(worker, ledger, "取消完成原文")
    releases = record_release(worker)
    entered, proceed = threading.Event(), threading.Event()

    def blocked_finish(job, **result):
        entered.set()
        assert proceed.wait(5)
        raise RuntimeError("private-test")

    worker.store.finish = blocked_finish
    posts = []

    async def request(path, payload=None):
        if path == "repos/team/pivot":
            return repo_info()
        if payload is not None:
            posts.append(payload)
            return dict(number=41, labels=[], state="open", **payload)
        return []

    task = asyncio.create_task(worker.step(lambda job: sync(job, request)))
    try:
        await wait_thread_event(entered)
        active = feedback_row(ledger)
        assert active["lease"] is not None
        assert active["post_uncertain"] is True and active["issue"] is None
        assert len(posts) == 1
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, 1)
        await asyncio.sleep(0.03)
        assert feedback_row(ledger)["lease"] == active["lease"]
        proceed.set()
        await wait_pending(worker)
        assert releases == [{"id": active["id"], "lease": active["lease"]}]
        row = feedback_row(ledger)
        assert row["lease"] is None
        assert row["post_uncertain"] is True and row["issue"] is None
        assert row["analysis"] == active["analysis"]
        assert row["status"] == "processing" and row["failures"] == 0
        assert row["destination"] == "team/pivot" and row["reason_code"] is None
        assert len(posts) == 1
    finally:
        proceed.set()
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await wait_pending(worker)


async def test_release_zero_result_settles_cleanup_without_retrying(ledger, monkeypatch):
    monkeypatch.setattr(feedback_runtime, "CLEANUP_TIMEOUT", 0.02)
    worker = runtime(ledger, "team/pivot")
    await make_analyzed(worker, ledger, "零结果原文")
    original_finish = worker.store.finish
    original_release = worker.store.release
    attempts = []

    def failing_finish(job, **result):
        raise RuntimeError("private-test")

    def vanished_release(job):
        attempts.append(dict(job))
        original_release(job)
        return 0

    worker.store.finish = failing_finish
    worker.store.release = vanished_release
    posts = []

    async def request(path, payload=None):
        if path == "repos/team/pivot":
            return repo_info()
        if payload is not None:
            posts.append(payload)
            return dict(number=51, labels=[], state="open", **payload)
        return []

    try:
        assert await worker.step(lambda job: sync(job, request))
        await wait_pending(worker)
        assert len(attempts) == 1
        row = feedback_row(ledger)
        assert row["lease"] is None
        assert row["post_uncertain"] is True and row["issue"] is None
        assert len(posts) == 1
    finally:
        worker.store.finish = original_finish
        await wait_pending(worker)


async def test_legacy_rows_upgrade_is_idempotent_and_preserves_originals(ledger):
    png = base64.b64decode(PNG)
    now = datetime.now(timezone.utc)
    shapes = [
        ("pending", 0, None, None, None, 1, False),
        ("pending", 2, None, None, None, 1, False),
        ("pending", 1, None, "team/pivot", None, 1, False),
        ("pending", 5, RESULT, None, None, 1, False),
        ("processing", 2, RESULT, "team/pivot", 11, 1, False),
        ("processing", 1, None, None, None, 1, True),
        ("processing", 3, None, "team/pivot", None, 1, True),
        ("verifying", 0, RESULT, "team/pivot", 12, -1, False),
        ("resolved", 3, None, None, 13, 1, False),
        ("pending", 1, None, "team/pivot", None, -1, False),
        ("processing", 1, None, "team/pivot", 14, 1, False),
        ("verifying", 2, None, "team/other", None, 1, False),
        ("pending", 0, None, "team/pivot", None, 1, False),
        ("processing", 2, RESULT, "team/pivot", None, 1, True),
    ]
    ids, before, leases = [], {}, {}
    with ledger._tx() as db:
        db.execute(text(OLD_SCHEMA))
        for index, (status, failures, analysis, destination, issue, offset, leased) in enumerate(shapes, 1):
            row_id = uuid4()
            lease_id = uuid4() if leased else None
            description = f"旧原文 {index}\n多行" + ("" if index % 2 else " ")
            images = [png] if index % 2 else []
            media = ["image/png"] if index % 2 else []
            digest = sha256(description.encode())
            for image in images:
                digest.update(sha256(image).digest())
            fingerprint = digest.hexdigest()
            ids.append(row_id)
            before[row_id] = (description, fingerprint, images)
            leases[row_id] = lease_id
            db.execute(text("""
                INSERT INTO feedback_inbox
                    (id, owner, command, created_at, fingerprint, description, images, media,
                     status, analysis, destination, issue, due, lease, failures)
                VALUES (:id, 'legacy', :command, :created_at, :fingerprint, :description,
                    :images, :media, :status, CAST(:analysis AS jsonb), :destination, :issue,
                    :due, :lease, :failures)
            """), dict(
                id=row_id, command=uuid4(), created_at=now, fingerprint=fingerprint,
                description=description, images=images, media=media, status=status,
                analysis=json.dumps(analysis) if analysis else None, destination=destination,
                issue=issue, due=now + timedelta(hours=offset),
                lease=lease_id, failures=failures,
            ))
        ensure_inbox(db)
    with ledger._tx() as db:
        ensure_inbox(db)
    with ledger.readonly() as db:
        columns = set(db.execute(text("""
            SELECT attname FROM pg_attribute
            WHERE attrelid='feedback_inbox'::regclass AND NOT attisdropped
        """)).scalars())
        rows = db.execute(text("""
            SELECT id, description, fingerprint, images, status, analysis, issue, destination,
                failures, lease, reason_code, post_uncertain, migration_version,
                extract(epoch from (due-now())) AS wait
            FROM feedback_inbox
        """)).mappings().all()
    assert {"reason_code", "post_uncertain", "migration_version"} <= columns
    assert len(rows) == 14
    by_id = {row["id"]: row for row in rows}
    assert set(by_id) == set(before)
    for row_id, (description, fingerprint, images) in before.items():
        row = by_id[row_id]
        assert row["description"] == description
        assert row["fingerprint"] == fingerprint
        assert [bytes(image) for image in row["images"]] == images
        assert row["migration_version"] == 2
    for index in (2, 3, 10, 12):
        row = by_id[ids[index - 1]]
        assert row["failures"] == 0 and row["lease"] is None and row["wait"] <= 1
        uncertain = index in (3, 10, 12)
        assert row["post_uncertain"] is uncertain
        assert row["reason_code"] == ("reconcile_pending" if uncertain else None)
        assert row["analysis"] is None and row["status"] == shapes[index - 1][0]
    for index, failures in ((6, 1), (7, 3), (14, 2)):
        row = by_id[ids[index - 1]]
        assert row["failures"] == failures and row["lease"] == leases[ids[index - 1]]
        assert row["wait"] > 3000
    assert by_id[ids[5]]["post_uncertain"] is False and by_id[ids[5]]["reason_code"] is None
    assert by_id[ids[5]]["analysis"] is None and by_id[ids[5]]["status"] == "processing"
    assert by_id[ids[6]]["post_uncertain"] is True and by_id[ids[6]]["reason_code"] == "reconcile_pending"
    assert by_id[ids[6]]["analysis"] is None and by_id[ids[6]]["status"] == "processing"
    assert by_id[ids[0]]["failures"] == 0 and by_id[ids[0]]["wait"] > 3000
    assert by_id[ids[3]]["failures"] == 5 and by_id[ids[3]]["analysis"] == RESULT
    assert by_id[ids[4]]["issue"] == 11 and by_id[ids[4]]["failures"] == 2
    assert by_id[ids[8]]["failures"] == 3 and by_id[ids[8]]["status"] == "resolved"
    assert by_id[ids[10]]["failures"] == 1 and by_id[ids[10]]["issue"] == 14
    assert by_id[ids[10]]["wait"] > 3000
    zero_fail = by_id[ids[12]]
    assert zero_fail["failures"] == 0 and zero_fail["lease"] is None
    assert zero_fail["post_uncertain"] is True and zero_fail["reason_code"] == "reconcile_pending"
    assert zero_fail["analysis"] is None and zero_fail["status"] == "pending"
    analyzed = by_id[ids[13]]
    assert analyzed["failures"] == 2 and analyzed["lease"] == leases[ids[13]]
    assert analyzed["wait"] > 3000
    assert analyzed["post_uncertain"] is True and analyzed["reason_code"] == "reconcile_pending"
    assert analyzed["analysis"] == RESULT and analyzed["destination"] == "team/pivot"
    assert analyzed["issue"] is None and analyzed["status"] == "processing"
    with ledger._tx() as db:
        db.execute(text("""
            UPDATE feedback_inbox SET failures=2, due=now()+interval '1 hour',
                reason_code='github_timeout' WHERE id=:id
        """), dict(id=ids[13]))
        db.execute(text("UPDATE feedback_inbox SET failures=2, due=now()+interval '1 hour' WHERE id=:id"),
                   dict(id=ids[1]))
        ensure_inbox(db)
    with ledger._tx() as db:
        ensure_inbox(db)
    with ledger.readonly() as db:
        rows = db.execute(text("""
            SELECT id, failures, reason_code, post_uncertain, analysis, destination,
                extract(epoch from (due-now())) AS wait
            FROM feedback_inbox WHERE id IN (:first, :second)
        """), dict(first=ids[1], second=ids[13])).mappings().all()
    after = {row["id"]: row for row in rows}
    assert after[ids[1]]["failures"] == 2 and after[ids[1]]["wait"] > 3000
    assert after[ids[1]]["reason_code"] is None and after[ids[1]]["post_uncertain"] is False
    assert after[ids[13]]["failures"] == 2 and after[ids[13]]["wait"] > 3000
    assert after[ids[13]]["reason_code"] == "github_timeout"
    assert after[ids[13]]["post_uncertain"] is True
    assert after[ids[13]]["analysis"] == RESULT and after[ids[13]]["destination"] == "team/pivot"


async def test_partial_upgrade_with_existing_columns_migrates_once(ledger):
    now = datetime.now(timezone.utc)
    zero_id, failed_id, leased_id, published_id = uuid4(), uuid4(), uuid4(), uuid4()
    active_lease = uuid4()
    with ledger._tx() as db:
        db.execute(text(OLD_SCHEMA))
        db.execute(text("ALTER TABLE feedback_inbox ADD COLUMN reason_code text"))
        db.execute(text("ALTER TABLE feedback_inbox ADD COLUMN post_uncertain boolean NOT NULL DEFAULT false"))
        rows = [
            (zero_id, "pending", None, "team/pivot", None, 0, now, None),
            (failed_id, "pending", None, "team/pivot", None, 2, now + timedelta(hours=1), None),
            (leased_id, "processing", None, "team/pivot", None, 2, now + timedelta(hours=1), active_lease),
            (published_id, "verifying", RESULT, "team/pivot", 31, 0, now + timedelta(hours=1), None),
        ]
        for row_id, status, analysis, destination, issue, failures, due, lease in rows:
            db.execute(text("""
                INSERT INTO feedback_inbox
                    (id, owner, command, created_at, fingerprint, description, images, media,
                     status, analysis, destination, issue, due, lease, failures, reason_code, post_uncertain)
                VALUES (:id, 'legacy', :command, :created_at, :fingerprint, '旧原文', '{}', '{}',
                    :status, CAST(:analysis AS jsonb), :destination, :issue, :due, :lease, :failures,
                    'github_timeout', false)
            """), dict(id=row_id, command=uuid4(), created_at=now,
                       fingerprint=sha256(f"旧原文{row_id}".encode()).hexdigest(),
                       status=status, analysis=json.dumps(analysis) if analysis else None,
                       destination=destination, issue=issue, due=due, lease=lease, failures=failures))
        ensure_inbox(db)
    with ledger.readonly() as db:
        columns = set(db.execute(text("""
            SELECT attname FROM pg_attribute
            WHERE attrelid='feedback_inbox'::regclass AND NOT attisdropped
        """)).scalars())
        rows = {
            row["id"]: row for row in db.execute(text("""
                SELECT id, failures, lease, post_uncertain, reason_code, migration_version,
                    extract(epoch from (due-now())) AS wait, status, analysis
                FROM feedback_inbox
            """)).mappings().all()
        }
    assert "migration_version" in columns
    assert all(row["migration_version"] == 2 for row in rows.values())
    for row_id in (zero_id, failed_id, leased_id):
        assert rows[row_id]["post_uncertain"] is True
        assert rows[row_id]["reason_code"] == "reconcile_pending"
    assert rows[zero_id]["failures"] == 0
    assert rows[failed_id]["failures"] == 0 and rows[failed_id]["lease"] is None
    assert rows[failed_id]["wait"] <= 1
    assert rows[leased_id]["failures"] == 2
    assert rows[leased_id]["lease"] == active_lease and rows[leased_id]["wait"] > 3000
    assert rows[published_id]["post_uncertain"] is False
    assert rows[published_id]["reason_code"] == "github_timeout"
    assert rows[published_id]["status"] == "verifying"
    with ledger._tx() as db:
        db.execute(text("""
            UPDATE feedback_inbox SET failures=2, due=now()+interval '1 hour',
                reason_code='github_timeout', post_uncertain=false WHERE id=:id
        """), dict(id=failed_id))
        ensure_inbox(db)
    with ledger.readonly() as db:
        after = db.execute(text("""
            SELECT failures, reason_code, post_uncertain, extract(epoch from (due-now())) AS wait
            FROM feedback_inbox WHERE id=:id
        """), dict(id=failed_id)).mappings().one()
    assert after["failures"] == 2 and after["wait"] > 3000
    assert after["reason_code"] == "github_timeout" and after["post_uncertain"] is False


async def test_legacy_zero_failure_bound_row_reconciles_without_reposting(ledger):
    now = datetime.now(timezone.utc)
    row_id = uuid4()
    with ledger._tx() as db:
        db.execute(text(OLD_SCHEMA))
        db.execute(text("""
            INSERT INTO feedback_inbox
                (id, owner, command, created_at, fingerprint, description, images, media,
                 status, analysis, destination, issue, due, lease, failures)
            VALUES (:id, 'legacy', :command, :created_at, :fingerprint, '旧零失败原文', '{}',
                '{}', 'pending', NULL, 'team/pivot', NULL, :due, NULL, 0)
        """), dict(id=row_id, command=uuid4(), created_at=now,
                   fingerprint=sha256("旧零失败原文".encode()).hexdigest(), due=now))
        ensure_inbox(db)
    worker = runtime(ledger, "team/pivot")
    stream_calls = []
    worker.stream = stream_ok(stream_calls)
    posted = []

    async def request(path, payload=None):
        if path == "repos/team/pivot":
            return repo_info()
        if payload:
            posted.append(payload)
            raise AssertionError("zero-failure legacy row must reconcile before any POST")
        return []

    publish = lambda job: sync(job, request)
    assert await worker.step(publish)
    row = worker.store.history("legacy", 0)[0]
    assert row["id"] == row_id and row["status"] == "processing"
    assert row["title"] == RESULT["title"] and row["post_uncertain"] is True
    assert await worker.step(publish)
    row = worker.store.history("legacy", 0)[0]
    assert row["issue"] is None and row["post_uncertain"] is True
    assert row["reason_code"] == "reconcile_pending" and row["publish_stage"] == "reconcile"
    assert posted == [] and len(stream_calls) == 1


async def test_legacy_migration_preserves_active_lease(ledger):
    now = datetime.now(timezone.utc)
    active_id, expired_id = uuid4(), uuid4()
    active_lease, expired_lease = uuid4(), uuid4()
    with ledger._tx() as db:
        db.execute(text(OLD_SCHEMA))
        db.execute(text("""
            INSERT INTO feedback_inbox
                (id, owner, command, created_at, fingerprint, description, images, media,
                 status, analysis, destination, issue, due, lease, failures)
            VALUES (:id, 'legacy', :command, :created_at, :fingerprint, '活跃租约旧行', '{}',
                '{}', 'pending', NULL, 'team/pivot', NULL, :due, :lease, 2)
        """), dict(id=active_id, command=uuid4(), created_at=now,
                   fingerprint=sha256("活跃租约旧行".encode()).hexdigest(),
                   due=now + timedelta(hours=1), lease=active_lease))
        db.execute(text("""
            INSERT INTO feedback_inbox
                (id, owner, command, created_at, fingerprint, description, images, media,
                 status, analysis, destination, issue, due, lease, failures)
            VALUES (:id, 'legacy', :command, :created_at, :fingerprint, '过期租约旧行', '{}',
                '{}', 'pending', NULL, NULL, NULL, :due, :lease, 2)
        """), dict(id=expired_id, command=uuid4(), created_at=now,
                   fingerprint=sha256("过期租约旧行".encode()).hexdigest(),
                   due=now - timedelta(hours=1), lease=expired_lease))
        ensure_inbox(db)
    with ledger.readonly() as db:
        rows = {
            row["id"]: row for row in db.execute(text("""
                SELECT id, failures, lease, post_uncertain, reason_code,
                    extract(epoch from (due-now())) AS wait
                FROM feedback_inbox
            """)).mappings().all()
        }
    assert rows[active_id]["failures"] == 2 and rows[active_id]["lease"] == active_lease
    assert rows[active_id]["wait"] > 3000
    assert rows[active_id]["post_uncertain"] is True
    assert rows[active_id]["reason_code"] == "reconcile_pending"
    assert rows[expired_id]["failures"] == 2 and rows[expired_id]["lease"] == expired_lease
    assert rows[expired_id]["wait"] < 0
    assert rows[expired_id]["post_uncertain"] is False and rows[expired_id]["reason_code"] is None
    store = FeedbackStore(ledger)
    assert store.claim("team/pivot") is None
    assert store.finish(dict(id=expired_id, lease=expired_lease, failures=2), failed=True) == 1
    due_now(ledger)
    claimed = store.claim("team/pivot")
    assert claimed["id"] == expired_id and claimed["lease"] != expired_lease
    assert store.finish(dict(id=active_id, lease=active_lease, failures=0),
                        analysis=RESULT, status="processing") == 1
    reclaimed = store.claim("team/pivot")
    assert reclaimed["id"] == active_id and reclaimed["lease"] != active_lease


async def test_legacy_post_failure_reconciles_without_reposting(ledger):
    png = base64.b64decode(PNG)
    now = datetime.now(timezone.utc)
    row_id = uuid4()
    with ledger._tx() as db:
        db.execute(text(OLD_SCHEMA))
        db.execute(text("""
            INSERT INTO feedback_inbox
                (id, owner, command, created_at, fingerprint, description, images, media,
                 status, analysis, destination, issue, due, lease, failures)
            VALUES (:id, 'legacy', :command, :created_at, :fingerprint, '旧原文', :images,
                :media, 'pending', NULL, 'team/pivot', NULL, :due, NULL, 2)
        """), dict(id=row_id, command=uuid4(), created_at=now,
                   fingerprint=sha256("旧原文".encode()).hexdigest(),
                   images=[png], media=["image/png"], due=now + timedelta(hours=1)))
        ensure_inbox(db)
    worker = runtime(ledger, "team/pivot")
    stream_calls = []
    worker.stream = stream_ok(stream_calls)
    posted = []

    async def request(path, payload=None):
        if path == "repos/team/pivot":
            return repo_info()
        if payload:
            posted.append(payload)
            raise AssertionError("legacy POST failure must reconcile first")
        return []

    publish = lambda job: sync(job, request)
    assert await worker.step(publish)
    due_now(ledger)
    assert await worker.step(publish)
    row = worker.store.history("legacy", 0)[0]
    assert row["id"] == row_id and row["title"] == RESULT["title"]
    assert row["issue"] is None and row["post_uncertain"] is True
    assert row["reason_code"] == "reconcile_pending"
    assert posted == [] and len(stream_calls) == 1


async def test_legacy_analyzed_failure_reconciles_without_reanalysis_or_reposting(ledger):
    now = datetime.now(timezone.utc)
    row_id = uuid4()
    with ledger._tx() as db:
        db.execute(text(OLD_SCHEMA))
        db.execute(text("""
            INSERT INTO feedback_inbox
                (id, owner, command, created_at, fingerprint, description, images, media,
                 status, analysis, destination, issue, due, lease, failures)
            VALUES (:id, 'legacy', :command, :created_at, :fingerprint, '旧原文', '{}',
                '{}', 'processing', CAST(:analysis AS jsonb), 'team/pivot', NULL,
                :due, NULL, 2)
        """), dict(id=row_id, command=uuid4(), created_at=now,
                   fingerprint=sha256("旧原文".encode()).hexdigest(),
                   analysis=json.dumps(RESULT), due=now - timedelta(hours=1)))
        ensure_inbox(db)
    worker = runtime(ledger, "team/pivot")
    stream_calls = []

    async def unexpected_stream(*args):
        stream_calls.append(1)
        raise AssertionError("legacy analysis must not rerun")
        yield StreamEvent(kind="text_delta", text="")

    worker.stream = unexpected_stream
    posted = []

    async def request(path, payload=None):
        if path == "repos/team/pivot":
            return repo_info()
        if payload:
            posted.append(payload)
            raise AssertionError("legacy POST failure must reconcile first")
        return []

    assert await worker.step(lambda job: sync(job, request))
    row = worker.store.history("legacy", 0)[0]
    assert row["id"] == row_id and row["title"] == RESULT["title"]
    assert row["issue"] is None and row["post_uncertain"] is True
    assert row["reason_code"] == "reconcile_pending" and row["publish_stage"] == "reconcile"
    with ledger.readonly() as db:
        saved = db.execute(text("""
            SELECT analysis, destination, failures, lease FROM feedback_inbox WHERE id=:id
        """), dict(id=row_id)).mappings().one()
    assert saved["analysis"] == RESULT and saved["destination"] == "team/pivot"
    assert saved["failures"] == 0 and saved["lease"] is None
    assert posted == [] and stream_calls == []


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
        assert row["publish_stage"] == "analysis"

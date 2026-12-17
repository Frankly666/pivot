"""Composer H1/H2: stable receipts, private content, target isolation, and exact stop."""
from __future__ import annotations
from tests.coordination_fixture import wait_jobs, with_coordinator, advance

import asyncio
import json
import threading
from datetime import timedelta
from collections.abc import AsyncIterator
from dataclasses import replace
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from pivot_ai import StreamEvent
from pivot_app import AppSettings, create_app
from pivot_app.attachments import AttachmentStore, detect_content
from pivot_ledger import Ledger, LedgerError, TaskSpec
from pivot_ledger.turn_commit import TurnCommit
from pivot_worker import ExecutorCapabilities, FakeExecutor, WorkerConfig, WorkerHost
from pivot_worker.attachments import download_attachment, materialize_attachments
from tests.test_worker import _TestClientAdapter
from tests.test_app_router import _await_terminal


def _settings(database: str, tmp_path: Path, *, fake: bool = True) -> AppSettings:
    base = AppSettings.from_env(root_dir=Path(__file__).resolve().parents[1], database_url=database)
    return replace(base, use_fake_router=fake, router_model="test-model", model_api_key="test", artifacts_dir=tmp_path / "artifacts", attachments_dir=tmp_path / "private")


def _upload(cli: TestClient, text: str, name: str = "note.txt") -> dict[str, Any]:
    response = cli.post("/api/v1/user/attachments", content=text.encode(), headers={"X-Attachment-Name": name})
    response.raise_for_status()
    return response.json()


def test_attachment_bytes_and_private_lifecycle(database: str, tmp_path: Path):
    settings = _settings(database, tmp_path)
    with TestClient(create_app(settings)) as cli:
        uploaded = _upload(cli, "ACTUAL_ATTACHMENT_CONTENT_A")
        assert uploaded["handle"].startswith("att_") and "path" not in uploaded
        assert cli.get(f"/api/v1/user/attachments/{uploaded['handle']}").text == "ACTUAL_ATTACHMENT_CONTENT_A"
        receipt = cli.post("/api/v1/user/messages", json={"client_message_id": "att-a", "text": "只回答", "attachments": [{"handle": uploaded["handle"]}]})
        assert receipt.status_code == 200
        assert receipt.json()["turn_id"].startswith("trn_")
        assert cli.post("/api/v1/user/messages", json={"client_message_id": "att-a", "text": "只回答"}).status_code == 409
        assert cli.post("/api/v1/user/messages", json={"client_message_id": "att-b", "text": "复用", "attachments": [{"handle": uploaded["handle"]}]}).status_code == 422
        assert cli.get(f"/api/v1/user/attachments/{uploaded['handle']}").status_code == 200
        ledger = Ledger(database)
        with ledger.readonly() as db:
            from pivot_ledger import schema as S
            message = db.get(S.Message, receipt.json()["message_id"])
            assert "ACTUAL_ATTACHMENT_CONTENT_A" not in str(message.blocks)
        assert ledger.expire_attachments() == []
        ledger.dispose()
    for data in (b"", b"\xff\xd8not-a-jpeg", b"\x89PNG\r\n\x1a\ninvalid"):
        try:
            detect_content(data)
        except LedgerError:
            pass
        else:
            raise AssertionError("invalid bytes accepted")


def test_real_png_reaches_main_brain_without_persisting_bytes(database: str, tmp_path: Path):
    import base64
    from pivot_app.model_catalog import ModelCatalog
    captured: list[Any] = []

    async def stream(_s, messages, _t):
        captured.append(messages[-1]["content"])
        yield StreamEvent(kind="text_delta", text='{"kind":"answer","text":"图片已读取"}')
        yield StreamEvent(kind="message_end")

    settings = _settings(database, tmp_path)
    from pivot_app.model_catalog import ModelCatalogDto, ModelItem
    catalog = ModelCatalog(settings)
    catalog._last = ModelCatalogDto(state="verified", models=[ModelItem(id="test-model", image_input=True, max_input_tokens=100000)])
    app = create_app(settings, stream_fn=stream, catalog=catalog)
    with TestClient(app) as cli:
        raw = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")
        upload = cli.post("/api/v1/user/attachments", content=raw, headers={"X-Attachment-Name": "pixel.png"})
        assert upload.status_code == 200
        receipt = cli.post("/api/v1/user/messages", json={"client_message_id": "real-png", "text": "看图", "attachments": [{"handle": upload.json()["handle"]}]})
        assert receipt.status_code == 200
        _await_terminal(cli, "real-png")
        image = next(block for block in captured[0] if block.get("type") == "image")
        assert base64.b64decode(image["source"]["data"]) == raw
        ledger = Ledger(database)
        try:
            with ledger.readonly() as db:
                from pivot_ledger import schema as S
                assert base64.b64encode(raw).decode() not in str(db.query(S.Message).all())
                assert base64.b64encode(raw).decode() not in str(db.query(S.Setting).all())
                assert all(not event.data.get("message", {}).get("blocks") or "base64" not in str(event.data) for event in app.state.bus.after(0))
        finally:
            ledger.dispose()


def test_continuation_preserves_original_access_and_plugin(database: str, tmp_path: Path):
    from pivot_app.decision import Dispatch
    from pivot_app.turns import make_plan
    ledger = Ledger(database)
    try:
        original = ledger.create_task("continuation-original", TaskSpec(title="原外部任务", goal="原任务", plugin="external-publish", access="external", session_id="user:primary"))
        settings = _settings(database, tmp_path)
        with TestClient(create_app(settings)) as cli:
            plugins = cli.app.state.plugins
            accepted = ledger.accept_message("user:primary", "continuation-next", "明确续作", channel="web", task_ref=original.id)
            claimed = ledger.claim_turn(accepted.turn_id or "", "continuation-owner")
            assert claimed is not None
            plan = make_plan(accepted.turn_id or "", "continuation-owner", claimed.attempt, Dispatch(plugin="external-publish", goal="续作", title="续作", continue_task=original.id), plugins, target=original.id, ledger=ledger, message=claimed.message)
            publication = ledger.commit_turn(plan)
            assert publication.tasks[0]["id"] == original.id and publication.tasks[0]["iteration"] == 2
            assert publication.tasks[0]["access"] == "external" and publication.tasks[0]["state"] == "waiting"
            assert publication.gates and publication.gates[0]["kind"] == "approval"
    finally:
        ledger.dispose()


def test_real_text_content_reaches_isolated_main_brain(database: str, tmp_path: Path):
    captured: list[Any] = []

    async def stream(_system: str, messages: list[dict[str, Any]], _tools: list[dict[str, Any]]) -> AsyncIterator[StreamEvent]:
        captured.append(messages[0]["content"])
        yield StreamEvent(kind="text_delta", text='{"kind":"answer","text":"读取完成"}')
        yield StreamEvent(kind="message_end")

    with TestClient(create_app(_settings(database, tmp_path), stream_fn=stream)) as cli:
        attachment = _upload(cli, "UNIQUE_ATTACHMENT_TEXT_6428")
        cli.post("/api/v1/user/messages", json={"client_message_id": "content-a", "text": "读取资料", "attachments": [{"handle": attachment["handle"]}]})
        _await_terminal(cli, "content-a")
        text = "\n".join(block.get("text", "") for block in captured[0])
        assert "UNIQUE_ATTACHMENT_TEXT_6428" in text


def test_pending_targets_do_not_mix_and_stop_is_exact(database: str, tmp_path: Path):
    settings = _settings(database, tmp_path)
    ledger = Ledger(database)
    try:
        a = ledger.create_task("target-a", TaskSpec(title="目标A", goal="A", plugin="research", session_id="user:primary"))
        b = ledger.create_task("target-b", TaskSpec(title="目标B", goal="B", plugin="research", session_id="user:primary"))
        first = ledger.accept_message("user:primary", "turn-a", "问A", channel="web", task_ref=a.id)
        second = ledger.accept_message("user:primary", "turn-b", "问B", channel="web", task_ref=b.id)
        assert first.turn_id != second.turn_id
        stop = ledger.request_turn_stop(first.turn_id or "", "user:primary")
        assert stop.status == "aborted"
        assert ledger.claim_turn(first.turn_id or "", "one") is None
        second_claim = ledger.claim_turn(second.turn_id or "", "two")
        assert second_claim is not None
        assert ledger.claim_turn(second.turn_id or "", "duplicate-owner") is None
        ledger.request_turn_stop(second.turn_id or "", "user:primary")
        stopped = ledger.commit_turn(TurnCommit(turn_id=second.turn_id or "", owner="two", attempt=second_claim.attempt, reply="迟到"))
        assert stopped.status == "aborted"
        try:
            ledger.request_turn_stop(second.turn_id or "", "im:other:x")
        except LedgerError as exc:
            assert exc.status == 404
        else:
            raise AssertionError("cross-session stop accepted")
    finally:
        ledger.dispose()


def test_attachment_store_rejects_cross_session_read(database: str, tmp_path: Path):
    settings = _settings(database, tmp_path)
    ledger = Ledger(database)
    try:
        store = AttachmentStore(ledger, settings)
        item = store.create("user:primary", b"private-A", "a.txt")
        assert store.read(item["handle"], session_id="user:primary")[1] == b"private-A"
        try:
            store.read(item["handle"], session_id="im:other:user")
        except LedgerError:
            pass
        else:
            raise AssertionError("cross-session attachment read accepted")
    finally:
        ledger.dispose()


def test_worker_reads_only_leased_job_attachment(database: str, tmp_path: Path):
    async def dispatch(_s, _m, _t):
        yield StreamEvent(kind="text_delta", text='{"kind":"dispatch","plugin":"research","goal":"读取指定资料","title":"资料读取"}')
        yield StreamEvent(kind="message_end")
    with TestClient(create_app(_settings(database, tmp_path), stream_fn=with_coordinator(dispatch))) as cli:
        item = _upload(cli, "WORKER_ACTUAL_CONTENT")
        cli.post("/api/v1/user/messages", json={"client_message_id": "worker-att", "text": "读取资料", "attachments": [{"handle": item["handle"]}]})
        _await_terminal(cli, "worker-att")
        wait_jobs(cli)
        jc = cli.post("/api/v1/admin/join-codes", json={"ttl_s": 300, "uses": 2}, headers={"X-Admin-Token": "test-admin-token"}).json()["join_code"]
        client = _TestClientAdapter(cli)
        wid, secret = client.enroll(jc, "isolated-worker", {"os": "linux"}, 1)
        inventory = [{"name": "claude-code", "version": "fake-1.0", "attachment_input": True}]
        assert client.claim(1, {"os": "linux"}, [{"name": "fake", "attachment_input": True}]) is None
        assert client.claim(1, {"os": "linux"}, []) is None
        job = client.claim(1, {"os": "linux"}, inventory)
        assert job and job["attachments"][0]["handle"] == item["handle"]
        assert job["attachments"][0]["media_type"] == "text/plain" and job["attachments"][0]["size"] == len(b"WORKER_ACTUAL_CONTENT")
        assert download_attachment(client, item["handle"], job) == b"WORKER_ACTUAL_CONTENT"
        try:
            download_attachment(client, item["handle"], {**job, "fencing_token": job["fencing_token"] + 1})
        except RuntimeError:
            pass
        else:
            raise AssertionError("stale fencing allowed attachment read")
        root = tmp_path / "worker"
        path, = materialize_attachments(client, job, root)
        assert path.name == "input-1.txt" and path.read_bytes() == b"WORKER_ACTUAL_CONTENT"
        host = WorkerHost(WorkerConfig("http://testserver", wid, secret, "isolated", {"os": "linux"}, state_dir=root), client=client, executors={"claude-code": FakeExecutor("claude-code", capabilities=ExecutorCapabilities(attachments=True))})
        assert host.execute_job(job)["status"] == "accepted"


def test_slow_stream_stop_does_not_dispatch_or_stop_next_turn(database: str, tmp_path: Path):
    calls: list[str] = []
    started = threading.Event()
    release = threading.Event()

    async def slow(_s, messages, _t):
        text = str(messages[-1]["content"])
        calls.append(text)
        started.set()
        while not release.is_set():
            await asyncio.sleep(0.01)
        yield StreamEvent(kind="text_delta", text='{"kind":"dispatch","plugin":"research","goal":"不应派单","title":"停止竞态"}')
        yield StreamEvent(kind="message_end")

    settings = _settings(database, tmp_path)
    app = create_app(settings, stream_fn=slow)
    with TestClient(app) as cli:
        receipt = cli.post("/api/v1/user/messages", json={"client_message_id": "slow-stop", "text": "慢模型任务"}).json()
        assert started.wait(3)
        for _ in range(100):
            if cli.get("/api/v1/user/snapshot").json()["active_turn"]:
                break
            threading.Event().wait(0.01)
        stopped = cli.post("/api/v1/user/turns/abort", params={"turn_id": receipt["turn_id"]})
        assert stopped.status_code == 200
        release.set()
        deadline = threading.Event()
        for _ in range(200):
            snap = cli.get("/api/v1/user/snapshot").json()
            user = next(m for m in snap["messages"] if m["client_message_id"] == "slow-stop")
            if user["status"] == "aborted":
                break
            deadline.wait(0.02)
        assert user["status"] == "aborted"
        assert not snap["tasks"]
        assert app.state.runner._aborts.get(receipt["turn_id"]) is None or not app.state.runner._aborts[receipt["turn_id"]].is_set()
        next_receipt = cli.post("/api/v1/user/messages", json={"client_message_id": "after-stop", "text": "下一回合"})
        assert next_receipt.status_code == 200
        _await_terminal(cli, "after-stop")
        terminal = cli.post("/api/v1/user/turns/abort", params={"turn_id": next_receipt.json()["turn_id"]}).json()
        assert terminal["status"] == "done" and terminal["aborted"] is False


def test_two_owners_and_stale_commit_cannot_duplicate_effect(database: str, tmp_path: Path):
    from pivot_ledger.turn_commit import TurnCommit
    ledger = Ledger(database)
    try:
        accepted = ledger.accept_message("user:primary", "owner-race", "调研并派单", channel="web")
        first = ledger.claim_turn(accepted.turn_id or "", "owner-a")
        assert first is not None
        assert ledger.claim_turn(accepted.turn_id or "", "owner-b") is None
        ledger.request_turn_stop(accepted.turn_id or "", "user:primary")
        result = ledger.commit_turn(TurnCommit(turn_id=accepted.turn_id or "", owner="owner-a", attempt=first.attempt, reply="迟到", stopped=True))
        assert result.status == "aborted"
        assert ledger.commit_turn(TurnCommit(turn_id=accepted.turn_id or "", owner="owner-a", attempt=first.attempt, reply="重复", stopped=True)).status == "aborted"
        with ledger.readonly() as db:
            from pivot_ledger import schema as S
            assert db.query(S.Task).count() == 0
            assert db.query(S.Message).filter(S.Message.role == "assistant").count() == 0
    finally:
        ledger.dispose()


def test_two_messages_keep_targets_and_real_content_isolated(database: str, tmp_path: Path):
    captured: dict[str, Any] = {}

    async def stream(_s, messages, _t):
        content = messages[0]["content"]
        if isinstance(content, str):
            yield StreamEvent(kind="text_delta", text=json.dumps(dict(action="wait",reply="已收到")))
        else:
            data = json.loads(content[0]["text"])
            key = data["user"][-1]
            captured[key] = str(content)
            yield StreamEvent(kind="text_delta", text=json.dumps(dict(action="run",reply="处理",
                keep_jobs=[j["id"] for j in data["jobs"] if j["state"] == "pending"],
                jobs=[dict(step_id="read",role_label="核查",goal="处理"+key)])))
        yield StreamEvent(kind="message_end")

    settings = _settings(database, tmp_path)
    ledger = Ledger(database)
    try:
        a = ledger.create_task("target-aa", TaskSpec(coordinated=True,title="目标A", goal="A", plugin="research", session_id="user:primary"))
        b = ledger.create_task("target-bb", TaskSpec(coordinated=True,title="目标B", goal="B", plugin="research", session_id="user:primary"))
        assert advance(ledger) == 2
    finally:
        ledger.dispose()
    with TestClient(create_app(settings, stream_fn=stream)) as cli:
        first_file, second_file = _upload(cli, "SECRET_ONLY_A"), _upload(cli, "SECRET_ONLY_B")
        for cid, text, target, item in (("isolated-a", "指令A", a.id, first_file), ("isolated-b", "指令B", b.id, second_file)):
            receipt = cli.post("/api/v1/user/messages", json={"client_message_id": cid, "text": text, "task_ref": target, "attachments": [{"handle": item["handle"]}]})
            assert receipt.status_code == 200
            _await_terminal(cli, cid)
        assert "SECRET_ONLY_A" in captured["A"] and "SECRET_ONLY_B" not in captured["A"]
        assert "SECRET_ONLY_B" in captured["B"] and "SECRET_ONLY_A" not in captured["B"]
        assert a.id in captured["A"] and b.id not in captured["A"]
        assert b.id in captured["B"] and a.id not in captured["B"]
        snap = cli.get("/api/v1/user/snapshot").json()
        assert {t["id"] for t in snap["tasks"]} == {a.id,b.id}
        with cli.app.state.ledger.readonly() as db:
            from pivot_ledger import schema as S
            assert db.query(S.Task).count() == 2
            for target, expected in ((a.id,first_file),(b.id,second_file)):
                jobs = db.query(S.Job).filter(S.Job.task_id == target).all()
                assert len(jobs) == 2
                job, = [j for j in jobs if j.envelope["attachments"]]
                assert job.envelope["attachments"][0]["handle"] == expected["handle"]
        assert cli.post("/api/v1/user/tasks/" + a.id + "/cancel?channel=wecom&peer_id=other").status_code == 404
        assert cli.get("/api/v1/user/tasks/" + a.id + "?channel=wecom&peer_id=other").status_code == 404


def test_pending_restart_and_two_runner_race_commit_once(database: str, tmp_path: Path):
    settings = _settings(database, tmp_path)
    ledger = Ledger(database)
    calls: list[str] = []

    async def dispatch(_s, _m, _t):
        calls.append("called")
        yield StreamEvent(kind="text_delta", text='{"kind":"dispatch","plugin":"research","goal":"双Runner只派一单","title":"恢复去重"}')
        yield StreamEvent(kind="message_end")

    try:
        pending = ledger.accept_message("user:primary", "pending-restart", "待重启指令", channel="web")
        expired = ledger.accept_message("user:primary", "expired-restart", "租约过期指令", channel="web",worker_model="workbuddy/hy4flash")
        with ledger._tx() as db:
            from pivot_ledger import schema as S
            from pivot_ledger.types import utcnow
            old = db.query(S.Message).filter(S.Message.turn_id == pending.turn_id).one()
            old.created_at = utcnow() - timedelta(seconds=2)
            old.status = "processing"
            db.add(S.Setting(namespace="turn_owner", key=pending.turn_id or "", value={"owner": "dead-owner", "attempt": 1, "lease_until": "2020-01-01T00:00:00+00:00"}, updated_at=utcnow()))
        assert set(ledger.recoverable_turns()) == {pending.turn_id, expired.turn_id}
        renewed = ledger.claim_turn(pending.turn_id or "", "restart-owner")
        assert renewed is not None and renewed.attempt == 2
        assert ledger.renew_turn_lease(pending.turn_id or "", "restart-owner", renewed.attempt)
        with ledger._tx() as db:
            from pivot_ledger import schema as S
            for row in db.query(S.Message).filter(S.Message.role == "user"):
                if row.turn_id == pending.turn_id:
                    row.status = "processing"
            owner = db.get(S.Setting, ("turn_owner", pending.turn_id))
            owner.value = {**owner.value, "lease_until": "2020-01-01T00:00:00+00:00"}
    except Exception:
        ledger.dispose()
        raise
    with TestClient(create_app(settings, stream_fn=with_coordinator(dispatch))) as cli:
        snap = _await_terminal(cli, "expired-restart")
        assert next(m for m in snap["messages"] if m["client_message_id"] == "pending-restart")["status"] == "done"
        wait_jobs(cli,2)
        recovered = Ledger(database)
        try:
            with recovered.readonly() as db:
                from pivot_ledger import schema as S
                for turn_id in (pending.turn_id, expired.turn_id):
                    assert db.query(S.Task).filter(S.Task.created_by_turn == turn_id).count() == 1
                    task = db.query(S.Task).filter(S.Task.created_by_turn == turn_id).one()
                    assert db.query(S.Job).filter(S.Job.task_id == task.id).count() == 1
                assert db.query(S.Message).filter(S.Message.role == "assistant", S.Message.task_id.is_(None)).count() == 2
                assert db.query(S.Message).filter(S.Message.role == "assistant", S.Message.task_id.is_not(None)).count() == 2
        finally:
            recovered.dispose()
        assert cli.get("/api/v1/user/snapshot").json()["active_turn"] is None
    assert len(calls) == 2


def test_real_two_runners_race_same_turn_only_one_effect(database: str, tmp_path: Path):
    from pivot_app.plugin import PluginRegistry
    from pivot_app.runner import TurnRunner
    from pivot_app.sse import EventBus

    settings = _settings(database, tmp_path)
    ledger = Ledger(database)
    plugins = PluginRegistry([settings.root_dir / "plugins"])
    entered = threading.Barrier(2)
    release = threading.Event()
    calls: list[str] = []

    async def slow(_s, _m, _t):
        calls.append("model")
        entered.wait(timeout=3)
        release.wait(3)
        yield StreamEvent(kind="text_delta", text='{"kind":"dispatch","plugin":"research","goal":"竞争只派一单","title":"唯一效果"}')
        yield StreamEvent(kind="message_end")

    try:
        accepted = ledger.accept_message("user:primary", "real-race", "双Runner竞争", channel="web")
        runners = [TurnRunner(ledger, plugins, EventBus(), settings, stream_fn=slow) for _ in range(2)]

        async def race():
            return await asyncio.gather(*(runner.process(accepted.turn_id or "") for runner in runners))

        async def run():
            task = asyncio.create_task(race())
            await asyncio.to_thread(entered.wait, 3)
            release.set()
            return await task

        results = asyncio.run(run())
        assert len([result for result in results if result is not None]) == 1
        assert len(calls) == 1
        with ledger.readonly() as db:
            from pivot_ledger import schema as S
            assert db.query(S.Task).count() == 1
            assert db.query(S.Message).filter(S.Message.role == "assistant").count() == 1
        assert advance(ledger) == 1
        with ledger.readonly() as db:
            assert db.query(S.Job).count() == 1
    finally:
        release.set()
        ledger.dispose()


def test_task_isolation_query_lookup_and_cancel_gate(database: str, tmp_path: Path):
    from pivot_tools import lookup_payload
    settings = _settings(database, tmp_path)
    ledger = Ledger(database)
    try:
        other = ledger.create_task("other-session-task", TaskSpec(title="其它会话资料", goal="IM_PRIVATE_TASK", plugin="research", session_id="im:wecom:u1"))
        assert "IM_PRIVATE_TASK" not in ledger.project("user:primary").text
        assert other.id in lookup_payload(ledger, task_id=other.id, session_id="im:wecom:u1")["content"]
        assert "不存在" in lookup_payload(ledger, task_id=other.id, session_id="user:primary")["content"]
        with ledger.readonly() as db:
            from pivot_ledger import schema as S
            gate = db.query(S.Gate).filter(S.Gate.task_id == other.id).first()
        if gate is not None:
            try:
                ledger.resolve_gate("cross-gate", gate.id, "user", "approve", session_id="user:primary")
            except LedgerError as exc:
                assert exc.status == 404
            else:
                raise AssertionError("cross-session gate resolution accepted")
        with TestClient(create_app(_settings(database, tmp_path))) as cli:
            assert cli.get(f"/api/v1/user/tasks/{other.id}").status_code == 404
            assert cli.post(f"/api/v1/user/tasks/{other.id}/cancel").status_code == 404
            assert cli.get(f"/api/v1/user/tasks/{other.id}?channel=wecom&peer_id=u1").status_code == 200
    finally:
        ledger.dispose()


def test_cross_session_stream_and_gate_are_closed(database: str, tmp_path: Path):
    settings = _settings(database, tmp_path)
    with TestClient(create_app(settings)) as cli:
        web = cli.post("/api/v1/user/messages", json={"client_message_id": "private-web", "text": "WEB_PRIVATE_CONTENT"}).json()
        im = cli.post("/api/v1/user/messages", json={"client_message_id": "private-im", "text": "IM_PRIVATE_CONTENT", "channel": "wecom", "peer_id": "u1"}).json()
        _await_terminal(cli, "private-web")
        im_sse = cli.get("/api/v1/user/stream?after=0&channel=wecom&peer_id=u1&once=1").text
        web_sse = cli.get("/api/v1/user/stream?after=0&channel=web&once=1").text
        assert "IM_PRIVATE_CONTENT" in im_sse and "WEB_PRIVATE_CONTENT" not in im_sse
        assert "WEB_PRIVATE_CONTENT" in web_sse and "IM_PRIVATE_CONTENT" not in web_sse
        assert cli.post("/api/v1/user/turns/abort?turn_id=" + web["turn_id"] + "&channel=wecom&peer_id=u1").status_code == 404
        assert im["turn_id"] != web["turn_id"]


def test_restart_recovers_same_turn_without_duplicate_task(database: str, tmp_path: Path):
    calls = []

    async def stream(_s, _m, _t):
        calls.append(1)
        yield StreamEvent(kind="text_delta", text='{"kind":"dispatch","plugin":"research","goal":"重启仅一单","title":"重启去重"}')
        yield StreamEvent(kind="message_end")

    settings = _settings(database, tmp_path)
    with TestClient(create_app(settings, stream_fn=with_coordinator(stream))) as cli:
        receipt = cli.post("/api/v1/user/messages", json={"client_message_id": "restart-once", "text": "调研重启"}).json()
        _await_terminal(cli, "restart-once")
        wait_jobs(cli)
        first_turn = receipt["turn_id"]
        assert cli.post("/api/v1/user/messages", json={"client_message_id": "restart-once", "text": "调研重启"}).json()["turn_id"] == first_turn
    with TestClient(create_app(settings, stream_fn=with_coordinator(stream))) as restarted:
        replay = restarted.post("/api/v1/user/messages", json={"client_message_id": "restart-once", "text": "调研重启"}).json()
        assert replay["turn_id"] == first_turn and replay["duplicate"] is True
        assert restarted.get("/api/v1/user/snapshot").json()["active_turn"] is None
    assert len(calls) == 1

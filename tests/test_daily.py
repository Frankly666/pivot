"""Real PostgreSQL/HTTP, deterministic provider and independent answer sessions."""
import asyncio
import base64
import time
import uuid
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select
from sqlalchemy.exc import IntegrityError

from pivot_ai import StreamEvent
from pivot_app import create_app
import pivot_app.attachments as attachments_module
import pivot_app.cloud_business as cloud_business_module
from pivot_app.api import daily as daily_api
from pivot_app.attachments import AttachmentStore
from pivot_app.cloud_business import register_cloud_business
from pivot_app.main import AppSettings
from pivot_app.model_catalog import ModelCatalogDto, ModelItem
from pivot_cloud.auth import Device, grant
import pivot_ledger.api as ledger_api
from pivot_ledger import schema as S
import pivot_ledger.messages as ledger_messages
from pivot_ledger.types import sha256_text, utcnow
from tests.cloud_business import test_business
from tests.test_walker_takeover import _settings

MODEL, SECRET, gateway = test_business.MODEL, test_business.SECRET, test_business.gateway
ORIGIN = "https://daily.pivot.test"
API = "/api/v1/user"
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")
JPEG = b"\xff\xd8\xff\xc0\x00\x08" + b"\x00" * 6 + b"\xff\xd9"
INTENT = {"Origin": ORIGIN, "X-Pivot-Intent": "cloud"}
INSTANCE_ID = "cd" * 16
OTHER_INSTANCE_ID = "ef" * 16
ALT_ORIGIN = "https://restart.daily.pivot.test"


def _cloud_sid(thread, instance_id=INSTANCE_ID):
    return daily_api.cloud_thread_session(daily_api.cloud_owner_prefix(instance_id), UUID(str(thread)))


def _client_for_app(app, origin=ORIGIN, device=None):
    device = device or Device("test device", "test", time.monotonic() + 300)

    async def authorized(scope, receive, send):
        await app(grant(scope, device), receive, send)

    return httpx.AsyncClient(transport=httpx.ASGITransport(app=authorized),
                             base_url=origin, headers={"Origin": origin}, trust_env=False)


def _cloud_settings(database, tmp_path, gateway, *, image_input=True):
    gateway.data = [{"id": MODEL, "capabilities": {"image_input": image_input}}]
    return AppSettings(
        root_dir=Path(__file__).resolve().parents[1], database_url=database, admin_token="admin-test",
        model_gateway_url=gateway.url, model_api_key=SECRET, router_model="", use_fake_router=False,
        coding_projects={}, terminal_cookie="d" * 48, cloud_origin=ORIGIN,
        attachments_dir=tmp_path / "attachments", artifacts_dir=tmp_path / "blobs",
    )


@pytest.fixture
def cloud_daily(database, tmp_path, gateway):
    settings = _cloud_settings(database, tmp_path, gateway)
    app = create_app(settings)
    register_cloud_business(app, settings=settings, state=tmp_path,
                            config={"version": "1.0.0-test", "instance_id": INSTANCE_ID},
                            catalog=app.state.model_catalog)
    device = Device("test device", "test", time.monotonic() + 300)

    def client_for(as_owner=True, owner_device=device):
        async def authorized(scope, receive, send):
            await app(grant(scope, owner_device), receive, send)

        return httpx.AsyncClient(transport=httpx.ASGITransport(app=authorized if as_owner else app),
                                 base_url=ORIGIN, headers={"Origin": ORIGIN}, trust_env=False)

    try:
        yield SimpleNamespace(app=app, settings=settings, device=device, client=client_for)
    finally:
        app.state.ledger.dispose()


async def _verify_model(owner, app, gateway, *, origin=ORIGIN):
    await app.state.cloud_business.resume()
    response = await owner.post(API + "/cloud/verify", json={"model": MODEL, "confirm": "test-and-select"},
                                headers={"Origin": origin, "X-Pivot-Intent": "cloud",
                                         "X-Command-Id": str(uuid.uuid4())})
    assert response.status_code == 200 and response.json()["selected"] == MODEL


async def _wait(client, path, predicate, timeout=8):
    async with asyncio.timeout(timeout):
        while True:
            rows = (await client.get(path)).json()
            if predicate(rows):
                return rows
            await asyncio.sleep(.02)


def _done(rows):
    return len(rows) == 2 and rows[0]["status"] == "done" and rows[1]["role"] == "assistant"


def _pixel_upload(thread, name="shot.png", **extra):
    return {"headers": {**INTENT, "Content-Type": "application/octet-stream",
                        "X-Attachment-Name": name, "X-Daily-Thread": thread, **extra},
            "content": PNG}


def test_daily_boundary(database,tmp_path):
    seen = []

    async def stream(system,messages,tools):
        seen.append((system,messages,tools))
        yield StreamEvent(kind='text_delta',text='段落'*2500 if '长文' in str(messages[-1]) else '**答复**')
        if '等待' in str(messages[-1]):
            await asyncio.sleep(10)
        yield StreamEvent(kind='message_end')

    def ask(path,text,**kw):
        return client.post(path,json=dict(client_message_id=str(uuid.uuid4()),text=text,**kw))

    def wait(path,n):
        for _ in range(150):
            rows = client.get(path).json()
            if len(rows)>=n and all(r['status'] in ('done','aborted') for r in rows):
                return rows
            time.sleep(.02)
        raise AssertionError(rows)

    cfg = _settings(database,tmp_path)
    api = '/api/v1/user'
    a,b = [api+'/daily/'+str(uuid.uuid4()) for _ in range(2)]
    with TestClient(create_app(cfg,stream_fn=stream)) as client:
        assert ask(a,'不要接受',task_ref='fake').status_code == 422
        doc = client.post(a+'/attachments',content=b'only here',headers={'X-Attachment-Name':'memo.txt'}).json()
        assert ask(b,'禁止跨会话',attachments=[{'handle':doc['handle']}]).status_code >= 400
        assert ask(a,'普通问题',attachments=[{'handle':doc['handle']}]).status_code == 200
        assert ask(a,'立即创建任务并派给执行器').status_code == 200
        rows = wait(a,4)
        assert 'only here' in str(seen[0]) and '普通问题' in str(seen[1])
        assert all(not tools for _,_,tools in seen)
        assert [r['text'] for r in rows if r['role']=='assistant'] == ['**答复**']*2
        pending = ask(b,'等待').json()
        assert client.post(a+'/stop',params={'turn_id':pending['turn_id']}).status_code>=400
        assert client.post(b+'/stop',params={'turn_id':pending['turn_id']}).json()['aborted']
        assert wait(b,1)[0]['status']=='aborted'
        assert not client.get(api+'/snapshot').json()['messages']
        assert len(client.get(api+'/daily').json())==2
        with client.app.state.ledger.readonly() as db:
            for table in [S.Task,S.Job,S.Gate]:
                assert not db.scalar(select(table))
    with TestClient(create_app(cfg,stream_fn=stream)) as client:
        assert wait(a,4)==rows
        assert ask(b,'新问题').status_code==200
        wait(b,3)
        assert ask(b,'长文').status_code == 200
        assert wait(b,5)[-1]['text'] == '段落'*2500
        assert '普通问题' not in str(seen[-1])


def test_daily_model_override_is_verified_and_conversation_scoped(database, tmp_path):
    async def stream(system, messages, tools):
        yield StreamEvent(kind="text_delta", text="**答复**")
        yield StreamEvent(kind="message_end")

    cfg = _settings(database, tmp_path)
    path = "/api/v1/user/daily/" + str(uuid.uuid4())
    with TestClient(create_app(cfg, stream_fn=stream)) as client:
        client.app.state.model_catalog._last = ModelCatalogDto(
            state="verified",
            models=[
                ModelItem(id="workbuddy/hy4std"),
                ModelItem(id="workbuddy/hy4flash"),
            ],
            message="test catalog",
        )

        invalid = client.post(path, json={
            "client_message_id": str(uuid.uuid4()),
            "text": "未验证模型",
            "model": "workbuddy/not-verified",
        })
        assert invalid.status_code == 422
        assert "模型目录" in invalid.json()["detail"]

        client_id = str(uuid.uuid4())
        payload = {
            "client_message_id": client_id,
            "text": "显式选择模型",
            "model": "workbuddy/hy4flash",
        }
        accepted = client.post(path, json=payload)
        assert accepted.status_code == 200
        user = accepted.json()
        assert {"kind": "model", "id": "workbuddy/hy4flash", "override": True} in user["blocks"]

        repeated = client.post(path, json=payload)
        assert repeated.status_code == 200
        assert repeated.json()["id"] == user["id"]
        changed = client.post(path, json={**payload, "model": "workbuddy/hy4std"})
        assert changed.status_code == 409

        inherited = client.post(path, json={
            "client_message_id": str(uuid.uuid4()),
            "text": "沿用默认模型",
        })
        assert inherited.status_code == 200
        model_blocks = [block for block in inherited.json()["blocks"] if block["kind"] == "model"]
        assert all("override" not in block for block in model_blocks)


def test_local_adapter_inventory_matches_bundled_worker():
    from pivot_app.api.executors import detect_local
    from pivot_worker.executors import discover_executors
    inventory = detect_local()
    assert set(inventory) == {'claude-code', 'codex', 'pi', 'cursor'}
    bundled = discover_executors()
    assert {key for key, row in inventory.items() if row['adapter']} == set(inventory).intersection(bundled)


async def test_cloud_daily_owner_sessions_history_stream_and_work_page(cloud_daily, gateway):
    app, settings = cloud_daily.app, cloud_daily.settings
    gateway.answer = "**云端答复**"
    async with cloud_daily.client() as owner:
        await _verify_model(owner, app, gateway)
        thread = str(uuid.uuid4())
        assert (await owner.get(API + "/daily")).json() == []
        receipt = await owner.post(API + "/cloud/daily/send", headers=INTENT, json={
            "thread": thread, "client_message_id": str(uuid.uuid4()), "text": "云端第一问"})
        assert receipt.status_code == 200
        expected = _cloud_sid(thread)
        assert receipt.json()["session_id"] == expected
        assert expected == "daily:" + sha256_text("pivot/daily-owner/v2:" + INSTANCE_ID) + ":" + thread
        assert expected.startswith("daily:") and expected.endswith(":" + thread)
        assert expected != "daily:" + sha256_text("user:primary") + ":" + thread
        assert app.state.daily_owner_context == daily_api.cloud_owner_prefix(INSTANCE_ID)
        rows = await _wait(owner, API + "/daily/" + thread, _done)
        assert [row["text"] for row in rows] == ["云端第一问", "**云端答复**"]
        assert all(row["session_id"] == expected for row in rows)
        assert [(item["id"], item["title"]) for item in (await owner.get(API + "/daily")).json()] == [(thread, "云端第一问")]

        legacy_id = str(uuid.uuid4())
        legacy = "daily:" + sha256_text("user:primary") + ":" + legacy_id
        with app.state.ledger._tx() as db:
            db.add(S.Session(session_id=legacy, channel="web", peer_id=None,
                             created_at=utcnow(), updated_at=utcnow()))
        assert [item["id"] for item in (await owner.get(API + "/daily")).json()] == [thread]
        assert (await owner.get(API + "/daily/" + legacy_id)).json() == []

        second_device = Device("second device", "later", time.monotonic() + 300)
        async with cloud_daily.client(owner_device=second_device) as other_device:
            assert (await other_device.get(API + "/daily")).json()[0]["id"] == thread
            assert len((await other_device.get(API + "/daily/" + thread)).json()) == 2

        long_thread = str(uuid.uuid4())
        assert (await owner.post(API + "/cloud/daily/send", headers=INTENT, json={
            "thread": long_thread, "client_message_id": str(uuid.uuid4()), "text": "长" * 80})).status_code == 200
        await _wait(owner, API + "/daily/" + long_thread, _done)
        titles = {item["id"]: item["title"] for item in (await owner.get(API + "/daily")).json()}
        assert titles[long_thread] == "长" * 56

        stream = await owner.get(API + "/daily/" + thread + "/stream?once=true")
        assert stream.status_code == 200 and stream.headers["content-type"].startswith("text/event-stream")
        assert "event: heartbeat" in stream.text
        scoped = {event.session_id for event in app.state.bus.after(0) if event.event in {"message", "turn", "daily_text"}}
        assert scoped == {expected, _cloud_sid(long_thread)}

        async with cloud_daily.client(False) as anon:
            assert (await anon.get(API + "/daily")).status_code == 403
            assert (await anon.get(API + "/daily/" + thread)).status_code == 403
            assert (await anon.get(API + "/daily/" + thread + "/stream?once=true")).status_code == 403
            assert (await anon.post(API + "/cloud/daily/send", headers=INTENT, json={
                "thread": thread, "client_message_id": str(uuid.uuid4()), "text": "越权"})).status_code == 403

        work_cid = str(uuid.uuid4())
        work = await owner.post(API + "/messages", headers={"Origin": ORIGIN}, json={
            "client_message_id": work_cid, "text": "工作页消息"})
        assert work.status_code == 200 and work.json()["session_id"] == "user:primary"
        await _wait(owner, API + "/messages", lambda items: any(
            item["client_message_id"] == work_cid and item["status"] in {"done", "failed", "aborted"} for item in items))
        work_rows = (await owner.get(API + "/messages")).json()
        assert any(row["text"] == "工作页消息" for row in work_rows)
        assert all("云端第一问" not in row["text"] for row in work_rows)
        assert all(row["text"] != "工作页消息" for row in (await owner.get(API + "/daily/" + thread)).json())
        assert {item["id"] for item in (await owner.get(API + "/daily")).json()} == {thread, long_thread}
        with app.state.ledger.readonly() as db:
            for table in (S.Task, S.Job, S.Gate, S.Worker):
                assert db.scalar(select(func.count()).select_from(table)) == 0


async def test_cloud_daily_request_guards(cloud_daily):
    thread = str(uuid.uuid4())
    send, stop, attach = (API + "/cloud/daily/" + name for name in ("send", "stop", "attachments"))
    body = {"thread": thread, "client_message_id": str(uuid.uuid4()), "text": "问题"}
    upload = {**INTENT, "Content-Type": "application/octet-stream",
              "X-Attachment-Name": "a.png", "X-Daily-Thread": thread}
    async with cloud_daily.client() as owner, cloud_daily.client(False) as anon:
        assert (await anon.post(send, headers=INTENT, json=body)).status_code == 403
        assert (await anon.post(stop, headers=INTENT, json={"thread": thread, "turn_id": "trn_x"})).status_code == 403
        assert (await anon.post(attach, headers=upload, content=PNG)).status_code == 403
        assert (await owner.post(send, headers={"Origin": "https://evil.test", "X-Pivot-Intent": "cloud"},
                                 json=body)).status_code == 403
        for path, payload in ((send, body), (stop, {"thread": thread, "turn_id": "trn_x"})):
            for headers in ({"Origin": ORIGIN}, {"Origin": ORIGIN, "X-Pivot-Intent": "bad"},
                            [("Origin", ORIGIN), ("X-Pivot-Intent", "cloud"), ("X-Pivot-Intent", "cloud")]):
                assert (await owner.post(path, headers=headers, json=payload)).status_code == 403
            assert (await owner.post(path + "?x=1", headers=INTENT, json=payload)).status_code == 400
        no_intent = {key: value for key, value in upload.items() if key != "X-Pivot-Intent"}
        assert (await owner.post(attach, headers=no_intent, content=PNG)).status_code == 403
        assert (await owner.post(attach, headers={**upload, "X-Pivot-Intent": "bad"}, content=PNG)).status_code == 403
        assert (await owner.post(attach, headers=[
            ("Origin", ORIGIN), ("X-Pivot-Intent", "cloud"), ("X-Pivot-Intent", "cloud"),
            ("Content-Type", "application/octet-stream"), ("X-Attachment-Name", "a.png"),
            ("X-Daily-Thread", thread)], content=PNG)).status_code == 403
        assert (await owner.post(attach + "?x=1", headers=upload, content=PNG)).status_code == 400
        assert (await owner.post(attach, headers={**upload, "Content-Type": "application/json"},
                                 content=b"{}")).status_code == 400
        for forbidden in ({"task_ref": "tsk_1"}, {"worker_model": "workbuddy/hy4std"}, {"channel": "web"},
                          {"peer_id": "x"}, {"priority": 0}, {"unknown": 1}):
            assert (await owner.post(send, headers=INTENT, json={**body, **forbidden})).status_code == 422
        for bad in ({"client_message_id": body["client_message_id"], "text": "x"},
                    {**body, "thread": "not-a-uuid"}, {**body, "text": "x" * 4001},
                    {**body, "attachments": [{"handle": "att_" + "a" * 32}] * 5},
                    {**body, "attachments": [{"handle": "bad"}]}):
            assert (await owner.post(send, headers=INTENT, json=bad)).status_code == 422
        for forbidden in ({"task_ref": "tsk_1"}, {"worker_model": "workbuddy/hy4std"}, {"channel": "web"},
                          {"peer_id": "x"}):
            assert (await owner.post(stop, headers=INTENT, json={
                "thread": thread, "turn_id": "trn_x", **forbidden})).status_code == 422
        for bad in ({"thread": thread}, {"turn_id": "trn_x"}, {"thread": thread, "turn_id": ""},
                    {"thread": "bad", "turn_id": "trn_x"}):
            assert (await owner.post(stop, headers=INTENT, json=bad)).status_code == 422
        for missing in ("X-Daily-Thread", "X-Attachment-Name"):
            headers = {key: value for key, value in upload.items() if key != missing}
            assert (await owner.post(attach, headers=headers, content=PNG)).status_code == 400
        assert (await owner.post(attach, headers={**upload, "X-Daily-Thread": "bad"}, content=PNG)).status_code == 400
        assert (await owner.post(attach, headers=[
            ("Origin", ORIGIN), ("X-Pivot-Intent", "cloud"), ("Content-Type", "application/octet-stream"),
            ("X-Attachment-Name", "a.png"), ("X-Daily-Thread", thread), ("X-Daily-Thread", thread)],
            content=PNG)).status_code == 400
        assert (await owner.post(attach, headers=[
            ("Origin", ORIGIN), ("X-Pivot-Intent", "cloud"), ("Content-Type", "application/octet-stream"),
            ("X-Attachment-Name", "a.png"), ("X-Attachment-Name", "b.png"), ("X-Daily-Thread", thread)],
            content=PNG)).status_code == 400
        assert (await owner.post(attach, headers=upload, content=b"not an image")).status_code == 422
        assert (await owner.post(attach, headers=upload, content=b"")).status_code == 422
        huge = b"\x89PNG\r\n\x1a\n" + b"0" * (8 * 1024 * 1024)
        assert (await owner.post(attach, headers=upload, content=huge)).status_code == 413


async def test_cloud_daily_attachments_are_image_only_and_thread_scoped(cloud_daily, gateway):
    app = cloud_daily.app
    gateway.answer = "收到图片"
    async with cloud_daily.client() as owner:
        await _verify_model(owner, app, gateway)
        thread_a, thread_b = str(uuid.uuid4()), str(uuid.uuid4())
        response = await owner.post(API + "/cloud/daily/attachments", **_pixel_upload(thread_a))
        assert response.status_code == 200
        dto_a = response.json()
        assert dto_a["media_type"] == "image/png" and dto_a["title"] == "shot.png" and dto_a["size"] == len(PNG)
        assert dto_a["handle"].startswith("att_")
        dto_b = (await owner.post(API + "/cloud/daily/attachments", **_pixel_upload(thread_b))).json()

        cross = await owner.post(API + "/cloud/daily/send", headers=INTENT, json={
            "thread": thread_a, "client_message_id": str(uuid.uuid4()), "text": "跨线程附件",
            "attachments": [{"handle": dto_b["handle"]}]})
        assert cross.status_code == 422
        attached = await owner.post(API + "/cloud/daily/send", headers=INTENT, json={
            "thread": thread_b, "client_message_id": str(uuid.uuid4()), "text": "",
            "attachments": [{"handle": dto_b["handle"]}]})
        assert attached.status_code == 200
        rows = await _wait(owner, API + "/daily/" + thread_b, _done)
        assert rows[0]["text"] == "" and rows[1]["text"] == "收到图片"
        titles = {item["id"]: item["title"] for item in (await owner.get(API + "/daily")).json()}
        assert titles[thread_b] == "附件对话"
        content = gateway.calls[-1][1]["messages"][-1]["content"]
        assert any(block.get("type") == "image" and block["source"]["media_type"] == "image/png" for block in content)

        reuse = await owner.post(API + "/cloud/daily/send", headers=INTENT, json={
            "thread": thread_b, "client_message_id": str(uuid.uuid4()), "text": "再次使用",
            "attachments": [{"handle": dto_b["handle"]}]})
        assert reuse.status_code == 422
        handles = [dto_a["handle"]]
        for _ in range(4):
            handles.append((await owner.post(API + "/cloud/daily/attachments", **_pixel_upload(thread_a))).json()["handle"])
        too_many = await owner.post(API + "/cloud/daily/send", headers=INTENT, json={
            "thread": thread_a, "client_message_id": str(uuid.uuid4()), "text": "五个附件",
            "attachments": [{"handle": handle} for handle in handles]})
        assert too_many.status_code == 422
        four = await owner.post(API + "/cloud/daily/send", headers=INTENT, json={
            "thread": thread_a, "client_message_id": str(uuid.uuid4()), "text": "四个附件",
            "attachments": [{"handle": handle} for handle in handles[:4]]})
        assert four.status_code == 200
        await _wait(owner, API + "/daily/" + thread_a, _done)
        with app.state.ledger.readonly() as db:
            for table in (S.Task, S.Job, S.Gate):
                assert db.scalar(select(func.count()).select_from(table)) == 0


async def test_cloud_daily_idempotency_stop_and_stream_failure(cloud_daily, gateway):
    app = cloud_daily.app
    gateway.answer = "完成"
    async with cloud_daily.client() as owner:
        await _verify_model(owner, app, gateway)
        thread_one, cid = str(uuid.uuid4()), str(uuid.uuid4())
        body = {"thread": thread_one, "client_message_id": cid, "text": "只发一次"}
        first, second = await asyncio.gather(
            owner.post(API + "/cloud/daily/send", headers=INTENT, json=body),
            owner.post(API + "/cloud/daily/send", headers=INTENT, json=body),
        )
        assert first.status_code == second.status_code == 200
        assert first.json()["id"] == second.json()["id"]
        assert first.json()["turn_id"] == second.json()["turn_id"]
        sid_one = first.json()["session_id"]
        await _wait(owner, API + "/daily/" + thread_one, _done)
        with app.state.ledger.readonly() as db:
            assert db.scalar(select(func.count()).select_from(S.Message).where(
                S.Message.session_id == sid_one, S.Message.client_message_id == cid)) == 1
            assert db.scalar(select(func.count()).select_from(S.Message).where(
                S.Message.session_id == sid_one, S.Message.role == "assistant")) == 1
        conflict = await owner.post(API + "/cloud/daily/send", headers=INTENT, json={
            "thread": thread_one, "client_message_id": cid, "text": "不同的内容"})
        assert conflict.status_code == 409

        thread_two = str(uuid.uuid4())
        gateway.behavior = "delay"
        gateway.reached.clear()
        gateway.release.clear()
        started = await owner.post(API + "/cloud/daily/send", headers=INTENT, json={
            "thread": thread_two, "client_message_id": str(uuid.uuid4()), "text": "等待停止"})
        assert started.status_code == 200
        turn_id = started.json()["turn_id"]
        await asyncio.wait_for(asyncio.to_thread(gateway.reached.wait, 5), 6)
        assert (await owner.post(API + "/cloud/daily/stop", headers=INTENT, json={
            "thread": thread_one, "turn_id": turn_id})).status_code == 404
        stopped = await owner.post(API + "/cloud/daily/stop", headers=INTENT, json={
            "thread": thread_two, "turn_id": turn_id})
        assert stopped.status_code == 200 and stopped.json()["aborted"] is True and stopped.json()["status"] == "aborted"
        again = await owner.post(API + "/cloud/daily/stop", headers=INTENT, json={
            "thread": thread_two, "turn_id": turn_id})
        assert again.status_code == 200 and again.json()["aborted"] is True and again.json()["status"] == "aborted"
        gateway.release.set()
        await asyncio.sleep(.1)
        aborted = (await owner.get(API + "/daily/" + thread_two)).json()
        assert len(aborted) == 1 and aborted[0]["status"] == "aborted"
        terminal = [event for event in app.state.bus.after(0) if event.event == "turn"
                    and event.data.get("turn_id") == turn_id and event.data.get("phase") == "end"]
        assert len(terminal) == 1 and terminal[0].data["status"] == "aborted"

        gateway.behavior = "truncated"
        thread_three = str(uuid.uuid4())
        failed = await owner.post(API + "/cloud/daily/send", headers=INTENT, json={
            "thread": thread_three, "client_message_id": str(uuid.uuid4()), "text": "断流问题"})
        assert failed.status_code == 200
        failed_rows = await _wait(owner, API + "/daily/" + thread_three,
                                  lambda rows: len(rows) == 2 and rows[0]["status"] == "failed")
        assert failed_rows[1]["text"] != "完成" and "未收到完整" in failed_rows[1]["text"]
        gateway.behavior = "ok"
        retried = await owner.post(API + "/cloud/daily/send", headers=INTENT, json={
            "thread": thread_three, "client_message_id": str(uuid.uuid4()), "text": "重试问题"})
        assert retried.status_code == 200
        done_rows = await _wait(owner, API + "/daily/" + thread_three,
                                lambda rows: len(rows) == 4 and rows[2]["status"] == "done")
        assert done_rows[3]["text"] == "完成"
        with app.state.ledger.readonly() as db:
            for table in (S.Task, S.Job, S.Gate, S.Worker):
                assert db.scalar(select(func.count()).select_from(table)) == 0


def test_cloud_daily_instance_context_validation_and_conflict():
    for bad in ("", "a" * 31, "a" * 33, "A" * 32, "g" * 32, "0" * 31 + "G", None, 123):
        with pytest.raises(ValueError):
            daily_api.cloud_owner_prefix(bad)
    state = SimpleNamespace()
    prefix = daily_api.bind_cloud_owner_context(state, INSTANCE_ID)
    assert state.daily_owner_context == prefix
    assert daily_api.bind_cloud_owner_context(state, INSTANCE_ID) == prefix
    with pytest.raises(RuntimeError):
        daily_api.bind_cloud_owner_context(state, OTHER_INSTANCE_ID)
    assert state.daily_owner_context == prefix


async def test_cloud_daily_owner_prefix_stable_across_cookie_domain_restart(cloud_daily, gateway, tmp_path):
    app, settings = cloud_daily.app, cloud_daily.settings
    gateway.answer = "**云端答复**"
    thread = str(uuid.uuid4())
    expected = _cloud_sid(thread)
    async with cloud_daily.client() as owner:
        await _verify_model(owner, app, gateway)
        sent = await owner.post(API + "/cloud/daily/send", headers=INTENT, json={
            "thread": thread, "client_message_id": str(uuid.uuid4()), "text": "重启前"})
        assert sent.status_code == 200 and sent.json()["session_id"] == expected
        await _wait(owner, API + "/daily/" + thread, _done)

    restarted_settings = replace(settings, terminal_cookie="e" * 48)
    restarted = create_app(restarted_settings)
    register_cloud_business(restarted, settings=restarted_settings, state=tmp_path,
                            config={"version": "1.0.0-test", "instance_id": INSTANCE_ID},
                            catalog=restarted.state.model_catalog)
    rebranded_settings = replace(settings, terminal_cookie="f" * 48, cloud_origin=ALT_ORIGIN)
    rebranded = create_app(rebranded_settings)
    register_cloud_business(rebranded, settings=rebranded_settings, state=tmp_path,
                            config={"version": "1.0.0-test", "instance_id": INSTANCE_ID},
                            catalog=rebranded.state.model_catalog)
    try:
        assert restarted.state.daily_owner_context == daily_api.cloud_owner_prefix(INSTANCE_ID)
        assert rebranded.state.daily_owner_context == daily_api.cloud_owner_prefix(INSTANCE_ID)
        async with _client_for_app(restarted) as fresh:
            await restarted.state.cloud_business.resume()
            listing = (await fresh.get(API + "/daily")).json()
            assert [item["id"] for item in listing] == [thread]
            rows = (await fresh.get(API + "/daily/" + thread)).json()
            assert [row["session_id"] for row in rows] == [expected, expected]
            follow_up = await fresh.post(API + "/cloud/daily/send",
                                         headers=INTENT, json={
                                             "thread": thread, "client_message_id": str(uuid.uuid4()),
                                             "text": "重启后"})
            assert follow_up.status_code == 200 and follow_up.json()["session_id"] == expected
            await _wait(fresh, API + "/daily/" + thread,
                        lambda items: len(items) == 4 and items[2]["status"] == "done"
                        and items[3]["role"] == "assistant" and items[3]["status"] == "done")
            rows = (await fresh.get(API + "/daily/" + thread)).json()
            assert [row["session_id"] for row in rows] == [expected] * 4
        async with _client_for_app(rebranded, ALT_ORIGIN) as moved:
            listing = (await moved.get(API + "/daily")).json()
            assert [item["id"] for item in listing] == [thread]
            rows = (await moved.get(API + "/daily/" + thread)).json()
            assert [row["session_id"] for row in rows] == [expected] * 4
            stream = await moved.get(API + "/daily/" + thread + "/stream?once=true")
            assert stream.status_code == 200 and expected in stream.text
    finally:
        restarted.state.ledger.dispose()
        rebranded.state.ledger.dispose()


async def test_cloud_daily_missing_or_invalid_context_fails_closed(database, tmp_path, gateway):
    settings = _cloud_settings(database, tmp_path, gateway)
    app = create_app(settings)
    thread = str(uuid.uuid4())
    local_sid = "daily:" + sha256_text("user:primary") + ":" + thread
    try:
        app.state.ledger.accept_message(local_sid, "local-1", "本地旧消息", channel="web")
        app.state.ledger.accept_message("user:primary", "work-1", "工作页消息", channel="web")
        async with _client_for_app(app) as owner:
            for path in (API + "/daily", API + "/daily/" + thread,
                         API + "/daily/" + thread + "/stream?once=true"):
                response = await owner.get(path)
                assert response.status_code == 503
                assert "本地旧消息" not in response.text and "工作页消息" not in response.text
            for invalid in (None, "", "garbage", "daily:" + "A" * 64 + ":", "daily:" + "0" * 63 + ":"):
                app.state.daily_owner_context = invalid
                assert (await owner.get(API + "/daily")).status_code == 503
                assert (await owner.get(API + "/daily/" + thread)).status_code == 503
                assert (await owner.get(API + "/daily/" + thread + "/stream?once=true")).status_code == 503
            app.state.daily_owner_context = None
            daily_api.bind_cloud_owner_context(app.state, INSTANCE_ID)
            assert (await owner.get(API + "/daily")).json() == []
            assert (await owner.get(API + "/daily/" + thread)).json() == []
            stream = await owner.get(API + "/daily/" + thread + "/stream?once=true")
            assert stream.status_code == 200 and "本地旧消息" not in stream.text
            cid = str(uuid.uuid4())
            assert (await owner.post(API + "/daily/" + thread, json={
                "client_message_id": cid, "text": "绕过尝试"})).status_code == 403
            assert (await owner.post(API + "/daily/" + thread + "/attachments",
                                     headers={"X-Attachment-Name": "x.txt"}, content=b"doc")).status_code == 403
            assert (await owner.post(API + "/daily/" + thread + "/stop",
                                     params={"turn_id": "trn_x"})).status_code == 403
        with app.state.ledger.readonly() as db:
            assert db.scalar(select(func.count()).select_from(S.Message).where(
                S.Message.client_message_id == cid)) == 0
    finally:
        app.state.ledger.dispose()


async def test_cloud_daily_other_instance_isolation_and_conflicting_context(database, tmp_path, gateway):
    settings_a = _cloud_settings(database, tmp_path, gateway)
    app_a = create_app(settings_a)
    register_cloud_business(app_a, settings=settings_a, state=tmp_path,
                            config={"instance_id": INSTANCE_ID}, catalog=app_a.state.model_catalog)
    settings_b = replace(settings_a)
    app_b = create_app(settings_b)
    register_cloud_business(app_b, settings=settings_b, state=tmp_path,
                            config={"instance_id": OTHER_INSTANCE_ID}, catalog=app_b.state.model_catalog)
    thread = str(uuid.uuid4())
    prefix_a = daily_api.cloud_owner_prefix(INSTANCE_ID)
    prefix_b = daily_api.cloud_owner_prefix(OTHER_INSTANCE_ID)
    assert prefix_a != prefix_b
    try:
        gateway.answer = "实例答复"
        app_a.state.ledger.accept_message("user:primary", str(uuid.uuid4()), "A 工作页消息", channel="web")
        async with _client_for_app(app_a) as owner_a:
            await _verify_model(owner_a, app_a, gateway)
            sent = await owner_a.post(API + "/cloud/daily/send", headers=INTENT, json={
                "thread": thread, "client_message_id": str(uuid.uuid4()), "text": "A 实例消息"})
            assert sent.status_code == 200 and sent.json()["session_id"] == prefix_a + thread
            await _wait(owner_a, API + "/daily/" + thread, _done)
            titles_a = [item["title"] for item in (await owner_a.get(API + "/daily")).json()]
            assert "A 工作页消息" not in titles_a
        async with _client_for_app(app_b) as owner_b:
            assert (await owner_b.get(API + "/daily")).json() == []
            assert (await owner_b.get(API + "/daily/" + thread)).json() == []
            stream = await owner_b.get(API + "/daily/" + thread + "/stream?once=true")
            assert stream.status_code == 200 and prefix_a not in stream.text
            work_rows = (await owner_b.get(API + "/messages")).json()
            assert all("A 实例消息" not in row["text"] for row in work_rows)
            await _verify_model(owner_b, app_b, gateway)
            sent_b = await owner_b.post(API + "/cloud/daily/send", headers=INTENT, json={
                "thread": thread, "client_message_id": str(uuid.uuid4()), "text": "B 实例消息"})
            assert sent_b.status_code == 200 and sent_b.json()["session_id"] == prefix_b + thread
            await _wait(owner_b, API + "/daily/" + thread, _done)
        async with _client_for_app(app_a) as owner_a:
            rows_a = (await owner_a.get(API + "/daily/" + thread)).json()
            assert [row["text"] for row in rows_a] == ["A 实例消息", "实例答复"]
            assert all(row["session_id"] == prefix_a + thread for row in rows_a)
        with pytest.raises(RuntimeError):
            register_cloud_business(app_a, settings=settings_a, state=tmp_path,
                                    config={"instance_id": OTHER_INSTANCE_ID},
                                    catalog=app_a.state.model_catalog)
        assert app_a.state.daily_owner_context == prefix_a
    finally:
        app_a.state.ledger.dispose()
        app_b.state.ledger.dispose()


async def test_cloud_daily_body_read_rechecks_owner(cloud_daily, gateway, monkeypatch):
    app, settings = cloud_daily.app, cloud_daily.settings
    async with cloud_daily.client() as owner:
        await _verify_model(owner, app, gateway)

    thread = str(uuid.uuid4())
    cid = str(uuid.uuid4())
    send_device = Device("send-body", "test", time.monotonic() + 300)
    real_json = cloud_business_module._daily_json

    async def read_json_then_revoke(request):
        data = await real_json(request)
        send_device.revoked.set()
        return data

    with monkeypatch.context() as m:
        m.setattr(cloud_business_module, "_daily_json", read_json_then_revoke)
        async with cloud_daily.client(owner_device=send_device) as client:
            response = await client.post(API + "/cloud/daily/send", headers=INTENT, json={
                "thread": thread, "client_message_id": cid, "text": "body 读完后撤销"})
            assert response.status_code == 403
    with app.state.ledger.readonly() as db:
        sid = _cloud_sid(thread)
        assert db.scalar(select(func.count()).select_from(S.Message).where(S.Message.session_id == sid)) == 0
        assert db.scalar(select(func.count()).select_from(S.Idempotency).where(
            S.Idempotency.key == f"{sid}:{cid}")) == 0

    stop_thread = str(uuid.uuid4())
    pending = app.state.ledger.accept_message(_cloud_sid(stop_thread), str(uuid.uuid4()), "等待停止", channel="web")
    stop_device = Device("stop-body", "test", time.monotonic() + 300)

    async def read_stop_then_expire(request):
        data = await real_json(request)
        stop_device.until = 0
        return data

    with monkeypatch.context() as m:
        m.setattr(cloud_business_module, "_daily_json", read_stop_then_expire)
        async with cloud_daily.client(owner_device=stop_device) as client:
            response = await client.post(API + "/cloud/daily/stop", headers=INTENT, json={
                "thread": stop_thread, "turn_id": pending.turn_id})
            assert response.status_code == 403
    with app.state.ledger.readonly() as db:
        row = db.scalars(select(S.Message).where(S.Message.turn_id == pending.turn_id)).first()
        assert row.status == "pending"
        assert db.scalar(select(func.count()).select_from(S.Event).where(
            S.Event.kind == "turn_stop_requested")) == 0

    upload_thread = str(uuid.uuid4())
    attach_device = Device("attach-body", "test", time.monotonic() + 300)
    real_bytes = cloud_business_module._daily_attachment_bytes

    async def read_bytes_then_revoke(request):
        data = await real_bytes(request)
        attach_device.revoked.set()
        return data

    with monkeypatch.context() as m:
        m.setattr(cloud_business_module, "_daily_attachment_bytes", read_bytes_then_revoke)
        async with cloud_daily.client(owner_device=attach_device) as client:
            response = await client.post(API + "/cloud/daily/attachments", **_pixel_upload(upload_thread))
            assert response.status_code == 403
    assert not [p for p in settings.attachments_dir.rglob("*") if p.is_file()] if settings.attachments_dir.exists() else True
    with app.state.ledger.readonly() as db:
        assert db.scalar(select(func.count()).select_from(S.Setting).where(
            S.Setting.namespace == "attachment")) == 0


async def test_cloud_daily_accept_and_stop_recheck_owner_after_locks(cloud_daily, gateway, monkeypatch):
    app, settings = cloud_daily.app, cloud_daily.settings
    async with cloud_daily.client() as owner:
        await _verify_model(owner, app, gateway)

    thread = str(uuid.uuid4())
    sid = _cloud_sid(thread)
    handle = AttachmentStore(app.state.ledger, settings).create(sid, PNG, "shot.png")["handle"]
    calls_before = len(gateway.calls)
    send_device = Device("send-lock", "test", time.monotonic() + 300)
    real_lock_scope = ledger_messages.lock_scope
    fired = []

    def lock_then_expire(db, session_id, task_id):
        real_lock_scope(db, session_id, task_id)
        if not fired and session_id == sid:
            fired.append(True)
            send_device.until = 0

    with monkeypatch.context() as m:
        m.setattr(ledger_messages, "lock_scope", lock_then_expire)
        async with cloud_daily.client(owner_device=send_device) as client:
            cid = str(uuid.uuid4())
            response = await client.post(API + "/cloud/daily/send", headers=INTENT, json={
                "thread": thread, "client_message_id": cid, "text": "锁后过期",
                "attachments": [{"handle": handle}]})
            assert response.status_code == 403
    assert fired == [True]
    with app.state.ledger.readonly() as db:
        assert db.scalar(select(func.count()).select_from(S.Message).where(S.Message.session_id == sid)) == 0
        assert db.scalar(select(func.count()).select_from(S.Idempotency).where(
            S.Idempotency.key == f"{sid}:{cid}")) == 0
        assert db.get(S.Setting, ("attachment", handle)).value["bound_message_id"] is None
    assert len(gateway.calls) == calls_before

    stop_thread = str(uuid.uuid4())
    pending = app.state.ledger.accept_message(_cloud_sid(stop_thread), str(uuid.uuid4()), "等待停止", channel="web")
    stop_device = Device("stop-lock", "test", time.monotonic() + 300)
    fired_stop = []

    def expire_after_message_lock(conn, cursor, statement, parameters, context, executemany):
        if not fired_stop and "FROM messages" in statement and "FOR UPDATE" in statement:
            fired_stop.append(True)
            stop_device.until = 0

    event.listen(app.state.ledger._engine, "after_cursor_execute", expire_after_message_lock)
    try:
        async with cloud_daily.client(owner_device=stop_device) as client:
            response = await client.post(API + "/cloud/daily/stop", headers=INTENT, json={
                "thread": stop_thread, "turn_id": pending.turn_id})
            assert response.status_code == 403
    finally:
        event.remove(app.state.ledger._engine, "after_cursor_execute", expire_after_message_lock)
    assert fired_stop == [True]
    with app.state.ledger.readonly() as db:
        row = db.scalars(select(S.Message).where(S.Message.turn_id == pending.turn_id)).first()
        assert row.status == "pending"
        assert db.scalar(select(func.count()).select_from(S.Event).where(
            S.Event.kind == "turn_stop_requested")) == 0


async def test_cloud_daily_attachment_rechecks_owner_at_write_boundaries(cloud_daily, gateway, monkeypatch):
    app, settings = cloud_daily.app, cloud_daily.settings
    thread = str(uuid.uuid4())
    upload = _pixel_upload(thread)

    def no_files():
        return not settings.attachments_dir.exists() or not [
            p for p in settings.attachments_dir.rglob("*") if p.is_file()]

    # Revoke/expire after the temp file is written but before it lands at the final path.
    device_before_land = Device("fsync", "test", time.monotonic() + 300)
    real_fsync = attachments_module.os.fsync
    fired_fsync = []

    def fsync_then_expire(fd):
        real_fsync(fd)
        if not fired_fsync:
            fired_fsync.append(True)
            device_before_land.until = 0

    with monkeypatch.context() as m:
        m.setattr(attachments_module.os, "fsync", fsync_then_expire)
        async with cloud_daily.client(owner_device=device_before_land) as client:
            response = await client.post(API + "/cloud/daily/attachments", **upload)
            assert response.status_code == 403
    assert fired_fsync == [True] and no_files()

    # Expire right after the file lands, before its metadata is registered.
    device_after_land = Device("replace", "test", time.monotonic() + 300)
    real_replace = attachments_module.os.replace
    fired_replace = []

    def replace_then_expire(src, dst):
        real_replace(src, dst)
        if not fired_replace:
            fired_replace.append(True)
            device_after_land.until = 0

    with monkeypatch.context() as m:
        m.setattr(attachments_module.os, "replace", replace_then_expire)
        async with cloud_daily.client(owner_device=device_after_land) as client:
            response = await client.post(API + "/cloud/daily/attachments", **upload)
            assert response.status_code == 403
    assert fired_replace == [True] and no_files()

    # Expire after the attachment row is flushed but before the transaction commits.
    device_tx = Device("register-tx", "test", time.monotonic() + 300)
    fired_tx = []

    def expire_after_insert(conn, cursor, statement, parameters, context, executemany):
        if not fired_tx and "INSERT INTO settings" in statement:
            fired_tx.append(True)
            device_tx.until = 0

    event.listen(app.state.ledger._engine, "after_cursor_execute", expire_after_insert)
    try:
        async with cloud_daily.client(owner_device=device_tx) as client:
            response = await client.post(API + "/cloud/daily/attachments", **upload)
            assert response.status_code == 403
    finally:
        event.remove(app.state.ledger._engine, "after_cursor_execute", expire_after_insert)
    assert fired_tx == [True] and no_files()
    with app.state.ledger.readonly() as db:
        assert db.scalar(select(func.count()).select_from(S.Setting).where(
            S.Setting.namespace == "attachment")) == 0


async def test_cloud_daily_attachment_mime_is_checked_atomically(cloud_daily, gateway):
    app, settings = cloud_daily.app, cloud_daily.settings
    gateway.answer = "收到图片"
    async with cloud_daily.client() as owner:
        await _verify_model(owner, app, gateway)
        thread_img = str(uuid.uuid4())
        thread_jpg = str(uuid.uuid4())
        png_upload = await owner.post(API + "/cloud/daily/attachments", **_pixel_upload(thread_img))
        assert png_upload.status_code == 200 and png_upload.json()["media_type"] == "image/png"
        jpeg_upload = await owner.post(API + "/cloud/daily/attachments",
                                       **{**_pixel_upload(thread_jpg, name="shot.jpg"), "content": JPEG})
        assert jpeg_upload.status_code == 200 and jpeg_upload.json()["media_type"] == "image/jpeg"
        fake_png = await owner.post(API + "/cloud/daily/attachments",
                                    **{**_pixel_upload(thread_img), "content": b"\x89PNG\r\n\x1a\nnot-a-png"})
        assert fake_png.status_code == 422
        fake_jpeg = await owner.post(API + "/cloud/daily/attachments",
                                     **{**_pixel_upload(thread_jpg, name="bad.jpg"), "content": b"\xff\xd8bad"})
        assert fake_jpeg.status_code == 422

        png_send = await owner.post(API + "/cloud/daily/send", headers=INTENT, json={
            "thread": thread_img, "client_message_id": str(uuid.uuid4()), "text": "",
            "attachments": [{"handle": png_upload.json()["handle"]}]})
        assert png_send.status_code == 200
        await _wait(owner, API + "/daily/" + thread_img, _done)
        assert any(block.get("type") == "image" and block["source"]["media_type"] == "image/png"
                   for block in gateway.calls[-1][1]["messages"][-1]["content"])
        jpeg_send = await owner.post(API + "/cloud/daily/send", headers=INTENT, json={
            "thread": thread_jpg, "client_message_id": str(uuid.uuid4()), "text": "",
            "attachments": [{"handle": jpeg_upload.json()["handle"]}]})
        assert jpeg_send.status_code == 200
        await _wait(owner, API + "/daily/" + thread_jpg, _done)
        assert any(block.get("type") == "image" and block["source"]["media_type"] == "image/jpeg"
                   for block in gateway.calls[-1][1]["messages"][-1]["content"])

        thread_txt = str(uuid.uuid4())
        sid_txt = _cloud_sid(thread_txt)
        txt_dto = AttachmentStore(app.state.ledger, settings).create(sid_txt, b"plain text", "fake.png")
        assert txt_dto["media_type"] == "text/plain"
        calls_before = len(gateway.calls)
        cid_txt = str(uuid.uuid4())
        rejected = await owner.post(API + "/cloud/daily/send", headers=INTENT, json={
            "thread": thread_txt, "client_message_id": cid_txt, "text": "伪图",
            "attachments": [{"handle": txt_dto["handle"]}]})
        assert rejected.status_code == 422
        with app.state.ledger.readonly() as db:
            assert db.scalar(select(func.count()).select_from(S.Message).where(
                S.Message.session_id == sid_txt)) == 0
            assert db.scalar(select(func.count()).select_from(S.Idempotency).where(
                S.Idempotency.key == f"{sid_txt}:{cid_txt}")) == 0
            assert db.get(S.Setting, ("attachment", txt_dto["handle"])).value["bound_message_id"] is None
        assert len(gateway.calls) == calls_before

        thread_mix = str(uuid.uuid4())
        sid_mix = _cloud_sid(thread_mix)
        png_dto = AttachmentStore(app.state.ledger, settings).create(sid_mix, PNG, "ok.png")
        txt_dto2 = AttachmentStore(app.state.ledger, settings).create(sid_mix, b"note", "note.txt")
        cid_mix = str(uuid.uuid4())
        mixed = await owner.post(API + "/cloud/daily/send", headers=INTENT, json={
            "thread": thread_mix, "client_message_id": cid_mix, "text": "混合",
            "attachments": [{"handle": png_dto["handle"]}, {"handle": txt_dto2["handle"]}]})
        assert mixed.status_code == 422
        with app.state.ledger.readonly() as db:
            assert db.scalar(select(func.count()).select_from(S.Message).where(
                S.Message.session_id == sid_mix)) == 0
            assert db.scalar(select(func.count()).select_from(S.Idempotency).where(
                S.Idempotency.key == f"{sid_mix}:{cid_mix}")) == 0
            assert db.get(S.Setting, ("attachment", png_dto["handle"])).value["bound_message_id"] is None
            assert db.get(S.Setting, ("attachment", txt_dto2["handle"])).value["bound_message_id"] is None
        assert len(gateway.calls) == calls_before

        thread_exp = str(uuid.uuid4())
        sid_exp = _cloud_sid(thread_exp)
        exp_dto = AttachmentStore(app.state.ledger, settings).create(sid_exp, PNG, "exp.png")
        with app.state.ledger._tx() as db:
            row = db.get(S.Setting, ("attachment", exp_dto["handle"]))
            value = dict(row.value)
            value["expires_at"] = (utcnow() - timedelta(seconds=1)).isoformat()
            row.value = value
        cid_exp = str(uuid.uuid4())
        expired = await owner.post(API + "/cloud/daily/send", headers=INTENT, json={
            "thread": thread_exp, "client_message_id": cid_exp, "text": "过期",
            "attachments": [{"handle": exp_dto["handle"]}]})
        assert expired.status_code == 422
        with app.state.ledger.readonly() as db:
            assert db.scalar(select(func.count()).select_from(S.Message).where(
                S.Message.session_id == sid_exp)) == 0
            assert db.scalar(select(func.count()).select_from(S.Idempotency).where(
                S.Idempotency.key == f"{sid_exp}:{cid_exp}")) == 0

        thread_replay = str(uuid.uuid4())
        sid_replay = _cloud_sid(thread_replay)
        replay_dto = (await owner.post(API + "/cloud/daily/attachments", **_pixel_upload(thread_replay))).json()
        cid_replay = str(uuid.uuid4())
        replay_body = {"thread": thread_replay, "client_message_id": cid_replay, "text": "重放图片",
                       "attachments": [{"handle": replay_dto["handle"]}]}
        first = await owner.post(API + "/cloud/daily/send", headers=INTENT, json=replay_body)
        assert first.status_code == 200
        await _wait(owner, API + "/daily/" + thread_replay, _done)
        calls_after = len(gateway.calls)
        again = await owner.post(API + "/cloud/daily/send", headers=INTENT, json=replay_body)
        assert again.status_code == 200
        assert again.json()["id"] == first.json()["id"] and again.json()["turn_id"] == first.json()["turn_id"]
        assert again.json()["session_id"] == sid_replay
        assert len(gateway.calls) == calls_after
        with app.state.ledger.readonly() as db:
            assert db.scalar(select(func.count()).select_from(S.Message).where(
                S.Message.session_id == sid_replay, S.Message.client_message_id == cid_replay)) == 1
            assert db.scalar(select(func.count()).select_from(S.Message).where(
                S.Message.session_id == sid_replay, S.Message.role == "assistant")) == 1
            assert db.get(S.Setting, ("attachment", replay_dto["handle"])).value["bound_message_id"] == cid_replay


async def test_cloud_daily_replay_rechecks_owner_and_skips_duplicate_side_effects(cloud_daily, gateway, monkeypatch):
    app = cloud_daily.app
    async with cloud_daily.client() as owner:
        await _verify_model(owner, app, gateway)
        scheduled = []

        def record_schedule(turn_id, *, session_id="user:primary", channel="web"):
            scheduled.append((turn_id, session_id, channel))

        monkeypatch.setattr(app.state.runner, "schedule", record_schedule)
        thread = str(uuid.uuid4())
        sid = _cloud_sid(thread)
        cid = str(uuid.uuid4())
        body = {"thread": thread, "client_message_id": cid, "text": "只接受一次"}

        def message_events():
            return [ev for ev in app.state.bus.after(0, session_id=sid) if ev.event == "message"]

        first = await owner.post(API + "/cloud/daily/send", headers=INTENT, json=body)
        assert first.status_code == 200
        receipt = first.json()
        assert receipt["status"] == "pending"
        assert len(scheduled) == 1 and len(message_events()) == 1

        replay = await owner.post(API + "/cloud/daily/send", headers=INTENT, json=body)
        assert replay.status_code == 200
        assert {key: replay.json()[key] for key in (
            "id", "session_id", "client_message_id", "turn_id", "status", "text", "blocks")} == {
            key: receipt[key] for key in (
                "id", "session_id", "client_message_id", "turn_id", "status", "text", "blocks")}
        assert len(scheduled) == 1 and len(message_events()) == 1

        with app.state.ledger._tx() as db:
            row = db.get(S.Message, receipt["id"])
            row.status = "processing"
        processing_replay = await owner.post(API + "/cloud/daily/send", headers=INTENT, json=body)
        assert processing_replay.status_code == 200
        assert processing_replay.json()["id"] == receipt["id"]
        assert processing_replay.json()["turn_id"] == receipt["turn_id"]
        assert processing_replay.json()["status"] == "processing"
        assert len(scheduled) == 1 and len(message_events()) == 1

        replay_device = Device("replay-row-lock", "test", time.monotonic() + 300)
        fired = []

        def expire_after_message_lock(conn, cursor, statement, parameters, context, executemany):
            if not fired and "FROM messages" in statement and "FOR UPDATE" in statement:
                fired.append(True)
                replay_device.until = 0

        event.listen(app.state.ledger._engine, "after_cursor_execute", expire_after_message_lock)
        try:
            async with cloud_daily.client(owner_device=replay_device) as client:
                denied = await client.post(API + "/cloud/daily/send", headers=INTENT, json=body)
        finally:
            event.remove(app.state.ledger._engine, "after_cursor_execute", expire_after_message_lock)
        assert denied.status_code == 403
        assert receipt["text"] not in denied.text
        assert receipt["id"] not in denied.text and cid not in denied.text
        assert fired == [True]
        assert len(scheduled) == 1 and len(message_events()) == 1
        with app.state.ledger.readonly() as db:
            rows = db.scalars(select(S.Message).where(
                S.Message.session_id == sid, S.Message.client_message_id == cid)).all()
            assert [row.id for row in rows] == [receipt["id"]]
            assert rows[0].status == "processing"


async def test_cloud_daily_first_accept_rechecks_owner_before_commit(cloud_daily, gateway, monkeypatch):
    app = cloud_daily.app
    async with cloud_daily.client() as owner:
        await _verify_model(owner, app, gateway)
        scheduled = []
        monkeypatch.setattr(app.state.runner, "schedule",
                            lambda turn_id, *, session_id="user:primary", channel="web":
                            scheduled.append((turn_id, session_id, channel)))
        cases = (
            ("session-lock", lambda sql: "pg_advisory_xact_lock" in sql),
            ("message-lock", lambda sql: "FROM messages" in sql and "FOR UPDATE" in sql),
            ("commit-boundary", lambda sql: "INSERT INTO idempotency" in sql),
        )
        for label, predicate in cases:
            thread = str(uuid.uuid4())
            sid = _cloud_sid(thread)
            cid = str(uuid.uuid4())
            text = f"授权过期-{label}"
            body = {"thread": thread, "client_message_id": cid, "text": text}
            device = Device(label, "test", time.monotonic() + 300)
            fired = []

            def expire_after(conn, cursor, statement, parameters, context, executemany,
                             *, _predicate=predicate, _fired=fired, _device=device):
                if not _fired and _predicate(statement):
                    _fired.append(True)
                    _device.until = 0

            event.listen(app.state.ledger._engine, "after_cursor_execute", expire_after)
            try:
                async with cloud_daily.client(owner_device=device) as client:
                    response = await client.post(API + "/cloud/daily/send", headers=INTENT, json=body)
            finally:
                event.remove(app.state.ledger._engine, "after_cursor_execute", expire_after)
            assert response.status_code == 403, label
            assert fired == [True], label
            assert text not in response.text and cid not in response.text, label
            events = [ev for ev in app.state.bus.after(0, session_id=sid) if ev.event == "message"]
            assert events == [] and scheduled == [], label
            with app.state.ledger.readonly() as db:
                assert db.scalar(select(func.count()).select_from(S.Message).where(
                    S.Message.session_id == sid)) == 0, label
                assert db.scalar(select(func.count()).select_from(S.Idempotency).where(
                    S.Idempotency.key == f"{sid}:{cid}")) == 0, label
                assert db.get(S.Session, sid) is None, label


async def test_cloud_daily_integrity_recovery_rechecks_owner_and_has_single_side_effect(
        cloud_daily, gateway, monkeypatch):
    app = cloud_daily.app
    async with cloud_daily.client() as owner:
        await _verify_model(owner, app, gateway)
        scheduled = []

        def record_schedule(turn_id, *, session_id="user:primary", channel="web"):
            scheduled.append((turn_id, session_id, channel))

        monkeypatch.setattr(app.state.runner, "schedule", record_schedule)
        thread = str(uuid.uuid4())
        sid = _cloud_sid(thread)
        cid = str(uuid.uuid4())
        body = {"thread": thread, "client_message_id": cid, "text": "冲突恢复只接受一次"}

        def message_events():
            return [ev for ev in app.state.bus.after(0, session_id=sid) if ev.event == "message"]

        first = await owner.post(API + "/cloud/daily/send", headers=INTENT, json=body)
        assert first.status_code == 200
        receipt = first.json()
        assert len(scheduled) == 1 and len(message_events()) == 1

        def raise_conflict(*args, **kwargs):
            raise IntegrityError("INSERT INTO messages", {}, RuntimeError("duplicate"))

        monkeypatch.setattr(ledger_api, "accept_message_in_tx", raise_conflict)
        recovered = await owner.post(API + "/cloud/daily/send", headers=INTENT, json=body)
        assert recovered.status_code == 200
        assert {key: recovered.json()[key] for key in (
            "id", "session_id", "client_message_id", "turn_id", "status", "text", "blocks")} == {
            key: receipt[key] for key in (
                "id", "session_id", "client_message_id", "turn_id", "status", "text", "blocks")}
        assert len(scheduled) == 1 and len(message_events()) == 1

        recovery_device = Device("recovery-row-lock", "test", time.monotonic() + 300)
        fired = []

        def expire_after_message_lock(conn, cursor, statement, parameters, context, executemany):
            if not fired and "FROM messages" in statement and "FOR UPDATE" in statement:
                fired.append(True)
                recovery_device.until = 0

        event.listen(app.state.ledger._engine, "after_cursor_execute", expire_after_message_lock)
        try:
            async with cloud_daily.client(owner_device=recovery_device) as client:
                denied = await client.post(API + "/cloud/daily/send", headers=INTENT, json=body)
        finally:
            event.remove(app.state.ledger._engine, "after_cursor_execute", expire_after_message_lock)
        assert denied.status_code == 403
        assert receipt["text"] not in denied.text
        assert receipt["id"] not in denied.text and cid not in denied.text
        assert fired == [True]
        assert len(scheduled) == 1 and len(message_events()) == 1
        with app.state.ledger.readonly() as db:
            assert db.scalar(select(func.count()).select_from(S.Message).where(
                S.Message.session_id == sid)) == 1
            assert db.scalar(select(func.count()).select_from(S.Idempotency).where(
                S.Idempotency.key == f"{sid}:{cid}")) == 1


def test_daily_completion_publishes_runtime_daily_turn(database, tmp_path):
    async def stream(system, messages, tools):
        yield StreamEvent(kind="text_delta", text="完成")
        yield StreamEvent(kind="message_end")

    cfg = _settings(database, tmp_path)
    thread_id = str(uuid.uuid4())
    path = f"/api/v1/user/daily/{thread_id}"
    with TestClient(create_app(cfg, stream_fn=stream)) as client:
        bus = client.app.state.bus
        cursor = bus.cursor
        accepted = client.post(path, json={"client_message_id": str(uuid.uuid4()), "text": "ping"})
        assert accepted.status_code == 200
        turn_id = accepted.json()["turn_id"]
        for _ in range(150):
            rows = client.get(path).json()
            if len(rows) >= 2 and rows[0]["status"] == "done":
                break
            time.sleep(0.02)
        events = bus.after(cursor, channel="web", session_id="user:primary")
        daily_events = [e.data["daily_turn"] for e in events if e.event == "runtime" and "daily_turn" in e.data]
        assert any(d["phase"] == "start" and d["turn_id"] == turn_id and d["thread_id"] == thread_id for d in daily_events)
        assert any(d["phase"] == "end" and d["turn_id"] == turn_id and d["thread_id"] == thread_id and d["status"] == "done" for d in daily_events)


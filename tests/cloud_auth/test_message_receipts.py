"""Isolated replay contract: no production provider, account, or persistent service."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from pivot_app.api import user as user_routes
from pivot_cloud.auth import COOKIE
from pivot_ledger import schema as S
from tests.cloud_auth.test_cloud_entry import API, DEVICE, client, login, make_gateway


def test_same_authenticated_receipt_is_new_only_once(database, tmp_path, monkeypatch):
    gate = make_gateway(database, tmp_path)
    ledger, bus, runner = gate.app.state.ledger, gate.app.state.bus, gate.app.state.runner
    cid = "synthetic-same-receipt"
    body = {"client_message_id": cid, "text": "只核对这条测试消息。"}
    calls = []
    monkeypatch.setattr(runner, "schedule", lambda turn_id, **_: calls.append(turn_id))

    async def authenticated_cookie():
        async with client(gate) as session:
            assert (await session.post(API + "/messages", json=body, headers=DEVICE)).status_code == 401
            return await login(session)

    async def send(cookie, request_body):
        async with client(gate) as session:
            session.cookies.set(COOKIE, cookie)
            return await session.post(API + "/messages", json=request_body, headers=DEVICE)

    try:
        cookie = asyncio.run(authenticated_cookie())
        rendezvous = Barrier(2)
        call = user_routes._call

        def outside_transaction(fn, *args, **kwargs):
            if fn.__name__ in {"accept_message", "accept_message_once"} and args[1] == cid:
                rendezvous.wait(timeout=8)
            return call(fn, *args, **kwargs)

        with monkeypatch.context() as scheduled:
            scheduled.setattr(user_routes, "_call", outside_transaction)
            with ThreadPoolExecutor(max_workers=2) as pool:
                first, second = (pool.submit(asyncio.run, send(cookie, body)) for _ in range(2))
                replies = [first.result(timeout=12), second.result(timeout=12)]
        assert [item.status_code for item in replies] == [200, 200]
        receipts = [item.json() for item in replies]
        turn_id = receipts[0]["turn_id"]
        duplicate_flags = sorted(item["duplicate"] for item in receipts)
        message_events = [e for e in bus.after(0) if e.event == "message"]
        print(f"same authenticated CID: receipt_duplicate={duplicate_flags}, initial_SSE={len(message_events)}")
        assert {item["turn_id"] for item in receipts} == {turn_id}
        assert {item["message_id"] for item in receipts} == {receipts[0]["message_id"]}
        assert duplicate_flags == [False, True]
        assert len(message_events) == 1 and message_events[0].data["message"]["turn_id"] == turn_id
        assert calls == [turn_id, turn_id]  # a pending replay may recover a missed scheduler nudge

        conflict = asyncio.run(send(cookie, {**body, "text": "不同的测试内容。"}))
        assert conflict.status_code == 409
        assert len(bus.after(0)) == 1 and calls == [turn_id, turn_id]
        with ledger.readonly() as db:
            assert db.query(S.Message).filter_by(session_id="user:primary", client_message_id=cid).count() == 1
        with ThreadPoolExecutor(max_workers=2) as pool:
            claims = list(pool.map(lambda owner: ledger.claim_turn(turn_id, owner), ("owner-one", "owner-two")))
        assert sum(claim is not None for claim in claims) == 1

        independent = asyncio.run(send(cookie, {"client_message_id": "synthetic-independent",
                                                "text": "另一条独立测试消息。"}))
        assert independent.status_code == 200 and independent.json()["duplicate"] is False
        assert independent.json()["turn_id"] != turn_id
        assert len(bus.after(0)) == 2
    finally:
        ledger.dispose()


def test_same_card_format_receipt_keeps_one_user_message_and_original_report(database, tmp_path, monkeypatch):
    from hashlib import sha256

    import httpx
    from pivot_app import AppSettings, create_app
    from tests.test_card_presentation import FORMAT, RENDERED, ROOT, SOURCE, seed, snapshot

    settings = AppSettings(root_dir=ROOT, port=19321, database_url=database, admin_token="synthetic-only",
                           model_gateway_url="http://127.0.0.1:1", model_api_key="synthetic-only",
                           router_model="", use_fake_router=True, artifacts_dir=tmp_path / "artifacts",
                           attachments_dir=tmp_path / "attachments")
    app = create_app(settings)
    ledger, bus, runner = app.state.ledger, app.state.bus, app.state.runner
    cid = "synthetic-card-receipt"
    monkeypatch.setattr(runner, "schedule", lambda *_, **__: None)

    async def request(body):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as session:
            return await session.post("/api/v1/user/messages", json=body)

    try:
        card = seed(ledger)
        previous = snapshot(ledger, card)
        source_sha = sha256(SOURCE.encode()).hexdigest()
        body = {"client_message_id": cid, "text": FORMAT, "task_ref": card}
        rendezvous = Barrier(2)
        call = user_routes._call

        def outside_transaction(fn, *args, **kwargs):
            if fn.__name__ in {"accept_message", "accept_message_once"} and args[1] == cid:
                rendezvous.wait(timeout=8)
            return call(fn, *args, **kwargs)

        with monkeypatch.context() as scheduled:
            scheduled.setattr(user_routes, "_call", outside_transaction)
            with ThreadPoolExecutor(max_workers=2) as pool:
                first, second = (pool.submit(asyncio.run, request(body)) for _ in range(2))
                responses = [first.result(timeout=12), second.result(timeout=12)]
        assert [item.status_code for item in responses] == [200, 200]
        receipts = [item.json() for item in responses]
        turn_id = receipts[0]["turn_id"]
        assert {item["turn_id"] for item in receipts} == {turn_id}
        assert sorted(item["duplicate"] for item in receipts) == [False, True]
        assert len(bus.after(0)) == 1

        publication = asyncio.run(runner.process(turn_id))
        assert publication is not None
        with ledger.readonly() as db:
            user, = db.query(S.Message).filter_by(role="user", turn_id=turn_id).all()
            assistant, = db.query(S.Message).filter_by(role="assistant", turn_id=turn_id).all()
            assert user.task_id == assistant.task_id == card
            assert assistant.text == RENDERED
            assert sha256(db.get(S.Task, card).latest_result.encode()).hexdigest() == source_sha
        assert snapshot(ledger, card) == previous
    finally:
        ledger.dispose()

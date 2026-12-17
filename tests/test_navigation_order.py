from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from pivot_app.api.navigation import register_navigation
from pivot_ledger import Ledger
from pivot_ledger.views import snapshot

ORIGIN = "http://127.0.0.1:19113"
PATH = "/api/v1/user/navigation"
OWNER = "local-navigation-owner-test-only"
INITIAL = {"revision": 0, "order": []}
ORDER = ["screen:schedules", "chat", "action:feedback", "work", "screen:plugins", "magpie", "settings"]


def client(ledger, cookie=OWNER):
    app = FastAPI()
    router = APIRouter(prefix="/api/v1/user")
    register_navigation(router, ledger, SimpleNamespace(terminal_cookie=cookie, host="127.0.0.1", public_origin=""))
    app.include_router(router)
    return TestClient(app, base_url=ORIGIN, cookies={"pivot_owner": cookie}, headers={"Origin": ORIGIN})


def test_only_authenticated_same_origin_clients_may_change_the_order():
    api = client(None)
    assert api.put(PATH, json=INITIAL, headers={"Origin": "https://other.invalid"}).status_code == 403
    del api.headers["Origin"]
    assert api.put(PATH, json=INITIAL).status_code == 403
    assert api.get(PATH, headers={"X-Forwarded-Host": "other.invalid"}).status_code == 403
    api.cookies.clear()
    assert api.get(PATH).status_code == 403
    assert api.put(PATH, json=INITIAL, headers={"Origin": ORIGIN}).status_code == 403


@pytest.mark.parametrize("invalid", [
    {"order": ["work", "work"]}, {"order": ["more"]}, {"order": ["action:"]}, {"order": ["screen:x\n"]},
    {"order": [f"screen:{n}" for n in range(129)]}, {"owner": "other"}, {"revision": True},
])
def test_order_format_is_bounded_and_does_not_take_an_identity(invalid):
    assert client(None).put(PATH, json=INITIAL | invalid).status_code == 422


def test_owner_order_across_clients_and_simultaneous_first_saves(database):
    ledger = Ledger(database)
    try:
        desktop, phone = client(ledger), client(ledger)
        assert desktop.get(PATH).json() == INITIAL
        first = {"revision": 0, "order": ORDER}
        with ThreadPoolExecutor(max_workers=2) as pool:
            writes = list(pool.map(lambda c: c.put(PATH, json=first), [desktop, phone]))
        assert sorted(r.status_code for r in writes) == [200, 409]
        reply = phone.get(PATH)
        assert reply.json() == {"revision": 1, "order": ORDER}
        assert "no-store" in reply.headers["Cache-Control"]
        assert client(ledger, "different-owner").get(PATH).json() == INITIAL
        with ledger.readonly() as db:
            assert snapshot(db, "user:primary")["preferences"] == {}
        assert phone.put(PATH, json={"revision": 1, "order": []}).status_code == 200
        assert desktop.put(PATH, json=first).status_code == 409
        assert desktop.get(PATH).json() == {"revision": 2, "order": []}
    finally:
        ledger.dispose()

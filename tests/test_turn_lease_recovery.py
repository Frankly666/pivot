"""Exercise the real recovery sweep and session handoff without an engine or a Worker."""
from contextlib import nullcontext
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from pivot_app.runner import TurnRunner
from pivot_ledger import Ledger, messages, schema as S
from pivot_ledger.types import sha256_text

NOW = datetime(2026, 12, 13, 12, tzinfo=UTC)
PAST = "2026-12-13T19:59:59+08:00"
FUTURE = "2026-12-13T12:00:01Z"


class Rows(Ledger):
    def __init__(self):
        self.rows = []
        self.owners = {}

    def append(self, turn_id, status, lease=None, *, session="web", channel="web", role="user"):
        self.rows.append(S.Message(turn_id=turn_id, status=status, role=role, session_id=session,
                                   channel=channel, text="PRIVATE MESSAGE"))
        if lease is not None:
            self.owners[turn_id] = S.Setting(value={"lease_until": lease, "owner": "PRIVATE OWNER"})

    def readonly(self):
        return nullcontext(self)

    def get(self, entity, key):
        assert entity is S.Setting and key[0] == "turn_owner"
        return self.owners.get(key[1])

    def scalars(self, stmt):
        entity = stmt.column_descriptions[0]["entity"]
        if entity is S.Setting:
            p = stmt.compile().params
            keys = p.get("key_1", ())
            rows = []
            for key in keys:
                row = self.get(S.Setting, ("turn_owner", key))
                if row is not None:
                    row.key = key
                    rows.append(row)
            return rows
        assert entity is S.Message
        p = stmt.compile().params
        rows = [m for m in self.rows if m.role in p["role_1"] and m.status in p.get("status_1", [m.status])
                and m.session_id == p.get("session_id_1", m.session_id) and m.turn_id == p.get("turn_id_1", m.turn_id)]
        return SimpleNamespace(all=lambda: rows, first=lambda: rows[0] if rows else None)


class Recovery(TurnRunner):
    def __init__(self, ledger):
        self._ledger = ledger
        self.scheduled = []

    def schedule(self, turn_id, *, session_id, channel):
        self.scheduled.append((turn_id, session_id, channel))


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    monkeypatch.setattr(messages, "utcnow", lambda: NOW)


@pytest.mark.parametrize("metadata", [
    {}, None, [], {"lease_until": None}, {"lease_until": ""}, {"lease_until": 123},
    {"lease_until": "not a time"}, {"lease_until": "2000-01-01T00:00:00"},
])
def test_invalid_lease_is_never_treated_as_expired(metadata):
    store = Rows()
    store.append("pending", "pending")
    store.append("processing", "processing")
    store.append("healthy", "processing", PAST)
    for key in ("pending", "processing"):
        store.owners[key] = S.Setting(value=metadata)
    assert store.recoverable_turns() == ["healthy"]
    assert all(store.owners[key].value is metadata for key in ("pending", "processing"))
    assert [m.status for m in store.rows] == ["pending", "processing", "processing"]


def test_only_pending_without_owner_or_expired_leases_are_recoverable():
    store = Rows()
    store.append("orphan", "processing")
    store.append("current", "processing", FUTURE)
    store.append("awaiting", "pending", FUTURE)
    store.append("unclaimed", "pending")
    store.append("boundary", "processing", NOW.isoformat())
    store.append("expired", "pending", PAST)
    store.append("settled", "done", PAST)
    assert store.recoverable_turns() == ["unclaimed", "boundary", "expired"]


async def test_mixed_sweep_preserves_each_channel_and_does_not_log_private_data(caplog):
    store = Rows()
    store.append("daily", "pending", session="daily:mock")
    store.append("broken", "processing", "PRIVATE MALFORMED LEASE", session="PRIVATE SESSION")
    store.append("wake", "processing", PAST, session="im:mock", channel="im", role="wake")
    store.append("not-yet", "processing", FUTURE, session="im:mock", channel="im")
    runner = Recovery(store)
    await runner.recover()
    assert runner.scheduled == [("daily", "daily:mock", "web"), ("wake", "im:mock", "im")]
    runner.scheduled.clear()
    await runner.recover("im:mock")
    assert runner.scheduled == [("wake", "im:mock", "im")]
    assert store.recoverable_turns() == ["daily", "wake"]
    assert store.recoverable_turns("PRIVATE SESSION") == []
    assert caplog.text.count(sha256_text("broken")[:12]) == 1
    assert "PRIVATE" not in caplog.text
    assert store.owners["broken"].value["lease_until"] == "PRIVATE MALFORMED LEASE"


def test_storage_failures_are_not_silently_treated_as_bad_timestamps(monkeypatch):
    store = Rows()
    store.append("one", "processing", PAST)

    def fail(*_args):
        raise ValueError("failed to read owner")

    monkeypatch.setattr(store, "get", fail)
    with pytest.raises(ValueError, match="failed to read owner"):
        store.recoverable_turns()

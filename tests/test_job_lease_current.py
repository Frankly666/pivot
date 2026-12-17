"""Only in-memory defensive checks: no HTTP services, real credentials or database."""
from contextlib import nullcontext
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import Mock, patch

import httpx
import pytest
from fastapi import APIRouter, FastAPI

from pivot_app.api import worker as worker_api
from pivot_ledger import Ledger, LedgerError, schema as S
from pivot_ledger.guard import ingest_event_in_tx
from pivot_ledger.types import sha256_text, utcnow

BODY = b"synthetic"
DIGEST = sha256_text(BODY.decode())


def rows():
    clock = utcnow()
    task = S.Task(id="card", state="working", access="readonly", dispatch_spec={}, iteration=1, artifacts=[])
    job = S.Job(id="job", task_id=task.id, state="leased", worker_id="node", fencing_token=2,
                lease_token_hash=sha256_text("current"), lease_until=clock+timedelta(seconds=30),
                envelope={"goal":"离线样本"}, iteration=1, attempts=1)
    worker = S.Worker(id="node", revoked=False, paused=False)
    db = Mock(info={})
    db.get.side_effect = lambda cls, key, **kw: {S.Task:task, S.Job:job, S.Worker:worker}.get(cls)
    db.scalar.return_value = task
    db.scalars.return_value.first.return_value = job
    db.execute.return_value.first.return_value = None
    return SimpleNamespace(job=job, task=task, db=db, worker=worker, now=clock)


def event(r, kind="heartbeat"):
    return dict(event_id="event", job_id=r.job.id, kind=kind, fencing_token=2, lease_token="current",
                summary="已核对 12 件实物，记录一致。", occurred_at=r.now)


@pytest.mark.parametrize("kind", ["heartbeat", "progress", "completed", "transient_error"])
@pytest.mark.parametrize("deadline", [-1, 0, None])
def test_lease_deadline_is_exclusive_before_the_sweep(kind, deadline):
    r = rows()
    until = None if deadline is None else r.now + timedelta(seconds=deadline)
    r.job.lease_until = until
    ack = ingest_event_in_tx(r.db, "node", event(r, kind), now=r.now)
    assert ack.status == "rejected_stale_fencing" and ack.cancel
    assert (r.job.lease_until, r.job.state, r.job.fencing_token) == (until, "leased", 2)
    assert r.worker.last_seen_at is None


def test_clock_is_sampled_after_row_locks_and_existing_ack_still_replays():
    r = rows()
    def after_locks():
        assert "FOR UPDATE" in str(r.db.scalar.call_args.args[0])
        assert "FOR UPDATE" in str(r.db.scalars.call_args.args[0])
        return r.job.lease_until
    with patch("pivot_ledger.guard.utcnow", side_effect=after_locks):
        assert ingest_event_in_tx(r.db, "node", event(r)).cancel
    r = rows()
    ev = event(r, "completed")
    assert ingest_event_in_tx(r.db, "node", ev, now=r.now).status == "accepted"
    assert r.job.state == "done"
    r.db.get.side_effect = lambda cls, key, **kw: S.Event(id="event") if cls is S.Event else None
    assert ingest_event_in_tx(r.db, "node", ev).status == "duplicate"


def ledger(r):
    class Memory(Ledger):
        def __init__(self):
            pass

        def _tx(self):
            return nullcontext(r.db)
    return Memory()


def upload(r, **kwargs):
    return ledger(r).put_artifact("node", r.job.id, DIGEST, "report", "demo", len(BODY),
                                  lease_token="current", **kwargs)


@pytest.mark.parametrize("case", ["expired", "missing", "no_hash", "released", "cancelled",
                                  "blocked", "completed", "old_owner", "revoked", "closed_task"])
def test_only_current_live_owner_can_register(case):
    r = rows()
    if case == "expired":
        r.job.lease_until = r.now - timedelta(seconds=1)
    elif case == "missing":
        r.job.lease_until = None
    elif case == "no_hash":
        r.job.lease_token_hash = None
    elif case == "old_owner":
        r.job.lease_token_hash = sha256_text("rotated")
    elif case == "revoked":
        r.worker.revoked = True
    elif case == "closed_task":
        r.task.state = "done"
    else:
        r.job.state = {"released":"pending","cancelled":"dead","blocked":"blocked","completed":"done"}[case]
    with pytest.raises(LedgerError) as err:
        upload(r)
    assert err.value.status == 403
    r.db.execute.assert_not_called()


def test_parallel_gate_not_terminal_and_persistence_precedes_registration():
    r = rows()
    r.task.state = "waiting"
    def persist():
        assert "FOR UPDATE" in str(r.db.scalar.call_args.args[0])
        assert "FOR UPDATE" in str(r.db.scalars.call_args.args[0])
        assert not any("INSERT INTO events" in str(c.args[0]) for c in r.db.execute.call_args_list)
    save = Mock(side_effect=persist)
    assert upload(r, persist=save).sha256 == DIGEST
    save.assert_called_once()
    assert sum("INSERT INTO events" in str(c.args[0]) for c in r.db.execute.call_args_list) == 1
    r = rows()
    with pytest.raises(OSError):
        upload(r, persist=Mock(side_effect=OSError("test")))
    assert not any("INSERT INTO events" in str(c.args[0]) for c in r.db.execute.call_args_list)


async def test_storage_callback_only_reached_for_current_lease(tmp_path):
    r = rows()
    root = tmp_path / "synthetic"
    app, api = FastAPI(), APIRouter()
    worker_api._register_blobs(api, ledger(r), Mock(), SimpleNamespace(artifacts_dir=root))
    app.include_router(api)
    async def local_fixture(request, unused):
        return "node", BODY
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://fixture.invalid") as c:
        with patch.object(worker_api, "_auth_worker", local_fixture):
            headers = {"X-Pivot-Job":r.job.id,"X-Pivot-Lease":"current"}
            r.job.lease_until = r.now - timedelta(seconds=1)
            assert (await c.put("/artifacts/"+DIGEST,headers=headers)).status_code == 403
            assert not root.exists()
            r.job.lease_until = utcnow()+timedelta(seconds=30)
            assert (await c.put("/artifacts/"+DIGEST,headers=headers)).status_code == 200
            assert (root/DIGEST).read_bytes() == BODY
            assert len(list(root.iterdir())) == 1

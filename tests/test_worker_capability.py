"""Offline executor reports through the claim handler, candidate and lease checks."""
from contextlib import nullcontext
from subprocess import CompletedProcess, TimeoutExpired
from unittest.mock import Mock, patch

import httpx
import pytest
from fastapi import APIRouter, FastAPI

from pivot_app.api import worker
from pivot_ledger import Ledger, schema as S
from pivot_ledger.jobs import available_executors
from pivot_ledger.placement import _labels_match
from pivot_ledger.types import utcnow
from pivot_worker.config import WorkerConfig
from pivot_worker.executors import ClaudeCodeExecutor
from pivot_worker.host import WorkerHost

NAME = "claude-code"
KEY = "executor:" + NAME


class Store(Ledger):
    """One fresh worker, one eligible job. No engine, processes or actual work."""
    def __init__(self):
        self._release_fence = None
        self.info = {}
        self.node = S.Worker(id="w", name="synthetic", capacity=1, last_seen_at=utcnow(),
                             labels={"coordinator_v1": True}, paused=False, revoked=False)
        self.task = S.Task(id="t", state="queued", access="readonly", dispatch_spec={})
        self.job = S.Job(id="j", task_id="t", state="pending", requires=["coordinator_v1", KEY],
                         envelope={"executor": NAME}, attempts=0, fencing_token=1)

    def _tx(self):
        return nullcontext(self)

    def get(self, cls, key):
        return {S.Worker: self.node, S.Task: self.task, S.Setting: None}[cls]

    def scalars(self, stmt):
        entity = stmt.column_descriptions[0]["entity"]
        if entity is S.Worker:
            return [self.node]
        assert entity is S.Job
        return Mock(all=lambda: [self.job] if self.job.state == "pending" else [])

    def scalar(self, stmt):
        return None if stmt.column_descriptions[0]["entity"] is S.Message else 0

    def execute(self, stmt, params=None):
        assert str(stmt).startswith(("SELECT pg_advisory", "UPDATE tasks", "INSERT INTO events"))


async def submit(store, inventory, **labels):
    async def synthetic_identity(request, ledger):
        return store.node.id, await request.body()

    app = FastAPI()
    router = APIRouter(prefix="/api/v1/worker")
    worker._register_claim_and_events(router, store, Mock(), Mock())
    app.include_router(router)
    body = {"free_slots": 1, "labels": {"coordinator_v1": True, **labels}, "executors": inventory}
    with patch.object(worker, "_auth_worker", synthetic_identity):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as cli:
            return (await cli.post("/api/v1/worker/claim", json=body)).status_code


def inventory(binary, result=None):
    cfg = WorkerConfig(server_url="http://test", worker_id="w", secret="", name="synthetic")
    host = WorkerHost(cfg, client=Mock(), executors={NAME: ClaudeCodeExecutor()})
    with patch("pivot_worker.executors.shutil.which", return_value=binary), \
            patch("pivot_worker.executors.subprocess.run", side_effect=[result]):
        return host.executor_inventory()


async def test_missing_cli_remains_pending_then_healthy_report_can_lease_once():
    store = Store()
    missing = inventory(None)
    assert missing[0]["version"] == "unavailable"
    assert await submit(store, missing, **{KEY: True}) == 204
    assert NAME not in available_executors(store, store.task)
    assert not store.node.labels.get(KEY) and not store.node.labels.get("attachment_input")
    assert (store.job.state, store.job.attempts, store.job.fencing_token) == ("pending", 0, 1)
    healthy = inventory("synthetic", CompletedProcess([], 0, "2.1.0 (Claude Code)"))
    assert await submit(store, healthy) == 200
    assert NAME in available_executors(store, store.task)
    assert store.node.labels["attachment_input"] is True
    assert (store.job.state, store.job.attempts, store.job.fencing_token) == ("leased", 1, 2)
    assert await submit(store, missing) == 204
    assert (store.job.state, store.job.attempts, store.job.fencing_token) == ("leased", 1, 2)


@pytest.mark.parametrize("error", [CompletedProcess([], 1, "diagnostic"), TimeoutExpired("probe", 5), OSError()])
def test_failed_probe_reports_no_output_as_a_version(error):
    assert inventory("synthetic", error)[0]["version"] == "unavailable"


@pytest.mark.parametrize("value", [
    None, False, 0, -1, "", "  ", "0", " False ", "OFF", "none", "null", " unavailable ",
    "unknown", "disabled", "missing", [], {"version": "1"},
])
async def test_explicit_negative_report_cannot_reactivate_an_old_label(value):
    store = Store()
    store.node.labels[KEY] = value
    assert NAME not in available_executors(store, store.task)
    assert store.claim_job("w", 1).job_id is None
    assert await submit(store, [{"name": NAME, "version": value}], **{KEY: "old"}) == 204
    assert not store.node.labels.get(KEY)
    assert store.job.attempts == 0


@pytest.mark.parametrize("value", [True, 1, "1", "installed", "2.0.0", "toml-1.0", "fake-1.0"])
async def test_positive_legacy_labels_still_allow_work(value):
    store = Store()
    assert await submit(store, [], **{KEY: value}) == 200
    assert available_executors(store, store.task) == {NAME}


async def test_name_only_legacy_inventory_and_mixed_capabilities():
    store = Store()
    other = {"name": "other", "version": "unavailable", "attachment_input": True}
    assert await submit(store, [other, {"name": NAME}]) == 200
    assert not store.node.labels.get("attachment_input")
    assert available_executors(store, store.task) == {NAME}


def test_exact_version_requirement_does_not_reactivate_unavailable_or_change_other_labels():
    labels = {KEY: "unavailable", "os": "linux", "custom": "unknown"}
    assert not _labels_match([KEY + "=unavailable"], labels)
    assert _labels_match(["custom", "os=linux"], labels)
    assert _labels_match([KEY + "=1"], {KEY: "1"})
    assert not _labels_match([KEY + "=2"], {KEY: "1"})

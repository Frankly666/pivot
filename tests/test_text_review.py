"""Only the server-issued text companion can pick up the built-in review."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier

import pytest

from pivot_app.api.worker import ClaimReq, _claim_labels
from pivot_app.first_run import ready
from pivot_ledger import Ledger, LedgerError
from pivot_ledger.types import TaskSpec, sha256_text

MODEL = "workbuddy/hy4std"
LABELS = {"os": "darwin", "executor:claude-code": "2.1.353", "coordinator_v1": True,
          "text_review_v1": True, "readonly_only": True, "review:" + MODEL: True}
SPEC = TaskSpec("check", "sum", "research", model=MODEL, text_review=True,
                requires=("os=linux|darwin", "text_review_v1=True", "review:" + MODEL + "=True"))


@pytest.fixture
def ledger(database):
    db = Ledger(database)
    db.issue_join_code(code_id="check", digest=sha256_text("once"), ttl_s=600,
                       uses=1, classes=["claude-code"], text_only=True)
    try:
        yield db
    finally:
        db.dispose()


def test_companion_code_consumed_once_even_with_concurrent_enrollment(ledger):
    start = Barrier(2)

    def run():
        start.wait()
        try:
            return ledger.enroll("once", "test", LABELS, 1, require_text=True)
        except LedgerError as error:
            assert error.status == 401
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [pool.submit(run) for _ in range(2)]
        worker, = [r.result() for r in results if r.result()]
    assert worker.worker_id.startswith("wrk_text_") and not worker.labels
    assert not ready(ledger, MODEL)
    with pytest.raises(LedgerError):
        ledger.enroll(ledger.create_join_code(), "normal", {}, 1, require_text=True)


def test_placement_separates_regular_work_and_validates_availability(ledger):
    wid = ledger.enroll("once", "text", {}, 1, require_text=True).worker_id
    normal = ledger.enroll(ledger.create_join_code(), "normal", LABELS, 1).worker_id
    ledger.update_worker_presence(wid, LABELS)
    assert ready(ledger, MODEL)
    assert not ready(ledger, "workbuddy/hy4flash")
    regular = ledger.create_task("ordinary", TaskSpec("a", "a", "research"))
    assert not ledger.claim_job(wid, 1).job_id
    review = ledger.create_task("review", SPEC)
    ledger.update_worker_presence(normal, LABELS)
    assert not ledger.claim_job(normal, 1).job_id
    ledger.update_worker_presence(normal, {"os": "darwin", "executor:claude-code": "2.1.353"})
    assert ledger.claim_job(normal, 1).task_id == regular.id
    result = ledger.claim_job(wid, 1)
    assert result.task_id == review.id and result.envelope["text_review_v1"]
    assert not any(result.envelope.get(key) for key in ("attachments", "equipment", "upstream", "repo"))
    ledger.revoke_worker(wid)
    assert not ready(ledger, MODEL)


def test_no_implicit_permissions_or_unverified_adapter(ledger):
    for change in ({"access": "external"}, {"repo": "other"}, {"attachments": ({"handle": "x"},)},
                   {"executor": "codex"}, {"model": "other"}, {"references": (("id", "file"),)}):
        with pytest.raises(ValueError):
            ledger.create_task("invalid", replace(SPEC, **change))
    for capabilities in ({}, {"text_review_v1": "true"}, {"text_review_v1": True, "readonly_only": True}):
        claim = ClaimReq(free_slots=1, capabilities=capabilities, labels=LABELS,
                         executors=[{"name": "claude-code", "version": "unavailable"}])
        assert "text_review_v1" not in _claim_labels(claim)

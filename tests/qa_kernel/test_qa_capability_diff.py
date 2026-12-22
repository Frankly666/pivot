"""B: SQL JSONB capability prefilter vs Python _labels_match, parameterized differential.

Runs on real PostgreSQL. Every case creates a real pending job with the given requires
and checks that claim_job's observable result equals the Python predicate's answer.
"""
from __future__ import annotations

import itertools

import pytest
from sqlalchemy import select, text

from pivot_ledger import Ledger, TaskSpec, schema as S
from pivot_ledger import placement
from pivot_ledger.placement import _labels_match, platform_matches

_eligible_requirements = getattr(placement, "_eligible_requirements", None)

from .conftest import enroll


LABELS = [
    {"os": "linux", "git": "1", "executor:claude-code": "fake-1.0"},
    {"os": "linux", "git": "1", "executor:claude-code": True, "coordinator_v1": True, "readonly_only": True},
    {"os": "darwin", "git": "1", "executor:claude-code": "2.1", "bin:jq": "1.7"},
    {"os": "linux", "executor:claude-code": "0", "coordinator_v1": True, "bin:jq": "1.7"},
    {"os": "linux", "executor:claude-code": "fake", "skill_context": True, "attachment_input": True,
     "text_review_v1": True, "input_only_v1": True, "executor:probe-cli": "3"},
]

REQUIREMENTS = [
    [], ["os=linux"], ["os=darwin"], ["os=linux|darwin"], ["git"],
    ["executor:claude-code"], ["coordinator_v1"], ["bin:jq"], ["bin:jq=1.7"],
    ["executor:probe-cli"], ["skill_context", "attachment_input"], ["missing"],
    ["os=linux", "bin:jq=1.7"], ["os=linux", "executor:claude-code", "coordinator_v1"],
]


@pytest.mark.skipif(_eligible_requirements is None, reason="baseline has no SQL prefilter")
def test_python_predicate_matches_eligible_requirement_set():
    """Pure-function differential, all label/requirement combinations."""
    for labels in LABELS:
        eligible = set(_eligible_requirements(labels))
        for reqs in REQUIREMENTS:
            expected = _labels_match(list(reqs), labels)
            actual = all(req in eligible and
                         (platform_matches(req, labels) if req in ("os=linux", "os=darwin", "os=linux|darwin") else True)
                         for req in reqs)
            assert actual == expected, (labels, reqs, eligible, expected)


@pytest.mark.parametrize("labels,reqs", list(itertools.product(range(len(LABELS)), range(len(REQUIREMENTS)))))
def test_sql_jsonb_prefilter_never_rewrites_python_semantics(qa_database, labels, reqs):
    """Real-PG differential: insert a job, then claim under the exact same labels."""
    label_row, requirements = LABELS[labels], REQUIREMENTS[reqs]
    ledger = Ledger(qa_database, pool_size=3)
    try:
        # Declare only the case's labels, not the harness's baseline labels.
        code = ledger.create_join_code(ttl_s=600, uses=10)
        worker = ledger.enroll(code, "qa", dict(label_row), 4).worker_id
        task = ledger.create_task("diff", TaskSpec("标题", "目标", "research", access="readonly"))
        with ledger._tx() as db:
            job = db.scalar(select(S.Job).where(S.Job.task_id == task.id))
            job.requires = list(requirements)
            jid = job.id
        expected = _labels_match(list(requirements), label_row)
        claim = ledger.claim_job(worker, 2)
        with ledger.readonly() as db:
            state = db.get(S.Job, jid).state
        assert (claim.job_id == jid) == expected, (labels, reqs, label_row, requirements, state)
        assert (state == "leased") == expected
    finally:
        ledger.dispose()


def test_contained_by_uses_jsonb_array_not_json_scalar(qa_database):
    """JSONB prefilter must survive string/number/bool labels without a DB cast error."""
    ledger = Ledger(qa_database)
    try:
        worker = enroll(ledger, labels={"flag": "0", "num": 3, "yes": True})
        task = ledger.create_task("types", TaskSpec("类型", "目标", "research"))
        with ledger._tx() as db:
            db.get(S.Job, db.scalar(select(S.Job.id).where(S.Job.task_id == task.id))).requires = ["flag=0", "num=3", "yes=True"]
        assert ledger.claim_job(worker, 1).task_id == task.id
    finally:
        ledger.dispose()

"""A reported scalar assertion is distinct from an input echo and executor telemetry."""
from hashlib import sha256
from json import dumps
from types import SimpleNamespace

import pytest

from pivot_ledger import schema as S
from pivot_ledger.dependencies import ready
from pivot_ledger.guard import _receipt_problem, ingest_event_in_tx
from pivot_ledger.receipts import problem
from pivot_ledger.requirements import read_report
from pivot_ledger.types import ArtifactItem, utcnow
from pivot_worker.executors import ClaudeCodeExecutor
from pivot_worker.references import with_sources
from tests.test_release_assessment import Store

REQUEST = "交付一份报告，列出原始输入：上游数字=42；给出一句上游结论。"
SOURCE = "原始输入：上游数字=42\n一句上游结论：上游数字=42"
PLACEHOLDER = "empty_or_placeholder_conclusion"


def report_ref(db):
    return {"kind": "report", "sha256": db.digest}


@pytest.mark.parametrize("body", [
    SOURCE,
    SOURCE.replace("结论：上游数字=", "结论：上游数字为"),
    "- 原始数据：库存差值 = 0\r\n- 结论：库存差值为0。",
    "原始输入：余量差值=-2.5\n结论：余量差值为-2.5",
])
def test_scalar_report_only_proves_from_complete_registered_original(body):
    db = Store(REQUEST)
    assert problem(body, {}) == PLACEHOLDER  # a receipt alone is not the report
    assert db.ingest(body).status == "accepted"
    assert read_report(db, report_ref(db), require_full=True) == body
    assert db.events == ["completed"]


@pytest.mark.parametrize("body", [
    "原始输入：上游数字=42",
    "一句上游结论：上游数字为42",
    "标题：上游数字=42",
    "42",
    "上游数字=42",
    "原始输入：上游数字=42\n上游数字=42",
    "原始输入：上游数字=42\n一句上游结论：其他数字=42",
    "原始输入：上游数字=42\n一句上游结论：上游数字为43",
    SOURCE + "\n结论：上游数字为43",
    SOURCE + "\n未核对原始输入。",
    SOURCE + "\n计划核实原文。",
    "> " + SOURCE.replace("\n", "\n> "),
    SOURCE + "\n" + " " * 65_536 + "\n结论：上游数字为43",
    "权限拒绝 1 次",
    "用量 in=42 out=13 cache_read=0 model=workbuddy/hy4std",
])
def test_input_echo_ambiguity_and_clipped_contradiction_do_not_supply_evidence(body):
    db = Store(REQUEST)
    assert db.ingest(body, displayed=SOURCE).status == "rejected_receipt"
    assert not read_report(db, report_ref(db))
    assert db.job.state == "leased"


@pytest.mark.parametrize("mode", ["unregistered", "unavailable", "wrong_sha", "hold", "denial"])
def test_scalar_report_cannot_skip_evidence_gate(mode):
    db = Store(REQUEST, registration=mode != "unregistered", blob=mode != "unavailable")
    db.data = SOURCE.encode()
    db.digest = sha256(db.data).hexdigest()
    artifact = ArtifactItem(**report_ref(db), uri="memory-ref")
    if mode == "wrong_sha":
        db.data = b"unexpected content"
    summary = "没有核对原始输入。" if mode == "denial" else SOURCE
    assert _receipt_problem(db, db.job, summary, {}, [artifact], hold_review=mode == "hold")


@pytest.mark.parametrize("displayed", [
    "原始输入：上游数字=42 一句上游结论：上游数字为43",
    "读取失败",
])
def test_scalar_report_cannot_rescue_an_inconsistent_user_visible_summary(displayed):
    db = Store(REQUEST)
    ack = db.ingest(SOURCE, displayed=displayed)
    assert (ack.status, ack.reason) == ("rejected_receipt", PLACEHOLDER)
    assert db.job.state == "leased" and not db.job.brief_result
    assert read_report(db, report_ref(db)) == SOURCE


def test_scalar_rescue_also_requires_the_complete_assertion_in_the_brief_result():
    field = "库存数量" * 9
    body = f"原始输入：{field}={'31' * 33}\n结论：{field}={'31' * 33}"
    db = Store(REQUEST)
    ack = db.ingest(body)
    assert (ack.status, ack.reason) == ("rejected_receipt", PLACEHOLDER)
    assert read_report(db, report_ref(db)) == body


@pytest.mark.parametrize("body,displayed,headline,expected", [
    (SOURCE, SOURCE, "上游数字为43", None),
    (SOURCE, SOURCE, None, SOURCE.replace("\n", " ")),
    ("已核对 7 条记录，结果一致。", "已交付", "报告已登记", "报告已登记"),
])
def test_only_new_scalar_rescue_requires_a_consistent_visible_headline(body, displayed, headline, expected):
    class VisibleStore(Store):
        def execute(self, statement, params):
            if str(statement).startswith("UPDATE tasks"):
                self.task.latest_result = params["lr"]
            return super().execute(statement, params)

    db = VisibleStore(REQUEST)
    parsed = next(ClaudeCodeExecutor().parse([dumps({"type": "result", "result": displayed})]))
    db.data = body.encode()
    db.digest = sha256(db.data).hexdigest()
    detail = {k: v for k, v in parsed.detail.items() if k != "headline"}
    if headline is not None:
        detail["headline"] = headline
    artifact = ArtifactItem(**report_ref(db), uri="memory-ref", size=len(db.data))
    ack = ingest_event_in_tx(db, db.worker.id, dict(
        event_id="qa-visible-result", job_id=db.job.id, fencing_token=1, lease_token="synthetic-lease",
        kind="completed", occurred_at=utcnow(), summary=parsed.summary, detail=detail,
        artifacts=[artifact.model_dump()],
    ))
    if expected is None:
        assert (ack.status, ack.reason) == ("rejected_receipt", PLACEHOLDER)
        assert not db.task.latest_result and db.job.state == "leased"
    else:
        assert ack.status == "accepted"
        assert db.task.latest_result == expected


@pytest.mark.parametrize("conclusion", ["已完成", "读取失败"])
def test_executor_telemetry_is_retained_but_not_accepted_as_evidence(conclusion):
    result = {"type": "result", "result": conclusion, "permission_denials": [{}],
              "usage": {"input_tokens": 27, "output_tokens": 19}, "num_turns": 2}
    parsed = next(ClaudeCodeExecutor().parse([dumps(result)]))
    assert "权限拒绝 1 次" in parsed.detail["points"]
    assert problem(parsed.summary, parsed.detail) == PLACEHOLDER
    assert problem("已核对 7 条记录，结果一致。", parsed.detail) is None


def test_scalar_report_42_unblocks_only_its_verified_source_then_receives_84():
    db = Store(REQUEST)
    downstream = S.Task(id="qa-destination", session_id=db.task.session_id, state="queued",
                        dispatch_spec={"after_tasks": [db.task.id]})
    assert not ready(db, downstream)
    assert not downstream.dispatch_spec.get("references")
    denied = db.ingest(SOURCE.replace("结论：上游数字=42", "结论：上游数字=43"))
    assert denied.status == "rejected_receipt"
    assert not ready(db, downstream)
    assert not downstream.dispatch_spec.get("references")
    assert db.ingest(SOURCE).status == "accepted"
    assert not db.check()
    db.finish("上游结论已交付。")
    assert db.task.state == "done"
    assert ready(db, downstream)
    refs = downstream.dispatch_spec["references"]
    assert [(r["task_id"], r["job_id"], r["sha256"]) for r in refs] == [(db.task.id, db.job.id, db.digest)]
    client = SimpleNamespace(_request=lambda method, path: (200, db.data)
                             if method == "GET" and path.endswith("/" + db.digest) else (404, b""))
    job = with_sources(client, {"goal": "将来源数值乘以 2。", "references": refs})
    assert SOURCE in job["goal"] and db.digest in job["goal"]
    downstream_execution = Store("根据上游报告给出乘以 2 的结果。")
    calculated = "乘法结果：42×2=84。"
    assert downstream_execution.ingest(calculated).status == "accepted"
    assert read_report(downstream_execution, report_ref(downstream_execution)) == calculated
    downstream_execution.finish(calculated)
    assert downstream_execution.task.state == "done"
    assert downstream_execution.task.latest_result == calculated

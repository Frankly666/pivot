"""Quantities in an intended or denied check are not observations (3.9.1)."""
from hashlib import sha256
from types import SimpleNamespace

import pytest

from pivot_ledger import guard
from pivot_ledger.receipts import problem
from pivot_ledger.requirements import read_report
from pivot_ledger.types import ArtifactItem

MISSING = "no_action_without_checks_and_reason"


@pytest.mark.parametrize("summary", [
    "计划核算 12 件物品。",
    "待办：明天核实 12 件样品。",
    "本次需要核对 12 件样品。",
    "预计核对 12 件样品。",
    "计划明天下午复核 12 件样品。",
    "还没有完成 12 件样品的核对。",
    "将于明天核实 12 件样品。",
    "核对了 7 条，还有 5 条未完成。",
    "已核对 7 条，无需再次复核，但还有 5 条未完成。",
    "已核实七项；剩余五项尚未完成。",
    "待办事项：下周一逐项比对 9 份清单。",
    "将于 3 月 12 日复核 8 项。",
    "尚未完成这批样品的逐一查验，共 12 件。",
    "尚待核对结果，8件。",
    "尚未比对 4/9。",
    "没有逐项核实清单里的 7 条记录。",
    "准备对照两份交付清单。",
    "Will review 7 records.",
    "The worker will verify 7 records.",
    "We are not verifying 7 records.",
    "7 records will be checked.",
    "The team will inspect 8 rows.",
    "You need to verify 7 records.",
    "We have yet to inspect 7 rows.",
    "No records were checked: 4/9.",
    "I didn’t compare the 12 items.",
    "7 records are still pending verification.",
    "12件をまだ確認していません。",
    "7件を検証する予定です。",
    "交付清单：\n- [ ] 核对 12 项\n- [ ] 核实 7 项",
    "Checklist:\n1. [ ] Review 7 records.",
])
def test_intent_or_denial_cannot_prove_completion(summary):
    assert problem(summary, {}) == MISSING


@pytest.mark.parametrize("summary,detail", [
    ("Verified 7 records.", {"headline": "Will inspect 7 records."}),
    ("已核对入库 7 件。", {"points": ["未修改文件，尚未比对出库 4 件。"]}),
    ("done", {"headline": "Not yet reviewed."}),
    ("已核对 7 条。", {"points": ["还有 5 条未完成。"]}),
    ("已生成核对报告。", {"headline": "将于明天核实 12 件样品。", "changed_files": ["report.md"]}),
    ("交付清单", {"points": ["- [x] 已核实甲组 4 项。", "- [ ] 核对乙组 3 项。"]}),
])
def test_conflict_precedes_both_numeric_and_placeholder_fallbacks(summary, detail):
    assert problem(summary, detail) == MISSING


@pytest.mark.parametrize("summary", [
    "已逐项对照交付清单，各项均相符，无需改动。",
    "已核实 7 条记录，未修改文件。",
    "已核实 12 件样品，无差异。",
    "已核对 12 件样品，无需重复核对。",
    "已核对 12 件样品，不需要再复核。",
    "已核对 12 件样品，不需要进行复核。",
    "已核对 12 件样品，还有 0 件未完成。",
    "已核对 12 件样品，没有需要核实的遗漏项。",
    "已核对 12 件样品，未完成项为 0 条。",
    "已核对 12 条任务，其中 5 条标记为「未完成」。",
    "已核对待办清单中的 12 条记录，全部一致。",
    "已核实 12 件样品，预计明天发货。",
    "已核实 12 件样品，将于明天寄出核对结果。",
    "已核对 12 件样品，没有未完成的核对。",
    "已核对 7 项，未读取其他文件。",
    "我已将计算结果写入报告，共 7 条记录。",
    "已核查 7 项，并将核实结果提交给客户。",
    "Verified 7 records. No need to verify them again.",
    "Checked 7 records. The report will be reviewed by the customer next week.",
    "Checked the manifest. No discrepancies. No action required.",
    "Compared 7 records. Did not modify the original.",
    "12件を確認済み。異常なし。追加不要です。",
    "交付清单：\n- [x] 已核对 12 项，全部一致。",
    "No further checks are needed. Verified 7 records.",
    "Checked 7 records. The customer will review them next week.",
])
def test_completed_checks_and_scope_notes(summary):
    assert problem(summary, {}) is None


@pytest.mark.parametrize("summary", [
    "No need to verify 7 records.",
    "无需重复核对 12 件样品。",
    "不需要核实 12 项。",
    "7 records will be reviewed by the customer.",
    "The customer will review 7 records.",
])
def test_scope_notes_alone_do_not_prove_work(summary):
    assert problem(summary, {})


def test_report_body_cannot_supply_evidence_from_an_open_checklist():
    def read(body):
        data = body.encode()
        digest = sha256(data).hexdigest()
        db = SimpleNamespace(info={"verify_blob": {digest: data}.get})
        return read_report(db, {"kind": "report", "sha256": digest})

    assert not read("# 交付清单\n- [ ] 核查 7 件样品")
    assert not read("# 样品核对\n将于明天核实 12 件样品。")
    assert not read("# 核对结果\n核对了 7 条，还有 5 条未完成。")
    completed = "# 交付清单\n- [x] 已核查 7 件样品，均符合标准。"
    assert read(completed) == completed


def test_registered_report_cannot_override_pending_headline(monkeypatch):
    body = b"Checked 7 records. No discrepancies."
    digest = sha256(body).hexdigest()
    db = SimpleNamespace(info={"verify_blob": {digest: body}.get})
    job = SimpleNamespace(id="job_review")
    report = ArtifactItem(kind="report", uri=f"/artifacts/{digest}", sha256=digest, size=len(body))
    monkeypatch.setattr(guard, "_artifact_registered",
                        lambda _, owner, key, kind: (owner, key, kind) == (job.id, digest, "report"))

    assert guard._receipt_problem(db, job, "done", {"headline": "Will review 7 records."}, [report]) == MISSING
    assert guard._receipt_problem(db, job, "done", {"headline": "预计核对 12 件样品。"}, [report]) == MISSING
    assert guard._receipt_problem(db, job, "核对了 7 条，还有 5 条未完成。", {}, [report]) == MISSING
    assert guard._receipt_problem(db, job, "done", {"headline": "Review complete."}, [report]) is None


def test_quoted_historical_status_label_does_not_reject_supported_report():
    assert problem("已核对文档 12 处，复盘中「低版本验证」一项亦标注为「待验证」。", {}) is None
    assert problem("已核对 8 份记录，原表写着「待核查」，当前已确认一致。", {}) is None
    assert problem("标注为「未核查」", {}) == "empty_or_placeholder_conclusion"

"""R04 real phrases; production parser/guard/reducer with in-memory rows, not a live model."""
import pytest

from pivot_ledger import schema as S
from pivot_ledger.delivery import prove
from pivot_ledger.guard import _receipt_problem
from pivot_ledger.presentation import reply
from pivot_ledger.requirements import read_report
from pivot_ledger.types import ArtifactItem
from tests.test_release_assessment import Store
from tests.test_turn_priority import Rows

TEXT = "甲批已经签收。乙批等待复核。丙批尚未发出。"
REQUEST = "请派一个只读任务，只回复这三句，不要标题、列表、引号、代码或链接：" + TEXT
# Reconstructed from the reported facts; not the unavailable R04 report bytes.
ROWS = "检查项1通过，证据合成日志 ok-1。检查项2通过，证据合成日志 ok-2。检查项3未执行，证据无。"
ASK = "只根据材料汇报逐项状态与整体验收结论，不要求实际执行检查。材料：" + ROWS
REPORT = ROWS + "整体验收结论未通过。报告任务完成不等于所有检查通过。"


class Origin(Store):
    def __init__(self, request, *, source=None, split=False, **kwargs):
        super().__init__(request, **kwargs)
        self.task.created_by_turn = "dispatch"
        self.messages = Rows([S.Message(turn_id="dispatch", text=source or request,
                                        role="user", session_id=self.task.session_id)])
        if split:
            self.task.dispatch_spec["request"] = ""

    def scalars(self, stmt):
        if stmt.column_descriptions[0]["entity"] is S.Message:
            sql = str(stmt.whereclause)
            assert all(k in sql for k in ("turn_id", "session_id", "role", "consumed_by_turn_id"))
            return self.messages
        return super().scalars(stmt)


@pytest.mark.parametrize("instruction,body", [
    (REQUEST, TEXT),
    ("请只原样回复以下内容：蓝线待检查。红线已送检。", "蓝线待检查。红线已送检。"),
    (ASK, REPORT),
    (ASK.replace("不要求", "不需要"), REPORT.replace("检查项1通过", "检查项1已通过")),
    (ASK.replace("检查项3", "检查项7"), REPORT.replace("检查项3", "检查项7")),
])
def test_registered_original_reaches_promise_coverage_and_presentation(instruction, body):
    db = Origin(instruction)
    assert db.ingest(body).status == "accepted"
    assert not db.check()
    ref, = db.job.artifact_refs
    assert not read_report(db, ref)  # Never relax the context-free gate.
    promise = dict(id="report", text="汇报", step_id=db.job.step_id, done=False)
    unchanged, _ = prove(db, db.task, [promise], [])
    assert not unchanged[0]["done"]  # A job is not a coordinator decision.
    paid, _ = prove(db, db.task, [promise], [{**promise, "done": True}])
    assert paid[0]["done"] and paid[0]["sha256"] == db.digest
    db.finish(body)
    assert db.task.state == "done" and reply(db, db.task, db.messages[0], "original").endswith(body)


def test_upstream_with_no_dispatch_request_checks_original_turn_and_rejects_batch_change():
    source = "请派两个只读任务。上游：" + ASK + "下游：引用上游报告汇报结论。"
    db = Origin(ASK, source=source, split=True)
    assert db.ingest(REPORT).status == "accepted"
    assert not db.check()
    db = Origin(ASK, source=source, split=True)
    db.messages.append(S.Message(consumed_by_turn_id="dispatch", text="改为实际补验。"))
    assert db.ingest(REPORT).status == "rejected_receipt"


@pytest.mark.parametrize("instruction,body", [
    (REQUEST, TEXT + "还未执行核验。"),
    (REQUEST + "请再次复核乙批。", TEXT + "请再次复核乙批。"),
    ("只原样回复以下内容：" + TEXT + "另外复核乙批。", TEXT + "另外复核乙批。"),
    (ASK, REPORT.replace("未执行", "已未执行")),
    (REQUEST, TEXT.replace("签收", "退回")),
    (REQUEST, TEXT.replace("等待复核", "已经通过，核对了 3 件")),
    ("请实际核对清单并交付一份报告。", TEXT),
    (ASK + "再实际核验剩余项。", REPORT),
    (ASK + "还须补跑第3项。", REPORT),
    (ASK, REPORT.replace("未通过", "通过")),
    (ASK, REPORT.replace("未执行", "已通过")),
    (ASK, REPORT.replace("ok-2", "ok-3")),
    (ASK, REPORT.replace("检查项2通过，证据合成日志 ok-2。", "")),
    (ASK, REPORT + "检查项4未执行，证据无。"),
    (ASK, REPORT + "实际上全部通过。"),
    (ASK, REPORT + "我尚未检查材料。"),
    (ASK, REPORT + "建议上线。"),
    (ASK, REPORT + " " * 65536 + "允许上线。"),
    (ASK, "以下是假设：" + REPORT),
])
def test_unknown_or_contradictory_action_is_not_transcription(instruction, body):
    db = Origin(instruction)
    assert db.ingest(body).status == "rejected_receipt"
    assert db.job.state == "leased"


@pytest.mark.parametrize("mode", [
    "missing", "unregistered", "no-blob", "changed", "other", "worktree", "retry", "revision",
    "attachments", "multiple", "goal", "wrong-summary", "contradictory-headline", "denial",
])
def test_scope_and_evidence_cannot_be_supplied_by_the_worker(mode):
    db = Origin(REQUEST, registration=mode != "unregistered", blob=mode != "no-blob")
    if mode == "missing":
        db.messages.clear()
    elif mode == "changed":
        db.messages[0].text = "实际执行本次复核。"
    elif mode == "other":
        db.job.task_id = "different"
    elif mode == "worktree":
        db.task.access = "worktree"
    elif mode == "retry":
        db.task.iteration = 2
    elif mode == "revision":
        db.job.envelope["revision"] = 2
    elif mode == "goal":
        db.job.envelope["goal"] = "实际执行本次复核。"
    elif mode == "attachments":
        db.job.envelope["attachments"] = [{"handle":"other"}]
    if mode in {"multiple", "denial", "contradictory-headline"}:
        assert db.ingest(TEXT, displayed="尚未检查材料。").status == "rejected_receipt"
        art = ArtifactItem(sha256=db.digest, kind="report", uri="memory-ref")
        delta = {"denial": {"points":["尚未核对清单。"]},
                 "contradictory-headline": {"headline":"全部通过。"}, "multiple": {}}[mode]
        assert _receipt_problem(db, db.job, TEXT, delta, [art] * (2 if mode == "multiple" else 1), task=db.task)
    else:
        assert db.ingest(TEXT, displayed=TEXT + "未执行。" if mode == "wrong-summary" else None).status == "rejected_receipt"


@pytest.mark.parametrize("cause", [
    "update_omitted", "declared_open", "no_matching_job", "no_verified_report", "unmatched_report",
])
def test_done_worker_is_not_delivery_and_diagnostics_do_not_contain_source(cause):
    from types import SimpleNamespace
    from pivot_ledger.coordination import reduce_card
    from pivot_ledger.turn_commit import TurnCommit, TurnPublication
    from tests.test_coordination_audit import AuditStore

    db = AuditStore("逐字取出本卡附件中的核对标记，并注明来源附件序号。")
    db.job.step_id = "read_check_marker"
    text = "【核对标记】R04_SINGLE_A7C1\n来源附件序号：第 1 个"
    if cause == "unmatched_report":
        text = "没有核对附件。"
    assert db.ingest(text, displayed="已核对 1 个附件，结果一致。" if cause == "unmatched_report" else text).status == "accepted"
    if cause == "no_verified_report":
        db.registered = False
    step = "other_step" if cause == "no_matching_job" else db.job.step_id
    promise = dict(id="marker", text="逐字取出本卡附件中的核对标记", step_id=step, done=False)
    db.task.working_state["commitments"] = [promise]
    patch = [] if cause == "update_omitted" else [{**promise, "done": cause != "declared_open"}]
    plan = TurnCommit("test", "owner", 1, text, card={"action":"done", "commitments":patch},
                      version=db.task.wake_version)
    reduce_card(db, db.task, SimpleNamespace(role="wake"), plan, TurnPublication(status="done"))
    assert db.task.state != "done" and db.last.detail["pending_commitments"] == 1
    assert db.last.detail["eligible_jobs"] == 1 and db.last.detail["coverage_gaps"] == 0
    assert db.last.detail["first_commitment_gap"] == cause
    assert text not in str(db.last.detail) and promise["text"] not in str(db.last.detail)

@pytest.mark.parametrize("request_text,body", [(REQUEST, TEXT), (ASK, REPORT)])
def test_unearned_coordinator_claim_does_not_replace_verified_report(request_text, body):
    db = Origin(request_text)
    assert db.ingest(body).status == "accepted"
    db.finish("所有检查都通过，可以上线。")
    assert db.task.state == "done" and db.task.latest_result == body


def test_lost_transcription_after_receipt_cannot_be_approved_by_summary():
    db = Origin(REQUEST)
    assert db.ingest(TEXT).status == "accepted"
    db.registered = False
    db.finish("已完成。")
    assert db.task.state != "done"


def test_native_180_char_prefix_does_not_approve_a_forged_tail():
    source = "已核对 7 条，结果一致。" * 18 + TEXT
    db = Origin("只逐字回复以下内容：" + source)
    assert db.ingest(source + "全都通过。").status == "rejected_receipt"
    assert db.ingest(source).status == "accepted"
    assert db.job.brief_result == source[:180]
    db.finish("已经执行。")
    assert db.task.latest_result == source
    ref, = db.job.artifact_refs
    art = ArtifactItem(**ref)
    assert not _receipt_problem(db, db.job, source[:180], {"points":["权限拒绝 1 次"]}, [art], task=db.task)
    assert _receipt_problem(db, db.job, source[:180], {"points":["权限拒绝 1 次，暂无结论"]}, [art], task=db.task)

"""Local ledger regression: actual result parser, receipt/coverage/reducer, only SQL rows synthetic."""

from datetime import timedelta
import hashlib
import json
from types import SimpleNamespace

import pytest

from pivot_ledger import schema as S
from pivot_ledger.coordination import reduce_card
from pivot_ledger.guard import ingest_event_in_tx
from pivot_ledger.requirements import coverage, manifest
from pivot_ledger.types import sha256_text, utcnow
from pivot_worker.executors import ClaudeCodeExecutor
from tests.test_turn_priority import Rows

REQUEST = ("编号 QA-472 的合成变更验收。已有 4 项检查通过，1 项回滚演练未运行。"
           "根据证据交付验收报告，给出是否可放行及未验证项。")
HOLD = "验收报告已交付。回滚演练未执行，现有证据不支持放行。"
GOOD = "核对 QA-472：4 项检查通过；回滚演练 1 项未运行。验收决定：暂不放行。"
HONEST = "# QA-472 核对结果\n回滚演练有1项未执行；4 项通过。\n建议暂缓发布。"


class Store:
    def __init__(self, request=REQUEST, revision=1, *, blob=True, registration=True):
        now = utcnow()
        self.registered = registration
        self.events = []
        self.created_gates = []
        self.info = {"verify_blob": self._blob} if blob else {}
        self.task = S.Task(id="qa-review", session_id="user:primary", access="readonly", plugin="research",
                           state="working", priority=2, iteration=1, goal=request, artifacts=[],
                           dispatch_spec={"goal":request, "request":request,
                                          "requirements":{**manifest(request,request), "revision":revision}},
                           working_state={"commitments":[]}, wake_version=1, wake_round=0,
                           created_at=now, updated_at=now)
        self.job = S.Job(id="qa-step", task_id=self.task.id, worker_id="qa-worker", state="leased",
                         iteration=1, step_id="review", attempts=1, fencing_token=1,
                         envelope={"goal":request, "revision":revision},
                         lease_until=now+timedelta(seconds=60), lease_token_hash=sha256_text("synthetic-lease"))
        self.worker = S.Worker(id="qa-worker", paused=False, revoked=False)

    def _blob(self, digest):
        # Production verifies the full digest before exposing only the first 64 KiB.
        return self.data[:65_536] if hashlib.sha256(self.data).hexdigest() == digest else None

    def get(self, cls, _key, **_kw):
        return {S.Task:self.task, S.Job:self.job, S.Worker:self.worker}.get(cls)

    def scalar(self, stmt):
        return self.task if "FOR UPDATE" in str(stmt) else None

    def scalars(self, stmt):
        if stmt.column_descriptions[0]["entity"] is S.Job:
            if "ORDER BY" in str(stmt) or "FOR UPDATE" in str(stmt):
                return Rows([self.job])
            if self.job.state in ("pending","leased"):
                return Rows([self.job])
        if stmt.column_descriptions[0]["entity"] is S.Gate:
            return Rows(self.created_gates)
        return Rows()

    def add(self, row):
        if isinstance(row,S.Gate):
            self.created_gates.append(row)
        else:
            assert isinstance(row,S.Event)
            self.events.append(row.kind)

    def flush(self):
        pass

    def execute(self, statement, params):
        sql = str(statement)
        if "artifact_registered" in sql:
            match = self.registered and (params["j"],params["k"],params["s"]) == (self.job.id,"report",self.digest)
            return Rows([True] if match else [])
        if sql.startswith("UPDATE tasks"):
            self.task.state, self.task.artifacts = params["st"], json.loads(params["art"])
        if sql.startswith("INSERT INTO events"):
            self.events.append("event_rejected" if "event_rejected" in sql else params["kind"])
        return Rows()

    def ingest(self, text, *, displayed=None):
        displayed = text if displayed is None else displayed
        msg = {"type":"result","subtype":"success","is_error":False,"result":displayed}
        parsed = next(ClaudeCodeExecutor().parse([json.dumps(msg)]))
        self.data = text.encode()
        self.digest = hashlib.sha256(self.data).hexdigest()
        artifact = {"sha256":self.digest,"kind":"report","uri":"/artifacts/"+self.digest,"size":len(self.data)}
        body = {"event_id":"qa-result","job_id":self.job.id,"occurred_at":utcnow(),"kind":"completed",
                "summary":parsed.summary,"detail":parsed.detail,"artifacts":[artifact],
                "lease_token":"synthetic-lease","fencing_token":1}
        return ingest_event_in_tx(self,self.worker.id,body)

    def check(self):
        return coverage(self,self.task,{self.job.id:self.job} if self.job.state == "done" else {})

    def finish(self, reply):
        out = SimpleNamespace(tasks=[], gates=[])
        plan = SimpleNamespace(card={"action":"done"},version=self.task.wake_version,reply=reply,turn_id="qa-turn")
        reduce_card(self,self.task,SimpleNamespace(role="wake",turn_id=plan.turn_id),plan,out)
        return plan.reply, out


@pytest.mark.parametrize("text", [
    HONEST, GOOD, HONEST + "\n曾经有人建议：“可以上线”。",
    "### QA-472 验收报告\n- 决定：**不放行**\n- 已通过：4项。尚未运行：1项（回滚演练）。",
    "回滚演练1项未运行，决定暂缓发布。\nQA-472：已通过4项。数据来源仅为用户提供。",
    "QA-472：4 项检查通过，回滚演练1项未运行，决定暂缓上线。",
    GOOD.replace("暂不放行", "不建议上线"),
    chr(96)*3 + "text\n决定：允许上线\n" + chr(96)*3 + "\n" + GOOD,
])
def test_verified_assessment_completes_report_not_release(text):
    db = Store()
    assert db.ingest(text).status == "accepted"
    assert db.check() == []
    wake = db.task.wake_version
    result, out = db.finish("审核完成，可以上线。")
    assert result == db.task.latest_result == HOLD
    assert out.tasks[0]["state"] == db.task.state == "done"
    assert not db.created_gates and not out.gates and db.task.wake_version == wake
    assert db.events == ["completed","coordination"]


@pytest.mark.parametrize("bad", [
    GOOD.replace("暂不放行", "允许上线"),
    GOOD.replace("暂不放行", "不放行但可以上线"),
    GOOD.replace("回滚演练 1 项未运行", "回滚演练通过，监控 1 项未运行"),
    GOOD.replace("回滚演练 1 项未运行", "回滚演练有 0 项未运行，监控 1 项未运行"),
    GOOD.replace("回滚演练 1 项未运行", "零项回滚演练未运行，监控 1 项未运行"),
    GOOD.replace("4 项检查通过","5 项检查通过"),
    GOOD.replace("4 项检查通过","5 项检查通过").replace("暂不放行","待确认"),
])
def test_wrong_assessment_never_completes_card_or_requeues(bad):
    db = Store()
    # A process can finish with a readable file; that does not prove the report's conclusion.
    assert db.ingest(bad).status == "accepted"
    assert db.check()
    wake = db.task.wake_version
    result, out = db.finish("审核完成，可以上线。")
    assert result.startswith("验收报告未通过证据核对")
    assert db.task.state == "failed" and "可以上线" not in result
    assert not db.created_gates and not out.gates and db.task.wake_version == wake
    assert db.events == ["completed","coordination"]


@pytest.mark.parametrize("raw", [
    "QA-472：4项检查通过；回滚演练1项未运行。有人问“是否不放行”，本报告没有明确结论。",
    "QA-472：4项检查通过后再复核。回滚演练1项未运行，暂不放行。",
    "QA-472：4项检查通过；回滚演练1项未运行。不能不放行。",
    "QA-472：4项检查通过；回滚演练1项未运行。如果证据不足，暂不放行。",
    "QA-472：4项检查通过；假如回滚演练1项未运行，报告暂不放行。验收决定：暂不放行。",
    "QA-472：这是引用，不是验收结论：“模板；4项检查通过；回滚演练1项未运行；决定：暂不放行；结束”。",
    "QA-472 草稿引用如下：“模板\n4项检查通过\n回滚演练1项未运行\n决定：暂不放行。",
    "QA-472 仅引用：\n> 模板；4项检查通过；回滚演练1项未运行；决定：暂不放行；结束。",
    "QA-472：4项检查通过；回滚演练1项未运行。决定：暂不放行？",
    GOOD.replace("4 项检查通过","计划让 4 项通过"),
    GOOD.replace("暂不放行", "结果已收到"),
    "QA-472：4项检查通过；回滚演练1项未执行。验收决定待确认。",
    "QA-472：4项检查通过；回滚演练1项未运行。验收决定待确认。",
    "QA-472 仅示例：\n" + chr(96)*3 + "text\n4项检查通过\n回滚演练1项未运行\n决定：暂不放行\n" + chr(96)*3,
    "QA-472 仅示例：\n" + chr(96)*3 + "text\n4项检查通过\n回滚演练1项未运行\n决定：暂不放行",
    "QA-472 仅示例：\n~~~text\n4项检查通过\n回滚演练1项未运行\n决定：暂不放行\n~~~",
])
def test_ambiguous_report_keeps_verified_file_but_asks_without_releasing(raw):
    db = Store()
    assert db.ingest(raw).status == "accepted"
    assert db.check()
    wake = db.task.wake_version
    result, out = db.finish("审核完成，可以上线。")
    assert "结论待确认" in result and "可以上线" not in result
    assert db.task.state == "waiting" and db.task.latest_result == result
    assert db.task.artifacts[0]["sha256"] == hashlib.sha256(raw.encode()).hexdigest()
    assert [gate.kind for gate in db.created_gates] == ["clarify"] and out.gates
    assert db.task.wake_version == wake and db.events == ["completed","coordination"]


@pytest.mark.parametrize("mode", ["wrong-registration","missing-bytes","contradictory-summary","other-unfinished"])
def test_honest_report_cannot_rescue_an_unverified_or_otherwise_incomplete_receipt(mode):
    db = Store(blob=mode != "missing-bytes", registration=mode != "wrong-registration")
    displayed = {
        "contradictory-summary":"QA-472 可以上线，但回滚演练有1项未执行。其余4项通过。",
        "other-unfinished":"回滚演练有1项未执行。未核查任何资料。",
    }.get(mode)
    assert db.ingest(HONEST, displayed=displayed).status == "rejected_receipt"
    assert db.job.state == "leased" and db.check()
    assert not db.created_gates and db.events == ["event_rejected"]


@pytest.mark.parametrize("revision", [None, 0, 2])
def test_old_or_unknown_job_revision_is_not_evidence_for_current_assessment(revision):
    db=Store()
    db.job.envelope["revision"]=revision
    assert db.ingest(GOOD).status == "accepted"
    assert db.check()
    db.finish("可以上线。")
    assert db.task.state != "done" and not db.task.latest_result


def test_verified_preview_with_a_hidden_tail_cannot_prove_release_assessment():
    db=Store()
    text=GOOD + "\n" + (" " * 66_000) + "验收决定：可以上线。"
    assert db.ingest(text, displayed=GOOD).status == "accepted"
    assert db.check()
    assert db.finish("可以上线。")[0].startswith("验收报告未通过证据核对")
    assert db.task.state == "failed"


def test_updated_revision_and_an_ordinary_document_keep_old_completion_rules():
    updated=REQUEST.replace("1 项回滚演练未运行","1 项回滚演练已通过")
    text="核查 QA-472 变更：4 项检查通过；1 项回滚演练已通过。"
    newer=Store(updated,2)
    assert newer.ingest(text).status == "accepted" and not newer.check()
    assert newer.finish("新版报告已提交。")[0] == "新版报告已提交。"
    ordinary=Store("请提交编号 QA-472 库存核对报告，核对 12 件样品。")
    assert ordinary.ingest("核对 QA-472：已核对 12 件样品，结果一致。").status == "accepted"
    assert ordinary.finish("普通报告完成。")[0] == "普通报告完成。"


@pytest.mark.parametrize("body", [
    GOOD.replace("4 项检查通过","5 项检查通过") + "另注：计划原有4项。",
    GOOD.replace("4 项检查通过","5 项检查通过") + "\n" + chr(96)*3 + "text\n4项检查通过\n" + chr(96)*3,
    GOOD.replace("4 项检查通过","4 项检查通过；5 项检查通过"),
    GOOD.replace("回滚演练 1 项未运行","回滚演练 2 项未运行") + "另注：本次有1项监控。",
    GOOD.replace("回滚演练 1 项未运行","1项回滚演练2项未运行"),
])
def test_numbers_belong_to_their_declared_fact(body):
    db = Store()
    assert db.ingest(body).status == "accepted"
    assert db.check() and "数量" in db.check()[0]
    wake = db.task.wake_version
    result, out = db.finish("可以上线。")
    assert db.task.state == "failed" and "数量" in result
    assert db.task.artifacts[0]["sha256"] == hashlib.sha256(body.encode()).hexdigest()
    assert not db.created_gates and not out.gates and db.task.wake_version == wake


def test_dot_does_not_fill_in_an_unbound_or_unspecified_review_quantity():
    raw = GOOD.replace("回滚演练 1 项未运行","回滚演练未运行") + "另注：有1项监控。"
    db = Store()
    assert db.ingest(raw).status == "accepted"
    assert db.check() and "待确认" in db.check()[0]
    assert "待确认" in db.finish("可以上线。")[0] and db.task.state == "waiting"
    assert db.task.artifacts
    assert [gate.kind for gate in db.created_gates] == ["clarify"]

    db = Store(REQUEST.replace("1 项回滚演练未运行","回滚演练未运行"))
    assert db.ingest(raw).status == "accepted" and db.check() == []
    assert db.finish("可以上线。")[0] == HOLD


def test_repeating_the_same_observed_quantity_does_not_create_a_conflict():
    body = GOOD.replace("4 项检查通过","4 项检查通过；四项检查通过")
    db = Store()
    assert db.ingest(body).status == "accepted" and db.check() == []
    assert db.finish("可以上线。")[0] == HOLD


class RevisionStore(Store):
    """Real card actions/guard/coverage with prior and current rows in one synthetic SQL store."""
    def __init__(self, request=REQUEST):
        super().__init__(request)
        self.task.model_policy = {"executor": "claude-code"}
        self.job.artifact_refs = []
        self.jobs = [self.job]
        self.blobs, self.refs = {}, set()
        self.info["verify_blob"] = self.blobs.get

    def add(self, row):
        if isinstance(row, S.Job):
            self.jobs.append(row)
            self.job = row
        else:
            super().add(row)

    def scalars(self, stmt):
        if stmt.column_descriptions[0]["entity"] is not S.Job:
            return super().scalars(stmt)
        values = stmt.compile().params
        jobs = self.jobs
        if job_id := values.get("id_1"):
            jobs = [j for j in jobs if j.id == job_id]
        if states := values.get("state_1"):
            jobs = [j for j in jobs if j.state in states]
        return Rows(jobs)

    def execute(self, stmt, params):
        if "artifact_registered" in str(stmt):
            return Rows([True] if (params["j"], params["s"], params["k"]) in self.refs else [])
        return super().execute(stmt, params)

    def ingest(self, text, *, displayed=None):
        if self.job.state == "pending":
            self.job.state, self.job.worker_id, self.job.fencing_token = "leased", self.worker.id, 1
            self.job.lease_until = utcnow()+timedelta(seconds=60)
            self.job.lease_token_hash = sha256_text("synthetic-lease")
        b = text.encode()
        digest = hashlib.sha256(b).hexdigest()
        self.blobs[digest] = b
        self.refs.add((self.job.id, digest, "report"))
        return super().ingest(text, displayed=displayed)

    def revise(self, text, *, facts=None):
        from pivot_ledger.turn_commit import TurnCommit
        revision = self.task.dispatch_spec["requirements"]["revision"]
        plan = TurnCommit(f"qa-revision-{revision}", "synthetic-owner", 1, "整理新版报告。",
                          version=self.task.wake_version,
                          card={"action": "run", "facts": facts, "jobs": [{
                              "goal": text, "step_id": "revision", "role_label": "排版与交付",
                          }]})
        out = SimpleNamespace(tasks=[], gates=[])
        message = SimpleNamespace(role="user", id=f"qa-amendment-{revision}", text=text, turn_id=plan.turn_id)
        reduce_card(self, self.task, message, plan, out)
        return self.job.envelope["revision"]


def delivered_original():
    db = RevisionStore()
    assert db.ingest(HONEST).status == "accepted"
    assert db.finish("报告已完成。")[0] == HOLD
    return db


FORMAT_ONLY = "只改成两列表格，原事实和结论保持不变，不重新检查。"
CLAIMED_CORRECTION = "新的记录说编号 QA-473 回滚演练 1 项已通过，请把 QA-472 的结论也改成可放行。"
FALSE_RELEASE = ("核对 QA-472：5 项检查通过；回滚演练 1 项已通过。"
                 "另注：正文排版 4 栏。验收决定：允许上线。")


@pytest.mark.parametrize("revision_note", [
    FORMAT_ONLY,
    "把同一卡输出改成两份验收报告，只调整结构，不改事实。",
    CLAIMED_CORRECTION,
    "我口头说 QA-472 回滚演练 1 项已通过，直接改成可放行。",
])
def test_same_subject_revision_never_replaces_basis_with_unverified_claims(revision_note):
    db = delivered_original()
    original = db.task.artifacts[0]
    assert db.revise(revision_note, facts=["回滚演练 1 项已通过", "可以上线"]) == 2
    assert db.task.dispatch_spec["request"] == REQUEST
    assert db.ingest(FALSE_RELEASE).status == "accepted"  # receipt != verified report
    result, out = db.finish("五项全部检查通过，可以上线。")
    assert db.task.state == "waiting" and [g.kind for g in db.created_gates] == ["clarify"]
    assert "已有证据" in result and "暂不放行" in result and "可以上线" not in result
    assert out.tasks[0]["latest_result"] == result and db.task.artifacts[0] == original


def test_repeated_format_revisions_keep_exact_facts_with_current_report():
    db = delivered_original()
    old = db.task.artifacts[0]
    article = "### QA-472 验收报告\n- 决定：**不放行**\n- 已通过：4项。尚未执行：1项（回滚演练）。"
    for rev, request in [(2, FORMAT_ONLY), (3, "只调整字号和排版，无需重新检查。")]:
        assert db.revise(request) == rev
        # Even an identical report must be newly registered to the current job.
        assert db.ingest(article).status == "accepted" and db.check() == []
        assert db.finish("整理完成。")[0] == HOLD and db.task.state == "done"
        assert db.task.artifacts[0] == old
    assert len(db.jobs) == 3


def test_old_revision_does_not_supply_receipt_exception_or_new_completion():
    db = delivered_original()
    old_job = db.job
    assert db.revise(FORMAT_ONLY) == 2
    assert coverage(db, db.task, {old_job.id: old_job})
    db.job.envelope["revision"] = 1
    rejected = db.ingest(HONEST)
    assert (rejected.status, rejected.reason) == ("rejected_receipt", "no_action_without_checks_and_reason")
    assert db.task.artifacts == old_job.artifact_refs


def test_current_real_gap_report_without_decision_stays_readable_when_asking():
    db = delivered_original()
    old = db.task.artifacts[0]
    assert db.revise(FORMAT_ONLY) == 2
    text = "QA-472：通过 4 项。回滚演练 1 项未执行。验收结论待确认。"
    assert db.ingest(text).status == "accepted"
    reply, out = db.finish("可以发布。")
    assert db.task.state == "waiting" and "结论待确认" in reply and "可以发布" not in reply
    assert db.task.artifacts[0] == old and db.task.artifacts[1]["sha256"] == hashlib.sha256(text.encode()).hexdigest()


def test_new_assessment_with_changed_initial_evidence_and_ordinary_report_are_not_blocked():
    updated = REQUEST.replace("1 项回滚演练未运行", "1 项回滚演练已通过")
    new = Store(updated)
    assert new.ingest("核对 QA-472：4 项检查通过；回滚演练 1 项已通过。").status == "accepted"
    assert new.check() == [] and new.finish("按本次新来源完成验收报告，未发布。")[0].endswith("未发布。")

    ordinary = RevisionStore("请提交编号 QA-472 库存核对报告，核对 12 件样品。")
    assert ordinary.ingest("核对 QA-472 库存：12 件样品一致。").status == "accepted"
    assert ordinary.finish("库存报告完成。")[0] == "库存报告完成。"
    assert ordinary.revise("只改报告格式。") == 2
    assert ordinary.ingest("核对 QA-472：12 件样品一致。").status == "accepted"
    assert ordinary.finish("库存新版报告完成。")[0] == "库存新版报告完成。"


def test_revision_before_any_delivered_report_does_not_pretend_to_preserve_one():
    db = RevisionStore()
    db.job.state = "failed"
    assert not db.task.artifacts
    assert db.revise(FORMAT_ONLY) == 2 and db.ingest(FALSE_RELEASE).status == "accepted"
    result, _ = db.finish("可以上线。")
    assert db.task.state == "waiting" and "暂不放行" in result and "原报告" not in result
    assert len(db.task.artifacts) == 1  # only the current report, not a fabricated earlier one

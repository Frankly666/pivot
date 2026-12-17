"""Same-card presentation through the native API and transactional ledger."""
import json
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from pivot_ai import StreamEvent
from pivot_app import AppSettings, create_app
from pivot_ledger import Ledger, TaskSpec, schema as S
from pivot_ledger.jobs import spawn
from pivot_ledger.turn_commit import TurnCommit
from pivot_ledger.types import LedgerError
from tests.test_app_router import _await_terminal

ROOT = Path(__file__).resolve().parents[1]
SID = "user:primary"
FORMAT = "只改格式，不改事实。\n改成三行。"
GROK_FORMAT = "只改格式，不改事实。换成三行。"
R04_ID = "tsk_1a923085158e4e"
R04_PREFIX = f"请明确处理任务卡 {R04_ID}："
R04_SOURCE = "已核对记录，甲批已经签收且与记录一致。乙批正在入库。丙批尚未发出。"
R04_FORMAT = R04_PREFIX + GROK_FORMAT
LITERAL_REPORT = '已核对记录：设置项 `theme.mode` 为 "dark"，与[原始记录](https://example.test/theme)一致。'
MIXED = f"请对任务卡 {R04_ID}：" + GROK_FORMAT + "另外把甲批改成已退回。"
SOURCE = "本轮核对了三条记录。两条一致。一条缺少来源，暂不能确认。"
RENDERED = "本轮核对了三条记录。  \n两条一致。  \n一条缺少来源，暂不能确认。"


def seed(ledger, *, state="done", revision=1, job_revision=1):
    card = ledger.create_task("presentation", TaskSpec(
        title="核对记录", goal="核对这三条记录，只需要结论", plugin="research",
        access="readonly", model="workbuddy/hy4std", coordinated=True,
    ))
    with ledger._tx() as db:
        task = db.get(S.Task, card.id)
        job = spawn(db, task, dict(step_id="check", role_label="核对", goal=task.goal), "seed", 0)
        job.state, job.brief_result = "done", SOURCE
        job.envelope = {**job.envelope, "revision":job_revision}
        req = task.dispatch_spec["requirements"]
        task.dispatch_spec = {**task.dispatch_spec, "requirements":{**req,"revision":revision,"reuse":[job.id]}}
        task.state, task.latest_result = state, SOURCE
        task.handled_version = task.wake_version
    return card.id


def snapshot(ledger, tid):
    with ledger.readonly() as db:
        return [
            [{c.key: getattr(row,c.key) for c in entity.__table__.columns}
             for row in db.scalars(select(entity).where((entity.id if entity is S.Task else entity.task_id) == tid).order_by(entity.id))]
            for entity in (S.Task, S.Job, S.Gate)
        ]


@pytest.mark.parametrize("forwarded", [False, True])
def test_plain_presentation_returns_stored_result_with_no_card_write(database, tmp_path, forwarded):
    settings = replace(AppSettings.from_env(root_dir=ROOT,database_url=database),
        use_fake_router=False, artifacts_dir=tmp_path / "artifacts", attachments_dir=tmp_path / "attachments")
    ledger = Ledger(database)
    tid, calls = seed(ledger), []

    async def scripted(system, *_args):
        scoped = system.startswith("你是单卡协调代理")
        calls.append(scoped)
        if scoped:
            raw = {"action":"wait", "reply":"不得调用协调模型"}
        else:
            raw = {"kind":"dispatch", "plugin":"research", "goal":"只排版", "title":"核对记录",
                   "continue_task":tid}
        yield StreamEvent(kind="text_delta", text=json.dumps(raw))
        yield StreamEvent(kind="message_end", stop_reason="end_turn")

    with TestClient(create_app(settings, stream_fn=scripted)) as cli:
        before = snapshot(ledger,tid)
        request = dict(client_message_id="format", text=FORMAT)
        if not forwarded:
            request["task_ref"] = tid
        first = cli.post("/api/v1/user/messages", json=request).json()
        _await_terminal(cli, "format")
        scoped_id = ("forward:" + first["turn_id"]) if forwarded else "format"
        if forwarded:
            _await_terminal(cli,scoped_id)
        msgs = cli.get("/api/v1/user/messages").json()
        scoped, = [m for m in msgs if m["client_message_id"] == scoped_id]
        assistant, = [m for m in msgs if m["turn_id"] == scoped["turn_id"] and m["role"] == "assistant"]
        assert assistant["task_id"] == tid and assistant["text"] == RENDERED
        duplicate = cli.post("/api/v1/user/messages", json=request).json()
        assert duplicate["duplicate"] and duplicate["message_id"] == first["message_id"]
        assert snapshot(ledger,tid) == before
        assert calls == ([False] if forwarded else [])
    ledger.dispose()


@pytest.mark.parametrize("state,revision", [("failed",1),("done",2)])
def test_no_fabricated_result_and_no_writes_when_evidence_is_not_current(database,state,revision):
    ledger = Ledger(database)
    tid = seed(ledger,state=state,revision=revision)
    msg = ledger.accept_message(SID,"format",FORMAT,channel="web",task_ref=tid)
    claim = ledger.claim_turn(msg.turn_id,"test")
    before = snapshot(ledger,tid)
    turn = TurnCommit(msg.turn_id,"test",claim.attempt,"",version=claim.version)
    pub = ledger.commit_turn(turn)
    assert "没有可供重新排版" in pub.messages[-1]["text"] and SOURCE not in pub.messages[-1]["text"]
    assert not pub.tasks and not pub.gates and snapshot(ledger,tid) == before
    assert ledger.commit_turn(turn).duplicate
    ledger.dispose()


def test_presentation_cannot_cross_scope_or_consume_new_action(database):
    ledger = Ledger(database)
    tid = seed(ledger)
    with pytest.raises(LedgerError,match="无权引用"):
        ledger.accept_message("im:probe:foreign","wrong",FORMAT,channel="probe",task_ref=tid)
    first = ledger.accept_message(SID,"format",FORMAT,channel="web",task_ref=tid)
    second = ledger.accept_message(SID,"action","追加一个新核查目标。",channel="web",task_ref=tid)
    claim = ledger.claim_turn(first.turn_id,"test")
    assert not claim.batch
    before = snapshot(ledger,tid)
    with pytest.raises(LedgerError,match="租约"):
        ledger.commit_turn(TurnCommit(first.turn_id,"wrong",claim.attempt,"",version=claim.version))
    assert snapshot(ledger,tid) == before
    assert ledger.commit_turn(TurnCommit(first.turn_id,"test",claim.attempt,"",version=claim.version)).messages[-1]["text"] == RENDERED
    next_claim = ledger.claim_turn(second.turn_id,"test")
    assert next_claim.message.text == "追加一个新核查目标。"
    ledger.dispose()


@pytest.mark.parametrize("channel,mode,instruction", [
    ("web", "scoped", GROK_FORMAT), ("probe", "scoped", GROK_FORMAT),
    ("web", "forward", GROK_FORMAT), ("web", "mention", GROK_FORMAT),
    ("web", "scoped", FORMAT), ("web", "forward", FORMAT),
    ("web", "scoped", R04_FORMAT), ("web", "forward", R04_FORMAT),
    ("web", "scoped-literals", R04_FORMAT),
])
async def test_presentation_at_http_and_turn_boundaries_without_sockets(channel,mode,instruction):
    from types import SimpleNamespace
    from pivot_app.runner import TurnRunner
    from pivot_app.turns import make_plan
    from tests.test_turn_priority import API, REGISTRY, Rows, task, user_api

    store, bus, client = user_api()
    peer_id = {"peer_id": "r03"} if channel == "probe" else {}
    sid = "im:probe:r03" if peer_id else SID
    source, rendered = SOURCE, RENDERED
    if instruction == R04_FORMAT:
        source = R04_SOURCE
        assert sha256(source.encode()).hexdigest() == "5fda4261bac359fd739650617b29839abf7dc9dde2e7ec90243dc0137afc2074"
        rendered = "已核对记录，甲批已经签收且与记录一致。  \n乙批正在入库。  \n丙批尚未发出。"
    if mode == "scoped-literals":
        source = LITERAL_REPORT
        rendered = "为保留原有标记、排版和字面值，以下按原样显示。\n\n" + source
    card = task(R04_ID,state="done",session=sid)
    card.dispatch_spec = {"goal":card.goal,"requirements":{"revision":1,"documents":0}}
    card.model_policy, card.working_state, card.latest_result = {}, {}, source
    card.artifacts, card.handled_version, card.wake_round, card.phase = [], 0, 0, "done"
    store.add(card)
    failed_source = "失败作业残留记录。不得作为本卡已验收结论。不要显示。"
    blobs = {sha256(s.encode()).hexdigest(): s.encode() for s in (source, failed_source)}
    registered = set()
    for jid, state, report, step in [("job_failed", "failed", failed_source, "old"),
                                     ("job_display", "done", source, "check")]:
        digest = sha256(report.encode()).hexdigest()
        registered.add((jid, "report", digest))
        store.add(S.Job(id=jid, task_id=card.id, iteration=1, step_id=step, state=state,
                        brief_result=report, artifact_refs=[{"kind":"report","sha256":digest}],
                        envelope={"revision":1}))
    execute = store.execute
    store.execute = lambda stmt, params=None: (
        Rows([True] if (params["j"], params["k"], params["s"]) in registered else [])
        if "artifact_registered" in str(stmt) else execute(stmt, params))
    store.info = {"verify_blob": blobs.get}
    calls = []

    async def stream(system, *_args):
        calls.append(system)
        raw = ({"kind":"dispatch", "plugin":"research", "goal":"只排版",
                "title":"核对记录", "continue_task":card.id} if system == "router"
               else {"action":"lookup", "reply":"旧实现只给状态"})
        yield StreamEvent(kind="text_delta", text=json.dumps(raw))
        yield StreamEvent(kind="message_end", stop_reason="end_turn")

    runner = TurnRunner(store, REGISTRY, bus, SimpleNamespace(), stream_fn=stream, catalog=SimpleNamespace())
    runner.claim_next = lambda _sid: None  # Each turn is driven explicitly.
    text = (f"@{card.id}：" if mode == "mention" else "") + instruction
    body = {"client_message_id":"first","text":text,"channel":channel,**peer_id}
    if mode.startswith("scoped"):
        body["task_ref"] = card.id
    async with client:
        before = deepcopy(snapshot(store,card.id))
        saved = await client.post(API+"/messages",json=body)
        assert saved.status_code == 200
        receipt = saved.json()
        tid = receipt["turn_id"]
        if not mode.startswith("scoped"):
            claim = store.claim_turn(tid,"router")
            decision, _, _ = await runner._model_decision("router", text, tid, stream)
            plan = make_plan(tid,"router",claim.attempt,decision,REGISTRY,ledger=store,message=claim.message)
            publication = store.commit_turn(plan)
            assert "已把最新要求转交给原任务" in publication.messages[-1]["text"]
            tid = next(m.turn_id for m in store.of(S.Message) if m.client_message_id == "forward:"+tid)
        await runner.process(tid)
        history = (await client.get(API+"/messages",params={"channel":channel,**peer_id})).json()
        reply, = [m for m in history if m["role"] == "assistant" and m["turn_id"] == tid]
        assert reply["text"] == rendered and reply["task_id"] == card.id
        assert snapshot(store,card.id) == before
        assert not store.of(S.Gate) and len(store.of(S.Job)) == 2
        assert calls == ([] if mode.startswith("scoped") else ["router"])
        assert (await client.post(API+"/messages",json=body)).json()["duplicate"]


@pytest.mark.parametrize("role,tid,blocks,text", [
    ("user", R04_ID, [], MIXED),
    ("user", R04_ID, [], R04_FORMAT + "再运行。"),
    ("user", R04_ID, [], "取消" + R04_FORMAT),
    ("user", R04_ID, [], f"「{R04_FORMAT}」是什么意思？"),
    ("user", R04_ID, [], f"任务卡 tsk_second：{R04_FORMAT}"),
    ("user", "tsk_other", [], R04_FORMAT),
    ("user", R04_ID, [{"kind":"task_ref", "task_id":"tsk_other"}], R04_FORMAT),
    ("user", R04_ID, [{"kind":"attachments", "items":[]}], R04_FORMAT),
    ("wake","task",[],FORMAT),
    ("user",None,[],FORMAT),
    ("user","task",[{"kind":"attachments","items":[]}],FORMAT),
    ("user","task",[],FORMAT + "另把数字改为四。"),
    ("user","task",[],FORMAT + "\n再去跑一次。"),
    ("user","task",[],"“只改格式，不改事实。”是什么意思？"),
    ("user","task",[],"改成三行"),
    ("user","task",[],"只改格式"),
    ("user","task",[],"只改格式，不改事实。\n另外改代码。"),
    ("user","tsk_display",[],"@tsk_other：" + GROK_FORMAT),
    ("user","tsk_display",[],"@tsk_display @tsk_other " + GROK_FORMAT),
    ("user","tsk_display",[{"kind":"attachments","items":[]}],GROK_FORMAT),
    ("user","tsk_display",[],GROK_FORMAT + "并修正第二条事实。"),
])
def test_presentation_intent_is_an_entire_scoped_user_input(role,tid,blocks,text):
    from types import SimpleNamespace
    from pivot_ledger.presentation import request_mode
    assert request_mode(SimpleNamespace(role=role, task_id=tid, blocks=blocks, text=text)) is None


@pytest.mark.parametrize("text,mode", [
    (GROK_FORMAT, "three"),
    ("只改排版，不改结论，请分为3行。", "three"),
    ("请只改原结论的排版，整理成３行！", "three"),
    ("任务 tsk_display：" + GROK_FORMAT, "three"),
    ("任务卡 tsk_display：" + GROK_FORMAT, "three"),
    ("请对任务卡 tsk_display：" + GROK_FORMAT, "three"),
    ("tsk_display: " + GROK_FORMAT, "three"),
    ("只改格式，不改事实。换成四行。", "original"),
])
def test_presentation_accepts_exact_grok_wording_and_adjacent_format_phrasings(text,mode):
    from types import SimpleNamespace
    from pivot_ledger.presentation import request_mode

    assert request_mode(SimpleNamespace(role="user",task_id="tsk_display",blocks=[],text=text)) == mode


@pytest.mark.parametrize("case", ["valid","other_card","older","unregistered","tampered","preview","missing","partial"])
def test_presentation_requires_one_complete_current_verified_source(case):
    from hashlib import sha256
    from types import SimpleNamespace
    from pivot_ledger.presentation import NO_SOURCE, reply
    from tests.test_release_assessment import Store

    db = Store(request="合成记录核对")
    db.task.handled_version = db.task.wake_version
    db.task.state = "done"
    db.task.latest_result = "没有证据的旧结论，不能代替原文。"
    db.job.state, db.job.brief_result = "done", SOURCE
    db.data = SOURCE.encode()
    if case == "preview":
        db.data += b" " * 65536
    db.digest = sha256(db.data).hexdigest()
    db.job.artifact_refs = [{"sha256":db.digest,"kind":"report"}]
    if case == "unregistered":
        db.registered = False
    if case == "tampered":
        db.data += b"tampered"
    if case == "older":
        db.task.dispatch_spec["requirements"].update(revision=2,reuse=[db.job.id])
    if case == "missing":
        db.job.artifact_refs = []
        db.task.dispatch_spec["requirements"]["documents"] = 1
    if case == "partial":
        db.job.artifact_refs = []
        db.job.brief_result = SOURCE + "一" * (180-len(SOURCE))
    sid = "other" if case == "other_card" else db.task.session_id
    text = reply(db,db.task,SimpleNamespace(session_id=sid),"three")
    assert text == (RENDERED if case == "valid" else NO_SOURCE)


@pytest.mark.parametrize("presentation_first", [True,False])
@pytest.mark.parametrize("phrase", [GROK_FORMAT, R04_FORMAT])
def test_batch_does_not_swallow_an_adjacent_instruction(presentation_first, phrase):
    from tests.test_turn_priority import Store, task

    store = Store()
    card = task(R04_ID)
    card.model_policy = {}
    store.add(card)
    card.dispatch_spec = {"goal": card.goal}
    action = "继续执行另一个真实核查。"
    ordered = [phrase,action] if presentation_first else [action,phrase]
    first,second = [store.accept_message(SID,str(i),text,channel="web",task_ref=card.id) for i,text in enumerate(ordered)]
    claim = store.claim_turn(first.turn_id,"test")
    assert claim.batch == [] and claim.message.text == ordered[0]
    assert store.get(S.Message,second.id).status == "pending"


def test_stale_card_version_never_publishes_a_presentation():
    from tests.test_turn_priority import Store, task

    store = Store()
    card = task("tsk_display",state="done")
    card.model_policy = {}
    store.add(card)
    sent = store.accept_message(SID,"format",FORMAT,channel="web",task_ref=card.id)
    claim = store.claim_turn(sent.turn_id,"current")
    card.wake_version += 1
    with pytest.raises(LedgerError,match="租约"):
        store.commit_turn(TurnCommit(sent.turn_id,"obsolete",claim.attempt,"",version=claim.version))
    result = store.commit_turn(TurnCommit(sent.turn_id,"current",claim.attempt,"",version=claim.version))
    assert result.status == "pending" and not result.messages
    assert all(m.role == "user" for m in store.of(S.Message))


@pytest.mark.parametrize("body", [
    "核对已确认编号 `甲。乙`。结果正常。",
    "核对了‘甲。乙’。结果正常。",
    "核对了[甲。乙](https://example.invalid)。结果正常。",
    "核对精确值 01。02。结果正常。",
    "核对了 ~~甲。乙~~。结果正常。",
    "核对了 $甲。乙$。结果正常。",
    "核对了 01。02。结果正常。",
])
def test_presentation_returns_literals_unchanged(body):
    from types import SimpleNamespace
    from pivot_ledger.presentation import reply
    from tests.test_release_assessment import Store

    db = Store(request="合成记录核对")
    db.task.handled_version, db.task.state = db.task.wake_version, "done"
    db.job.state, db.job.brief_result, db.job.artifact_refs = "done", body, []
    text = reply(db,db.task,SimpleNamespace(session_id=db.task.session_id),"three")
    notice, original = text.split("\n\n",1)
    assert "按原样" in notice and original == body


@pytest.mark.parametrize("access", ["worktree","external"])
async def test_non_readonly_card_still_calls_its_coordinator(access):
    from types import SimpleNamespace
    from pivot_app.runner import TurnRunner
    from tests.test_turn_priority import REGISTRY, task, user_api

    store, bus, client = user_api()
    await client.aclose()
    card = task("tsk_display",state="working")
    card.dispatch_spec = {"goal":card.goal}
    card.access, card.model_policy, card.working_state = access, {}, {}
    store.add(card)
    calls = []
    async def stream(system,*_args):
        calls.append(system)
        yield StreamEvent(kind="text_delta",text='{"action":"lookup","reply":"普通协调"}')
        yield StreamEvent(kind="message_end",stop_reason="end_turn")

    runner = TurnRunner(store,REGISTRY,bus,SimpleNamespace(),stream_fn=stream,catalog=SimpleNamespace())
    runner.claim_next = lambda _sid: None
    accepted = store.accept_message(SID,"ordinary",FORMAT,channel="web",task_ref=card.id)
    await runner.process(accepted.turn_id)
    assert len(calls) == 1 and calls[0].startswith("你是单卡协调代理")
    assert [m for m in store.of(S.Message) if m.role == "assistant"]

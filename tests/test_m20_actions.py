"""M2-0 card action protocol: derivation, generic entry, session isolation, idempotency, SSE (ADR-0004)."""

from __future__ import annotations

import json
import uuid
from dataclasses import replace
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import text

from pivot_app import AppSettings, create_app
from pivot_app.actions import derive_actions, render_goal
from pivot_app.plugin import PluginRegistry
from pivot_ledger import Ledger, TaskSpec
from pivot_ledger import schema as S
from pivot_ledger.types import WorkerEventKind, WorkerEventV2, utcnow

ROOT = Path(__file__).resolve().parents[1]
ARTIFACT = {"kind": "report", "uri": "/api/v1/user/artifacts/" + "ab" * 32, "sha256": "ab" * 32, "title": "报告", "size": 12}


def _settings(database: str, tmp_path: Path) -> AppSettings:
    base = AppSettings.from_env(root_dir=ROOT, database_url=database)
    return replace(base, use_fake_router=True, artifacts_dir=tmp_path / "artifacts", attachments_dir=tmp_path / "private")


def _ids(actions: list[Any]) -> list[str]:
    return [a.id for a in actions]


def _card_ids(card: dict[str, Any]) -> list[str]:
    return [a["id"] for a in card["actions"]]


def _task(state: str = "queued", **over: Any) -> dict[str, Any]:
    return {"id": "tsk_1", "state": state, "plugin": "research", "goal": "原始目标", "latest_result": "上一轮结论", "artifacts": [], **over}


def _gate(kind: str, state: str = "open", gate_id: str = "gat_1") -> dict[str, Any]:
    return {"id": gate_id, "task_id": "tsk_1", "kind": kind, "state": state}


def _registry(tmp_path: Path, followups: str = "", root: str = "plugins") -> PluginRegistry:
    pdir = tmp_path / root / "plugins" / "probe"
    (pdir / "skills" / "run").mkdir(parents=True, exist_ok=True)
    (pdir / "plugin.yaml").write_text(
        "apiVersion: pivot.plugin/v1\nname: probe\nversion: 1.0.0\nsummary: 动作协议探针\nwhen_to_use: 测试\n"
        "inputs:\n  goal: {type: string, required: true}\noutputs: [report]\nrequires: [os=linux]\naccess: readonly\n"
        "runner:\n  executor: claude-code\n  model: sonnet\n  timeout_s: 300\nskills: [run]\n" + followups + "ui:\n  renderer: report\n",
        encoding="utf-8",
    )
    (pdir / "skills" / "run" / "SKILL.md").write_text("# Run", encoding="utf-8")
    return PluginRegistry([tmp_path / root / "plugins"])


def _app(database: str, tmp_path: Path) -> Any:
    return create_app(_settings(database, tmp_path))


def _seed(database: str, *, access: str = "readonly", state: str | None = None, session: str = "user:primary", goal: str = "调研 A") -> str:
    """Create one task; `state` forces a state the ledger would not reach on its own (e.g. done)."""
    ledger = Ledger(database, plugin_exists=lambda _n: True)
    try:
        task_id = ledger.create_task(f"seed_{uuid.uuid4().hex[:10]}", TaskSpec(title="调研 A", goal=goal, plugin="research", access=access, session_id=session)).id  # type: ignore[arg-type]
        if state is not None:
            with ledger._tx() as db:
                db.execute(text("UPDATE tasks SET state = :s, updated_at = :now WHERE id = :id"), {"s": state, "now": utcnow(), "id": task_id})
        return task_id
    finally:
        ledger.dispose()


def _open_gate(database: str, task_id: str, kind: str, session: str = "user:primary") -> str:
    ledger = Ledger(database, plugin_exists=lambda _n: True)
    try:
        return ledger.open_gate(task_id, kind, {"question": "要哪个范围？"}, key=f"g_{uuid.uuid4().hex[:10]}", session_id=session).id  # type: ignore[arg-type]
    finally:
        ledger.dispose()


def _set_artifacts(database: str, task_id: str, artifacts: list[dict[str, Any]]) -> None:
    ledger = Ledger(database, plugin_exists=lambda _n: True)
    try:
        with ledger._tx() as db:
            db.execute(text("UPDATE tasks SET artifacts = CAST(:a AS jsonb) WHERE id = :id"), {"a": json.dumps(artifacts), "id": task_id})
    finally:
        ledger.dispose()


def _count(database: str, table: type, **filters: Any) -> int:
    with Ledger(database, plugin_exists=lambda _n: True).readonly() as db:
        return db.query(table).filter_by(**filters).count()


def _act(cli: TestClient, task_id: str, action_id: str, command_id: str, **body: Any):
    return cli.post(f"/api/v1/user/tasks/{task_id}/actions/{action_id}", json={"command_id": command_id, **body})


# ---------- 1..4: 各任务状态 ----------


def test_case01_non_terminal_states_offer_cancel_with_confirm():
    for state in ("queued", "working", "waiting"):
        cancel = derive_actions(_task(state), [], None)[0]
        assert (cancel.id, cancel.kind, cancel.tone) == ("cancel", "command", "danger") and cancel.confirm
        assert cancel.input is None and cancel.href is None
    for state in ("done", "failed", "cancelled"):
        assert _ids(derive_actions(_task(state), [], None)) == []


def test_case02_cancel_is_first_then_gates_then_followups_then_links(tmp_path: Path):
    plugins = _registry(tmp_path, "followups:\n  - label: 再深挖\n    plugin: probe\n    \"on\": [waiting]\n")
    actions = derive_actions(_task("waiting", plugin="probe", artifacts=[ARTIFACT]), [_gate("approval")], plugins)
    assert _ids(actions) == ["cancel", "gate:gat_1:approve", "gate:gat_1:reject", "followup:0", "link:" + "ab" * 6]
    link = actions[-1]
    assert (link.kind, link.href, link.confirm) == ("link", "/api/v1/user/artifacts/" + "ab" * 32, None)


def test_case03_gates_of_other_tasks_or_closed_gates_contribute_nothing():
    other = {"id": "gat_9", "task_id": "tsk_other", "kind": "review", "state": "open"}
    closed = [_gate("review", state="resolved"), _gate("clarify", state="cancelled")]
    assert _ids(derive_actions(_task("waiting"), [other, *closed], None)) == ["cancel"]


def test_case04_artifacts_become_links_only():
    untitled = {**ARTIFACT, "sha256": "cd" * 32, "title": ""}
    actions = derive_actions(_task("done", artifacts=[ARTIFACT, untitled]), [], None)
    assert [a.kind for a in actions] == ["link", "link"] and actions[1].label == "report"
    assert actions[0].id == "link:" + "ab" * 6 and actions[0].href.endswith("ab" * 32)


# ---------- 5..7: 各门禁种类 ----------


def test_case05_approval_gate_actions():
    approve, reject = derive_actions(_task("waiting"), [_gate("approval")], None)[1:]
    assert (approve.id, approve.label, approve.tone, approve.input) == ("gate:gat_1:approve", "批准", "primary", None)
    assert (reject.id, reject.label, reject.tone, reject.input) == ("gate:gat_1:reject", "拒绝", "danger", None)


def test_case06_review_gate_requires_text_on_rework_only():
    accept, rework = derive_actions(_task("waiting"), [_gate("review")], None)[1:]
    assert (accept.id, accept.tone, accept.input) == ("gate:gat_1:accept", "primary", None)
    assert rework.id == "gate:gat_1:rework" and rework.input is not None and rework.input.required is True and rework.input.placeholder


def test_case07_clarify_gate_is_a_single_required_answer():
    (answer,) = derive_actions(_task("waiting"), [_gate("clarify")], None)[1:]
    assert answer.id == "gate:gat_1:answer" and answer.kind == "command" and answer.input is not None and answer.input.required is True


# ---------- 8..10: followups ----------


def test_case08_followup_on_defaults_to_done_and_honours_explicit_states(tmp_path: Path):
    default = _registry(tmp_path, "followups:\n  - label: 再深挖\n    plugin: probe\n", root="default")
    both = _registry(tmp_path, "followups:\n  - label: 再深挖\n    plugin: probe\n    \"on\": [done, failed]\n", root="both")
    assert _ids(derive_actions(_task("done", plugin="probe"), [], default)) == ["followup:0"]
    assert _ids(derive_actions(_task("failed", plugin="probe"), [], default)) == []
    assert _ids(derive_actions(_task("failed", plugin="probe"), [], both)) == ["followup:0"]
    assert _ids(derive_actions(_task("queued", plugin="probe"), [], both)) == ["cancel"]


def test_case09_followup_to_unknown_plugin_is_not_offered(tmp_path: Path):
    plugins = _registry(tmp_path, "followups:\n  - label: 转发\n    plugin: ghost\n")
    assert _ids(derive_actions(_task("done", plugin="probe"), [], plugins)) == []


def test_case10_goal_template_supports_only_goal_and_result():
    assert render_goal("{goal} / {result}", _task()) == "原始目标 / 上一轮结论"
    assert render_goal("{result}", _task(latest_result=None)) == ""
    assert render_goal("{goal} {other} {{goal}}", _task()) == "原始目标 {other} {原始目标}"  # one pass: {goal} inside {{...}} is still substituted
    assert render_goal("{goal} {result} {goal}", _task()) == "原始目标 上一轮结论 原始目标"


# ---------- 11..18: 通用入口 ----------


def test_case11_stale_action_is_409(database: str, tmp_path: Path):
    task_id = _seed(database, state="done")
    with TestClient(_app(database, tmp_path)) as cli:
        for action_id in ("cancel", "gate:gat_x:approve", "followup:7"):
            assert _act(cli, task_id, action_id, f"cmd_{action_id}").status_code == 409
        assert cli.get(f"/api/v1/user/tasks/{task_id}").json()["task"]["state"] == "done"
    assert _count(database, S.Event, task_id=task_id, kind="task_cancelled") == 0


def test_case12_cancel_runs_and_replay_with_same_command_id_is_idempotent(database: str, tmp_path: Path):
    task_id = _seed(database)
    with TestClient(_app(database, tmp_path)) as cli:
        first = _act(cli, task_id, "cancel", "cmd_cancel_1")
        assert first.status_code == 200 and first.json()["task"]["state"] == "cancelled"
        assert first.json()["task"]["actions"] == [] and "created_task" not in first.json()
        again = _act(cli, task_id, "cancel", "cmd_cancel_1")
        assert again.status_code == 200 and again.json()["task"]["state"] == "cancelled"
    assert _count(database, S.Event, task_id=task_id, kind="task_cancelled") == 1


def test_case13_command_id_reused_for_another_action_is_409(database: str, tmp_path: Path):
    task_id = _seed(database)
    gate_id = _open_gate(database, task_id, "clarify")
    with TestClient(_app(database, tmp_path)) as cli:
        assert _act(cli, task_id, f"gate:{gate_id}:answer", "cmd_shared", text="范围 A").status_code == 200
        reused = _act(cli, task_id, "cancel", "cmd_shared")
        assert reused.status_code == 409 and reused.json()["detail"] == "该 command_id 已用于其它动作。"
        assert cli.get(f"/api/v1/user/tasks/{task_id}").json()["task"]["state"] != "cancelled"


def test_case14_missing_required_text_is_422_and_gate_stays_open(database: str, tmp_path: Path):
    task_id = _seed(database)
    gate_id = _open_gate(database, task_id, "review")
    with TestClient(_app(database, tmp_path)) as cli:
        for n, body in enumerate(({}, {"text": ""}, {"text": "   "})):
            assert _act(cli, task_id, f"gate:{gate_id}:rework", f"cmd_blank_{n}", **body).status_code == 422
        assert cli.get(f"/api/v1/user/tasks/{task_id}").json()["gates"][0]["state"] == "open"
        assert _act(cli, task_id, f"gate:{gate_id}:accept", "cmd_accept_no_text").status_code == 200
    with Ledger(database, plugin_exists=lambda _n: True).readonly() as db:
        assert db.get(S.Gate, gate_id).payload["decision"] == "accept"


def test_case15_link_action_is_rejected_with_422(database: str, tmp_path: Path):
    task_id = _seed(database, state="done")
    _set_artifacts(database, task_id, [ARTIFACT])
    with TestClient(_app(database, tmp_path)) as cli:
        assert _card_ids(cli.get(f"/api/v1/user/tasks/{task_id}").json()["task"]) == ["followup:0", "link:" + "ab" * 6]
        assert _act(cli, task_id, "link:" + "ab" * 6, "cmd_link").status_code == 422


def test_case16_cross_session_task_is_404(database: str, tmp_path: Path):
    mine, other = _seed(database), _seed(database, session="im:wecom:u1")
    with TestClient(_app(database, tmp_path)) as cli:
        assert _act(cli, other, "cancel", "cmd_cross").status_code == 404
        assert cli.post(f"/api/v1/user/tasks/{other}/priority", json={"priority": 1}).status_code == 404
        assert cli.post(f"/api/v1/user/tasks/{other}/followup", json={"plugin": "research", "goal": "g", "title": "t"}).status_code == 404
        assert cli.get(f"/api/v1/user/tasks/{other}?channel=wecom&peer_id=u1").status_code == 200
        assert _act(cli, mine, "cancel", "cmd_mine").status_code == 200


def test_case17_followup_creates_a_child_with_rendered_goal(database: str, tmp_path: Path):
    task_id = _seed(database, state="done")
    with TestClient(_app(database, tmp_path)) as cli:
        res = _act(cli, task_id, "followup:0", "cmd_fu")
        assert res.status_code == 200, res.text
        child = res.json()["created_task"]
        assert (child["after_task_id"], child["plugin"], child["access"]) == (task_id, "research", "readonly")
        assert child["goal"] == "据此再深挖"  # the card folds the title; the rendered goal goes to the Job envelope
        assert _card_ids(res.json()["task"]) == ["followup:0"]
        replay = _act(cli, task_id, "followup:0", "cmd_fu")
        assert replay.status_code == 200 and replay.json()["created_task"]["id"] == child["id"]
    assert _count(database, S.Task, after_task_id=task_id) == 1
    with Ledger(database, plugin_exists=lambda _n: True).readonly() as db:
        envelope = db.query(S.Job).filter(S.Job.task_id == child["id"]).one().envelope
    assert envelope["goal"] == "在上一轮结论的基础上继续深挖：调研 A。已知结论："  # latest_result is empty until a worker reports


def test_case18_followup_to_external_plugin_opens_its_approval_gate(database: str, tmp_path: Path):
    task_id = _seed(database, state="done")
    with TestClient(_app(database, tmp_path)) as cli:
        res = cli.post(f"/api/v1/user/tasks/{task_id}/followup", json={"plugin": "external-publish", "goal": "发版", "title": "发版"})
        assert res.status_code == 200
        child = res.json()
        assert (child["access"], child["state"]) == ("external", "waiting")
        gate = next(g for g in cli.get("/api/v1/user/snapshot").json()["gates"] if g["task_id"] == child["id"])
        assert gate["kind"] == "approval"
        assert _card_ids(child) == ["cancel", f"gate:{gate['id']}:approve", f"gate:{gate['id']}:reject"]


# ---------- 19..22: 出口与 SSE ----------


def test_case19_every_read_exit_carries_the_same_actions(database: str, tmp_path: Path):
    task_id = _seed(database)
    gate_id = _open_gate(database, task_id, "clarify")
    expected = ["cancel", f"gate:{gate_id}:answer"]
    with TestClient(_app(database, tmp_path)) as cli:
        listed = next(t for t in cli.get("/api/v1/user/tasks").json() if t["id"] == task_id)
        detail = cli.get(f"/api/v1/user/tasks/{task_id}").json()["task"]
        snap = next(t for t in cli.get("/api/v1/user/snapshot").json()["tasks"] if t["id"] == task_id)
        assert _card_ids(listed) == _card_ids(detail) == _card_ids(snap) == expected


def test_case20_sse_task_events_carry_actions(database: str, tmp_path: Path):
    task_id = _seed(database)
    with TestClient(_app(database, tmp_path)) as cli:
        assert _act(cli, task_id, "cancel", "cmd_sse").status_code == 200
        text = cli.get("/api/v1/user/stream?after=0&once=1").text
    payloads = [json.loads(line[6:])["task"] for line in text.splitlines() if line.startswith("data: ") and '"task"' in line]
    assert payloads, text
    assert all(isinstance(p["actions"], list) for p in payloads)
    assert any(p["id"] == task_id and p["actions"] == [] for p in payloads)


def test_case21_legacy_endpoints_keep_their_shape_and_now_carry_actions(database: str, tmp_path: Path):
    task_id = _seed(database)
    gate_id = _open_gate(database, task_id, "approval")
    with TestClient(_app(database, tmp_path)) as cli:
        resolved = cli.post(f"/api/v1/user/gates/{gate_id}/resolve", json={"decision_id": "legacy_dec", "decision": "approve"})
        assert resolved.status_code == 200 and resolved.json()["status"] == "resolved"
        assert resolved.json()["gate"]["state"] == "resolved" and resolved.json()["task"]["id"] == task_id
        assert _card_ids(resolved.json()["task"]) == ["cancel"]
        cancelled = cli.post(f"/api/v1/user/tasks/{task_id}/cancel", headers={"X-Command-Id": "legacy_cancel"})
        assert cancelled.status_code == 200 and cancelled.json()["state"] == "cancelled" and cancelled.json()["actions"] == []
        follow = cli.post(f"/api/v1/user/tasks/{task_id}/followup", json={"plugin": "research", "goal": "继续", "title": "继续"})
        assert follow.status_code == 200 and follow.json()["after_task_id"] == task_id and "actions" in follow.json()
        prio = cli.post(f"/api/v1/user/tasks/{follow.json()['id']}/priority", json={"priority": 1})
        assert prio.status_code == 200 and prio.json()["priority"] == 1


def test_case22_worker_event_task_publication_carries_actions(database: str, tmp_path: Path):
    ledger = Ledger(database, plugin_exists=lambda _n: True)
    try:
        task_id = ledger.create_task("seed_w", TaskSpec(title="调研", goal="调研 B", plugin="research", access="readonly")).id
        wid = ledger.enroll(ledger.create_join_code(ttl_s=300, uses=1), "w", {"os": "linux", "executor:claude-code": "1"}, 1).worker_id
        claim = ledger.claim_job(wid, 1)
        assert claim.job_id and claim.lease_token and claim.envelope is not None
        blocked = WorkerEventV2(event_id="ev_blocked", job_id=claim.job_id, fencing_token=claim.envelope["fencing_token"], kind=WorkerEventKind.BLOCKED, occurred_at=utcnow(), summary="需要范围", question="范围？", lease_token=claim.lease_token)
        assert ledger.ingest_event(wid, blocked).status == "accepted"
    finally:
        ledger.dispose()
    with TestClient(_app(database, tmp_path)) as cli:
        detail = cli.get(f"/api/v1/user/tasks/{task_id}").json()
        gate = next(g for g in detail["gates"] if g["state"] == "open")
        assert gate["kind"] == "clarify"
        assert _card_ids(detail["task"]) == ["cancel", f"gate:{gate['id']}:answer"]


def test_live_card_keeps_open_gate_actions_even_without_separate_gate_event(database, tmp_path):
    from pivot_app.actions import bind
    from pivot_app.sse import EventBus
    task_id = _seed(database)
    gate_id = _open_gate(database, task_id, "clarify")
    ledger, bus = Ledger(database), EventBus()
    try:
        projector = bind(bus, ledger, _registry(tmp_path))
        card = projector.publish(bus, task_id)
        events = bus.after(0)
        assert [e.event for e in events] == ["task"]
        assert _card_ids(events[0].data["task"]) == _ids(card.actions) == ["cancel", f"gate:{gate_id}:answer"]
    finally:
        ledger.dispose()

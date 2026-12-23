"""Pinned project contract: true Web/Worker ASGI, synthetic rows, fixed decisions, real toy Git only."""

from dataclasses import replace
from datetime import timedelta
import json
import os
import subprocess
from unittest.mock import Mock

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.dialects import postgresql

from pivot_app.api.user import make_user_router
from pivot_app.api.worker import make_worker_router
from pivot_app.decision import Clarify, Dispatch
from pivot_app.plugin.loader import PluginFollowupSpec
from pivot_app.settings import AppSettings, CodingProject
from pivot_app.sse import EventBus
from pivot_app.turns import make_plan, publish_turn
from pivot_ledger import schema as S
from pivot_ledger.jobs import spawn
from pivot_ledger.placement import _candidates
from pivot_ledger.types import TaskSpec, utcnow
from pivot_worker.pinned_repo import WorkspaceBindingError, evidence_detail, repo_inventory
from pivot_worker.protocol import WorkerHttpClient
from pivot_worker.workspace import prepare_workspace
from tests.test_turn_priority import API, MODEL, REGISTRY, ROOT, Rows, Store as TurnRows, task as seed_task
from tests.test_worker_capability import Store as ClaimRows

HOST = "http://127.0.0.1"
COOKIE = "synthetic-" + "a" * 40
CLAIM = "/api/v1/worker/claim"
KEY = "fixture-stock"
OTHER = "fixture-log"
SHA = "a" * 40
NEW = "b" * 40
GOAL = "在已选样本中修复库存的 0 项读取。"
RECEIPT = dict(text=GOAL, client_message_id="pin-synthetic", project_key=KEY)
OWNER = {"Origin": HOST, "Cookie": "pivot_owner=" + COOKIE}
DECISION = Dispatch(plugin="code-change", title="修复合成样本", goal=GOAL)


def cfg(sha=SHA, mode=True):
    projects = {KEY: CodingProject(sha, ("w",)), OTHER: CodingProject(SHA, ("other",))}
    return AppSettings(
        ROOT,
        "unused",
        "test-only",
        "http://unused.invalid",
        "",
        MODEL,
        True,
        terminal_cookie=COOKIE,
        coding_projects=projects if mode else None,
    )


def web(rows=None, settings=None, plugins=REGISTRY):
    rows = rows or TurnRows()
    settings = settings or cfg()
    app, bus = FastAPI(), EventBus()
    app.include_router(make_user_router(rows, plugins, Mock(), bus, settings, catalog=Mock()))
    return rows, bus, httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=HOST)


def compile_job(rows, bus, turn):
    control = rows.claim_turn(turn, "fixed-router")
    plan = make_plan(
        turn, control.owner, control.attempt, DECISION, REGISTRY, ledger=rows, message=control.message
    )
    publication = rows.commit_turn(plan)
    publish_turn(bus, control.message.session_id, "web", turn, publication)
    (task,) = rows.of(S.Task)
    job = spawn(rows, task, {"goal": GOAL, "role_label": "核对", "step_id": "stock"}, turn, 0)
    job.attempts, job.fencing_token = 0, 1
    return task, job


class Claims(ClaimRows):
    readonly = ClaimRows._tx

    def scalars(self, stmt):
        entity = stmt.column_descriptions[0]["entity"]
        if entity in (S.Event, S.Gate):
            return Rows()
        if entity is S.Job and "FOR UPDATE" not in str(stmt):
            return Rows([self.job])
        return super().scalars(stmt)

    def __init__(self, task, job, worker="w"):
        super().__init__()
        self.task, self.job, self.node.id = task, job, worker
        self.used = set()

    def verify_worker_secret(self, worker_id):
        return COOKIE if worker_id == self.node.id else None

    def check_worker_nonce(self, worker_id, nonce):
        if nonce in self.used:
            return False
        self.used.add(nonce)
        return True


async def claim_once(rows, caps=None, repos=None, **static):
    app = FastAPI()
    app.include_router(make_worker_router(rows, REGISTRY, EventBus(), cfg()))
    body = json.dumps(
        {
            "free_slots": 1,
            "labels": {"os": "linux", "git": "1", "coordinator_v1": True, **static},
            "executors": [{"name": "claude-code", "version": "2.1.332"}],
            "capabilities": caps or {},
            "pinned_repos": repos or {},
        }
    ).encode()
    worker = WorkerHttpClient(HOST, rows.node.id, COOKIE)
    headers = worker._signed_headers("POST", CLAIM, body, {"Content-Type": "application/json"})
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=HOST) as client:
        result = await client.post(CLAIM, headers=headers, content=body)
        replay = await client.post(CLAIM, headers=headers, content=body)
    assert replay.status_code == 401
    return result


async def test_owner_route_guards_reads_all_scoped_mutations_and_pin_creation():
    rows, bus, client = web()
    async with client:
        assert (await client.get(API + "/coding-projects")).status_code == 403
        assert (await client.get(API + "/snapshot")).status_code == 403
        assert (await client.get(API + "/stream?once=1")).status_code == 403
        assert (await client.get(API + "/artifacts/missing")).status_code == 403
        for path, body in [
            (API + "/messages", RECEIPT),
            (API + "/tasks/sample/actions/rework", {}),
            (API + "/gates/sample/resolve", {}),
            (API + "/tasks/sample/followup", {}),
        ]:
            assert (await client.post(path, json=body, headers={"Origin": HOST})).status_code == 403
        assert not rows.of(S.Message)
        assert (
            await client.post(API + "/messages", json=RECEIPT, headers={"Cookie": OWNER["Cookie"]})
        ).status_code == 403
        assert (
            await client.post(
                API + "/messages", json=RECEIPT, headers={**OWNER, "Origin": "http://unrelated.invalid"}
            )
        ).status_code == 403
        assert (
            await client.post(
                API + "/messages", json=RECEIPT, headers={**OWNER, "X-Forwarded-Host": "127.0.0.1"}
            )
        ).status_code == 403
        assert (
            await client.post(API + "/messages", json=RECEIPT, headers={**OWNER, "Host": "unrelated.invalid"})
        ).status_code == 403
        assert (await client.get(API + "/coding-projects", headers=OWNER)).json() == {"keys": [OTHER, KEY]}
        for body in [{**RECEIPT, "channel": "im", "peer_id": "sample"}, {**RECEIPT, "task_ref": "sample"}]:
            assert (await client.post(API + "/messages", json=body, headers=OWNER)).status_code == 403
        assert (
            await client.post(
                API + "/messages", json={**RECEIPT, "project_key": "fixture-missing"}, headers=OWNER
            )
        ).status_code == 422
        assert not rows.of(S.Message)
        assert (
            await client.post(API + "/messages", json={**RECEIPT, "repo_path": "unregistered"}, headers=OWNER)
        ).status_code == 422
        created = await client.post(API + "/messages", json=RECEIPT, headers=OWNER)
        assert created.status_code == 200
    task, job = compile_job(rows, bus, created.json()["turn_id"])
    assert task.repo == KEY and job.envelope["repo"] == {"key": KEY, "base_sha": SHA}


class FollowupRows(TurnRows):
    def __init__(self):
        super().__init__()
        self._plugin_exists = lambda name: REGISTRY.get(name) is not None
        self.created_events = 0

    def execute(self, stmt, params=None):
        if "INSERT INTO events" in str(stmt):
            self.created_events += 1
            return Rows()
        return super().execute(stmt, params)


@pytest.mark.parametrize("entry", ["followup", "actions"])
async def test_legacy_followups_require_project_for_a_new_worktree(entry):
    rows = FollowupRows()
    rows.add(seed_task("finished", state="done"))
    origin = REGISTRY.get("research")
    # The readonly action keeps its real manifest behavior; add a benign fixture action targeting a worktree.
    manifest = origin.manifest.model_copy(update={"followups": [
        *origin.manifest.followups,
        PluginFollowupSpec(label="复查合成样本", plugin="code-change"),
    ]})
    plugins = Mock(wraps=REGISTRY)
    plugins.get.side_effect = lambda name: replace(origin, manifest=manifest) if name == "research" else REGISTRY.get(name)
    rows, bus, client = web(rows, plugins=plugins)
    prefix = API + "/tasks/finished/"

    def request(plugin, index, command):
        if entry == "followup":
            return prefix + "followup", {"command_id": command, "plugin": plugin, "title": GOAL, "goal": GOAL}
        return prefix + f"actions/followup:{index}", {"command_id": command}

    async with client:
        path, body = request("code-change", 1, "synthetic-legacy-worktree")
        blocked = await client.post(path, json=body, headers=OWNER)
        assert blocked.status_code == 409
        assert blocked.json()["detail"] == "请从已授权项目新建代码任务，未创建任务。"
        assert len(rows.of(S.Task)) == 1 and rows.of(S.Task)[0].state == "done"
        assert not rows.of(S.Job) and not rows.of(S.Message) and not rows.of(S.Idempotency)
        assert not rows.created_events and bus.cursor == 0

        path, body = request("research", 0, "synthetic-legacy-readonly")
        allowed = await client.post(path, json=body, headers=OWNER)
        repeated = await client.post(path, json=body, headers=OWNER)
        assert allowed.status_code == repeated.status_code == 200
        card = allowed.json().get("created_task", allowed.json())
        repeat_card = repeated.json().get("created_task", repeated.json())
        assert card["access"] == "readonly" and card["after_task_id"] == "finished"
        assert card["id"] == repeat_card["id"]
        assert len(rows.of(S.Task)) == 2 and len(rows.of(S.Job)) == rows.created_events == 1

        historic = rows.create_task("preset-history", TaskSpec(
            title=GOAL, goal=GOAL, plugin="code-change", access="worktree", after_task="finished"
        ))
        path, body = request("code-change", 1, "preset-history")
        receipt = await client.post(path, json=body, headers=OWNER)
        assert receipt.status_code == 200
        assert receipt.json().get("created_task", receipt.json())["id"] == historic.id
        assert len(rows.of(S.Task)) == 3 and len(rows.of(S.Job)) == rows.created_events == 2


async def test_default_off_and_no_mutation_of_frozen_receipt_on_config_rotation():
    rows, bus, client = web(settings=cfg(mode=False))
    async with client:
        assert (await client.get(API + "/coding-projects")).status_code == 404
        assert (await client.post(API + "/messages", json=RECEIPT, headers=OWNER)).status_code == 403
        ordinary = {k: v for k, v in RECEIPT.items() if k != "project_key"}
        assert (await client.post(API + "/messages", json=ordinary)).status_code == 200
        assert (await client.post(API + "/messages", json=ordinary)).json()["duplicate"]
    rows, bus, client = web()
    async with client:
        first = (await client.post(API + "/messages", json=RECEIPT, headers=OWNER)).json()
        other = await client.post(
            API + "/messages", json={**RECEIPT, "client_message_id": "other"}, headers=OWNER
        )
        assert other.status_code == 200
    claim = rows.claim_turn(first["turn_id"], "fixed-router")
    assert claim.batch == []
    _, bus, client = web(rows, cfg(NEW))
    async with client:
        again = (await client.post(API + "/messages", json=RECEIPT, headers=OWNER)).json()
        assert again["duplicate"] and again["turn_id"] == first["turn_id"]
        assert (
            await client.post(API + "/messages", json={**RECEIPT, "project_key": OTHER}, headers=OWNER)
        ).status_code == 409
    frozen = next(x for x in rows.of(S.Message) if x.turn_id == first["turn_id"])
    assert next(x["repo"] for x in frozen.blocks if x["kind"] == "repo_pin") == {"key": KEY, "base_sha": SHA}


@pytest.mark.parametrize(
    "mode",
    ["legacy", "fake-static", "coerced", "wrong-key", "wrong-sha", "wrong-node", "exact", "wrong-card"],
)
async def test_same_request_hmac_identity_and_checkout_pin_required(mode):
    rows, bus, client = web()
    async with client:
        created = (await client.post(API + "/messages", json=RECEIPT, headers=OWNER)).json()
    task, job = compile_job(rows, bus, created["turn_id"])
    claims = Claims(task, job, "other" if mode == "wrong-node" else "w")
    caps = (
        {} if mode in {"legacy", "fake-static"} else {"pinned_repo_v1": "true" if mode == "coerced" else True}
    )
    repos = (
        ({OTHER: SHA} if mode == "wrong-key" else {KEY: NEW if mode == "wrong-sha" else SHA})
        if mode != "legacy"
        else {}
    )
    if mode == "wrong-card":
        job.envelope["repo"] = {"key": KEY, "base_sha": NEW}
        repos = {KEY: NEW}
    result = await claim_once(
        claims, caps, repos, **({"pinned_repo_v1": True} if mode == "fake-static" else {})
    )
    assert result.status_code == (200 if mode == "exact" else 204)
    if mode == "exact":
        data = result.json()
        assert data["repo"] == {"key": KEY, "base_sha": SHA} and job.attempts == 1
    else:
        assert job.attempts == 0 and job.state == "pending"


def test_project_selection_precedes_claim_window():
    q = _candidates("w", utcnow(), False, {"os": "linux"}, {KEY: SHA}).compile(dialect=postgresql.dialect())
    args = list(q.params.values())
    query = str(q)
    assert KEY in args and SHA in args
    for param in [p for p, v in q.params.items() if v in (KEY, SHA) and isinstance(v, str)]:
        assert query.index(param) < query.index("LIMIT")
    assert "worktree" in args
    missing = _candidates("w", utcnow(), False, {"os": "linux"}).compile(dialect=postgresql.dialect())
    assert "worktree" in missing.params.values() and SHA not in missing.params.values()


async def test_verified_real_local_worktree_uses_named_commit_not_current_head(tmp_path):
    root = tmp_path / "fixtures"
    root.mkdir()
    seed = root / "sample"
    seed.mkdir()
    env = {
        **os.environ,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "fixture@invalid.example",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "fixture@invalid.example",
    }

    def git(directory, *argv):
        return subprocess.run(
            ["git", "-c", "core.hooksPath=" + os.devnull, "-C", str(directory), *argv],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()

    git(seed, "init", "-q", "-b", "fixture")
    file = seed / "stock.txt"
    file.write_text("initial\n")
    git(seed, "add", "--", "stock.txt")
    git(seed, "commit", "-qm", "first")
    pinned = git(seed, "rev-parse", "HEAD")
    file.write_text("later\n")
    git(seed, "commit", "-qam", "second")
    assert git(seed, "rev-parse", "HEAD") != pinned
    projects = {KEY: {"directory": "sample", "base_sha": pinned}}
    rows, bus, client = web(settings=cfg(pinned))
    async with client:
        first = await client.post(API + "/messages", json=RECEIPT, headers=OWNER)
        assert first.status_code == 200
    task, built = compile_job(rows, bus, first.json()["turn_id"])
    assert repo_inventory(root, projects) == {KEY: pinned}
    accepted = await claim_once(Claims(task, built), {"pinned_repo_v1": True}, {KEY: pinned})
    assert accepted.status_code == 200
    job = accepted.json()
    assert job["repo"] == {"key": KEY, "base_sha": pinned}
    workspace = prepare_workspace(job, tmp_path / "worker", project_root=root, projects=projects)
    assert (workspace / "stock.txt").read_text() == "initial\n"
    assert git(workspace, "rev-parse", "HEAD") == pinned
    assert (seed / "stock.txt").read_text() == "later\n" and git(
        seed, "status", "--short"
    ) == ""  # original untouched
    zeros = "0" * 40
    bad = {**projects, KEY: {"directory": "sample", "base_sha": zeros}}
    failures = (
        {"repo": None},
        {"repo": {"key": KEY}},
        {"repo": {"key": KEY, "base_sha": zeros}},
        {"repo": {"key": KEY, "base_sha": pinned, "path": str(seed)}},
    )
    for n, extra in enumerate(failures):
        with pytest.raises(WorkspaceBindingError):
            prepare_workspace(
                {**job, "job_id": f"invalid-{n}", **extra},
                tmp_path / "other-worker",
                project_root=root,
                projects=bad if n == 2 else projects,
            )
    assert not (tmp_path / "other-worker").exists()


def test_project_mode_refuses_public_or_unauthenticated_start():
    for override in (
        {"host": "0.0.0.0"},
        {"public_origin": "https://private.invalid"},
        {"terminal_cookie": ""},
    ):
        with pytest.raises(ValueError):
            replace(cfg(), **override)


def test_worktree_progress_has_relative_paths_but_keeps_counts(tmp_path):
    workspace = tmp_path / "jobs" / "example"
    root = tmp_path / "repos"
    actual = evidence_detail(
        {
            "path": str(workspace / "src" / "parser.py"),
            "additions": 3,
            "workspace_path": str(workspace),
            "points": [f"已检查 {root}/sample"],
        },
        workspace,
        root,
    )
    assert actual == {"path": "src/parser.py", "additions": 3, "points": ["已检查 [工作区]/sample"]}
    unrelated = evidence_detail({"path": str(root / "other"), "deletions": 1}, workspace, root)
    assert unrelated == {}



class GateRows(TurnRows):
    _turn_scheduler = _loop = None

    def scalar(self, stmt):
        if "JOIN gates" in str(stmt):
            # A session clarification has no task to lock.
            return None
        values = stmt.compile().params.values()
        newer_than = next((v for v in values if hasattr(v, "tzinfo")), None)
        if newer_than is not None:
            return next((m.id for m in self.of(S.Message) if m.role == "user"
                         and m.session_id in values and m.task_id is None and m.created_at > newer_than), None)
        return self.scalars(stmt).first()

    def scalars(self, stmt):
        entity = stmt.column_descriptions[0]["entity"]
        where = str(stmt.whereclause) if stmt.whereclause is not None else ""
        values = stmt.compile().params.values()
        if entity is S.Gate and ".id =" in where:
            return Rows(g for g in self.of(S.Gate) if g.id in values)
        if entity is S.Gate and "verify_effect" in values:
            return Rows(
                g.id for g in self.of(S.Gate)
                if g.task_id in values and g.state == "open" and g.kind == "clarify"
                and (g.payload or {}).get("verify_effect") is True
            )
        if entity is S.Message and ".channel =" in where:
            return Rows(m for m in self.of(S.Message) if m.turn_id in values and m.session_id in values
                        and m.channel == "web" and m.role == "user" and m.status == "done" and m.task_id is None)
        return super().scalars(stmt)


async def _ask_project_color(rows, client, *, body=RECEIPT):
    receipt = await client.post(API + "/messages", json=body, headers=OWNER)
    assert receipt.status_code == 200, receipt.text
    turn = receipt.json()["turn_id"]
    control = rows.claim_turn(turn, "fixed-router")
    plan = make_plan(
        turn, control.owner, control.attempt, Clarify(question="按钮用绿色还是蓝色？"),
        REGISTRY, ledger=rows, message=control.message,
    )
    return rows.commit_turn(plan).gates[0]["id"]


async def test_formal_clarify_keeps_original_coding_pin():
    rows, bus, client = web(GateRows())
    async with client:
        gate = await _ask_project_color(rows, client)
        assert not rows.of(S.Task)
        assert (await _reply_project_color(client, gate, headers={"Origin": HOST})).status_code == 403
        foreign = await _reply_project_color(client, gate, query="?channel=probe&peer_id=other")
        assert foreign.status_code == 404
        assert not _answer_rows(rows)
        res = await _reply_project_color(client, gate)
        assert res.status_code == 200, res.text
        duplicate = await _reply_project_color(client, gate)
        assert duplicate.status_code == 200 and duplicate.json()["turn"] == res.json()["turn"]
        assert len(_answer_rows(rows)) == 1
    task, job = compile_job(rows, bus, res.json()["turn"])
    assert task.dispatch_spec["repo_pin"] == job.envelope["repo"] == {"key": KEY, "base_sha": SHA}



async def _reply_project_color(client, gate, *, headers=OWNER, query=""):
    return await client.post(
        API + f"/gates/{gate}/resolve{query}",
        json={"decision_id": "color-synthetic", "decision": "answer", "text": "改成绿色"},
        headers=headers,
    )


@pytest.mark.parametrize("mode", ["expired", "changed", "removed", "stale"])
async def test_pinned_clarify_requires_current_selection(mode):
    rows, _, client = web(GateRows())
    async with client:
        gate_id = await _ask_project_color(rows, client)
        if mode == "expired":
            rows.get(S.Gate, gate_id).expires_at = utcnow() - timedelta(seconds=1)
        if mode == "stale":
            newer = await client.post(API + "/messages", json={"client_message_id": "newer",
                                      "text": "取消上一条，先做另一件事"}, headers=OWNER)
            assert newer.status_code == 200
        if mode not in {"changed", "removed"}:
            res = await _reply_project_color(client, gate_id)
    if mode in {"changed", "removed"}:
        updated = cfg(NEW) if mode == "changed" else replace(cfg(), coding_projects={})
        _, _, alternate = web(rows, settings=updated)
        async with alternate:
            res = await _reply_project_color(alternate, gate_id)
    assert res.status_code == 409, res.text
    assert "重新选择项目" in res.json()["detail"]
    assert rows.get(S.Gate, gate_id).state == "open"
    assert not rows.of(S.Task) and not _answer_rows(rows)


async def test_unbound_clarify_and_plain_message_do_not_infer_project():
    rows, _, client = web(GateRows())
    async with client:
        first = await _ask_project_color(rows, client)
        res = await client.post(API + "/messages", headers=OWNER,
            json={"client_message_id": "plain", "text": "改成绿色"})
        assert res.status_code == 200
        plain = rows.claim_turn(res.json()["turn_id"], "plain")
        with pytest.raises(ValueError, match="选择已登记"):
            make_plan(plain.message.turn_id, plain.owner, plain.attempt, DECISION, REGISTRY, message=plain.message)

    other, _, client = web(GateRows())
    async with client:
        unbound = {k: v for k, v in RECEIPT.items() if k != "project_key"}
        gate = await _ask_project_color(other, client, body=unbound)
        answer = await _reply_project_color(client, gate)
    assert answer.status_code == 200, answer.text
    (reply,) = _answer_rows(other)
    assert not any(b["kind"] == "repo_pin" for b in reply.blocks)
    assert first != gate


def _answer_rows(rows):
    return [m for m in rows.of(S.Message) if m.client_message_id.startswith("clarify_answer:")]


@pytest.mark.parametrize("other_session", [False, True])
async def test_clarify_decision_replay_is_for_the_requested_gate_only(other_session):
    rows, bus, client = web(GateRows())
    async with client:
        first = await _ask_project_color(rows, client)
        original = await _reply_project_color(client, first)
        assert original.status_code == 200, original.text
        turn = original.json()["turn"]
        replay = await _reply_project_color(client, first)
        assert replay.status_code == 200 and replay.json()["turn"] == turn

        body = {**RECEIPT, "client_message_id": "pin-second"}
        query = ""
        if other_session:
            body.pop("project_key")
            body.update(channel="probe", peer_id="synthetic-peer")
            query = "?channel=probe&peer_id=synthetic-peer"
        else:
            compile_job(rows, bus, turn)
        second = await _ask_project_color(rows, client, body=body)
        assert second != first and rows.get(S.Gate, second).state == "open"

        rows._schedule_turn = Mock()
        before = bus.cursor
        task_ids = {task.id for task in rows.of(S.Task)}
        collision = await _reply_project_color(client, second, query=query)

    assert collision.status_code == 409
    assert "turn" not in collision.json() and "gate" not in collision.json()
    assert rows.get(S.Gate, second).state == "open"
    assert [reply.turn_id for reply in _answer_rows(rows)] == [turn]
    assert {task.id for task in rows.of(S.Task)} == task_ids
    assert bus.cursor == before
    rows._schedule_turn.assert_not_called()

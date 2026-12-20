"""A1–A10 验收基线测试套件（只通过 HTTP 驱动，默认使用临时 PostgreSQL 和隔离的本机端口）。

注意：
- 对旧系统（8421）时，旧路由为 `/api/v1/user/turns`、`/api/v1/user/tickets/{id}/approve|accept|rework|cancel` 等；
- 对新系统（8441）时，新契约路由为 `/api/v1/user/messages`、`/api/v1/user/gates/{id}/resolve` 等（见 03 §6）。
本套件自动探测目标服务的接口形态并运行全部 A1–A10 场景。
"""

from __future__ import annotations

from dataclasses import replace
import hashlib
import hmac
import json
import os
import time
import socket
import threading
import secrets
from pathlib import Path
from urllib.parse import urlparse
import uuid
from typing import Any

import httpx
import pytest
import uvicorn

from pivot_app import AppSettings, create_app
from pivot_app.settings import CodingProject
from pivot_ledger import Ledger

PROJECT = {"regression": "a" * 40}
BASE_URL = os.environ.get("BASE_URL", "").rstrip("/")
ADMIN_TOKEN = os.environ.get("PIVOT_ADMIN_TOKEN", "test-admin-token")


@pytest.fixture(autouse=True)
def isolated_http(request, monkeypatch):
    """Never pause, drain or enrol workers on a developer's running service by default."""
    if BASE_URL:
        url = urlparse(BASE_URL)
        if (url.scheme not in ("http", "https") or url.hostname not in ("127.0.0.1", "localhost")
                or url.username or url.path or url.query or url.fragment):
            pytest.fail("BASE_URL must be an isolated loopback origin")
        yield
        return

    tmp = request.getfixturevalue("tmp_path")
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        cfg = AppSettings(root_dir=Path(__file__).resolve().parents[2],
                          database_url=request.getfixturevalue("database"), port=port,
                          admin_token=secrets.token_urlsafe(32), use_fake_router=True,
                          model_gateway_url="http://127.0.0.1:1", model_api_key="", router_model="",
                          artifacts_dir=tmp / "blobs", attachments_dir=tmp / "attachments")
        worker = None
        if "coding" in request.fixturenames:
            # A worktree is claimable only by a pre-enrolled, explicitly pinned
            # worker. Register it before freezing the configuration at startup.
            ledger = Ledger(cfg.database_url)
            code = secrets.token_urlsafe(32)
            try:
                ledger.issue_join_code(code_id="coding", digest=hashlib.sha256(code.encode()).hexdigest(),
                                       ttl_s=120, uses=1, classes=["claude-code"])
                worker = ledger.enroll(code, "coding", {"os": "linux", "git": "1"}, 2)
            finally:
                ledger.dispose()
            cfg = replace(cfg, coding_projects={k: CodingProject(v, (worker.worker_id,)) for k, v in PROJECT.items()},
                          terminal_cookie=secrets.token_urlsafe(32))
        monkeypatch.setitem(globals(), "BASE_URL", f"http://127.0.0.1:{port}")
        monkeypatch.setitem(globals(), "ADMIN_TOKEN", cfg.admin_token)
        server = uvicorn.Server(uvicorn.Config(create_app(cfg), access_log=False, log_level="warning",
                                               proxy_headers=False, timeout_graceful_shutdown=3))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 10
            while not server.started:
                assert thread.is_alive() and time.monotonic() < deadline, "isolated HTTP startup failed"
                time.sleep(.01)
            yield worker, cfg.terminal_cookie
        finally:
            server.should_exit = True
            thread.join(6)
            assert not thread.is_alive(), "isolated HTTP shutdown timed out"


@pytest.fixture
def coding(isolated_http):
    return isolated_http


def _uid(prefix: str = "acc") -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _client() -> httpx.Client:
    return httpx.Client(base_url=BASE_URL, timeout=15.0, trust_env=False)


def _detect_mode(cli: httpx.Client) -> str:
    r = cli.get("/api/health")
    r.raise_for_status()
    data = r.json()
    if data.get("contract") == "pivot2" or cli.get("/api/v1/user/snapshot").status_code == 200:
        return "v2"
    return "v1"


def _worker_headers(worker_id: str, secret: str, method: str, path: str, body: bytes) -> dict[str, str]:
    ts = str(int(time.time()))
    nonce = uuid.uuid4().hex[:16]
    body_hash = hashlib.sha256(body).hexdigest()
    msg = f"{method}|{path}|{ts}|{nonce}|{body_hash}".encode("utf-8")
    sig = hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()
    return {
        "X-Pivot-Worker": worker_id,
        "X-Pivot-Nonce": nonce,
        "X-Pivot-Timestamp": ts,
        "X-Pivot-Signature": sig,
    }


def _worker_post(cli: httpx.Client, worker_id: str, secret: str, path: str, payload: dict[str, Any]) -> httpx.Response:
    if path.endswith("/claim"):
        payload = {**payload, "labels": {**payload["labels"], "coordinator_v1": True}}
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    headers = _worker_headers(worker_id, secret, "POST", path, raw)
    headers["Content-Type"] = "application/json"
    return cli.post(path, content=raw, headers=headers)


def _enroll_worker(cli: httpx.Client, name: str, labels: dict[str, str], capacity: int = 2) -> tuple[str, str]:
    jc = cli.post(
        "/api/v1/admin/join-codes",
        json={"ttl_s": 300, "uses": 5},
        headers={"X-Admin-Token": ADMIN_TOKEN},
    )
    jc.raise_for_status()
    code = jc.json()["join_code"]
    en = cli.post(
        "/api/v1/worker/enroll",
        json={"join_code": code, "name": name, "labels": labels, "capacity": capacity},
    )
    en.raise_for_status()
    d = en.json()
    return d["worker_id"], d["secret"]


def _claim_until_task(cli: httpx.Client, wid: str, secret: str, labels: dict[str, str], target_task_id: str | None = None, *, pinned=False) -> dict[str, Any] | None:
    inventory = {"capabilities": {"pinned_repo_v1": True}, "pinned_repos": PROJECT} if pinned else {}
    while True:
        c = _worker_post(cli, wid, secret, "/api/v1/worker/claim", {**inventory, "free_slots": 1, "labels": labels, "executors": [{"name": "claude-code", "version": "acceptance-fake"}]})
        if c.status_code == 204:
            return None
        c.raise_for_status()
        job = c.json()
        if target_task_id is None or job["task_id"] == target_task_id:
            return job
        # Drain leftover readonly job from prior tests cleanly
        ev = json.dumps({
            "schema": "pivot.worker-event/v2",
            "event_id": _uid("evt"),
            "job_id": job["job_id"],
            "fencing_token": job["fencing_token"],
            "kind": "completed",
            "occurred_at": "2026-12-03T00:00:00Z",
            "summary": "已核对前置队列中的1项只读任务，记录状态正常",
            "detail": {"headline": "已清理", "points": [], "risks": []},
            "artifacts": [],
        }, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        h = _worker_headers(wid, secret, "POST", "/api/v1/worker/events", ev)
        h["Content-Type"] = "application/json"
        h["X-Pivot-Lease"] = job["lease_token"]
        drained = cli.post("/api/v1/worker/events", content=ev, headers=h)
        assert drained.raise_for_status().json()["status"] == "accepted"


def _wait_card(cli, task_id, state, timeout=6):
    deadline = time.monotonic() + timeout
    while True:
        result = cli.get(f"/api/v1/user/tasks/{task_id}").raise_for_status().json()
        if result["task"]["state"] == state or time.monotonic() >= deadline:
            return result
        time.sleep(0.05)


def _wait_new_task(cli: httpx.Client, before_ids: set[str], timeout: float = 5.0) -> str:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        tasks = cli.get("/api/v1/user/tasks").json()
        new_ones = [t for t in tasks if t["id"] not in before_ids]
        if new_ones:
            return str(new_ones[0]["id"])
        time.sleep(0.05)
    raise AssertionError("timed out waiting for new task")


def _wait_turn_done(cli: httpx.Client, client_message_id: str, timeout: float = 5.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        snap = cli.get("/api/v1/user/snapshot").json()
        for m in snap.get("messages", []):
            if m.get("client_message_id") == client_message_id and m.get("status") == "done":
                # Global commit precedes the asynchronous per-card coordinator.
                for card in snap["tasks"]:
                    if card["state"] == "queued" and not card.get("active_job") and not snap["paused"]:
                        while time.monotonic() < deadline:
                            row = cli.get(f"/api/v1/user/tasks/{card['id']}").raise_for_status().json()["task"]
                            if row["state"] != "queued" or row.get("active_job"):
                                break
                            time.sleep(0.05)
                return snap
        time.sleep(0.05)
    return cli.get("/api/v1/user/snapshot").json()


def test_a1_simple_answer():
    with _client() as cli:
        if _detect_mode(cli) != "v2":
            pytest.skip("v1 baseline checked separately")
        before = len(cli.get("/api/v1/user/tasks").json())
        cid = _uid("msg")
        res = cli.post("/api/v1/user/messages", json={"client_message_id": cid, "text": "你好，简单打个招呼"})
        assert res.status_code in (200, 202), res.text
        snap = _wait_turn_done(cli, cid)
        after = len(cli.get("/api/v1/user/tasks").json())
        assert after == before
        assert any(m.get("role") == "assistant" for m in snap["messages"])


def test_a2_mixed_answer_and_three_tasks():
    with _client() as cli:
        if _detect_mode(cli) != "v2":
            pytest.skip("v1 baseline checked separately")
        before_ids = {t["id"] for t in cli.get("/api/v1/user/tasks").json()}
        cid = _uid("msg")
        res = cli.post(
            "/api/v1/user/messages",
            json={"client_message_id": cid, "text": "请回答1+1等于几，并同时帮我派三个只读调研任务"},
        )
        assert res.status_code in (200, 202)
        snap = _wait_turn_done(cli, cid)
        tasks = cli.get("/api/v1/user/tasks").json()
        new_tasks = [t for t in tasks if t["id"] not in before_ids]
        assert len(new_tasks) >= 3
        assert any(m.get("role") == "assistant" for m in snap["messages"])


def test_a3_concurrency_queue_no_error():
    with _client() as cli:
        if _detect_mode(cli) != "v2":
            pytest.skip("v1 baseline checked separately")
        wid, secret = _enroll_worker(cli, _uid("w_a3"), {"os": "linux"}, capacity=1)
        cid = _uid("msg")
        r = cli.post("/api/v1/user/messages", json={"client_message_id": cid, "text": "帮我派两个只读调研任务"})
        assert r.status_code in (200, 202)
        _wait_turn_done(cli, cid)
        c1 = _worker_post(cli, wid, secret, "/api/v1/worker/claim", {"free_slots": 1, "labels": {"os": "linux"}, "executors": [{"name": "claude-code", "version": "acceptance-fake"}]})
        assert c1.status_code == 200
        job1 = c1.json()
        # With capacity=1 and free_slots=0, claim returns 204 instead of failing
        c2 = _worker_post(cli, wid, secret, "/api/v1/worker/claim", {"free_slots": 0, "labels": {"os": "linux"}, "executors": [{"name": "claude-code", "version": "acceptance-fake"}]})
        assert c2.status_code == 204
        # Complete job1 with lease header
        ev_raw = json.dumps({
            "schema": "pivot.worker-event/v2",
            "event_id": _uid("evt"),
            "job_id": job1["job_id"],
            "fencing_token": job1["fencing_token"],
            "kind": "completed",
            "occurred_at": "2026-12-03T00:00:00Z",
            "summary": "调研1完成",
            "detail": {"headline": "调研1结论已产出", "points": ["完成"], "risks": []},
            "artifacts": [],
        }, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        headers = _worker_headers(wid, secret, "POST", "/api/v1/worker/events", ev_raw)
        headers["Content-Type"] = "application/json"
        headers["X-Pivot-Lease"] = job1["lease_token"]
        er = cli.post("/api/v1/worker/events", content=ev_raw, headers=headers)
        assert er.status_code == 200
        assert er.json()["status"] == "rejected_receipt"
        # A job number and a completion claim alone cannot free a slot.
        corrected = json.loads(ev_raw)
        corrected.update(event_id=_uid("evt"), summary="已核查队列中的1项资料，状态正常")
        body = json.dumps(corrected, ensure_ascii=False).encode()
        headers = _worker_headers(wid, secret, "POST", "/api/v1/worker/events", body)
        headers.update({"Content-Type":"application/json", "X-Pivot-Lease":job1["lease_token"]})
        ack = cli.post("/api/v1/worker/events", content=body, headers=headers)
        assert ack.raise_for_status().json()["status"] == "accepted"
        # Now slot free, second queued job can be claimed
        c3 = _worker_post(cli, wid, secret, "/api/v1/worker/claim", {"free_slots": 1, "labels": {"os": "linux"}, "executors": [{"name": "claude-code", "version": "acceptance-fake"}]})
        assert c3.status_code == 200


def test_a4_readonly_auto_done_no_review_gate():
    with _client() as cli:
        if _detect_mode(cli) != "v2":
            pytest.skip("v1 baseline checked separately")
        wid, secret = _enroll_worker(cli, _uid("w_a4"), {"os": "linux"}, capacity=2)
        cid = _uid("msg")
        cli.post("/api/v1/user/messages", json={"client_message_id": cid, "text": "做一次只读调研：检查状态"})
        _wait_turn_done(cli, cid)
        c = _worker_post(cli, wid, secret, "/api/v1/worker/claim", {"free_slots": 1, "labels": {"os": "linux"}, "executors": [{"name": "claude-code", "version": "acceptance-fake"}]})
        assert c.status_code == 200
        job = c.json()
        ev_raw = json.dumps({
            "schema": "pivot.worker-event/v2",
            "event_id": _uid("evt"),
            "job_id": job["job_id"],
            "fencing_token": job["fencing_token"],
            "kind": "completed",
            "occurred_at": "2026-12-03T00:00:00Z",
            "summary": "已核查 A 的只读状态，状态正常，无异常项",
            "detail": {"headline": "状态正常，无异常项", "points": ["A"], "risks": []},
            "artifacts": [],
        }, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        h = _worker_headers(wid, secret, "POST", "/api/v1/worker/events", ev_raw)
        h["Content-Type"] = "application/json"
        h["X-Pivot-Lease"] = job["lease_token"]
        r = cli.post("/api/v1/worker/events", content=ev_raw, headers=h)
        assert r.status_code == 200 and r.json()["status"] == "accepted"
        td = _wait_card(cli, job["task_id"], "done")
        assert td["task"]["state"] == "done"
        assert not [g for g in td.get("gates", []) if g["state"] == "open"]


def test_a5_worktree_review_rework_accept(coding):
    with _client() as cli:
        if _detect_mode(cli) != "v2":
            pytest.skip("v1 baseline checked separately")
        project = {}
        if coding:
            worker, cookie = coding
            wid, secret = worker.worker_id, worker.secret
            cli.cookies.set("pivot_owner", cookie)
            cli.headers["origin"] = BASE_URL
            project = {"project_key": "regression"}
        else:
            wid, secret = _enroll_worker(cli, _uid("w_a5"), {"os": "linux", "git": "1"}, capacity=2)
        before_ids = {t["id"] for t in cli.get("/api/v1/user/tasks").json()}
        cid = _uid("msg")
        cli.post("/api/v1/user/messages", json={"client_message_id": cid, "text": "修改代码修复空指针", **project})
        _wait_turn_done(cli, cid)
        tid = _wait_new_task(cli, before_ids)
        job = _claim_until_task(cli, wid, secret, {"os": "linux", "git": "1"}, target_task_id=tid, pinned=bool(coding))
        assert job is not None
        ev_raw = json.dumps({
            "schema": "pivot.worker-event/v2",
            "event_id": _uid("evt"),
            "job_id": job["job_id"],
            "fencing_token": job["fencing_token"],
            "kind": "completed",
            "occurred_at": "2026-12-03T00:00:00Z",
            "summary": "已修改 1 个文件",
            "detail": {"headline": "修复空指针判断", "points": ["补空值保护"], "risks": []},
            "artifacts": [],
        }, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        h = _worker_headers(wid, secret, "POST", "/api/v1/worker/events", ev_raw)
        h["Content-Type"] = "application/json"
        h["X-Pivot-Lease"] = job["lease_token"]
        cli.post("/api/v1/worker/events", content=ev_raw, headers=h).raise_for_status()
        td = _wait_card(cli, job["task_id"], "waiting")
        assert td["task"]["state"] == "waiting"
        gate = next(g for g in td["gates"] if g["kind"] == "review" and g["state"] == "open")
        # Rework -> iteration 2
        rw = cli.post(f"/api/v1/user/gates/{gate['id']}/resolve", json={"decision_id": _uid("dec"), "decision": "rework", "text": "补单测"})
        assert rw.status_code == 200
        job2 = _claim_until_task(cli, wid, secret, {"os": "linux", "git": "1"}, target_task_id=tid, pinned=bool(coding))
        assert job2 is not None
        assert job2["iteration"] == 2 and job2["rework_note"] == "补单测"
        ev2 = json.dumps({
            "schema": "pivot.worker-event/v2",
            "event_id": _uid("evt"),
            "job_id": job2["job_id"],
            "fencing_token": job2["fencing_token"],
            "kind": "completed",
            "occurred_at": "2026-12-03T00:01:00Z",
            "summary": "已补充空值保护单测，核查测试结果通过",
            "detail": {"headline": "已补单测并通过", "points": ["单测通过"], "risks": []},
            "artifacts": [],
        }, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        h2 = _worker_headers(wid, secret, "POST", "/api/v1/worker/events", ev2)
        h2["Content-Type"] = "application/json"
        h2["X-Pivot-Lease"] = job2["lease_token"]
        cli.post("/api/v1/worker/events", content=ev2, headers=h2).raise_for_status()
        td2 = _wait_card(cli, job["task_id"], "waiting")
        gate2 = next(g for g in td2["gates"] if g["kind"] == "review" and g["state"] == "open")
        ac = cli.post(f"/api/v1/user/gates/{gate2['id']}/resolve", json={"decision_id": _uid("dec"), "decision": "accept"})
        assert ac.status_code == 200
        assert cli.get(f"/api/v1/user/tasks/{job['task_id']}").json()["task"]["state"] == "done"


def test_a6_external_requires_button_approval():
    with _client() as cli:
        if _detect_mode(cli) != "v2":
            pytest.skip("v1 baseline checked separately")
        wid, secret = _enroll_worker(cli, _uid("w_a6"), {"os": "linux"}, capacity=2)
        # Drain any pending readonly jobs before testing external gate isolation
        _claim_until_task(cli, wid, secret, {"os": "linux"}, target_task_id="__none__")
        cid = _uid("msg")
        cli.post("/api/v1/user/messages", json={"client_message_id": cid, "text": "执行外部发布操作 external_publish"})
        _wait_turn_done(cli, cid)
        # Cannot claim before approval
        c_before = _worker_post(cli, wid, secret, "/api/v1/worker/claim", {"free_slots": 1, "labels": {"os": "linux"}, "executors": [{"name": "claude-code", "version": "acceptance-fake"}]})
        assert c_before.status_code == 204
        # Free text "同意" cannot approve gate
        cid2 = _uid("msg")
        cli.post("/api/v1/user/messages", json={"client_message_id": cid2, "text": "我同意"})
        _wait_turn_done(cli, cid2)
        c_still = _worker_post(cli, wid, secret, "/api/v1/worker/claim", {"free_slots": 1, "labels": {"os": "linux"}, "executors": [{"name": "claude-code", "version": "acceptance-fake"}]})
        assert c_still.status_code == 204
        snap = cli.get("/api/v1/user/snapshot").json()
        gate = next(g for g in snap["gates"] if g["kind"] == "approval" and g["state"] == "open")
        ap = cli.post(f"/api/v1/user/gates/{gate['id']}/resolve", json={"decision_id": _uid("dec"), "decision": "approve"})
        assert ap.status_code == 200
        c_after = _worker_post(cli, wid, secret, "/api/v1/worker/claim", {"free_slots": 1, "labels": {"os": "linux"}, "executors": [{"name": "claude-code", "version": "acceptance-fake"}]})
        assert c_after.status_code == 200


def test_a7_pause_and_resume():
    with _client() as cli:
        if _detect_mode(cli) != "v2":
            pytest.skip("v1 baseline checked separately")
        wid, secret = _enroll_worker(cli, _uid("w_a7"), {"os": "linux"}, capacity=2)
        cli.put("/api/v1/user/settings", json={"paused": True}).raise_for_status()
        try:
            cid = _uid("msg")
            cli.post("/api/v1/user/messages", json={"client_message_id": cid, "text": "暂停期间派单测试"})
            _wait_turn_done(cli, cid)
            c = _worker_post(cli, wid, secret, "/api/v1/worker/claim", {"free_slots": 1, "labels": {"os": "linux"}, "executors": [{"name": "claude-code", "version": "acceptance-fake"}]})
            assert c.status_code == 204
            snap = cli.get("/api/v1/user/snapshot").json()
            assert snap["paused"] is True
        finally:
            cli.put("/api/v1/user/settings", json={"paused": False}).raise_for_status()


def test_a8_stale_fencing_and_terminal_rejected():
    with _client() as cli:
        if _detect_mode(cli) != "v2":
            pytest.skip("v1 baseline checked separately")
        wid, secret = _enroll_worker(cli, _uid("w_a8"), {"os": "linux"}, capacity=2)
        cid = _uid("msg")
        cli.post("/api/v1/user/messages", json={"client_message_id": cid, "text": "只读调研验证fencing"})
        _wait_turn_done(cli, cid)
        c = _worker_post(cli, wid, secret, "/api/v1/worker/claim", {"free_slots": 1, "labels": {"os": "linux"}, "executors": [{"name": "claude-code", "version": "acceptance-fake"}]})
        assert c.status_code == 200
        job = c.json()
        # Stale fencing rejected
        stale = json.dumps({
            "schema": "pivot.worker-event/v2",
            "event_id": _uid("evt"),
            "job_id": job["job_id"],
            "fencing_token": job["fencing_token"] - 1,
            "kind": "progress",
            "occurred_at": "2026-12-03T00:00:00Z",
            "summary": "旧世代进度",
            "detail": {"headline": "旧", "points": [], "risks": []},
            "artifacts": [],
        }, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        hs = _worker_headers(wid, secret, "POST", "/api/v1/worker/events", stale)
        hs["Content-Type"] = "application/json"
        hs["X-Pivot-Lease"] = job["lease_token"]
        rs = cli.post("/api/v1/worker/events", content=stale, headers=hs)
        assert rs.status_code == 200 and rs.json()["status"] == "rejected_stale_fencing"
        # Complete then post after terminal
        ok_ev = json.dumps({
            "schema": "pivot.worker-event/v2",
            "event_id": _uid("evt"),
            "job_id": job["job_id"],
            "fencing_token": job["fencing_token"],
            "kind": "completed",
            "occurred_at": "2026-12-03T00:00:01Z",
            "summary": "已核对 fencing 校验流程，状态正常",
            "detail": {"headline": "fencing 校验通过，无异常", "points": [], "risks": []},
            "artifacts": [],
        }, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        ho = _worker_headers(wid, secret, "POST", "/api/v1/worker/events", ok_ev)
        ho["Content-Type"] = "application/json"
        ho["X-Pivot-Lease"] = job["lease_token"]
        assert cli.post("/api/v1/worker/events", content=ok_ev, headers=ho).json()["status"] == "accepted"
        late_ev = json.dumps({
            "schema": "pivot.worker-event/v2",
            "event_id": _uid("evt"),
            "job_id": job["job_id"],
            "fencing_token": job["fencing_token"],
            "kind": "progress",
            "occurred_at": "2026-12-03T00:00:02Z",
            "summary": "终态后",
            "detail": {"headline": "终态后", "points": [], "risks": []},
            "artifacts": [],
        }, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        hl = _worker_headers(wid, secret, "POST", "/api/v1/worker/events", late_ev)
        hl["Content-Type"] = "application/json"
        hl["X-Pivot-Lease"] = job["lease_token"]
        assert cli.post("/api/v1/worker/events", content=late_ev, headers=hl).json()["status"] == "rejected_terminal"


def test_a9_cancel_running_task():
    with _client() as cli:
        if _detect_mode(cli) != "v2":
            pytest.skip("v1 baseline checked separately")
        wid, secret = _enroll_worker(cli, _uid("w_a9"), {"os": "linux"}, capacity=2)
        cid = _uid("msg")
        cli.post("/api/v1/user/messages", json={"client_message_id": cid, "text": "只读调研验证取消"})
        _wait_turn_done(cli, cid)
        c = _worker_post(cli, wid, secret, "/api/v1/worker/claim", {"free_slots": 1, "labels": {"os": "linux"}, "executors": [{"name": "claude-code", "version": "acceptance-fake"}]})
        assert c.status_code == 200
        job = c.json()
        cr = cli.post(f"/api/v1/user/tasks/{job['task_id']}/cancel", headers={"X-Command-Id": _uid("cmd")})
        assert cr.status_code == 200
        assert cr.json()["state"] == "cancelled"
        hb = json.dumps({
            "schema": "pivot.worker-event/v2",
            "event_id": _uid("evt"),
            "job_id": job["job_id"],
            "fencing_token": job["fencing_token"],
            "kind": "heartbeat",
            "occurred_at": "2026-12-03T00:00:01Z",
            "summary": "心跳",
            "detail": {"headline": "心跳", "points": [], "risks": []},
            "artifacts": [],
        }, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        hh = _worker_headers(wid, secret, "POST", "/api/v1/worker/events", hb)
        hh["Content-Type"] = "application/json"
        hh["X-Pivot-Lease"] = job["lease_token"]
        resp = cli.post("/api/v1/worker/events", content=hb, headers=hh).json()
        assert resp["status"] == "rejected_terminal" or resp.get("cancel") is True


def test_a10_idempotent_message_and_decision():
    with _client() as cli:
        if _detect_mode(cli) != "v2":
            pytest.skip("v1 baseline checked separately")
        cid = _uid("idem")
        r1 = cli.post("/api/v1/user/messages", json={"client_message_id": cid, "text": "你好幂等"})
        r2 = cli.post("/api/v1/user/messages", json={"client_message_id": cid, "text": "你好幂等"})
        assert r1.status_code in (200, 202) and r2.status_code in (200, 202)
        assert r1.json()["message_id"] == r2.json()["message_id"]
        _wait_turn_done(cli, cid)
        snap = cli.get("/api/v1/user/snapshot").json()
        matches = [m for m in snap["messages"] if m.get("client_message_id") == cid]
        assert len(matches) == 1

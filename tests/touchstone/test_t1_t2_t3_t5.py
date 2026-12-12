"""Touchstone T1 (New IM Channel), T2 (Plugin Hot Reload), T3 (New Worker Label Placement), T5 (Swap Executor SPI)."""

from __future__ import annotations
from tests.coordination_fixture import wait_jobs, with_coordinator, advance

import ast
import asyncio
import importlib.util
import json
import shutil
from pathlib import Path
from typing import Any

import httpx
from fastapi.testclient import TestClient

from pivot_ai import StreamEvent
from pivot_app import AppSettings, create_app
from pivot_worker import ExecutorCapabilities, FakeExecutor, WorkerConfig, WorkerHost, WorkerHttpClient


class _TCWorkerClient(WorkerHttpClient):
    def __init__(self, tc: TestClient, worker_id: str = "", secret: str = "") -> None:
        super().__init__("http://testserver", worker_id, secret)
        self._tc = tc

    def _request(self, method: str, path: str, body: bytes = b"", extra_headers: dict[str, str] | None = None, *, sign: bool = True) -> tuple[int, bytes]:
        headers = self._signed_headers(method, path, body, extra_headers) if sign else dict(extra_headers or {})
        resp = self._tc.request(method, path, content=body if method in {"POST", "PUT"} else None, headers=headers)
        return resp.status_code, resp.content

    def claim(self, free_slots: int, labels: dict[str, Any], executors: list[dict[str, Any]], *, wait_s: int = 0) -> dict[str, Any] | None:
        path = "/api/v1/worker/claim"
        body = json.dumps({"free_slots": free_slots, "labels": {**labels, "coordinator_v1": True}, "executors": executors}, separators=(",", ":")).encode("utf-8")
        headers = self._signed_headers("POST", path, body, {"Content-Type": "application/json"})
        r = self._tc.post(path, content=body, headers=headers)
        return None if r.status_code == 204 else r.json()


def _write_plugin(pdir: Path, name: str, executor: str, requires: list[str]) -> None:
    (pdir / "skills" / "run").mkdir(parents=True)
    req_s = ", ".join(requires)
    lines = [
        "apiVersion: pivot.plugin/v1",
        f"name: {name}",
        "version: 1.0.0",
        "summary: 动态试金石插件",
        "when_to_use: 试金石测试",
        "inputs:",
        "  goal: {type: string, required: true}",
        "outputs: [report]",
        f"requires: [{req_s}]",
        "access: readonly",
        "runner:",
        f"  executor: {executor}",
        "  model: fake",
        "  timeout_s: 300",
        "ui:",
        "  renderer: report",
    ]
    if executor == "claude-code":
        lines.append("skills: [run]")
    (pdir / "plugin.yaml").write_text("\n".join(lines), encoding="utf-8")
    (pdir / "skills" / "run" / "SKILL.md").write_text("# Run", encoding="utf-8")


def test_t1_new_im_channel_zero_kernel_import(database: str, tmp_path: Path):
    client_py = tmp_path / "fake_feishu.py"
    client_py.write_text(
        """
import httpx

async def roundtrip(app, peer: str, text: str) -> tuple[int, str]:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as c:
        r = await c.post("/api/v1/user/messages", json={"client_message_id": f"fs_{peer}", "text": text, "channel": "feishu", "peer_id": peer})
        assert r.status_code == 200
        sse = await c.get("/api/v1/user/stream", params={"after": 0, "channel": "feishu", "peer_id": peer, "once": 1})
        return r.status_code, sse.text
""".strip(),
        encoding="utf-8",
    )
    tree = ast.parse(client_py.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert all(not a.name.startswith("pivot_") for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert not (node.module or "").startswith("pivot_")

    spec = importlib.util.spec_from_file_location("fake_feishu", client_py)
    mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    assert spec and spec.loader
    spec.loader.exec_module(mod)

    root = Path(__file__).resolve().parents[2]
    app = create_app(AppSettings.from_env(root_dir=root, database_url=database))
    with TestClient(app):
        code, sse_text = asyncio.run(mod.roundtrip(app, "ou_999", "你好"))
        assert code == 200 and "im:feishu:ou_999" in sse_text


def test_t2_plugin_hot_reload(database: str, tmp_path: Path):
    extra_dir = tmp_path / "extra_plugins"
    pdir = extra_dir / "dynamic-probe"
    _write_plugin(pdir, "dynamic-probe", "fake", ["os=linux"])
    root = Path(__file__).resolve().parents[2]
    cfg = AppSettings(root_dir=root, database_url=database, admin_token="test-admin-token", model_gateway_url="http://127.0.0.1:3425", model_api_key="", router_model="cursor/grok-4.7@500k", use_fake_router=True, plugin_paths=(extra_dir,), artifacts_dir=tmp_path / "arts")

    async def pick_dyn(_s, _m, _t):
        yield StreamEvent(kind="text_delta", text='{"kind":"dispatch","plugin":"dynamic-probe","goal":"run","title":"动态探针"}')
        yield StreamEvent(kind="message_end")

    app = create_app(cfg, stream_fn=with_coordinator(pick_dyn))
    with TestClient(app) as cli:
        rl = cli.post("/api/v1/admin/plugins/reload", headers={"X-Admin-Token": "test-admin-token"})
        assert rl.status_code == 200 and "dynamic-probe" in rl.json()["plugins"]
        cli.post("/api/v1/user/messages", json={"client_message_id": "t2_m", "text": "探针"}).raise_for_status()
        wait_jobs(cli)
        jc = cli.post("/api/v1/admin/join-codes", json={"ttl_s": 300, "uses": 2}, headers={"X-Admin-Token": "test-admin-token"}).json()["join_code"]
        wc = _TCWorkerClient(cli)
        wid, wsec = wc.enroll(jc, "probe-worker", {"os": "linux"}, 1)
        job = wc.claim(1, {"os": "linux"}, [{"name": "fake", "version": "1"}])
        assert job is not None
        shutil.rmtree(pdir)
        rl2 = cli.post("/api/v1/admin/plugins/reload", headers={"X-Admin-Token": "test-admin-token"})
        assert "dynamic-probe" not in rl2.json()["plugins"]
        host = WorkerHost(WorkerConfig("http://testserver", wid, wsec, "probe-worker", {"os": "linux"}, state_dir=tmp_path / "ws"), client=wc)
        assert host.execute_job(job)["status"] == "accepted"


def test_t3_new_worker_label_placement_no_fallback(database: str, tmp_path: Path):
    extra_dir = tmp_path / "t3_plugins"
    _write_plugin(extra_dir / "labeled-probe", "labeled-probe", "fake", ["os=linux", "runtime=k8s"])
    root = Path(__file__).resolve().parents[2]
    cfg = AppSettings(root_dir=root, database_url=database, admin_token="test-admin-token", model_gateway_url="http://127.0.0.1:3425", model_api_key="", router_model="cursor/grok-4.7@500k", use_fake_router=True, plugin_paths=(extra_dir,), artifacts_dir=tmp_path / "arts3")

    async def pick_lbl(_s, _m, _t):
        yield StreamEvent(kind="text_delta", text='{"kind":"dispatch","plugin":"labeled-probe","goal":"run","title":"K8s探针"}')
        yield StreamEvent(kind="message_end")

    app = create_app(cfg, stream_fn=with_coordinator(pick_lbl))
    with TestClient(app) as cli:
        cli.post("/api/v1/user/messages", json={"client_message_id": "t3_m", "text": "k8s任务"}).raise_for_status()
        wait_jobs(cli)
        jc = cli.post("/api/v1/admin/join-codes", json={"ttl_s": 300, "uses": 3}, headers={"X-Admin-Token": "test-admin-token"}).json()["join_code"]
        c1, c2 = _TCWorkerClient(cli), _TCWorkerClient(cli)
        c1.enroll(jc, "plain-worker", {"os": "linux"}, 1)
        c2.enroll(jc, "k8s-worker", {"os": "linux", "runtime": "k8s"}, 1)
        assert c1.claim(1, {"os": "linux"}, []) is None
        job = c2.claim(1, {"os": "linux", "runtime": "k8s"}, [{"name": "fake", "version": "1"}])
        assert job is not None and job["plugin"]["name"] == "labeled-probe"


def test_t5_swap_executor_spi_zero_server_diff(database: str, tmp_path: Path):
    extra_dir = tmp_path / "exec_plugins"
    _write_plugin(extra_dir / "alt-exec-task", "alt-exec-task", "alt-cli", ["executor:alt-cli"])
    root = Path(__file__).resolve().parents[2]
    cfg = AppSettings(root_dir=root, database_url=database, admin_token="test-admin-token", model_gateway_url="http://127.0.0.1:3425", model_api_key="", router_model="cursor/grok-4.7@500k", use_fake_router=True, plugin_paths=(extra_dir,), artifacts_dir=tmp_path / "arts2")

    async def pick_alt(_s, _m, _t):
        yield StreamEvent(kind="text_delta", text='{"kind":"dispatch","plugin":"alt-exec-task","goal":"run alt","title":"替代执行器"}')
        yield StreamEvent(kind="message_end")

    app = create_app(cfg, stream_fn=with_coordinator(pick_alt))
    with TestClient(app) as cli:
        cli.post("/api/v1/user/messages", json={"client_message_id": "t5_m", "text": "用替代执行器"}).raise_for_status()
        wait_jobs(cli)
        jc = cli.post("/api/v1/admin/join-codes", json={"ttl_s": 300, "uses": 2}, headers={"X-Admin-Token": "test-admin-token"}).json()["join_code"]
        wc = _TCWorkerClient(cli)
        wid, wsec = wc.enroll(jc, "alt-worker", {"os": "linux"}, 1)
        alt_exec = FakeExecutor("alt-cli", capabilities=ExecutorCapabilities(stream=False, resume=False, inject=False, interrupt=True))
        host = WorkerHost(WorkerConfig("http://testserver", wid, wsec, "alt-worker", {"os": "linux"}, state_dir=tmp_path / "ws3"), client=wc, executors={"alt-cli": alt_exec})
        job = wc.claim(1, {"os": "linux"}, host.executor_inventory())
        assert job is not None and job["executor"] == "alt-cli"
        assert host.execute_job(job)["status"] == "accepted"
        wait_jobs(cli,state='done')
        assert cli.get(f"/api/v1/user/tasks/{job['task_id']}").json()["task"]["state"] == "done"

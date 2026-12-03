"""Touchstones T1 (New IM Channel), T2 (Plugin Hot Reload), T3 (New Worker Label Placement), T5 (Swap Executor SPI)."""

from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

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
        body = json.dumps({"free_slots": free_slots, "labels": labels, "executors": executors}, separators=(",", ":")).encode("utf-8")
        headers = self._signed_headers("POST", path, body, {"Content-Type": "application/json"})
        r = self._tc.post(path, content=body, headers=headers)
        return None if r.status_code == 204 else r.json()


def test_t1_new_im_channel_zero_kernel_import(database: str, tmp_path: Path):
    client_py = tmp_path / "fake_feishu.py"
    client_py.write_text(
        """
import asyncio, httpx

async def roundtrip(app, peer: str, text: str) -> tuple[int, str]:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as c:
        r = await c.post("/api/v1/user/messages", json={"client_message_id": f"fs_{peer}", "text": text, "channel": "feishu", "peer_id": peer})
        assert r.status_code == 200
        sse = await c.get("/api/v1/user/stream?after=0&channel=feishu&once=1")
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

    import asyncio, importlib.util
    spec = importlib.util.spec_from_file_location("fake_feishu", client_py)
    mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    assert spec and spec.loader
    spec.loader.exec_module(mod)

    root = Path(__file__).resolve().parents[1]
    app = create_app(AppSettings.from_env(root_dir=root, database_url=database))
    with TestClient(app):
        code, sse_text = asyncio.run(mod.roundtrip(app, "ou_999", "你好"))
        assert code == 200 and "im:feishu:ou_999" in sse_text


def test_t2_plugin_hot_reload_and_t3_new_worker(database: str, tmp_path: Path):
    extra_dir = tmp_path / "extra_plugins"
    pdir = extra_dir / "dynamic-probe"
    (pdir / "skills" / "probe").mkdir(parents=True)
    (pdir / "plugin.yaml").write_text(
        """
apiVersion: pivot.plugin/v1
name: dynamic-probe
version: 1.0.0
summary: 动态热加载测试插件
when_to_use: 测试热加载能力时使用
inputs:
  goal: {type: string, required: true}
outputs: [probe_report]
requires: [os=linux, custom_tag=alpha]
access: readonly
runner:
  executor: fake
  model: fake
  timeout_s: 300
ui:
  renderer: probe_report
""".strip(),
        encoding="utf-8",
    )
    (pdir / "skills" / "probe" / "SKILL.md").write_text("# Probe", encoding="utf-8")

    root = Path(__file__).resolve().parents[1]
    cfg = AppSettings(
        root_dir=root,
        database_url=database,
        admin_token="test-admin-token",
        model_gateway_url="http://127.0.0.1:3425",
        model_api_key="",
        router_model="cursor/grok-4.7@500k",
        use_fake_router=True,
        plugin_paths=(extra_dir,),
        artifacts_dir=tmp_path / "arts",
    )
    from pivot_ai import StreamEvent
    async def pick_dynamic(_sys, _msgs, _tools):
        yield StreamEvent(kind="text_delta", text='{"kind":"dispatch","plugin":"dynamic-probe","goal":"run probe","title":"动态探针"}')
        yield StreamEvent(kind="message_end")

    app = create_app(cfg, stream_fn=pick_dynamic)
    with TestClient(app) as cli:
        # Reload & verify plugin appears
        rl = cli.post("/api/v1/admin/plugins/reload", headers={"X-Admin-Token": "test-admin-token"})
        assert rl.status_code == 200 and "dynamic-probe" in rl.json()["plugins"]
        cli.post("/api/v1/user/messages", json={"client_message_id": "t2_m", "text": "跑一下动态探针"}).raise_for_status()
        # Enroll 2 workers: w1 without custom_tag, w2 with custom_tag=alpha (T3)
        jc = cli.post("/api/v1/admin/join-codes", json={"ttl_s": 300, "uses": 3}, headers={"X-Admin-Token": "test-admin-token"}).json()["join_code"]
        c1, c2 = _TCWorkerClient(cli), _TCWorkerClient(cli)
        w1_id, w1_sec = c1.enroll(jc, "plain-worker", {"os": "linux"}, 1)
        w2_id, w2_sec = c2.enroll(jc, "alpha-worker", {"os": "linux", "custom_tag": "alpha"}, 1)
        assert c1.claim(1, {"os": "linux"}, []) is None  # Placement never falls back!
        job = c2.claim(1, {"os": "linux", "custom_tag": "alpha"}, [])
        assert job is not None
        # Remove plugin dir & reload: in-flight job STILL finishes cleanly
        import shutil
        shutil.rmtree(pdir)
        rl2 = cli.post("/api/v1/admin/plugins/reload", headers={"X-Admin-Token": "test-admin-token"})
        assert "dynamic-probe" not in rl2.json()["plugins"]
        host = WorkerHost(WorkerConfig("http://testserver", w2_id, w2_sec, "alpha-worker", {"os": "linux", "custom_tag": "alpha"}, state_dir=tmp_path / "ws"), client=c2)
        assert host.execute_job(job)["status"] == "accepted"


def test_t5_swap_executor_spi_zero_server_diff(database: str, tmp_path: Path):
    extra_dir = tmp_path / "exec_plugins"
    pdir = extra_dir / "alt-exec-task"
    pdir.mkdir(parents=True)
    (pdir / "plugin.yaml").write_text(
        """
apiVersion: pivot.plugin/v1
name: alt-exec-task
version: 1.0.0
summary: 替换执行器测试插件
when_to_use: 验证执行器SPI可插拔
inputs:
  goal: {type: string, required: true}
outputs: [report]
requires: [executor:alt-cli]
access: readonly
runner:
  executor: alt-cli
  model: alt
  timeout_s: 120
ui:
  renderer: report
""".strip(),
        encoding="utf-8",
    )
    root = Path(__file__).resolve().parents[1]
    cfg = AppSettings(
        root_dir=root, database_url=database, admin_token="test-admin-token",
        model_gateway_url="http://127.0.0.1:3425", model_api_key="", router_model="cursor/grok-4.7@500k",
        use_fake_router=True, plugin_paths=(extra_dir,), artifacts_dir=tmp_path / "arts2",
    )
    from pivot_ai import StreamEvent
    async def pick_alt(_sys, _msgs, _tools):
        yield StreamEvent(kind="text_delta", text='{"kind":"dispatch","plugin":"alt-exec-task","goal":"run alt","title":"替代执行器"}')
        yield StreamEvent(kind="message_end")

    app = create_app(cfg, stream_fn=pick_alt)
    with TestClient(app) as cli:
        cli.post("/api/v1/user/messages", json={"client_message_id": "t5_m", "text": "用替代执行器"}).raise_for_status()
        jc = cli.post("/api/v1/admin/join-codes", json={"ttl_s": 300, "uses": 2}, headers={"X-Admin-Token": "test-admin-token"}).json()["join_code"]
        wc = _TCWorkerClient(cli)
        wid, wsec = wc.enroll(jc, "alt-worker", {"os": "linux"}, 1)
        alt_exec = FakeExecutor("alt-cli", capabilities=ExecutorCapabilities(stream=False, resume=False, inject=False, interrupt=True))
        host = WorkerHost(WorkerConfig("http://testserver", wid, wsec, "alt-worker", {"os": "linux"}, state_dir=tmp_path / "ws3"), client=wc, executors={"alt-cli": alt_exec})
        job = wc.claim(1, {"os": "linux"}, host.executor_inventory())
        assert job is not None and job["executor"] == "alt-cli"
        assert host.execute_job(job)["status"] == "accepted"
        assert cli.get(f"/api/v1/user/tasks/{job['task_id']}").json()["task"]["state"] == "done"

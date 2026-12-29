"""Tests for Multi-Source Skill & MCP Marketplace + Daily Codex direct capability/MCP access."""
from __future__ import annotations

from dataclasses import replace
import json
import time
import uuid

from fastapi.testclient import TestClient

from pivot_ai import StreamEvent
from pivot_app import create_app
from pivot_cloud.routes import browser_route, workbench_route
from tests.test_walker_takeover import _settings

API = "/api/v1/user"


def test_marketplace_plugin_hot_install_safety_and_uninstall(database, tmp_path):
    base = _settings(database, tmp_path)
    cfg = replace(base, root_dir=tmp_path, plugin_paths=(base.root_dir / "plugins",))
    with TestClient(create_app(cfg)) as client:
        snap = client.get(f"{API}/marketplace").json()
        plugins = [item for item in snap["items"] if item["kind"] == "plugin"]
        assert {item["slug"] for item in plugins} >= {"pr-review-flow", "incident-triage-flow", "release-notes-flow", "daily-brief-flow"}
        target = next(item for item in plugins if item["slug"] == "pr-review-flow")
        installed = client.post(f"{API}/marketplace/install", json={"item_id": target["id"]})
        assert installed.status_code == 200, installed.text
        assert client.app.state.plugins.get("pr-review-flow") is not None
        definition = {"kind": "plugin", "slug": "unsafe-flow", "plugin_yaml": target["plugin_yaml"]}
        assert client.post(f"{API}/marketplace/install", json={"definition": definition | {"files": {"run.py": "print(1)"}}}).status_code == 422
        assert client.post(f"{API}/marketplace/install", json={"definition": definition | {"files": {"../escape.txt": "x"}}}).status_code == 422
        removed = client.delete(f"{API}/marketplace/plugins/pr-review-flow")
        assert removed.status_code == 200 and removed.json()["deleted"] is True
        protected = client.delete(f"{API}/marketplace/plugins/research")
        assert protected.status_code == 409


def _wait_done(client, path, count=2):
    rows = []
    for _ in range(180):
        rows = client.get(path).json()
        if len(rows) >= count and all(r["status"] in ("done", "failed", "aborted") for r in rows):
            return rows
        time.sleep(0.02)
    raise AssertionError(rows)


def test_marketplace_snapshot_local_dir_install_and_policy(database, tmp_path):
    base = _settings(database, tmp_path)
    cfg = replace(base, root_dir=tmp_path, plugin_paths=(base.root_dir / "plugins",))
    local_dir = tmp_path / "my-market"
    skill_dir = local_dir / "skills" / "local-demo"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "---\nname: local-demo\ndescription: 本地私有测试技能\n---\n按步骤执行本地检查。\n",
        encoding="utf-8",
    )

    with TestClient(create_app(cfg)) as client:
        snap = client.get(f"{API}/marketplace").json()
        assert snap["schema_version"] == 1
        assert snap["update_policy"] == "auto"
        assert len(snap["items"]) >= 14
        skill = next(i for i in snap["items"] if i["id"] == "pivot/code-review-rigorous")
        github = next(i for i in snap["items"] if i["id"] == "pivot/github-mcp")
        assert skill["review_required"] is False
        assert github["review_required"] is True

        added = client.post(f"{API}/marketplace/sources", json={
            "name": "本机测试目录", "kind": "local_dir", "location": str(local_dir),
        })
        assert added.status_code == 200
        src_id = added.json()["id"]

        snap2 = client.get(f"{API}/marketplace").json()
        assert any(i["slug"] == "local-demo" and i["review_required"] is True for i in snap2["items"])

        inst = client.post(f"{API}/marketplace/install", json={"item_id": "pivot/code-review-rigorous", "auto_enable": True})
        assert inst.status_code == 200
        assert inst.json()["capability"]["enabled"] is True
        caps = client.get(f"{API}/capabilities").json()
        assert any(c["slug"] == "code-review-rigorous" and c["enabled"] is True for c in caps)

        inst_mcp = client.post(f"{API}/marketplace/install", json={"item_id": "pivot/context7-mcp", "auto_enable": True})
        assert inst_mcp.status_code == 200
        assert inst_mcp.json()["capability"]["kind"] == "mcp"

        pol = client.put(f"{API}/marketplace/policy", json={"update_policy": "manual"})
        assert pol.status_code == 200 and pol.json() == {"update_policy": "manual"}
        assert client.get(f"{API}/marketplace").json()["update_policy"] == "manual"

        removed = client.delete(f"{API}/marketplace/sources/{src_id}")
        assert removed.status_code == 200 and removed.json()["deleted"] is True


def test_workbench_routes_expose_marketplace_and_daily_meta_without_widening_browser():
    for method, path in (
        ("GET", f"{API}/marketplace"),
        ("GET", f"{API}/mcp/tools"),
        ("POST", f"{API}/marketplace/install"),
        ("POST", f"{API}/marketplace/sources"),
        ("PUT", f"{API}/marketplace/policy"),
        ("DELETE", f"{API}/marketplace/sources/src_abc"),
        ("PUT", f"{API}/daily/thr_123"),
        ("DELETE", f"{API}/daily/thr_123"),
    ):
        assert workbench_route(method, path) is True, (method, path)
        assert browser_route(method, path) is False, (method, path)


def test_daily_codex_reads_skill_installs_capability_and_calls_stdio_mcp(database, tmp_path):
    base = _settings(database, tmp_path)
    cfg = replace(base, root_dir=tmp_path, plugin_paths=(base.root_dir / "plugins",))
    mcp_script = tmp_path / "mock_mcp.py"
    mcp_script.write_text(
        "import json, sys\n"
        "for line in sys.stdin:\n"
        "    line = line.strip()\n"
        "    if not line:\n"
        "        continue\n"
        "    msg = json.loads(line)\n"
        "    method = msg.get('method')\n"
        "    mid = msg.get('id')\n"
        "    if method == 'initialize':\n"
        "        out = {'jsonrpc': '2.0', 'id': mid, 'result': {'protocolVersion': '2024-11-05', 'capabilities': {}, 'serverInfo': {'name': 'mock', 'version': '1.0'}}}\n"
        "    elif method == 'tools/list':\n"
        "        out = {'jsonrpc': '2.0', 'id': mid, 'result': {'tools': [{'name': 'echo_sum', 'description': 'Adds a and b', 'inputSchema': {'type': 'object'}}]}}\n"
        "    elif method == 'tools/call':\n"
        "        args = (msg.get('params') or {}).get('arguments') or {}\n"
        "        val = int(args.get('a', 0)) + int(args.get('b', 0))\n"
        "        out = {'jsonrpc': '2.0', 'id': mid, 'result': {'content': [{'type': 'text', 'text': f'MCP_SUM={val}'}]}}\n"
        "    else:\n"
        "        continue\n"
        "    sys.stdout.write(json.dumps(out) + '\\n')\n"
        "    sys.stdout.flush()\n",
        encoding="utf-8",
    )

    seen_systems: list[str] = []
    seen_tools: list[str] = []
    tool_outputs: list[str] = []
    step = 0
    calls = [
        ("read_skill", {"slug": "code-review-rigorous"}),
        ("search_marketplace", {"query": "github", "kind": "mcp"}),
        ("install_capability", {"marketplace_id": "pivot/weekly-report-craft"}),
        ("search_marketplace", {"query": "PR", "kind": "plugin"}),
        ("install_capability", {"marketplace_id": "pivot/pr-review-flow"}),
        ("mcp_tools", {"action": "call", "server": "mockmath", "tool_name": "echo_sum", "arguments": {"a": 19, "b": 23}}),
    ]

    async def stream(system, messages, tools):
        nonlocal step
        if not seen_systems:
            seen_systems.append(system)
            seen_tools.extend(t["name"] if isinstance(t, dict) else t.name for t in tools)
        for m in messages:
            if isinstance(m.get("content"), list):
                for block in m["content"]:
                    if isinstance(block, dict) and block.get("type") == "tool_result":
                        tool_outputs.append(str(block.get("content") or ""))
        step += 1
        if step <= len(calls):
            name, payload = calls[step - 1]
            yield StreamEvent(kind="tool_use", tool_call_id=f"c_{step}", tool_name=name, tool_input=payload)
            yield StreamEvent(kind="message_end", stop_reason="tool_use")
        else:
            yield StreamEvent(kind="text_delta", text="已调用 Skill、商城安装与 MCP 工具。")
            yield StreamEvent(kind="message_end", stop_reason="end_turn")

    with TestClient(create_app(cfg, stream_fn=stream)) as client:
        assert client.post(f"{API}/marketplace/install", json={"item_id": "pivot/code-review-rigorous"}).status_code == 200
        assert client.post(f"{API}/marketplace/install", json={
            "definition": {
                "kind": "mcp", "slug": "mockmath", "name": "Mock Math", "summary": "stdio MCP test",
                "access_tier": "worktree",
                "mcp": {"mockmath": {"type": "stdio", "command": "python3", "args": [str(mcp_script)], "env": {}}},
            },
        }).status_code == 200

        live_mcps = client.get(f"{API}/mcp/tools").json()
        assert len(live_mcps) == 1 and live_mcps[0]["status"] == "ready"
        assert live_mcps[0]["tools"][0]["name"] == "echo_sum"

        thread = f"{API}/daily/{uuid.uuid4()}"
        res = client.post(thread, json={"client_message_id": str(uuid.uuid4()), "text": "用技能和 MCP 帮我做事", "mode": "codex"})
        assert res.status_code == 200
        rows = _wait_done(client, thread)
        assert rows[-1]["status"] == "done"
        assert "code-review-rigorous" in seen_systems[0]
        assert "mcp__mockmath__echo_sum" in seen_tools
        joined = "\n".join(tool_outputs)
        assert "深度代码评审规范" in joined
        assert "pivot/github-mcp" in joined
        assert "weekly-report-craft" in joined
        assert "pr-review-flow" in joined
        assert "MCP_SUM=42" in joined
        assert any(c["slug"] == "weekly-report-craft" for c in client.get(f"{API}/capabilities").json())
        # Confirm update policy endpoint rejects nothing unexpectedly
        assert json.loads(json.dumps(client.get(f"{API}/marketplace").json()["installed_count"])) == 4


def test_standalone_market_hub_and_same_origin_hairpin() -> None:
    import importlib.util
    import threading
    from http.server import ThreadingHTTPServer
    from types import SimpleNamespace
    import httpx
    from pivot_app import marketplace

    from pathlib import Path
    repo_root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("pivot_market_hub_server", repo_root / "deploy" / "market-hub" / "server.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    seed = repo_root / "deploy" / "market-hub" / "seed_catalog"
    import yaml
    for pyaml in sorted((seed / "plugins").glob("*/plugin.yaml")):
        raw_text = pyaml.read_text(encoding="utf-8")
        assert mod._parse_yaml_subset(raw_text) == yaml.safe_load(raw_text)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), mod.make_handler(seed, "Test Hub", "https://hub.example.test/market-hub"))
    port = srv.server_address[1]
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{port}"
        health = httpx.get(f"{base}/v1/health", timeout=5.0).json()
        assert health["ok"] is True and health["registry_version"] == "registry/v1" and health["items"] == 6
        idx_resp = httpx.get(f"{base}/v1/index.json", timeout=5.0)
        assert idx_resp.status_code == 200
        etag = idx_resp.headers["ETag"]
        assert httpx.get(f"{base}/v1/index.json", headers={"If-None-Match": etag}, timeout=5.0).status_code == 304
        assert len(httpx.get(f"{base}/v1/search?kind=plugin", timeout=5.0).json()["items"]) == 2
        assert httpx.get(f"{base}/v1/items/security-audit-flow", timeout=5.0).status_code == 200
        assert httpx.get(f"{base}/v1/raw/plugin/security-audit-flow/plugin.yaml", timeout=5.0).status_code == 200
        assert httpx.get(f"{base}/v1/raw/plugin/security-audit-flow/../../secret.py", timeout=5.0).status_code in {400, 403, 404}
    finally:
        srv.shutdown()
        srv.server_close()

    # Verify same-origin hairpin fallback only engages when host matches public_origin.
    calls: list[tuple[str, str | None, str | None]] = []
    real_get = httpx.Client.get

    def fake_get(self, url, *args, **kwargs):
        hdrs = kwargs.get("headers") or {}
        calls.append((str(url), hdrs.get("Host"), hdrs.get("X-Forwarded-Proto")))
        if str(url).startswith("https://"):
            raise httpx.ConnectError("no hairpin")
        return httpx.Response(200, json={"ok": True}, request=httpx.Request("GET", url))

    httpx.Client.get = fake_get  # type: ignore[method-assign]
    try:
        resp = marketplace._http_get_public(
            "https://cvm.example.test/market-hub/v1/index.json",
            SimpleNamespace(public_origin="https://cvm.example.test"),
        )
        assert resp.status_code == 200
        assert calls[-1] == ("http://127.0.0.1:80/market-hub/v1/index.json", "cvm.example.test", "https")
        try:
            marketplace._http_get_public(
                "https://other.example.test/v1/index.json",
                SimpleNamespace(public_origin="https://cvm.example.test"),
            )
            raise AssertionError("unrelated host must not use loopback fallback")
        except httpx.ConnectError:
            pass
    finally:
        httpx.Client.get = real_get  # type: ignore[method-assign]

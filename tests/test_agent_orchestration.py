"""Tests for deterministic one-click orchestration, dynamic routing, and explicit agent dispatch."""
from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace
import uuid

import pytest
from fastapi.testclient import TestClient

from pivot_app import create_app
from pivot_app.agent_orchestration import (
    AUTO_AGENT_PRIORITY,
    auto_configure_environment,
    build_runtime_context_block,
    pick_flash_model,
    pick_smart_model,
    read_routing_policy,
    resolve_dispatch_executor,
    resolve_live_model,
    save_routing_policy,
)
from pivot_cloud.routes import workbench_route
from pivot_ledger import Ledger, schema as S
from pivot_ledger.types import utcnow
from tests.test_walker_takeover import _settings

API = "/api/v1/user"


class _FakeCatalog:
    def __init__(self, models: list[str], *, cloud_instance: str = ""):
        self.cloud_instance = cloud_instance
        self.current = SimpleNamespace(
            state="verified",
            models=[SimpleNamespace(id=m, image_input=False, max_input_tokens=128_000) for m in models],
        )

    def refresh(self) -> None:
        return None

    def cloud_signature(self, model: str, verified_at: str) -> str:
        return f"sig:{model}:{verified_at}"

    def cloud_selection(self, ledger: Ledger) -> tuple[str | None, str | None]:
        row = ledger.get_setting("model", "router") or {}
        cloud = row.get("cloud") or {}
        if cloud.get("instance") == self.cloud_instance and cloud.get("signature"):
            return str(row.get("id") or ""), str(cloud.get("verified_at") or "")
        return None, None


def _seed_online_worker(ledger: Ledger, worker_id: str, name: str, labels: dict) -> None:
    now = utcnow()
    with ledger._tx() as db:
        db.merge(S.Worker(
            id=worker_id, name=name, secret_hash="h_" + worker_id, capacity=2,
            paused=False, revoked=False, last_seen_at=now, created_at=now, labels=labels,
        ))


def test_model_picking_and_healing():
    models = [
        "workbuddy/auto",
        "workbuddy/echo",
        "workbuddy/hy4.1-flash",
        "anthropic/claude-opus-5.5",
        "openai/gpt-5.3-codex",
        "google/gemini-2.5-pro",
        "google/gemini-2.5-flash",
    ]
    assert pick_flash_model(models) in ("workbuddy/hy4.1-flash", "google/gemini-2.5-flash")
    assert pick_smart_model(models, "claude-code") == "anthropic/claude-opus-5.5"
    assert pick_smart_model(models, "codex") == "openai/gpt-5.3-codex"
    assert pick_smart_model(models, "gemini") == "google/gemini-2.5-pro"
    assert resolve_live_model("workbuddy/hy4flash", models, role="flash", executor_id="codex") in (
        "workbuddy/hy4.1-flash", "google/gemini-2.5-flash",
    )


def test_auto_configure_environment_heals_legacy_and_enables_online(database, tmp_path):
    ledger = Ledger(database)
    cfg = replace(_settings(database, tmp_path), root_dir=tmp_path)
    _seed_online_worker(ledger, "wrk_cvm", "本机 CVM", {
        "coordinator_v1": True,
        "readonly_only": False,
        "executor:claude-code": "2.1.358",
        "executor:codex": "0.180.0",
        "executor:gemini": "0.74.1",
    })
    ledger.upsert_setting("executor", "codex", {
        "model": "workbuddy/hy4std",
        "fallback_model": "workbuddy/hy4flash",
        "allowed_access": ["readonly"],
        "max_concurrent": 1,
        "timeout_s": 900,
        "effort": "low",
        "heartbeat_interval_s": 5,
        "enabled": False,
    })
    catalog = _FakeCatalog([
        "workbuddy/hy4.1-flash",
        "anthropic/claude-opus-5.5",
        "openai/gpt-5.3-codex",
        "google/gemini-2.5-pro",
    ], cloud_instance="inst_1")

    res = auto_configure_environment(ledger, cfg, catalog, which=lambda _bin: None)
    assert res["ok"] is True
    assert res["main_model"] == "workbuddy/hy4.1-flash"
    assert [a["id"] for a in res["ready_agents"]] == ["claude-code", "codex", "gemini"]
    assert res["online_hosts"] == ["本机 CVM"]
    assert res["healed_count"] >= 4
    assert "3 个 Agent 就绪" in res["summary"]

    codex = ledger.get_setting("executor", "codex")
    assert codex["enabled"] is True
    assert codex["model"] == "openai/gpt-5.3-codex"
    assert codex["fallback_model"] == "workbuddy/hy4.1-flash"
    assert codex["allowed_access"] == ["readonly", "worktree"]
    assert codex["max_concurrent"] >= 2
    assert codex["effort"] == "medium"

    goose = ledger.get_setting("executor", "goose")
    assert goose["enabled"] is False
    assert ledger.get_setting("model", "router")["cloud"]["instance"] == "inst_1"
    assert read_routing_policy(ledger)["priority"] == list(AUTO_AGENT_PRIORITY)


def test_resolve_dispatch_executor_explicit_refusals_and_auto(database):
    ledger = Ledger(database)
    _seed_online_worker(ledger, "wrk_1", "Host-1", {
        "coordinator_v1": True,
        "readonly_only": False,
        "executor:codex": "0.180.0",
        "executor:gemini": "0.74.1",
    })
    ledger.upsert_setting("executor", "codex", {
        "model": "openai/gpt-5.3-codex", "fallback_model": "workbuddy/hy4.1-flash",
        "allowed_access": ["readonly", "worktree"], "enabled": True, "effort": "high",
    })
    ledger.upsert_setting("executor", "gemini", {
        "model": "google/gemini-2.5-pro", "fallback_model": "workbuddy/hy4.1-flash",
        "allowed_access": ["readonly"], "enabled": True, "effort": "medium",
    })
    ledger.upsert_setting("executor", "goose", {
        "model": "workbuddy/hy4.1-flash", "allowed_access": ["readonly"], "enabled": False,
    })
    catalog = _FakeCatalog(["openai/gpt-5.3-codex", "google/gemini-2.5-pro", "workbuddy/hy4.1-flash"])

    # Auto picks codex over gemini by priority, including worktree (no claude-code hardcoding).
    chosen, model, effort = resolve_dispatch_executor(
        ledger, requested_executor=None, decision_executor=None,
        plugin_executor="claude-code", access="worktree", catalog=catalog,
    )
    assert (chosen, model, effort) == ("codex", "openai/gpt-5.3-codex", "high")

    # Explicit default routing overrides priority queue.
    save_routing_policy(ledger, default_executor="gemini", priority=list(AUTO_AGENT_PRIORITY))
    chosen, model, _ = resolve_dispatch_executor(
        ledger, requested_executor=None, decision_executor=None,
        plugin_executor="claude-code", access="readonly", catalog=catalog,
    )
    assert (chosen, model) == ("gemini", "google/gemini-2.5-pro")

    # Explicit refusal messages in Chinese.
    with pytest.raises(ValueError, match="已停用"):
        resolve_dispatch_executor(
            ledger, requested_executor="goose", decision_executor=None,
            plugin_executor="claude-code", access="readonly", catalog=catalog,
        )
    with pytest.raises(ValueError, match="没有在线执行机"):
        resolve_dispatch_executor(
            ledger, requested_executor="claude-code", decision_executor=None,
            plugin_executor="claude-code", access="readonly", catalog=catalog,
        )
    with pytest.raises(ValueError, match="权限"):
        resolve_dispatch_executor(
            ledger, requested_executor="gemini", decision_executor=None,
            plugin_executor="claude-code", access="worktree", catalog=catalog,
        )


def test_http_routes_and_cloud_allowlist(database, tmp_path):
    assert workbench_route("POST", f"{API}/executors/auto-configure") is True
    assert workbench_route("GET", f"{API}/executors/routing") is True
    assert workbench_route("PUT", f"{API}/executors/routing") is True

    cfg = replace(_settings(database, tmp_path), root_dir=tmp_path)
    app = create_app(cfg)
    with TestClient(app) as client:
        res = client.post(f"{API}/executors/auto-configure", json={})
        assert res.status_code == 200
        assert res.json()["ok"] is True

        put_res = client.put(f"{API}/executors/routing", json={"default_executor": "codex"})
        assert put_res.status_code == 200
        assert put_res.json()["default_executor"] == "codex"
        assert client.get(f"{API}/executors/routing").json()["default_executor"] == "codex"

        msg = client.post(f"{API}/messages", json={
            "client_message_id": str(uuid.uuid4()),
            "text": "请帮我修复一个问题",
            "worker_executor": "codex",
            "worker_model": "openai/gpt-5.3-codex",
        })
        assert msg.status_code in (200, 202), msg.text


def test_build_runtime_context_block_reports_live_hosts_and_agents(database, tmp_path):
    ledger = Ledger(database)
    cfg = replace(_settings(database, tmp_path), root_dir=tmp_path)
    ledger.upsert_setting("model", "router", {"id": "workbuddy/hy4.1-flash"})
    _seed_online_worker(ledger, "wrk_cvm", "本机 CVM", {
        "coordinator_v1": True, "readonly_only": False,
        "executor:claude-code": "2.1.358", "executor:codex": "0.180.0",
    })
    ledger.upsert_setting("executor", "claude-code", {
        "model": "anthropic/claude-opus-5.5", "allowed_access": ["readonly", "worktree"], "enabled": True,
    })
    ledger.upsert_setting("executor", "codex", {
        "model": "openai/gpt-5.3-codex", "allowed_access": ["readonly"], "enabled": True,
    })
    block = build_runtime_context_block(ledger, cfg)
    assert "## 当前运行环境（实况）" in block
    assert "workbuddy/hy4.1-flash" in block
    assert "本机 CVM（可读写 worktree）" in block
    assert "Claude Code (claude-code) · 版本 2.1.358 · 模型 anthropic/claude-opus-5.5 · 权限 可读写 · 已启用" in block
    assert "Codex (codex) · 版本 0.180.0 · 模型 openai/gpt-5.3-codex · 权限 只读 · 已启用" in block
    assert "Goose" in block and "未安装/离线 Agent" in block
    assert "默认调度策略" in block and "能力目录" in block


def test_find_cli_binary_and_daily_sanitized_path(tmp_path):
    from pivot_app.daily_codex import _sanitized_env
    from pivot_app.executor_catalog import find_cli_binary

    local_bin = tmp_path / ".local" / "bin"
    local_bin.mkdir(parents=True)
    fake_cli = local_bin / "pivot-fake-cli-probe"
    fake_cli.write_text("#!/bin/sh\necho 0.73.1\n", encoding="utf-8")
    fake_cli.chmod(0o755)

    assert find_cli_binary("pivot-fake-cli-probe", extra_dirs=(local_bin,)) == str(fake_cli)
    assert find_cli_binary("pivot-fake-cli-probe", extra_dirs=(local_bin,), which=lambda _b: None) is None

    env = _sanitized_env(tmp_path)
    parts = env["PATH"].split(":")
    assert parts[0] == str(local_bin)
    assert "/srv/workspace/.local/bin" in parts
    assert "/opt/node-current/bin" in parts


def test_probe_binary_reads_stderr_version_for_pi(tmp_path):
    from pivot_worker.cli_adapters import _probe_binary

    fake_pi = tmp_path / "pi"
    fake_pi.write_text("#!/bin/sh\necho 0.73.1 >&2\n", encoding="utf-8")
    fake_pi.chmod(0o755)
    assert _probe_binary("pi", str(fake_pi)) == "0.73.1"


def test_auto_configure_marks_unauthenticated_cursor_needs_auth_and_publishes_refresh(database, tmp_path):
    from pivot_app.sse import EventBus

    ledger = Ledger(database)
    cfg = replace(_settings(database, tmp_path), root_dir=tmp_path)
    bus = EventBus()
    start_cursor = bus.cursor
    _seed_online_worker(ledger, "wrk_cvm", "本机 CVM", {
        "coordinator_v1": True, "readonly_only": False,
        "executor:claude-code": "2.1.358", "executor:codex": "0.180.0",
    })
    catalog = _FakeCatalog(["workbuddy/hy4.1-flash", "anthropic/claude-opus-5.5", "openai/gpt-5.3-codex"])
    res = auto_configure_environment(
        ledger, cfg, catalog,
        which=lambda b: "/srv/workspace/.local/bin/cursor-agent" if b == "cursor-agent" else None,
        login_check=lambda _id, _bin: False,
        bus=bus,
    )
    assert [a["id"] for a in res["ready_agents"]] == ["claude-code", "codex"]
    assert [a["id"] for a in res["needs_auth_agents"]] == ["cursor"]
    assert res["needs_auth_agents"][0]["reason"] == "login_required"
    assert any(a["id"] == "cursor" and a["reason"] == "login_required" for a in res["unavailable_agents"])
    assert ledger.get_setting("executor", "cursor")["enabled"] is False
    assert "尚未登录" in res["summary"]
    refreshed = [e for e in bus.after(start_cursor, channel="web", session_id="user:primary")
                 if e.event == "runtime" and e.data.get("workers_refresh") is True]
    assert len(refreshed) == 1




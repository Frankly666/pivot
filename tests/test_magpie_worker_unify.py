"""Magpie worker unify: composer 工作机 model -> job, gateway settings, hy4 defaults."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import select

from pivot_app import AppSettings, create_app
from pivot_app.decision import Dispatch
from pivot_app.plugin import PluginRegistry
from pivot_app.turns import make_plan, resolve_worker_model
from pivot_ledger import Ledger
from pivot_ledger import schema as S
from pivot_worker.executors import DEFAULT_READONLY_FALLBACK_MODEL, DEFAULT_READONLY_MODEL, ClaudeCodeExecutor
from pivot_worker.workspace import magpie_gateway_env, materialize_claude_config, write_magpie_settings

ROOT = Path(__file__).resolve().parents[1]


def _plan(ledger: Ledger, label: str = "mwu"):
    accepted = ledger.accept_message("user:primary", label, "比较报价", channel="web")
    claimed = ledger.claim_turn(accepted.turn_id or "", "mwu-owner")
    assert claimed is not None
    plan = make_plan(accepted.turn_id or "", "mwu-owner", claimed.attempt,
                     Dispatch(plugin="research", goal="比较三家报价", title="比较报价"),
                     PluginRegistry([ROOT / "plugins"]), ledger=ledger, message=claimed.message)
    ledger.commit_turn(plan)  # mark the turn terminal, so the next message can be claimed
    return plan


def _pref(ledger: Ledger, value: str | None) -> None:
    ledger.remember(f"pref_mwu_{value or 'none'}", "model.worker", value)


def test_dispatch_preference_model_worker_wins_over_plugin_sonnet(database: str):
    ledger = Ledger(database)
    try:
        _pref(ledger, "workbuddy/hy4flash")
        plan = _plan(ledger)
        assert plan.effects[0].task.model == "workbuddy/hy4flash"
        from tests.coordination_fixture import advance
        assert advance(ledger)==1
        with ledger.readonly() as db:
            job = db.scalars(select(S.Job)).one()
        assert job.envelope["model"] == "workbuddy/hy4flash"
    finally:
        ledger.dispose()


def test_dispatch_falls_back_to_executor_profile_then_plugin(database: str):
    ledger = Ledger(database)
    try:
        # No preference, but the executor profile has the full gateway id.
        ledger.upsert_setting("executor", "claude-code", {"model": "workbuddy/hy4std"})
        assert _plan(ledger).effects[0].task.model == "workbuddy/hy4std"
        assert resolve_worker_model(ledger, "claude-code", "sonnet") == "workbuddy/hy4std"

        # Empty / non-full preference values must not leak into the envelope.
        for i, raw in enumerate(("", "  ", "sonnet", "bad id/with space")):
            _pref(ledger, raw)
            assert _plan(ledger, f"mwu_pref_{i}").effects[0].task.model == "workbuddy/hy4std"

        # Without a usable profile, the plugin manifest value is the last resort.
        ledger.upsert_setting("executor", "claude-code", {"model": "sonnet"})
        _pref(ledger, None)
        assert _plan(ledger, "mwu_plugin_fallback").effects[0].task.model == "workbuddy/hy4std"
        assert resolve_worker_model(None, "claude-code", "sonnet") == "sonnet"
        assert resolve_worker_model(ledger, "unknown-executor", "sonnet") == "sonnet"
    finally:
        ledger.dispose()


def test_materialize_claude_config_writes_magpie_gateway_settings(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    monkeypatch.delenv("ANTHROPIC_BASE_URL", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("PIVOT_MAGPIE_URL", raising=False)
    monkeypatch.delenv("PIVOT_MAGPIE_TOKEN", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "empty-home"))
    root = tmp_path / "configs" / "job_hy4"
    materialize_claude_config(root, template_dir=None, plugin_dir=None, job_model="workbuddy/hy4flash")
    data = json.loads((root / "settings.json").read_text(encoding="utf-8"))
    env = data["env"]
    assert env["ANTHROPIC_BASE_URL"] == "http://127.0.0.1:3425"
    assert env["ANTHROPIC_AUTH_TOKEN"]
    assert data["model"] == "workbuddy/hy4flash"
    assert (root / "settings.json").stat().st_mode & 0o077 == 0
    assert magpie_gateway_env({})["ANTHROPIC_BASE_URL"] == "http://127.0.0.1:3425"


def test_gateway_settings_copy_only_magpie_env_keys(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("PIVOT_MAGPIE_URL", "http://127.0.0.1:3425")
    monkeypatch.delenv("PIVOT_MAGPIE_TOKEN", raising=False)
    host = {"env": {
        "ANTHROPIC_BASE_URL": "http://127.0.0.1:3425", "ANTHROPIC_AUTH_TOKEN": "magpie",
        "ANTHROPIC_DEFAULT_SONNET_MODEL": "workbuddy/hy4std",
        "CLAUDE_CODE_MODEL_CAPABILITIES": "workbuddy/hy4std=effort",
        "UNRELATED_SECRET": "must-not-leak", "PIVOT_ADMIN_TOKEN": "must-not-leak",
    }, "permissions": {"defaultMode": "bypassPermissions"}}
    root = tmp_path / "cfg"
    root.mkdir()
    write_magpie_settings(root, job_model="sonnet", host_settings=host)
    data = json.loads((root / "settings.json").read_text(encoding="utf-8"))
    assert set(data) == {"env"}  # a bare alias is not a model id; --model stays authoritative
    assert data["env"]["ANTHROPIC_BASE_URL"] == "http://127.0.0.1:3425"
    assert data["env"]["ANTHROPIC_DEFAULT_SONNET_MODEL"] == "workbuddy/hy4std"
    assert "UNRELATED_SECRET" not in data["env"] and "PIVOT_ADMIN_TOKEN" not in data["env"]
    assert "permissions" not in data
    assert "must-not-leak" not in (root / "settings.json").read_text(encoding="utf-8")


def test_resolve_model_defaults_to_hy4std_and_hy4flash():
    assert DEFAULT_READONLY_MODEL == "workbuddy/hy4std"
    assert DEFAULT_READONLY_FALLBACK_MODEL == "workbuddy/hy4flash"
    ex = ClaudeCodeExecutor()
    assert ex.resolve_model(None) == "workbuddy/hy4std"
    assert ex.resolve_model("") == "workbuddy/hy4std"
    assert ex.resolve_model("sonnet") == "workbuddy/hy4std"
    assert ex.resolve_model("workbuddy/hy4flash") == "workbuddy/hy4flash"
    cmd = ex.build_cmd({"goal": "g", "model": "workbuddy/hy4std", "access": "readonly"}, Path("/tmp"))
    assert cmd[cmd.index("--model") + 1] == "workbuddy/hy4std"
    assert cmd[cmd.index("--fallback-model") + 1] == "workbuddy/hy4flash"
    assert ClaudeCodeExecutor(model_map={"sonnet": "workbuddy/hy4flash"}).resolve_model("sonnet") == "workbuddy/hy4flash"


def test_one_click_join_command_uses_configured_profile_model(database: str):
    settings = replace(AppSettings.from_env(root_dir=ROOT, database_url=database), use_fake_router=True)
    with TestClient(create_app(settings)) as cli:
        assert cli.put("/api/v1/user/executor-profiles/claude-code", json={
            "model": "workbuddy/hy4flash", "fallback_model": "workbuddy/hy4std",
            "allowed_access": ["readonly"], "max_concurrent": 1, "timeout_s": 900,
            "effort": "low", "heartbeat_interval_s": 5, "enabled": True,
        }, headers={"X-Command-Id": "cmd_mwu_profile"}).status_code == 200
        body = cli.post("/api/v1/user/join-codes", json={"classes": ["claude-code"]}).json()
        assert "magpie claude workbuddy/hy4flash" in body["command"]
        assert "magpie claude workbuddy/hy4flash" in body["prompt"]
        assert "127.0.0.1:3425" in body["prompt"]  # `magpie finalize` wires the local gateway

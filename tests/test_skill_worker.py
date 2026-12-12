"""SA-89 kernel: capability library, single equipment assembly, worker materialization (ADR-0006).

Implementation coverage only. Passing these tests is not acceptance and not delivery.
"""
from __future__ import annotations

import hashlib
import json
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from pivot_app import AppSettings, create_app
from pivot_ledger import Ledger, TaskSpec
from pivot_ledger import schema as S
from pivot_ledger.equipment import CAPABILITY_NS, EQUIPMENT_NS, equipment_digest, ref_key, resolve_task_equipment, tier_rank
from pivot_ledger.types import utcnow
from pivot_worker.executors import ClaudeCodeExecutor
from pivot_worker.workspace import materialize_claude_config

from tests.test_sa89_skill_tool import ROOT, SKILL, SKILL_SHA, _settings, _ledger, _seed

def _fetch(ref: dict[str, Any]) -> bytes:
    assert ref["sha256"] == SKILL_SHA
    return SKILL.encode()


def test_case16_worker_materializes_skills_and_merges_mcp_without_values(tmp_path: Path):
    plugin = tmp_path / "plugin"
    (plugin / "skills" / "builtin").mkdir(parents=True)
    (plugin / "skills" / "builtin" / "SKILL.md").write_text("builtin")
    (plugin / "mcp.json").write_text(json.dumps({"mcpServers": {"shared": {"command": "old"}, "from-plugin": {"command": "plugin", "env": {"A": "b"}}}}))
    equipment = [
        {"kind": "skill", "slug": "pdf-extract", "sha256": SKILL_SHA},
        {"kind": "mcp", "slug": "pg", "definition": {"pg": {"command": "npx", "args": ["svr"], "env": {"MCPDB_PASSWORD": ""}}}},
        {"kind": "mcp", "slug": "shared-x", "definition": {"shared": {"command": "new"}}},
    ]
    root = tmp_path / "configs" / "job_x"
    out = materialize_claude_config(root, template_dir=None, plugin_dir=plugin, equipment=equipment, skill_fetch=_fetch)
    text = (root / "skills" / "pdf-extract" / "SKILL.md").read_text()
    assert text == SKILL and (root / "skills" / "builtin" / "SKILL.md").read_text() == "builtin"
    assert (root / "skills" / "pdf-extract" / "SKILL.md").stat().st_mode & 0o077 == 0
    servers = json.loads((root / "mcp.json").read_text())["mcpServers"]
    # A server that names no credential key gets no `env` object at all; one that names only empty keys
    # gets none either. The real values travel through the executor's environment, not this file.
    assert servers == {"shared": {"command": "new"}, "from-plugin": {"command": "plugin", "env": {"A": "b"}}, "pg": {"command": "npx", "args": ["svr"]}}
    assert "hunter" not in (root / "mcp.json").read_text() and (root / "mcp.json").stat().st_mode & 0o077 == 0
    assert out == {"servers": ["from-plugin", "pg", "shared"], "mcp_env_keys": ["MCPDB_PASSWORD"], "skills": ["pdf-extract"]}
    assert (root / "settings.json").is_file()


def test_case17_worker_refuses_a_bad_digest_slug_or_missing_fetcher(tmp_path: Path):
    root = tmp_path / "c1"
    # The control plane returns text that does not match the digest frozen in the envelope (or was swapped).
    with pytest.raises(RuntimeError, match="digest"):
        materialize_claude_config(root, template_dir=None, plugin_dir=None, equipment=[{"kind": "skill", "slug": "pdf-extract", "sha256": "0" * 64}], skill_fetch=lambda _ref: SKILL.encode())
    assert not (root / "skills" / "pdf-extract").exists()
    with pytest.raises(RuntimeError, match="slug"):
        materialize_claude_config(tmp_path / "c2", template_dir=None, plugin_dir=None, equipment=[{"kind": "skill", "slug": "../../etc", "sha256": SKILL_SHA}], skill_fetch=_fetch)
    with pytest.raises(RuntimeError, match="fetch"):
        materialize_claude_config(tmp_path / "c3", template_dir=None, plugin_dir=None, equipment=[{"kind": "skill", "slug": "pdf-extract", "sha256": SKILL_SHA}])
    assert not (tmp_path / "etc").exists() and not (tmp_path / "c2" / "skills" / "pdf-extract").exists()
    # No skill reference: no fetcher needed (a Worker that only carries an MCP, or nothing).
    out = materialize_claude_config(tmp_path / "c4", template_dir=None, plugin_dir=None, equipment=[{"kind": "mcp", "slug": "pg", "definition": {"pg": {"command": "npx"}}}])
    assert out["skills"] == [] and json.loads((tmp_path / "c4" / "mcp.json").read_text()) == {"mcpServers": {"pg": {"command": "npx"}}}


def test_case18_executor_reads_config_dir_and_is_always_strict(tmp_path: Path):
    ex = ClaudeCodeExecutor()
    plain = ex.build_cmd({"goal": "g", "access": "worktree"}, Path("/tmp"), config_dir=tmp_path)
    assert plain[-1] == "--strict-mcp-config" and "--mcp-config" not in plain
    (tmp_path / "mcp.json").write_text("{}")
    with_mcp = ex.build_cmd({"goal": "g", "access": "worktree"}, Path("/tmp"), config_dir=tmp_path)
    assert with_mcp[-3:] == ["--strict-mcp-config", "--mcp-config", str(tmp_path / "mcp.json")]
    readonly = ex.build_cmd({"goal": "g", "access": "readonly"}, Path("/tmp"), config_dir=tmp_path)
    assert "--strict-mcp-config" in readonly
    # The plugin dir is no longer a source of MCP servers: the job's config dir is the only one.
    stale = tmp_path / "plugin"
    stale.mkdir()
    (stale / "mcp.json").write_text("{}")
    (tmp_path / "mcp.json").unlink()
    assert "--mcp-config" not in ex.build_cmd({"goal": "g", "access": "worktree"}, Path("/tmp"), config_dir=tmp_path, plugin_dir=stale)


# ---------- S3: one bounded line for the main brain ----------


def test_case19_equipment_line_is_bounded_and_absent_when_empty():
    from pivot_app.prompt import equipment_line

    assert equipment_line([]) == "" and equipment_line(["", "  "]) == ""
    assert len(equipment_line([f"能力{'x' * 50}" for _ in range(30)])) <= 200
    assert "PDF" in equipment_line(["PDF", "PDF", "SQL"]) and equipment_line(["PDF", "PDF", "SQL"]).count("PDF") == 1


def test_case20_prompt_carries_labels_without_growing_the_catalog(tmp_path: Path):
    from datetime import datetime

    from pivot_app.prompt import SHANGHAI, build_router_prompt
    from pivot_ledger import Projection

    fixed = datetime(2026, 12, 10, 9, 0, tzinfo=SHANGHAI)
    common: dict[str, Any] = {"agent_dir": ROOT / "agent", "preferences": {}, "projection": Projection(session_id="s", text="", active_count=0, done_count=0, message_count=0), "current_text": "hi", "now": fixed}
    bare, _ = build_router_prompt(catalog_lines=["- research (readonly): 调研"], **common)
    armed, _ = build_router_prompt(catalog_lines=["- research (readonly): 调研"], equipment_labels=["PDF 精读", "SQL 只读查询"], **common)
    extra = [line for line in armed.split("\n") if line not in bare.split("\n")]
    # Exactly one line is added, right under the catalog, within the 200-character cap.
    assert len(extra) == 1 and len(extra[0]) <= 200 and "PDF 精读" in extra[0] and "SQL 只读查询" in extra[0]
    # It sits directly under the catalog block, inside that block.
    assert f"## 能力目录\n- research (readonly): 调研\n{extra[0]}\n\n" in armed
    # The catalog itself is untouched, and nothing is turned into a plugin the brain could choose.
    assert armed.count("- research (readonly): 调研") == 1 and "\n- PDF" not in armed
    assert len(armed) - len(bare) == len(extra[0]) + 1
    empty, _ = build_router_prompt(catalog_lines=["- research (readonly): 调研"], equipment_labels=[], **common)
    assert empty == bare


def test_case21_runner_exposes_lookup_only_and_announces_only_the_readonly_tier(database: str, tmp_path: Path):
    from pivot_ai import StreamEvent

    ledger = _ledger(database)
    _seed(ledger)
    ledger.dispose()
    tools_seen: list[Any] = []
    systems: list[str] = []

    async def stream(system, _messages, tools):
        tools_seen.append(tools)
        systems.append(system)
        yield StreamEvent(kind="text_delta", text='{"kind":"answer","text":"好的"}')
        yield StreamEvent(kind="message_end")

    settings = replace(_settings(database, tmp_path), use_fake_router=True)
    with TestClient(create_app(settings, stream_fn=stream)) as cli:
        res = cli.post("/api/v1/user/messages", json={"client_message_id": "m1", "text": "你能读 PDF 吗"})
        assert res.status_code == 200
        for _ in range(500):
            snap = cli.get("/api/v1/user/snapshot").json()
            if next(m["status"] for m in snap["messages"] if m["client_message_id"] == "m1") in {"done", "failed"}:
                break
            time.sleep(0.02)
    assert len(tools_seen)==len(systems)==1
    assert [t['name'] for t in tools_seen[0]]==['lookup']
    line = systems[0].split("已装备扩展能力", 1)[1].split("\n")[0]
    # No task is focused yet, so the narrowest tier is assumed: the write-tier skill and the MCPs stay unnamed.
    assert "PDF" in line and "write" not in line and "EXT" not in line and "PG" not in line and len(line) <= 200
    assert "npx" not in systems[0] and "PGPASSWORD" not in systems[0]

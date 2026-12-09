"""Step 0 (repo source, Option A): registered work repos for worktree jobs.

Kernel registers key -> path (pivot_ledger/repos.py); the three TaskSpec paths
fill the key for access=worktree; the envelope resolves key+path; the worker
derives a git worktree from the registered path (bare clone included). readonly
stays scratch. Uses the real /workspace/pivot-repo-mirror.git bare clone for the
end-to-end workspace tests.
"""

from __future__ import annotations

import subprocess
import uuid
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from pivot_app import AppSettings, create_app
from pivot_app.decision import Dispatch
from pivot_app.plugin import PluginRegistry
from pivot_app.turns import make_plan
from pivot_ledger import Ledger, TaskSpec
from pivot_ledger.repos import DEFAULT_REPO_KEY, WORK_REPOS, repo_entry
from pivot_worker.workspace import prepare_workspace

ROOT = Path(__file__).resolve().parents[1]
MIRROR = "/workspace/pivot-repo-mirror.git"
LIVE_CHECKOUT = "/workspace/pivot-agent-console"


def _settings(database: str, tmp_path: Path) -> AppSettings:
    base = AppSettings.from_env(root_dir=ROOT, database_url=database)
    return replace(base, use_fake_router=True, artifacts_dir=tmp_path / "artifacts", attachments_dir=tmp_path / "private")


# ---------- registry invariants ----------


def test_registry_shape():
    assert set(WORK_REPOS) == {"console"}
    assert WORK_REPOS["console"] == MIRROR
    # the registered path must not be the live checkout serving 8441
    assert WORK_REPOS["console"] != LIVE_CHECKOUT
    assert DEFAULT_REPO_KEY == "console"


def test_repo_entry_resolves_key_to_path():
    assert repo_entry("console") == {"key": "console", "path": MIRROR}
    assert repo_entry(None) is None
    assert repo_entry("no-such-key") is None
    assert repo_entry("console", base_ref="main")["base_ref"] == "main"
    # repo_entry never fabricates a path for an unregistered key
    assert repo_entry("") is None and repo_entry(" ") is None


# ---------- path 1: Router dispatch (_dispatch_spec) ----------


def test_dispatch_spec_fills_repo_key_for_worktree(database: str):
    ledger = Ledger(database)
    try:
        accepted = ledger.accept_message("user:primary", "c_wt", "改一下代码", channel="web")
        claimed = ledger.claim_turn(accepted.turn_id or "", "owner")
        assert claimed is not None
        plan = make_plan(accepted.turn_id or "", "owner", claimed.attempt, Dispatch(plugin="code-change", goal="修复 bug", title="修复"), PluginRegistry([ROOT / "plugins"]), ledger=ledger, message=claimed.message)
        spec = plan.effects[0].task
        assert spec.access == "worktree" and spec.repo == "console"
        published = ledger.commit_turn(plan).tasks[0]
        assert published["repo"] == "console"
    finally:
        ledger.dispose()


def test_dispatch_spec_leaves_repo_empty_for_readonly(database: str):
    ledger = Ledger(database)
    try:
        accepted = ledger.accept_message("user:primary", "c_ro", "做点调研", channel="web")
        claimed = ledger.claim_turn(accepted.turn_id or "", "owner")
        assert claimed is not None
        plan = make_plan(accepted.turn_id or "", "owner", claimed.attempt, Dispatch(plugin="research", goal="调研", title="调研"), PluginRegistry([ROOT / "plugins"]), ledger=ledger, message=claimed.message)
        spec = plan.effects[0].task
        assert spec.access == "readonly" and spec.repo is None
    finally:
        ledger.dispose()


# ---------- path 2+3: card followup & manual followup API ----------
# The real app serves the followup routes; a code-change task rendered by the
# report renderer offers no followups, so drive both creation paths directly
# through the HTTP surface the way the UI does.


def test_card_followup_task_created_with_repo_key(database: str, tmp_path: Path):
    """A followup action targeting the code-change (worktree) plugin fills the key."""
    from pivot_app.actions import ActionReq, bind, run_action
    from pivot_app.sse import EventBus
    from pivot_ledger.types import utcnow
    from sqlalchemy import text

    # A probe plugin (readonly) whose followup targets code-change (worktree).
    probe_dir = tmp_path / "plugins" / "probe"
    (probe_dir / "skills" / "run").mkdir(parents=True, exist_ok=True)
    (probe_dir / "plugin.yaml").write_text(
        "apiVersion: pivot.plugin/v1\nname: probe\nversion: 1.0.0\nsummary: 探针\nwhen_to_use: 测试\n"
        'inputs:\n  goal: {type: string, required: true}\noutputs: [report]\nrequires: [os=linux]\naccess: readonly\n'
        "runner:\n  executor: claude-code\n  model: sonnet\n  timeout_s: 300\nskills: [run]\n"
        "followups:\n  - label: 改代码\n    plugin: code-change\n    \"on\": [done]\n"
        "ui:\n  renderer: report\n",
        encoding="utf-8",
    )
    (probe_dir / "skills" / "run" / "SKILL.md").write_text("# Run", encoding="utf-8")
    registry = PluginRegistry([tmp_path / "plugins", ROOT / "plugins"])

    ledger = Ledger(database)
    try:
        parent = ledger.create_task("seed_wt", TaskSpec(title="探针", goal="探针", plugin="probe", access="readonly", session_id="user:primary"))  # type: ignore[arg-type]
        with ledger._tx() as db:
            db.execute(text("UPDATE tasks SET state = 'done', updated_at = :now WHERE id = :id"), {"now": utcnow(), "id": parent.id})
        bus = EventBus()
        projector = bind(bus, ledger, registry)
        with ledger.readonly() as db:
            card = projector.load(db, parent.id)
        action = next(a for a in card.actions if a.id.startswith("followup:"))
        res = run_action(projector, bus, ledger, registry, parent.id, action.id, ActionReq(command_id="cmd_fu_wt", text=""), "user:primary")
        assert res.created_task is not None
        assert res.created_task.plugin == "code-change" and res.created_task.access == "worktree"
        assert res.created_task.repo == "console"
    finally:
        ledger.dispose()


def test_manual_followup_api_fills_repo_key(database: str, tmp_path: Path):
    """POST /tasks/{id}/followup with plugin=code-change creates a worktree task with the key."""
    with TestClient(create_app(_settings(database, tmp_path))) as cli:
        # seed a done parent task owned by user:primary, then follow it up by hand
        ledger = Ledger(database)
        try:
            parent = ledger.create_task("seed_manual", TaskSpec(title="改代码", goal="改代码", plugin="code-change", access="worktree", session_id="user:primary"))  # type: ignore[arg-type]
        finally:
            ledger.dispose()
        child = cli.post(f"/api/v1/user/tasks/{parent.id}/followup", json={"plugin": "code-change", "goal": "继续改", "title": "继续改"}).json()
        assert child["access"] == "worktree"
        assert child["repo"] == "console"


# ---------- envelope + worker: the end-to-end chain ----------


def test_worktree_job_envelope_contains_path_and_gets_git_worktree(tmp_path: Path):
    # Build the envelope the same way create_task does, then hand it to the worker.
    from pivot_ledger.repos import repo_entry as _re
    env_repo = _re("console")
    assert env_repo and env_repo["path"] == MIRROR
    # unique per run: a stale registration on a reused branch name makes the
    # shared mirror refuse `worktree add -B` (same branch name => collision)
    job_id = f"job_wt_{uuid.uuid4().hex[:8]}"
    state = tmp_path / "state"
    ws = prepare_workspace({"job_id": job_id, "access": "worktree", "repo": env_repo}, state)
    assert ws == state / "worktrees" / job_id
    assert (ws / ".git").is_file()
    rc = subprocess.run(["git", "-C", str(ws), "status", "--porcelain"], capture_output=True, text=True)
    assert rc.returncode == 0
    # worktree metadata lives in the bare clone, not in any live checkout
    assert (Path(MIRROR) / "worktrees" / job_id).is_dir()
    assert not (Path(LIVE_CHECKOUT) / ".git" / "worktrees").exists() or job_id not in {p.name for p in (Path(LIVE_CHECKOUT) / ".git" / "worktrees").iterdir()}
    # leave no registration behind in the shared mirror
    subprocess.run(["git", "-C", MIRROR, "worktree", "remove", "--force", str(ws)], capture_output=True, check=False)


def test_readonly_job_stays_scratch(tmp_path: Path):
    state = tmp_path / "state"
    ws = prepare_workspace({"job_id": "job_ro_probe", "access": "readonly", "repo": {"key": "console", "path": MIRROR}}, state)
    assert ws == state / "scratch" / "job_ro_probe" and ws.is_dir()
    # even with no repo info at all
    ws2 = prepare_workspace({"job_id": "job_ro2", "access": "readonly"}, state)
    assert ws2 == state / "scratch" / "job_ro2"


def test_worktree_job_with_bare_repo_path_uses_worktree(tmp_path: Path):
    """A bare repo path (no .git subdir) is a valid worktree source — not scratch."""
    bare = tmp_path / "bare.git"
    subprocess.run(["git", "clone", "--bare", "-q", MIRROR, str(bare)], check=True)
    state = tmp_path / "state"
    ws = prepare_workspace({"job_id": "job_bare_probe", "access": "worktree", "repo": {"path": str(bare)}}, state)
    assert ws == state / "worktrees" / "job_bare_probe"
    assert (ws / ".git").is_file()


def test_worktree_job_with_unknown_or_missing_repo_falls_back_to_scratch(tmp_path: Path):
    state = tmp_path / "state"
    # repo key registered but path does not exist -> scratch (never a crash)
    ws = prepare_workspace({"job_id": "job_missing", "access": "worktree", "repo": {"key": "console", "path": str(tmp_path / "nope.git")}}, state)
    assert ws == state / "scratch" / "job_missing"
    # envelope without repo at all -> scratch
    ws2 = prepare_workspace({"job_id": "job_norepo", "access": "worktree"}, state)
    assert ws2 == state / "scratch" / "job_norepo"


# ---------- ledger end of the chain: envelope written with key+path ----------


def test_ledger_writes_envelope_with_key_and_path(database: str):
    ledger = Ledger(database)
    try:
        from pivot_ledger.schema import Job
        from sqlalchemy import select as _sel
        task = ledger.create_task("k_env", TaskSpec(title="改代码", goal="改代码", plugin="code-change", access="worktree", repo="console"))  # type: ignore[arg-type]
        with ledger.readonly() as db:
            job = db.scalars(_sel(Job).where(Job.task_id == task.id)).one()
        assert job.envelope["repo"] == {"key": "console", "path": MIRROR}
        # unregistered key keeps the legacy bare-key shape (worker falls back to scratch)
        task2 = ledger.create_task("k_env2", TaskSpec(title="x", goal="x", plugin="code-change", access="worktree", repo="ghost", session_id="user:primary"))  # type: ignore[arg-type]
        with ledger.readonly() as db:
            job2 = db.scalars(_sel(Job).where(Job.task_id == task2.id)).one()
        assert job2.envelope["repo"] == {"key": "ghost"}
    finally:
        ledger.dispose()

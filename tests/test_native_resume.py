"""Authorized task-scoped Claude resume: synthetic rows, no PTY or CLI launch."""
from contextlib import nullcontext
from datetime import timedelta
import json
from types import SimpleNamespace as Row
from unittest.mock import patch

import httpx
import pytest
from fastapi import APIRouter, FastAPI

from pivot_app.api.takeover import _close_dead_sessions, register_takeover_routes, walker_view
from pivot_app.terminals import TerminalRegistry
from pivot_ledger import schema as S
from pivot_ledger.types import utcnow
from pivot_worker.terminal import TerminalManager, TerminalPTY, ensure_claude_onboarding_skipped

URL = "/api/v1/user/tasks/t/terminals"
REQUEST = {"mode": "resume", "job_id": "job_a", "worker_id": "w"}


class Store:
    def __init__(self):
        self.task = Row(id="t", state="done", iteration=2, session_id="user:primary", access="worktree")
        self.worker = Row(id="w", name="test", paused=False, revoked=False, last_seen_at=utcnow(),
                          labels={"terminal": True, "executor:claude-code": "2.1.0"})
        self.job = Row(id="job_a", task_id="t", worker_id="w", state="done", iteration=2,
                       envelope={"executor": "claude-code", "access": "worktree"},
                       workspace_path="/synthetic/worktrees/job_a", fencing_token=4, lease_until=None,
                       updated_at=utcnow() - timedelta(seconds=1))
        self.settings = {}
        self.registry = TerminalRegistry()
        self.config = Row(terminal_enabled=True, public_origin="", host="127.0.0.1", terminal_cookie="test-only")
        self.app = FastAPI()
        router = APIRouter(prefix="/api/v1/user")
        register_takeover_routes(router, self, self.config, self.registry)
        self.app.include_router(router)

    def readonly(self):
        return nullcontext(self)

    def get(self, cls, key):
        if cls is S.Setting:
            return self.settings.get(key)
        row = {S.Worker: self.worker, S.Task: self.task, S.Job: self.job}[cls]
        return row if row.id == key else None

    def scalars(self, stmt):
        assert stmt.column_descriptions[0]["entity"] is S.Job
        return Row(all=lambda: [self.job])

    async def submit(self, payload=REQUEST, *, owner=True, origin="http://testserver", url=URL):
        cookies = {"pivot_owner": self.config.terminal_cookie} if owner else {}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://testserver",
                                     cookies=cookies, headers={"origin": origin}) as client:
            return await client.post(url, json=payload)


@pytest.mark.parametrize("change", [
    lambda db: setattr(db.job, "state", "leased"),
    lambda db: setattr(db.job, "state", "blocked"),
    lambda db: setattr(db.job, "state", "failed"),
    lambda db: setattr(db.job, "iteration", 1),
    lambda db: setattr(db.task, "state", "cancelled"),
    lambda db: setattr(db.task, "session_id", "another"),
    lambda db: setattr(db.task, "access", "readonly"),
    lambda db: setattr(db.job, "workspace_path", None),
    lambda db: db.job.envelope.update(executor="codex"),
    lambda db: db.job.envelope.update(access="external"),
    lambda db: setattr(db.worker, "paused", True),
    lambda db: setattr(db.worker, "revoked", True),
    lambda db: setattr(db.worker, "last_seen_at", utcnow() - timedelta(minutes=4)),
    lambda db: db.worker.labels.update(readonly_only=True),
    lambda db: db.worker.labels.update(terminal=False),
    lambda db: db.worker.labels.update({"executor:claude-code": "unavailable"}),
    lambda db: db.settings.update({("runtime", "paused"): Row(value={"paused": True})}),
    lambda db: db.settings.update({("runtime", "policy"): Row(value={"allowed_access": ["readonly"]})}),
])
async def test_only_current_eligible_claude_worktree_can_resume(change):
    db = Store()
    change(db)
    assert (await db.submit()).status_code in (403, 404, 409)
    assert not db.registry.all_sessions() and not db.registry.pop_commands("w")


async def test_owner_origin_and_explicit_target_are_required():
    db = Store()
    assert (await db.submit(owner=False)).status_code == 403
    assert (await db.submit(origin="https://other.invalid")).status_code == 403
    for update in ({"job_id": None}, {"worker_id": None}, {"job_id": "another"}, {"worker_id": "other"}):
        assert (await db.submit({**REQUEST, **update})).status_code in (403, 404, 409)
    assert (await db.submit({**REQUEST, "claude_session_id": "other"})).status_code == 422
    db.config.terminal_enabled = False
    assert (await db.submit()).status_code == 404
    assert not db.registry.all_sessions()


async def test_reconnect_uses_same_terminal_and_mode_and_never_discloses_native_id():
    db = Store()
    db.job.envelope["session_id"] = "synthetic_native_id"
    opened = await db.submit()
    assert opened.status_code == 200 and "synthetic_native_id" not in opened.text
    tid = opened.json()["terminal_id"]
    command, = db.registry.pop_commands("w")
    assert command["payload"]["mode"] == "resume"
    assert not db.registry.pop_commands("other")
    assert (await db.submit()).status_code == 429
    reconnect = {**REQUEST, "reissue": tid}
    assert (await db.submit({**reconnect, "mode": "view"})).status_code == 404
    assert (await db.submit(reconnect)).json()["terminal_id"] == tid
    assert not db.registry.pop_commands("w")
    db.job.fencing_token += 1
    assert (await db.submit(reconnect)).status_code == 404


async def test_darwin_readonly_claude_resume_allowed_and_shell_rejected():
    db = Store()
    db.task.access = "readonly"
    db.job.envelope = {"executor": "claude-code", "access": "readonly", "model": "workbuddy/hy4flash"}
    db.worker.labels = {"os": "darwin", "readonly_only": True, "terminal": True, "executor:claude-code": "2.1.353"}
    opened = await db.submit()
    assert opened.status_code == 200
    cmd, = db.registry.pop_commands("w")
    assert cmd["payload"]["mode"] == "resume" and cmd["payload"]["model"] == "workbuddy/hy4flash"
    shell_res = await db.submit({**REQUEST, "mode": "view"})
    assert shell_res.status_code == 403


def test_running_darwin_readonly_job_explains_lifecycle_instead_of_permission_error():
    db = Store()
    db.task.access = "readonly"
    db.task.state = "working"
    db.job.state = "leased"
    db.job.envelope = {"executor": "claude-code", "access": "readonly"}
    db.job.role_label = "定位遇见入口"
    db.job.step_id = "locate_entry"
    db.job.parent_job_id = None
    db.worker.labels = {"os": "darwin", "readonly_only": True, "terminal": True, "executor:claude-code": "2.1.353"}
    view = walker_view(db, db.job, db.task)
    assert view["takeover_ready"] is True
    assert view["shell_ready"] is False and view["resume_ready"] is False
    assert view["reason"] and "作业正在执行" in view["reason"] and "Claude Code" in view["reason"]
    db.job.state = "failed"
    failed_view = walker_view(db, db.job, db.task)
    assert failed_view["reason"] and "已完成" in failed_view["reason"]


@pytest.mark.parametrize("change", [
    lambda db: setattr(db.task, "iteration", 3),
    lambda db: setattr(db.task, "session_id", "another"),
    lambda db: db.job.envelope.update(session_id="different_session"),
])
async def test_no_obsolete_open_command_if_target_changed_before_sync(change):
    db = Store()
    assert (await db.submit()).status_code == 200
    change(db)
    _close_dead_sessions(db, "w", db.registry)
    assert not db.registry.all_sessions()
    assert all(c["kind"] != "open_terminal" for c in db.registry.pop_commands("w"))


@pytest.mark.parametrize("mode", ["view", "pause"])
async def test_running_job_still_has_separate_workspace_options(mode):
    db = Store()
    db.job.state = "leased"
    db.task.state = "working"
    assert (await db.submit({**REQUEST, "mode": mode})).status_code == 200
    assert db.registry.pop_commands("w")[0]["payload"]["mode"] == mode


def workspace(tmp_path):
    root = tmp_path.resolve()
    work = root / "worktrees" / "job_a"
    work.mkdir(parents=True)
    path = root / "configs" / "job_a" / "session_id"
    path.parent.mkdir(parents=True)
    return path, {**REQUEST, "terminal_id": "term", "workspace_path": str(work), "access": "worktree"}


@pytest.mark.parametrize("case", ["absent", "mismatch", "invalid", "linked", "missing_dir", "wrong_dir", "readonly"])
def test_no_session_guessing_or_blank_workspace_fallback(tmp_path, case):
    path, payload = workspace(tmp_path)
    payload["claude_session_id"] = "recorded_session"
    if case == "mismatch":
        path.write_text("different_session")
    elif case == "invalid":
        payload.pop("claude_session_id")
        path.write_text("-invalid")
    elif case == "linked":
        other = tmp_path / "unrelated"
        other.write_text("recorded_session")
        path.symlink_to(other)
    elif case == "wrong_dir":
        path.write_text("recorded_session")
        payload["workspace_path"] = str(tmp_path)
    elif case in ("missing_dir", "readonly"):
        path.write_text("recorded_session")
        payload.update({"workspace_path": ""} if case == "missing_dir" else {"readonly_only": True})
    manager = TerminalManager(tmp_path, None, None)
    with patch.object(TerminalPTY, "_open", side_effect=AssertionError), \
            patch("pivot_worker.terminal.terminal_env", return_value={}), \
            patch("pivot_worker.terminal.prepare_workspace", side_effect=AssertionError) as create:
        manager.handle({"kind": "open_terminal", "payload": payload})
        create.assert_not_called()
        TerminalPTY._open.assert_not_called()
    frame, = manager.frames()
    assert frame["type"] == "error" and "原会话" in frame["message"]
    assert "recorded_session" not in frame["message"]


def test_verified_worker_uses_local_id_and_only_builds_the_resume_argv(tmp_path):
    path, payload = workspace(tmp_path)
    path.write_text("ses_abc123")
    with patch("pivot_worker.terminal.terminal_env", return_value={}), \
            patch("pivot_worker.terminal.shutil.which", return_value="claude"), \
            patch.object(TerminalPTY, "_open", side_effect=RuntimeError("stop before PTY")) as start:
        with pytest.raises(RuntimeError, match="stop before PTY"):
            TerminalPTY(payload, tmp_path)
    assert start.call_args.args[0][:3] == ["claude", "--resume", "ses_abc123"]


def test_resume_skips_claude_onboarding_and_keeps_worktree_trust_boundary(tmp_path):
    root = tmp_path.resolve()
    scratch = root / "scratch" / "job_r"
    scratch.mkdir(parents=True)
    cfg = root / "configs" / "job_r"
    cfg.mkdir(parents=True)
    (cfg / ".claude.json").write_text(json.dumps({"firstStartVersion": "2.1.353"}), encoding="utf-8")
    (cfg / "settings.json").write_text(json.dumps({"model": "workbuddy/hy4std"}), encoding="utf-8")

    ensure_claude_onboarding_skipped(cfg, scratch, trust_workspace=True)
    state = json.loads((cfg / ".claude.json").read_text(encoding="utf-8"))
    settings = json.loads((cfg / "settings.json").read_text(encoding="utf-8"))
    assert state["firstStartVersion"] == "2.1.353"
    assert state["hasCompletedOnboarding"] is True
    assert state["projects"][str(scratch)]["hasTrustDialogAccepted"] is True
    assert settings == {"model": "workbuddy/hy4std", "theme": "auto"}

    (cfg / "settings.json").write_text(json.dumps({"model": "workbuddy/hy4std", "theme": "dark"}), encoding="utf-8")
    ensure_claude_onboarding_skipped(cfg, scratch, trust_workspace=True)
    assert json.loads((cfg / "settings.json").read_text(encoding="utf-8"))["theme"] == "dark"

    wt = root / "worktrees" / "job_w"
    wt.mkdir(parents=True)
    wt_cfg = root / "configs" / "job_w"
    wt_cfg.mkdir(parents=True)
    ensure_claude_onboarding_skipped(wt_cfg, wt, trust_workspace=False)
    wt_state = json.loads((wt_cfg / ".claude.json").read_text(encoding="utf-8"))
    assert wt_state == {"hasCompletedOnboarding": True}
    assert (wt_cfg / ".claude.json").stat().st_mode & 0o077 == 0


def test_resume_skips_onboarding_only_after_authorization(tmp_path):
    path, payload = workspace(tmp_path)
    path.write_text("ses_abc123")
    cfg = path.parent
    payload["claude_session_id"] = "wrong"
    with pytest.raises(PermissionError):
        TerminalPTY(payload, tmp_path)
    assert not (cfg / ".claude.json").exists()

    payload["claude_session_id"] = "ses_abc123"
    with patch("pivot_worker.terminal.terminal_env", return_value={}), \
            patch("pivot_worker.terminal.shutil.which", return_value="claude"), \
            patch.object(TerminalPTY, "_open", side_effect=RuntimeError("stop before PTY")):
        with pytest.raises(RuntimeError, match="stop before PTY"):
            TerminalPTY(payload, tmp_path)
    wt_state = json.loads((cfg / ".claude.json").read_text(encoding="utf-8"))
    assert wt_state == {"hasCompletedOnboarding": True}


def test_onboarding_skip_refuses_symlink_target(tmp_path):
    cfg = tmp_path / "configs" / "job_s"
    cfg.mkdir(parents=True)
    victim = tmp_path / "victim.json"
    victim.write_text('{"keep": true}', encoding="utf-8")
    (cfg / ".claude.json").symlink_to(victim)
    ensure_claude_onboarding_skipped(cfg, tmp_path, trust_workspace=True)
    assert json.loads(victim.read_text(encoding="utf-8")) == {"keep": True}

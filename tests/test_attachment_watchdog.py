"""A genuine Claude tool-use frame, replayed locally without a model call."""
from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

import pytest

from pivot_worker import ClaudeCodeExecutor, WorkerConfig, WorkerHost, WorkerHttpClient
from pivot_worker.attachments import materialize_attachments
from pivot_worker.watchdog import WatchdogMonitor


class _RecordingClient(WorkerHttpClient):
    def __init__(self):
        super().__init__("http://worker.invalid", "test", "test")
        self.events = []

    def _request(self, method, path, **kwargs):
        assert method == "GET" and path.startswith("/api/v1/worker/attachments/att_")
        return 200, b"outcome=42"

    def ensure_plugin_cached(self, *args):
        return None

    def send_event(self, event, *, lease_token):
        self.events.append(event)
        return {"status": "accepted", "cancel": event["summary"] == "watchdog:scope"}

    def upload_artifact(self, data, **kwargs):
        return {"kind": "report", "uri": "/fixture", "sha256": hashlib.sha256(data).hexdigest()}


class _FixtureClaude(ClaudeCodeExecutor):
    def build_cmd(self, job, workspace, **kwargs):
        path = Path(job["attachment_dir"]) / "input-1.txt"
        frame = _tool("Read", path)
        result = {"type": "result", "result": "已核对资料，结果为42。"}
        return [
            sys.executable, "-B", "-c",
            f"from pathlib import Path; assert Path({str(path)!r}).read_bytes() == b'outcome=42'; "
            f"print({frame!r}, flush=True); print({json.dumps(result)!r}, flush=True)",
        ]


def _tool(name, path):
    args = {"path": str(path), "pattern": "*"} if name == "Glob" else {"file_path": str(path)}
    return json.dumps({
        "type": "assistant",
        "message": {"content": [{"type": "tool_use", "name": name, "input": args}]},
    })


def _job(**extra):
    return {
        "job_id": "job_fixture", "task_id": "tsk_fixture", "fencing_token": 1, "lease_token": "test-lease",
        "access": "readonly", "goal": "核对附件中的值", "plugin": {}, "executor": "claude-code",
        "attachments": [{"handle": "att_" + "x" * 32, "media_type": "text/plain",
                         "size": len(b"outcome=42"), "digest": hashlib.sha256(b"outcome=42").hexdigest()}],
        **extra,
    }


def test_own_leased_attachment_read_reaches_completion(tmp_path):
    client = _RecordingClient()
    cfg = WorkerConfig("http://worker.invalid", "test", "test", "fixture", {"os": "linux"},
                       state_dir=tmp_path / "state", heartbeat_interval_s=30)
    host = WorkerHost(cfg, client=client, executors={"claude-code": _FixtureClaude()})

    assert host.execute_job(_job()) == {"status": "accepted", "cancel": False}
    assert [event["summary"] for event in client.events] == ["读取 input-1.txt", "已核对资料，结果为42。"]
    assert client.events[-1]["kind"] == "completed"


@pytest.fixture
def attachment(tmp_path):
    state = tmp_path.resolve() / "state"
    workspace = state / "scratch" / "job_fixture"
    workspace.mkdir(parents=True)
    files = materialize_attachments(_RecordingClient(), _job(), state)
    return state, workspace, files[0]


def _parse_frame(frame):
    return next(ClaudeCodeExecutor().parse(iter([frame])))


def _watch(monitor, frame):
    parsed = _parse_frame(frame)
    return monitor.record_output(parsed.summary, parsed.detail, tool_name=parsed.tool_name)


def test_relative_read_of_same_file_is_recognized(attachment):
    _, workspace, path = attachment
    monitor = WatchdogMonitor(workspace=str(workspace), attachment_files=(path,))
    assert _watch(monitor, _tool("Read", os.path.relpath(path, workspace))) is None


@pytest.mark.parametrize("case", ["neighbor", "unbound", "missing", "no_binding", "alias", "replaced", "write"])
def test_scope_check_still_flags_paths_that_are_not_authorized_reads(attachment, case):
    state, workspace, path = attachment
    files = (path,)
    target = path
    if case == "neighbor":
        target = state / "attachments" / "job_other" / path.name
        target.parent.mkdir()
        target.touch()
    elif case == "unbound":
        target = path.with_name("input-2.txt")
        target.touch()
    elif case == "missing":
        path.unlink()
    elif case == "no_binding":
        files = ()
    elif case == "alias":
        target = workspace / path.name
        target.symlink_to(path)
    elif case == "replaced":
        other = workspace / "replacement.txt"
        other.touch()
        path.unlink()
        path.symlink_to(other)
    monitor = WatchdogMonitor(workspace=str(workspace), attachment_files=files)
    assert _watch(monitor, _tool("Write" if case == "write" else "Read", target)) == "watchdog:scope"


def test_path_only_receipt_cannot_get_native_read_exemption(attachment):
    _, workspace, path = attachment
    monitor = WatchdogMonitor(workspace=str(workspace), attachment_files=(path,))
    assert monitor.record_output("读取 input-1.txt", {"path": str(path)}) == "watchdog:scope"


def test_attachment_handoff_rejects_symlink_to_another_job(attachment):
    state, _, path = attachment
    (path.parent.parent / "job_alias").symlink_to(path.parent, target_is_directory=True)
    with pytest.raises(RuntimeError, match="invalid attachment directory"):
        materialize_attachments(_RecordingClient(), _job(job_id="job_alias"), state)


def test_bad_digest_does_not_create_a_monitored_attachment(tmp_path):
    job = _job()
    job["attachments"][0]["digest"] = "0" * 64
    with pytest.raises(RuntimeError, match="integrity failure"):
        materialize_attachments(_RecordingClient(), job, tmp_path)
    assert not list(tmp_path.glob("attachments/*/input-*.txt"))


def test_bound_read_has_no_exemption_from_other_signals(attachment):
    _, workspace, path = attachment
    monitor = WatchdogMonitor(workspace=str(workspace), attachment_files=(path,))
    frame = _tool("Read", path)
    for _ in range(4):
        assert _watch(monitor, frame) is None
    assert _watch(monitor, frame) == "watchdog:repeated_output_loop"
    monitor.steps = 119
    assert _watch(monitor, frame) == "watchdog:hard_limit"


def _native_host(root, client):
    cfg = WorkerConfig("http://worker.invalid", "test", "test", "fixture", {"os": "linux"}, state_dir=root)
    return WorkerHost(cfg, client=client, executors={"claude-code": ClaudeCodeExecutor()})


@pytest.mark.parametrize("label", ["MARK", "SECRET_VALUE"])
def test_native_attachment_prompt_supplies_each_jobs_exact_read_path(tmp_path, label, monkeypatch):
    # Unlike _FixtureClaude, do not override build_cmd or guess an "input-N" filename.
    paths = []
    for letter in ("A", "B"):
        body = f"CARD_{letter}_{label}".encode()
        client = _RecordingClient()
        monkeypatch.setattr(client, "_request", lambda *a, **kw: (200, body))
        job = _job(job_id=f"job_{letter}", task_id=f"tsk_{letter}")
        ref = job["attachments"][0]
        ref.update(handle="att_" + letter * 32, title="note.txt", size=len(body),
                   digest=hashlib.sha256(body).hexdigest())
        host = _native_host(tmp_path / "worker data", client)
        prepared, adapter, files = host._prepare_job(job)
        workspace = host.cfg.state_dir / "scratch" / job["job_id"]
        cmd = adapter.build_cmd(prepared, workspace)
        prompt = cmd[cmd.index("-p") + 1]
        assert str(files[0]) in prompt and "Read" in prompt
        listed = json.loads(next(line for line in prompt.splitlines() if line.startswith('["')))
        assert listed == [str(files[0])]
        path = Path(listed[0])
        assert all(x not in prompt for x in (ref["handle"], "note.txt", body.decode(), *paths))
        assert "--add-dir" not in cmd
        paths.append(str(path))
        assert path.read_bytes() == body
        monitor = WatchdogMonitor(workspace=str(workspace), attachment_files=files)
        assert _watch(monitor, _tool("Read", path)) is None
        assert _watch(monitor, _tool("Glob", path.parent)) == "watchdog:scope"
        if letter == "B":
            assert _watch(monitor, _tool("Read", paths[0])) == "watchdog:scope"


def test_native_handoff_keeps_inline_reports_separate_from_uploaded_files(tmp_path):
    job = _job(references=[{"task_id": "tsk_parent", "sha256": hashlib.sha256(b"source").hexdigest()}])
    job["attachments"].append({**job["attachments"][0], "handle": "att_" + "Y" * 32, "media_type": "text/markdown"})

    class Client(_RecordingClient):
        def _request(self, method, path, **kwargs):
            return (200, b"source") if "/artifacts/" in path else super()._request(method, path, **kwargs)

    prepared, adapter, files = _native_host(tmp_path, Client())._prepare_job(job)
    prompt = adapter.build_cmd(prepared, tmp_path)[2]
    assert "以下只读原文" in prompt and "source" in prompt
    assert prompt.index(str(files[0])) < prompt.index(str(files[1]))
    assert "outcome=42" not in prompt


@pytest.mark.parametrize("field", ["attachment_files", "attachment_dir"])
def test_envelope_cannot_supply_native_paths(tmp_path, field):
    host = _native_host(tmp_path, _RecordingClient())
    with pytest.raises(RuntimeError):
        host._prepare_job(_job(attachments=[], **{field: "/untrusted/not-a-real-path"}))


def test_missing_authorization_does_not_forward_an_attachment_path(tmp_path, monkeypatch):
    client = _RecordingClient()
    monkeypatch.setattr(client, "_request", lambda *a, **kw: (403, b""))
    with pytest.raises(RuntimeError, match="attachment download denied"):
        _native_host(tmp_path, client)._prepare_job(_job())
    assert not list(tmp_path.glob("attachments/*/input-*"))


def test_no_files_and_unsupported_executor_do_not_get_a_handoff(tmp_path):
    from pivot_worker import FakeExecutor
    host = _native_host(tmp_path, _RecordingClient())
    job = _job(attachments=[])
    prepared, adapter, files = host._prepare_job(job)
    assert not files and adapter.build_cmd(prepared, tmp_path) == adapter.build_cmd(job, tmp_path)
    host.executors["fake"] = FakeExecutor()
    with pytest.raises(RuntimeError, match="does not support attachment"):
        host._prepare_job(_job(executor="fake"))


def test_coordinator_wake_reports_bound_media_not_private_names_or_handles():
    from types import SimpleNamespace
    from pivot_app.coordinator import context
    from tests.test_turn_priority import Store, task

    store = Store()
    card = task("tsk_11")
    card.model_policy, card.working_state = {}, {}
    card.dispatch_spec = {"attachments": [{**_job()["attachments"][0], "title": "note.txt"}]}
    store.add(card)
    _, data = context(store, SimpleNamespace(role="wake", task_id=card.id, text="", blocks=[]))
    assert data["attachments"] == ["text/plain"]
    assert "note.txt" not in str(data) and "att_" not in str(data)


def _watch_step(monitor, name, tool_input):
    frame = json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": name, "input": tool_input}]}})
    parsed = _parse_frame(frame)
    return monitor.record_output(parsed.summary, parsed.detail, tool_name=parsed.tool_name, step_key=parsed.step_key)


def test_readonly_project_discovery_skips_scope_but_guards_state_and_writes(tmp_path):
    state = tmp_path.resolve() / "state"
    workspace = state / "scratch" / "job_ro"
    project = tmp_path.resolve() / "Tencent" / "QQVipBiz"
    workspace.mkdir(parents=True)
    project.mkdir(parents=True)
    other_att = state / "attachments" / "job_other"
    other_att.mkdir(parents=True)
    monitor = WatchdogMonitor(workspace=str(workspace), allow_readonly_paths=True, protected_roots=(state,))

    assert _watch_step(monitor, "Glob", {"path": str(tmp_path.resolve()), "pattern": "**/QQVipBiz*"}) is None
    assert _watch_step(monitor, "Glob", {"path": str(project), "pattern": "*flip*"}) is None
    assert _watch_step(monitor, "Grep", {"path": str(project), "pattern": "flip"}) is None
    assert _watch_step(monitor, "Read", {"file_path": str(project / "card.ts")}) is None

    assert _watch_step(monitor, "Glob", {"path": str(other_att), "pattern": "*"}) == "watchdog:scope"
    assert monitor.last_scope_reason == "protected_path"
    assert _watch_step(monitor, "Write", {"file_path": str(project / "card.ts"), "content": "x"}) == "watchdog:scope"
    assert monitor.last_scope_reason == "write_outside_workspace"


def test_outside_scope_respects_cooldown_and_distinct_tool_inputs_do_not_loop(tmp_path):
    monitor = WatchdogMonitor(workspace=str(tmp_path.resolve()))
    ext_a = str(tmp_path.resolve().parent / "a.py")
    ext_b = str(tmp_path.resolve().parent / "b.py")
    assert _watch_step(monitor, "Read", {"file_path": ext_a}) == "watchdog:scope"
    assert monitor.last_scope_reason == "outside_workspace"
    assert _watch_step(monitor, "Read", {"file_path": ext_a}) is None
    assert _watch_step(monitor, "Read", {"file_path": ext_b}) == "watchdog:scope"

    loop_watch = WatchdogMonitor(workspace=str(tmp_path.resolve()), allow_readonly_paths=True)
    for idx in range(4):
        assert _watch_step(loop_watch, "Glob", {"path": str(tmp_path.resolve()), "pattern": f"*p{idx}*"}) is None
        assert _watch_step(loop_watch, "Bash", {"command": f"echo {idx}"}) is None
    assert _watch_step(loop_watch, "Glob", {"path": str(tmp_path.resolve()), "pattern": "*same*"}) is None
    for _ in range(3):
        assert _watch_step(loop_watch, "Glob", {"path": str(tmp_path.resolve()), "pattern": "*same*"}) is None
    assert _watch_step(loop_watch, "Glob", {"path": str(tmp_path.resolve()), "pattern": "*same*"}) == "watchdog:repeated_output_loop"

    bash_watch = WatchdogMonitor(workspace=str(tmp_path.resolve()))
    for _ in range(4):
        assert _watch_step(bash_watch, "Bash", {"command": "ls"}) is None
    assert _watch_step(bash_watch, "Bash", {"command": "ls"}) == "watchdog:repeated_output_loop"

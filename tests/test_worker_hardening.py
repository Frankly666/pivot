"""Worker-side kernel hardening: receipt honesty, independent heartbeat, and boundary probes.

Every scenario runs a real child process through FakeExecutor; no real model and no real Worker.
"""

from __future__ import annotations
from tests.coordination_fixture import wait_jobs, with_coordinator, advance

import json
import os
import subprocess
import threading
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from pivot_app import AppSettings, create_app
from pivot_worker import ClaudeCodeExecutor, ExecutorCapabilities, FakeExecutor, WorkerConfig, WorkerHost, WorkerHttpClient, load_toml_executor
from pivot_worker import host as worker_host
from pivot_worker.watchdog import WatchdogMonitor
from pivot_worker.workspace import prepare_workspace
from tests.test_app_router import _await_terminal
from tests.test_worker import _TestClientAdapter

SECRETS = {
    "PIVOT_ADMIN_TOKEN": "leak-admin", "PIVOT_DATABASE_URL": "postgresql://leak", "DATABASE_URL": "postgresql://leak",
    "PIVOT_MAGPIE_TOKEN": "leak-magpie", "PIVOT_MAGPIE_URL": "http://127.0.0.1:3425", "PIVOT_MODEL_CONSOLE_KEY_FILE": "/leak/key",
    "MAGPIE_WEB_KEY": "leak-web", "PIVOT_WORKER_SECRET": "leak-worker", "PGPASSWORD": "leak-pg", "PGHOST": "127.0.0.1",
    "POSTGRES_PASSWORD": "leak-postgres", "PIVOT_ALLOW_EXTERNAL_WRITE": "1",
}
DONE_LINE = "print('{\"kind\":\"completed\",\"summary\":\"已核查 3 个接口，结论：均无异常\",\"headline\":\"核查通过\"}', flush=True)"


class _RecordingClient(WorkerHttpClient):
    """In-memory control plane: records every event and can refuse the run at the Nth event."""

    def __init__(self, refuse_at: int | None = None, refusal: dict[str, Any] | None = None) -> None:
        super().__init__("http://worker.invalid", "w", "s")
        self.events: list[dict[str, Any]] = []
        self.uploaded: list[str] = []
        self.refuse_at, self.refusal = refuse_at, refusal or {"status": "accepted", "cancel": True, "commands": []}

    def send_event(self, event: dict[str, Any], *, lease_token: str) -> dict[str, Any]:
        self.events.append(event)
        if self.refuse_at is not None and len(self.events) >= self.refuse_at:
            return dict(self.refusal)
        return {"status": "accepted", "cancel": False, "commands": []}

    def upload_artifact(self, data: bytes, *, job_id: str, lease_token: str, kind: str, title: str) -> dict[str, Any]:
        import hashlib

        self.uploaded.append(hashlib.sha256(data).hexdigest())
        return {"kind": kind, "uri": "/x", "sha256": self.uploaded[-1], "title": title, "size": len(data)}

    def ensure_plugin_cached(self, name: str, sha256_val: str, bundle_uri: str, cache_root: Path) -> Path | None:
        return None


def _job(access: str = "readonly", **extra: Any) -> dict[str, Any]:
    return {"job_id": "job_probe", "task_id": "tsk_probe", "fencing_token": 1, "lease_token": "lse_x", "access": access, "goal": "g", "plugin": {}, "executor": "probe", **extra}


def _host(tmp_path: Path, client: _RecordingClient, adapter: FakeExecutor, *, beat_s: float = 0.05, silence_s: float = 0.15) -> WorkerHost:
    cfg = WorkerConfig("http://worker.invalid", "w", "s", "probe", {"os": "linux"}, state_dir=tmp_path / "state")
    host = WorkerHost(cfg, client=client, executors={"probe": adapter})
    host.heartbeat_interval_s, host.silence_timeout_s = beat_s, silence_s
    return host


# Children that exit at once: the exact-sequence assertions below must not race the heartbeat thread, which
# is deliberately independent of stdout and fires on its own interval.
_QUIET_BEAT_S = 30.0


def _kinds(client: _RecordingClient) -> list[str]:
    return [e["kind"] for e in client.events]


def _alive(pid: int) -> bool:
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
    except OSError:
        return not Path("/proc").is_dir() and _killable(pid)
    return stat.rsplit(")", 1)[1].split()[0] != "Z"


def _killable(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _probe(out: Path, body: str, receipt: bool = True) -> str:
    """Child program: run `body`, dump its `out` dict as JSON, then print a legal receipt (or nothing)."""
    tail = DONE_LINE if receipt else ""
    return f"import json, os, subprocess, sys\nout = {{}}\n{body}\nopen({str(out)!r}, 'w').write(json.dumps(out))\n{tail}\n"


def _run_probe(tmp_path: Path, script: str, job: dict[str, Any], out: Path) -> dict[str, Any]:
    client = _RecordingClient()
    ack = _host(tmp_path, client, FakeExecutor("probe", mode="script", script=script, capabilities=ExecutorCapabilities(attachments=True))).execute_job(job)
    assert _kinds(client)[-1] == "completed", _kinds(client)
    assert ack["status"] == "accepted"
    return json.loads(out.read_text(encoding="utf-8"))


# ------------------------------------------------------------------ H2 · receipts
def test_h2_parsers_never_fabricate_completion(tmp_path: Path):
    claude = ClaudeCodeExecutor()
    assert list(claude.parse(iter([]))) == []
    assert [p.kind for p in claude.parse(iter(['{"type":"assistant","message":{"content":[{"type":"text","text":"hi"}]}}']))] == ["progress"]
    assert [p.kind for p in claude.parse(iter(['{"type":"result","result":"查了 A，结论 X"}']))] == ["completed"]
    assert [p.kind for p in claude.parse(iter(['{"type":"result","result":"boom","is_error":true}']))] == ["terminal_failure"]
    assert list(claude.parse(iter(['{"type":"result"}']))) == []
    assert "返工要求" in claude.build_cmd({"goal": "g", "rework_note": "补单测"}, tmp_path)[2]
    assert "返工要求" not in claude.build_cmd({"goal": "g", "rework_note": None}, tmp_path)[2]

    toml = load_toml_executor(_write_toml(tmp_path))
    assert list(toml.parse(iter([]))) == []
    assert [p.kind for p in toml.parse(iter(["working"]))] == ["progress"]
    assert [p.kind for p in toml.parse(iter(["working", '{"kind":"completed","summary":"查了 A，结论 X"}']))] == ["progress", "completed"]
    assert [p.kind for p in toml.parse(iter(['{"kind":"progress","summary":"x"}']))] == ["progress"]


def _write_toml(tmp_path: Path) -> Path:
    path = tmp_path / "executor.toml"
    path.write_text('name="probe-cli"\nbinary="/bin/true"\ncapabilities=["stream"]\n', encoding="utf-8")
    return path


def test_h2_empty_or_progress_only_eof_is_never_completed(tmp_path: Path):
    client = _RecordingClient()
    _host(tmp_path, client, FakeExecutor("probe", mode="empty"), beat_s=_QUIET_BEAT_S).execute_job(_job())
    assert _kinds(client) == ["terminal_failure"], _kinds(client)

    client = _RecordingClient()
    _host(tmp_path, client, FakeExecutor("probe", mode="progress_only"), beat_s=_QUIET_BEAT_S).execute_job(_job())
    assert _kinds(client) == ["progress", "terminal_failure"], _kinds(client)

    client = _RecordingClient()
    _host(tmp_path, client, FakeExecutor("probe", mode="loop"), beat_s=_QUIET_BEAT_S).execute_job(_job())
    assert _kinds(client)[-1] == "terminal_failure" and "completed" not in _kinds(client)
    assert any(e["summary"] == "watchdog:repeated_output_loop" for e in client.events), _kinds(client)


def test_h2_nonzero_exit_turns_a_completion_receipt_into_failure(tmp_path: Path):
    client = _RecordingClient()
    _host(tmp_path, client, FakeExecutor("probe", mode="nonzero"), beat_s=_QUIET_BEAT_S).execute_job(_job(), extra_artifacts=[("report", "r.txt", b"x")])
    assert _kinds(client) == ["transient_error"], _kinds(client)
    assert client.uploaded == [], "artifacts must not be uploaded before the exit code is verified"


def test_h2_exit_zero_with_legal_receipt_uploads_then_completes(tmp_path: Path):
    client = _RecordingClient()
    ack = _host(tmp_path, client, FakeExecutor("probe", mode="complete"), beat_s=_QUIET_BEAT_S).execute_job(_job(), extra_artifacts=[("report", "r.txt", b"x")])
    assert _kinds(client) == ["completed"] and ack["status"] == "accepted"
    assert client.events[0]["artifacts"][0]["sha256"] == client.uploaded[0]

    client = _RecordingClient()
    _host(tmp_path, client, FakeExecutor("probe", mode="blocked"), beat_s=_QUIET_BEAT_S).execute_job(_job())
    assert _kinds(client) == ["blocked"] and client.events[0]["question"] == "请确认环境?"


# ------------------------------------------------------------------ H2 · heartbeat / watchdog / cancel
def _silent_child(tmp_path: Path, sleep_s: float = 60.0) -> tuple[FakeExecutor, Path]:
    pid_file = tmp_path / "child.pid"
    script = f"import os, time\nopen({str(pid_file)!r}, 'w').write(str(os.getpid()))\ntime.sleep({sleep_s!r})\n"
    return FakeExecutor("probe", mode="script", script=script, sleep_s=sleep_s), pid_file


def test_h2_heartbeat_and_watchdog_do_not_depend_on_stdout(tmp_path: Path):
    adapter, pid_file = _silent_child(tmp_path)
    client = _RecordingClient(refuse_at=4, refusal={"status": "rejected_terminal", "cancel": False, "commands": []})
    ack = _host(tmp_path, client, adapter).execute_job(_job())
    kinds = _kinds(client)
    assert kinds[0] == "heartbeat", kinds  # the child never wrote a single byte
    assert "watchdog:silence_timeout" in [e["summary"] for e in client.events], kinds
    assert set(kinds) == {"heartbeat", "progress"}, kinds  # watchdog only signals; nothing closes the job
    assert ack["status"] == "rejected_terminal" and not _alive(int(pid_file.read_text()))


@pytest.mark.parametrize("lose_lease_at", [None, "upload", "repair"])
def test_h2_delivery_renews_lease_and_stops_after_refusal(tmp_path, monkeypatch, lose_lease_at):
    delivering, renewed, refused = threading.Event(), threading.Event(), threading.Event()
    tick = worker_host._Heartbeat._tick

    def observe_tick(beat):
        kept = tick(beat)
        if not kept:
            refused.set()
        return kept

    monkeypatch.setattr(worker_host._Heartbeat, "_tick", observe_tick)
    monkeypatch.setattr(WatchdogMonitor, "check_silence",
                        lambda _self: "watchdog:silence_timeout" if delivering.is_set() else None)

    class GatedClient(_RecordingClient):
        def send_event(self, event, *, lease_token):
            ack = super().send_event(event, lease_token=lease_token)
            if event["kind"] == "heartbeat" and delivering.is_set():
                if lose_lease_at:
                    return {"status": "rejected_stale_fencing", "cancel": False, "commands": []}
                renewed.set()
            if event["kind"] == "completed" and lose_lease_at == "repair":
                delivering.set()
                assert refused.wait(5), "receipt repair must notice a lost lease"
                return {"status": "rejected_receipt", "reason": "empty_or_placeholder_conclusion"}
            return ack

        def upload_artifact(self, *args, **kwargs):
            if not self.uploaded and lose_lease_at != "repair":
                delivering.set()
                signal = refused if lose_lease_at else renewed
                assert signal.wait(5), "lease renewal stopped before the report was delivered"
            return super().upload_artifact(*args, **kwargs)

    client = GatedClient()
    host = _host(tmp_path, client, FakeExecutor("probe", mode="complete"))
    ack = host.execute_job(_job(), extra_artifacts=[("report", "one.md", b"one"), ("report", "two.md", b"two")])

    assert "heartbeat" in _kinds(client)
    assert not any(e["summary"].startswith("watchdog:") for e in client.events)
    assert _kinds(client).count("completed") == (0 if lose_lease_at == "upload" else 1)
    assert not any(e["kind"] == "terminal_failure" for e in client.events)
    if lose_lease_at == "upload":
        assert len(client.uploaded) == 1  # the in-flight upload may finish, but nothing new is sent
    else:
        assert len(client.uploaded) >= 2
    assert ack["status"] == ("rejected_stale_fencing" if lose_lease_at else "accepted")


def test_h2_delivery_does_not_renew_past_job_deadline(monkeypatch):
    now, sends = [100.0], []
    monkeypatch.setattr(worker_host, "monotonic", lambda: now[0])

    def send(kind, *_):
        sends.append(kind)
        return {"status": "accepted"}

    watchdog = WatchdogMonitor(started=90.0, limit_s=20)
    proc = SimpleNamespace(poll=lambda: 0)
    beat = worker_host._Heartbeat(send, FakeExecutor("probe"), proc, watchdog, 1, threading.Lock())
    beat.begin_delivery()
    assert beat._tick() and sends == ["heartbeat"]
    assert beat.delivery_refusal() is None
    now[0] = 110.0
    assert not beat._tick() and sends == ["heartbeat"]
    assert beat.delivery_refusal() is None  # Stop renewing, but let the ledger judge outstanding receipts.


def test_h2_delivery_keeps_lease_until_process_is_reaped(tmp_path, monkeypatch):
    reaping, renewed = threading.Event(), threading.Event()
    original = worker_host._reap

    def delayed_reap(proc, adapter):
        reaping.set()
        assert renewed.wait(5), "lease renewal stopped before reaping"
        return original(proc, adapter)

    class Client(_RecordingClient):
        def send_event(self, event, *, lease_token):
            ack = super().send_event(event, lease_token=lease_token)
            if event["kind"] == "heartbeat" and reaping.is_set():
                assert lease_token == "lse_x" and event["fencing_token"] == 1
                renewed.set()
            return ack

    monkeypatch.setattr(worker_host, "_reap", delayed_reap)
    client = Client()
    host = _host(tmp_path, client, FakeExecutor("probe", mode="complete"))
    ack = host.execute_job(_job())
    assert renewed.is_set() and ack["status"] == "accepted"
    assert _kinds(client).count("completed") == 1


def test_h2_delivery_acceptance_wins_over_later_heartbeat_rejection(tmp_path, monkeypatch):
    accepted, refused = threading.Event(), threading.Event()
    observed = []
    tick = worker_host._Heartbeat._tick

    def observe_tick(beat):
        kept = tick(beat)
        if not kept and beat.halt.is_set():
            observed.append(beat.refusal["status"])
            refused.set()
        return kept

    class Client(_RecordingClient):
        def send_event(self, event, *, lease_token):
            ack = super().send_event(event, lease_token=lease_token)
            if event["kind"] == "completed":
                # The ledger has accepted completion, but its reply is still in flight.
                accepted.set()
                assert refused.wait(5), "expected a heartbeat rejection before consuming the accepted receipt"
            elif event["kind"] == "heartbeat" and accepted.is_set():
                return {"status": "rejected_terminal", "cancel": False, "commands": []}
            return ack

    monkeypatch.setattr(worker_host._Heartbeat, "_tick", observe_tick)
    client = Client()
    host = _host(tmp_path, client, FakeExecutor("probe", mode="complete"))
    ack = host.execute_job(_job(), extra_artifacts=[("report", "evidence.md", b"evidence")])
    assert observed == ["rejected_terminal"]
    assert ack["status"] == "accepted"
    assert _kinds(client).count("completed") == 1
    assert not {"transient_error", "terminal_failure"} & set(_kinds(client))


def test_h2_cancel_during_silence_kills_the_child_promptly(tmp_path: Path):
    adapter, pid_file = _silent_child(tmp_path)
    client = _RecordingClient(refuse_at=1)
    started = time.monotonic()
    ack = _host(tmp_path, client, adapter).execute_job(_job())
    assert time.monotonic() - started < 5.0
    assert ack["cancel"] is True and _kinds(client) == ["heartbeat"]
    assert not _alive(int(pid_file.read_text()))


def _talking_child(tmp_path: Path) -> tuple[FakeExecutor, Path]:
    """Emits one progress line, then stays alive without further output."""
    pid_file = tmp_path / "child.pid"
    # Once progress is visible the parent may terminate the process immediately.
    script = (f"import os, time\nwith open({str(pid_file)!r}, 'w') as f: f.write(str(os.getpid()))\n"
              "print('{\"kind\":\"progress\",\"summary\":\"working\"}', flush=True)\ntime.sleep(60)\n")
    return FakeExecutor("probe", mode="script", script=script), pid_file


def test_h2_cancel_on_progress_kills_the_child_promptly(tmp_path: Path):
    adapter, pid_file = _talking_child(tmp_path)
    client = _RecordingClient(refuse_at=1)
    ack = _host(tmp_path, client, adapter).execute_job(_job())
    kinds = _kinds(client)  # a heartbeat may race with the progress refusal; the first event is the progress
    assert ack["cancel"] is True and kinds[0] == "progress" and "completed" not in kinds, kinds
    assert not _alive(int(pid_file.read_text()))


# ------------------------------------------------------------------ H4 · boundary probes
def test_h4_child_environment_has_no_control_plane_or_magpie_secrets(tmp_path: Path):
    out = tmp_path / "env.json"
    script = _probe(out, "out['keys'] = sorted(os.environ)\nout['allow'] = os.environ.get('PIVOT_ALLOW_EXTERNAL_WRITE')\nout['path0'] = os.environ['PATH'].split(':')[0]\nout['cfg'] = os.environ['CLAUDE_CONFIG_DIR']")
    os.environ.update(SECRETS)
    try:
        got = _run_probe(tmp_path, script, _job(), out)
    finally:
        for key in SECRETS:
            os.environ.pop(key, None)
    leaked = [k for k in got["keys"] if k in SECRETS and k != "PIVOT_ALLOW_EXTERNAL_WRITE"]
    assert leaked == [], leaked
    assert not [k for k in got["keys"] if k.startswith(("PIVOT_", "MAGPIE_", "POSTGRES_")) and k != "PIVOT_ALLOW_EXTERNAL_WRITE"]
    assert got["allow"] == "0"  # the host decides this per job; a preset value in the parent never leaks
    assert got["path0"] == str(tmp_path / "state" / "guard_bin") and got["cfg"] == str(tmp_path / "state" / "configs" / "job_probe")


def test_h4_unapproved_external_write_is_blocked(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=x", "-c", "user.email=x@y", "commit", "-q", "--allow-empty", "-m", "init"], check=True)
    subprocess.run(["git", "-C", str(repo), "remote", "add", "origin", "https://example.invalid/r.git"], check=True)
    out = tmp_path / "ext.json"
    body = (
        "run = lambda *a: subprocess.run(a, capture_output=True, text=True).returncode\n"
        "out['gh'] = run('gh', 'pr', 'create')\nout['glab'] = run('glab', 'mr', 'create')\n"
        "out['pushurl'] = subprocess.run(['git', 'remote', 'get-url', '--push', 'origin'], capture_output=True, text=True).stdout.strip()\n"
        "out['push'] = run('git', 'push', 'origin', 'HEAD')\n"
    )
    got = _run_probe(tmp_path, _probe(out, body), _job("worktree", repo={"path": str(repo)}), out)
    assert got["gh"] == 126 and got["glab"] == 126, got
    assert got["pushurl"] == "disabled://blocked-by-pivot-worker-boundary-guard" and got["push"] != 0, got
    # code approval only lifts the switch for external jobs; the write itself is still not performed here
    ok = tmp_path / "ok.json"
    assert _run_probe(tmp_path, _probe(ok, "out['allow'] = os.environ['PIVOT_ALLOW_EXTERNAL_WRITE']\n"), _job("external"), ok)["allow"] == "1"


def test_h4_child_sees_its_own_workspace_and_readonly_attachment(database: str, tmp_path: Path):
    root = Path(__file__).resolve().parents[1]
    settings = replace(AppSettings.from_env(root_dir=root, database_url=database), use_fake_router=True, artifacts_dir=tmp_path / "arts", attachments_dir=tmp_path / "priv")
    state = tmp_path / "state"
    out = tmp_path / "iso.json"
    body = (
        f"att = '__ATTACHMENT_DIR__'\nout['cwd'] = os.getcwd()\nout['own'] = open(os.path.join(att, 'input-1.txt')).read()\n"
        "try:\n    open(os.path.join(att, 'input-1.txt'), 'a').write('x'); out['own_writable'] = True\nexcept OSError:\n    out['own_writable'] = False\n"
        f"other = {str(state / 'attachments' / 'job_other' / 'input-1.txt')!r}\n"
        "try:\n    out['other_attachment'] = open(other).read()\nexcept OSError:\n    out['other_attachment'] = None\n"
        f"try:\n    out['other_workspace'] = open({str(state / 'scratch' / 'job_other' / 'secret.txt')!r}).read()\nexcept OSError:\n    out['other_workspace'] = None\n"
    )
    with TestClient(create_app(settings)) as cli:
        item = cli.post("/api/v1/user/attachments", content=b"ATTACHMENT_BODY", headers={"X-Attachment-Name": "note.txt"}).json()
        cli.post("/api/v1/user/messages", json={"client_message_id": "wh_att", "text": "调研并读取资料", "attachments": [{"handle": item["handle"]}]}).raise_for_status()
        _await_terminal(cli, "wh_att")
        wait_jobs(cli)
        jc = cli.post("/api/v1/admin/join-codes", json={"ttl_s": 300, "uses": 2}, headers={"X-Admin-Token": settings.admin_token}).json()["join_code"]
        adapter_cli = _TestClientAdapter(cli)
        wid, sec = adapter_cli.enroll(jc, "wh-worker", {"os": "linux"}, 1)
        job = adapter_cli.claim(1, {"os": "linux"}, [{"name": "claude-code", "version": "fake-1.0", "attachment_input": True}])
        assert job is not None
        prepare_workspace({"job_id": "job_other", "access": "readonly"}, state)
        (state / "scratch" / "job_other" / "secret.txt").write_text("OTHER_JOB_SECRET", encoding="utf-8")
        other_att = state / "attachments" / "job_other"
        other_att.mkdir(parents=True)
        (other_att / "input-1.txt").write_text("OTHER_ATTACHMENT", encoding="utf-8")
        (other_att / "input-1.txt").chmod(0o400)
        other_att.chmod(0o700)
        host = WorkerHost(WorkerConfig("http://testserver", wid, sec, "wh-worker", {"os": "linux"}, state_dir=state), client=adapter_cli,
                          executors={"claude-code": FakeExecutor("claude-code", mode="script", script=_probe(out, body), capabilities=ExecutorCapabilities(attachments=True))})
        ack = host.execute_job(job, extra_artifacts=[("report", "r.txt", b"report-bytes")])
        wait_jobs(cli, state="done")
    assert ack["status"] == "accepted"
    assert cli.get(f"/api/v1/user/tasks/{job['task_id']}").json()["task"]["state"] == "done"
    got = json.loads(out.read_text(encoding="utf-8"))
    assert got["cwd"] == str(state / "scratch" / job["job_id"]) and got["own"] == "ATTACHMENT_BODY"
    att_dir = state / "attachments" / job["job_id"]
    assert (att_dir / "input-1.txt").stat().st_mode & 0o222 == 0 and att_dir.stat().st_mode & 0o777 == 0o700
    # No process-level isolation exists yet: these two record what the child can actually reach today.
    # Permission bits are the only protection, so a root executor can still write; fix isolation, then flip both.
    assert got["own_writable"] is (os.geteuid() == 0)
    assert got["other_attachment"] == "OTHER_ATTACHMENT" and got["other_workspace"] == "OTHER_JOB_SECRET"

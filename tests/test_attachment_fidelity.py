"""Same title, distinct messages. Real HTTP/PG/WorkerHost with a deterministic child."""
import hashlib
import json
import sys

import pytest
from fastapi.testclient import TestClient

from pivot_ai import StreamEvent
from pivot_app import create_app
from pivot_ledger import schema as S
from pivot_worker import ClaudeCodeExecutor, ExecutorCapabilities, FakeExecutor, WorkerConfig, WorkerHost
from pivot_worker.attachments import download_attachment, materialize_attachments
from tests.test_app_router import _await_terminal
from tests.test_composer import _settings, _upload
from tests.test_worker import _TestClientAdapter


class _ReadFile(ClaudeCodeExecutor):
    def probe(self):
        return FakeExecutor(self.name, capabilities=ExecutorCapabilities(attachments=True)).probe()

    def build_cmd(self, job, workspace, **kwargs):
        return [sys.executable, "-c", """
import json, sys
from pathlib import Path
text = (Path(sys.argv[1]) / "input-1.txt").read_text()
print(json.dumps({"type": "result", "result": "标记：" + text, "is_error": False}))
""", job["attachment_dir"]]


def test_distinct_cards_with_same_filename_and_repeated_materialization(database, tmp_path):
    continuation = None

    async def dispatch(*_):
        decision = {"kind": "dispatch", "plugin": "research", "goal": "读取附件标记", "title": "核对标记"}
        if continuation:
            decision["continue_task"] = continuation
        yield StreamEvent(kind="text_delta", text=json.dumps(decision))
        yield StreamEvent(kind="message_end")

    app = create_app(_settings(database, tmp_path), stream_fn=dispatch)
    with TestClient(app) as cli:
        client = _TestClientAdapter(cli)
        labels = {"os": "linux", "git": "1"}
        wid, sec = client.enroll(app.state.ledger.create_join_code(), "test-worker", labels, 2)
        root = tmp_path / "worker"
        host = WorkerHost(WorkerConfig("http://testserver", wid, sec, "test-worker", labels, state_dir=root),
                          client=client, executors={"claude-code": _ReadFile()})
        cards = {}
        for cid, marker in (("att-1", "C1A2"), ("att-2", "D7E9")):
            handle = _upload(cli, marker, "note.txt")["handle"]
            payload = {"client_message_id": cid, "text": "核对本文件", "attachments": [{"handle": handle}]}
            assert cli.post("/api/v1/user/messages", json={**payload, "channel": "wecom", "peer_id": "other"}).status_code == 422
            receipt = cli.post("/api/v1/user/messages", json=payload).json()
            _await_terminal(cli, cid)
            with app.state.ledger.readonly() as db:
                task = db.query(S.Task).filter_by(created_by_turn=receipt["turn_id"]).one()
                assert task.session_id == receipt["session_id"] == "user:primary"
                cards[task.id] = handle, marker
        assert len(cards) == 2 and len({h for h, _ in cards.values()}) == 2
        jobs = [host._claim(0), host._claim(0)]
        assert {job["task_id"] for job in jobs} == cards.keys()
        for job in reversed(jobs):
            task_id = job["task_id"]
            handle, marker = cards[task_id]
            assert job["attachments"][0]["handle"] == handle
            other = next(h for h, _ in cards.values() if h != handle)
            with pytest.raises(RuntimeError, match="403"):
                download_attachment(client, other, job)
            path = materialize_attachments(client, job, root) / "input-1.txt"
            assert path.read_text() == marker and path.stat().st_mode & 0o777 == 0o400
            # A retry sees the previous attempt's 0400 input. Never truncate it.
            assert host.execute_job(job)["status"] == "accepted"
            card = cli.get(f"/api/v1/user/tasks/{task_id}").json()["task"]
            assert card["id"] == task_id and card["state"] == "done"
            ref, = card["artifacts"]
            data = cli.get(ref["uri"]).content
            assert hashlib.sha256(data).hexdigest() == ref["sha256"]
            assert data.decode().strip() == "标记：" + marker
            with pytest.raises(RuntimeError, match="403"):
                download_attachment(client, handle, job)

        continuation = jobs[0]["task_id"]
        original, marker = cards[continuation]
        replacement = _upload(cli, "OTHER", "note.txt")["handle"]
        payload = {"text": "继续本卡，核对标记", "task_ref": continuation}
        cli.post("/api/v1/user/messages", json={**payload, "client_message_id": "replace",
                 "attachments": [{"handle": replacement}]}).raise_for_status()
        snap = _await_terminal(cli, "replace")
        assert any(m["role"] == "assistant" and "不能更换原附件" in m["text"] for m in snap["messages"])
        assert host._claim(0) is None

        cli.post("/api/v1/user/messages", json={**payload, "client_message_id": "continue"}).raise_for_status()
        _await_terminal(cli, "continue")
        assert client.claim(1, labels, [{"name": "claude-code"}]) is None
        resumed = host._claim(0)
        assert resumed["task_id"] == continuation and resumed["iteration"] == 2
        assert resumed["attachments"][0]["handle"] == original
        assert download_attachment(client, original, resumed) == marker.encode()
        with pytest.raises(RuntimeError, match="403"):
            download_attachment(client, replacement, resumed)

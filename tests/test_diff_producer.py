"""Diff producer: tool_use → WorkerEventDetail path/+N/−M → get_task EventView."""

from __future__ import annotations

import json

from pivot_ledger import Ledger, TaskSpec, WorkerEventKind, WorkerEventV2
from pivot_ledger.types import utcnow
from pivot_ledger.views import get_task
from pivot_worker.executors import ClaudeCodeExecutor, line_diff_counts, tool_diff_fields, tool_progress


def _enroll(ledger: Ledger) -> str:
    code = ledger.create_join_code(ttl_s=300, uses=5)
    cred = ledger.enroll(code, "w-diff", {"os": "linux", "git": "1", "executor:claude-code": "fake-1.0"}, 2)
    return cred.worker_id


def test_line_diff_counts_edit_hunk():
    old = "a\nb\nc\n"
    new = "a\nB\nc\nd\n"
    add, dele = line_diff_counts(old, new)
    assert add == 2  # B and d (replace b→B counts as +1/−1, plus insert d)
    assert dele == 1


def test_tool_diff_fields_edit_and_write_and_read():
    edit = tool_diff_fields(
        "Edit",
        {"file_path": "/repo/src/app.ts", "old_string": "const a = 1\n", "new_string": "const a = 1\nconst b = 2\n"},
    )
    assert edit["path"] == "/repo/src/app.ts"
    assert edit["additions"] == 1
    assert edit["deletions"] == 0

    write = tool_diff_fields("Write", {"file_path": "notes.md", "content": "one\ntwo\nthree\n"})
    assert write["path"] == "notes.md"
    assert write["additions"] == 3
    assert "deletions" not in write  # unknown without prior body

    read = tool_diff_fields("Read", {"file_path": "notes.md"})
    assert read == {"path": "notes.md"}


def test_tool_progress_detail_carries_diffstat():
    out = tool_progress("Edit", {"file_path": "x.py", "old_string": "a\n", "new_string": "a\nb\n"})
    assert out.kind == "progress"
    assert out.detail["path"] == "x.py"
    assert out.detail["additions"] == 1
    assert out.detail["deletions"] == 0
    assert "修改" in out.summary


def test_claude_parse_emits_structured_diff_on_tool_use():
    line = json.dumps(
        {
            "type": "assistant",
            "message": {
                "content": [
                    {
                        "type": "tool_use",
                        "name": "Edit",
                        "input": {
                            "file_path": "src/main.ts",
                            "old_string": "export const x = 1\n",
                            "new_string": "export const x = 2\nexport const y = 3\n",
                        },
                    }
                ]
            },
        }
    )
    parsed = list(ClaudeCodeExecutor().parse(iter([line])))
    assert len(parsed) == 1
    detail = parsed[0].detail
    assert detail["path"] == "src/main.ts"
    assert detail["additions"] == 2
    assert detail["deletions"] == 1


def test_producer_ingest_round_trip_get_task(database: str):
    ledger = Ledger(database)
    try:
        wid = _enroll(ledger)
        pin = {"key": "fixture", "base_sha": "a" * 40}
        task = ledger.create_task("k_diff", TaskSpec(title="改文件", goal="编辑源码", plugin="research", access="worktree", repo="fixture", repo_pin=pin))
        claim = ledger.claim_job(wid, 1, pinned_repos={"fixture": pin["base_sha"]})
        assert claim.job_id and claim.lease_token
        fencing = claim.envelope["fencing_token"]
        detail = {
            "headline": "修改 src/app.ts",
            "points": [],
            "risks": [],
            "path": "src/app.ts",
            "additions": 12,
            "deletions": 3,
        }
        ev = WorkerEventV2(
            event_id="evt_diff_live_1",
            job_id=claim.job_id,
            fencing_token=fencing,
            kind=WorkerEventKind.PROGRESS,
            occurred_at=utcnow(),
            summary="修改 src/app.ts",
            detail=detail,
            lease_token=claim.lease_token,
        )
        assert ledger.ingest_event(wid, ev).status == "accepted"
        with ledger.readonly() as db:
            view = get_task(db, task.id)
        assert view is not None
        match = next(e for e in view["events"] if e["id"] == "evt_diff_live_1")
        assert match["path"] == "src/app.ts"
        assert match["additions"] == 12
        assert match["deletions"] == 3
    finally:
        ledger.dispose()

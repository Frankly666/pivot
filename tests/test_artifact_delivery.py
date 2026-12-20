"""The URL on a task is usable only by its session and only for the registered bytes."""
from dataclasses import replace
from hashlib import sha256

from fastapi.testclient import TestClient
from sqlalchemy import event

from pivot_app import AppSettings, create_app
from pivot_ledger import TaskSpec, schema as S

API = "/api/v1/user"


def test_artifact_delivery(database, tmp_path):
    store = tmp_path / "persistent"
    store.mkdir()
    payload = "已完成的跨版本报告".encode()
    digest = sha256(payload).hexdigest()
    uri = f"{API}/artifacts/{digest}"
    cfg = replace(AppSettings.from_env(database_url=database), artifacts_dir=store)
    app = create_app(cfg)
    ledger = app.state.ledger
    try:
        task = ledger.create_task("report", TaskSpec("检查报告", "核对原文", "research"))
        with ledger._tx() as db:
            db.get(S.Task, task.id).artifacts = [
                {"kind": "report", "sha256": digest, "uri": uri, "title": "任务报告", "size": len(payload)}
            ]
        # No background model, coordinator or schedule loop needed for a read.
        client = TestClient(app)
        card = client.get(f"{API}/tasks/{task.id}").raise_for_status().json()["task"]
        assert card["artifacts"][0]["uri"] == uri
        assert client.get(uri).status_code == 404
        other = tmp_path / "other"
        other.write_bytes(payload)
        blob = store / digest
        blob.symlink_to(other)
        assert client.get(uri).status_code == 404
        blob.unlink()
        blob.write_bytes(b"damaged")
        assert client.get(uri).status_code == 404
        blob.write_bytes(payload)
        assert client.get(uri, params={"channel": "im", "peer_id": "different"}).status_code == 404
        alien = sha256(b"private").hexdigest()
        (store / alien).write_bytes(b"private")
        assert client.get(f"{API}/artifacts/{alien}").status_code == 404
        queries = []
        event.listen(ledger._engine, "before_cursor_execute", lambda _c, _cur, sql, *_: queries.append(sql))
        assert client.get(f"{API}/artifacts/{digest.upper()}").status_code == 404
        assert client.get(f"{API}/artifacts/{digest[:-1]}").status_code == 404
        assert not queries
        result = client.get(uri)
        assert result.status_code == 200 and result.content == payload
        assert "no-store" in result.headers["cache-control"]
        assert len(queries) == 1 and "@>" in queries[0] and "EXISTS" in queries[0]
        part = client.get(uri, headers={"Range": "bytes=0-4"})
        assert part.status_code == 206 and part.content == payload[:5]
    finally:
        ledger.dispose()

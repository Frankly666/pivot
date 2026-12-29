"""Registry v1, isolated marketplace state and Daily dialogue integration."""
from __future__ import annotations

import importlib.util
import json
import secrets
import socket
import tempfile
import threading
import uuid
from contextlib import contextmanager
from dataclasses import replace
from http.client import HTTPResponse
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import yaml
from fastapi.testclient import TestClient
from sqlalchemy import JSON, MetaData, create_engine

from pivot_app import create_app
from pivot_app.daily_capabilities import build_daily_skill_prompt, daily_capability_tools
from pivot_app.daily_codex import _is_forbidden_path
from pivot_app.marketplace import MARKETPLACE_SOURCE_NS, _fetch_http_source, build_marketplace_snapshot, invalidate_source_cache
from pivot_app.marketplace_builtin import BUILTIN_MARKETPLACE_ITEMS
from pivot_app.marketplace_plugins import user_plugins_root, writable_state_root
from pivot_app.marketplace_publish import (
    discover_local_skills, get_source_token, has_source_token, http_request_public, hub_base_url,
    marketplace_tokens_path, package_asset_for_publish, publish_to_source, unpublish_from_source,
)
from pivot_app.plugin.loader import validate_plugin_dir
from pivot_ledger import LedgerError, schema as S
from pivot_loop import ToolCtx
from tests.test_daily_codex import _tool_stream, _wait_done
from tests.test_walker_takeover import _settings

API = "/api/v1/user"
MP = f"{API}/marketplace"
ROOT = Path(__file__).resolve().parents[1]
HUB = ROOT / "deploy/market-hub"
SKILL = (ROOT / "plugins/research/skills/research/SKILL.md").read_text(encoding="utf-8")
MANIFEST = (ROOT / "plugins/research/plugin.yaml").read_text(encoding="utf-8")
PUBLIC = "https://1.1.1.1/registry"


@pytest.fixture
def hub():
    spec = importlib.util.spec_from_file_location("market_hub", HUB / "server.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _plugin(slug="team-research"):
    return {"kind": "plugin", "slug": slug, "plugin_yaml": MANIFEST.replace("name: research", f"name: {slug}"),
            "files": {"skills/research/SKILL.md": SKILL}}


def _exchange(handler, request):
    """Exercise real HTTP parsing on connected sockets without requiring a listening port."""
    path = request.url.raw_path.removeprefix(b"/registry")
    line = request.method.encode() + b" " + path + b" HTTP/1.1\r\n"
    headers = b"".join(k + b": " + v + b"\r\n" for k, v in request.headers.raw)
    client, peer = socket.socketpair()
    with client, peer, ThreadingHTTPServer(("127.0.0.1", 0), handler, bind_and_activate=False) as server:
        client.settimeout(5)
        server.process_request(peer, ("127.0.0.1", 0))
        client.sendall(line + headers + b"\r\n" + request.content)
        with HTTPResponse(client) as response:
            response.begin()
            return httpx.Response(response.status, headers=response.getheaders(), content=response.read())


def _transport(hub, folder, key):
    handler = hub.make_handler(folder, "Team", PUBLIC, publish_token=key)
    return httpx.MockTransport(lambda request: _exchange(handler, request))


@contextmanager
def _tcp_client(hub, folder, key):
    handler = hub.make_handler(folder, "Team", PUBLIC, publish_token=key)
    try:
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    except PermissionError:
        pytest.skip("Host policy denied TCP loopback binding. Socket-pair HTTP coverage runs separately.")
    with server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with httpx.Client(base_url=f"http://127.0.0.1:{server.server_port}", trust_env=False) as client:
                yield client
        finally:
            server.shutdown()
            thread.join(5)


def _check_writes(client, folder, hub, key):
    auth = {"Authorization": f"Bearer {key}"}
    skill = {"kind": "skill", "slug": "research", "content": SKILL, "name": "只读调研"}
    mcp = {"kind": "mcp", "slug": "math", "mcpServers": {"math": {"type": "stdio", "command": "python3"}}}
    previous = client.get("/v1/index.json")
    assert previous.json()["items"] == []
    assert client.get("/v1/index.json", headers={"If-None-Match": previous.headers["etag"]}).status_code == 304
    for index, (payload, filename) in enumerate([(skill, "SKILL.md"), (mcp, "manifest.json"), (_plugin(), "plugin.yaml")], 1):
        kind, slug = payload["kind"], payload["slug"]
        response = client.post("/v1/publish", headers=auth, json=payload)
        assert response.status_code == 201 and response.json()["ok"]
        item = response.json()["item"]
        current = client.get("/v1/index.json", headers={"If-None-Match": previous.headers["etag"]})
        assert current.status_code == 200 and item in current.json()["items"] and len(current.json()["items"]) == index
        assert key not in current.text and "install_count" not in item
        assert client.get(f"/v1/items/{slug}").json() == item
        assert client.get(f"/v1/search?kind={kind}").json()["items"] == [item]
        raw = client.get(f"/v1/raw/{kind}/{slug}/{filename}")
        assert raw.status_code == 200
        assert client.get(f"/v1/raw/{kind}/{slug}/.meta/{kind}/{slug}.json").status_code == 400
        if kind == "plugin":
            assert hub._load_yaml(raw.text) == yaml.safe_load(raw.text) == yaml.safe_load(payload["plugin_yaml"])
            assert validate_plugin_dir(folder / "plugins" / slug)[1] == []
            assert client.get(f"/v1/raw/plugin/{slug}/skills/research/SKILL.md").text == SKILL
        elif kind == "skill":
            assert raw.text == SKILL and item["name"] == skill["name"]
        else:
            assert raw.json()["mcp"] == mcp["mcpServers"] and raw.json()["env_keys"] == []
        previous = current
    for row in previous.json()["items"]:
        kind, slug = row["kind"], row["slug"]
        path = f"/v1/items/{kind}/{slug}"
        deleted = client.delete(path, headers=auth)
        assert deleted.status_code == 200 and deleted.json() == {"ok": True, "kind": kind, "slug": slug, "deleted": True}
        assert not (folder / ".meta" / kind / f"{slug}.json").exists()
        assert row not in client.get("/v1/index.json").json()["items"]
        assert not client.delete(path, headers=auth).json()["deleted"]
    assert client.get("/v1/health").json()["items"] == 0


@pytest.mark.parametrize("tcp", [False, True], ids=["socketpair", "tcp"])
def test_registry_http(hub, tmp_path, tcp):
    assert hub.get_catalog(HUB / "seed_catalog", "Team", PUBLIC)[0]["items"] == []
    key = secrets.token_hex()
    with (_tcp_client(hub, tmp_path, key) if tcp else httpx.Client(
            base_url=PUBLIC, transport=_transport(hub, tmp_path, key))) as client:
        assert client.get("/").json()["items"] == client.get("/v1/health").json()["items"] == 0
        headers = client.options("/v1/publish").headers
        assert headers["access-control-allow-methods"] == "GET, POST, DELETE, OPTIONS"
        assert headers["access-control-allow-headers"] == "Authorization, Content-Type"
        _check_writes(client, tmp_path, hub, key)


def test_hub_replacement_rolls_back_both_files(hub, tmp_path):
    def reject(*args):
        raise ValueError("cannot read newly written entry")

    store = hub.store
    original = dict(kind="skill", slug="research", content=SKILL, name="original")
    store.change(tmp_path, *store.package(original))
    with pytest.raises(ValueError, match="cannot read"):
        store.change(tmp_path, *store.package(original | {"content": SKILL * 2, "name": "changed"}), read_item=reject)
    row = hub.get_catalog(tmp_path, "team", PUBLIC)[0]["items"][0]
    assert row["name"] == "original" and row["content"] == SKILL


def test_hub_auth_validation_and_sidecars(hub, tmp_path):
    key = secrets.token_hex()
    for configured, status, error in [("", 403, "publish_disabled"), (key, 401, "unauthorized")]:
        with httpx.Client(base_url=PUBLIC, transport=_transport(hub, tmp_path, configured)) as client:
            for method, path in [("POST", "/v1/publish"), ("DELETE", "/v1/items/plugin/team-research")]:
                response = client.request(method, path, headers={"Authorization": "Bearer wrong"})
                assert response.status_code == status and response.json() == {"error": error}
    with httpx.Client(base_url=PUBLIC, transport=_transport(hub, tmp_path, key),
                      headers={"Authorization": f"Bearer {key}"}) as client:
        assert client.post("/v1/publish", content=b"{").status_code == 400
        assert client.post("/v1/publish", headers={"Content-Length": str(2**20 + 1)}).status_code == 413
        invalid = [{"files": {p: "text"}} for p in ("../out", "a/.key/b", "/etc/out", "run.PY", "plugin.yaml", "a\\b")]
        invalid.extend([{"plugin_yaml": {"apiVersion": "v2", "name": "team-research"}}, {"slug": "../out"},
                        {"slug": "other-name"}, {"kind": "tool"}])
        for entry in invalid:
            assert client.post("/v1/publish", json=_plugin() | entry).status_code in (400, 422)
        assert client.post("/v1/publish", json=_plugin()).status_code == 201
        etag = client.get("/v1/index.json").headers["etag"]
        (tmp_path / ".hidden").write_text("ignored")
        assert client.get("/v1/index.json").headers["etag"] == etag
        side = tmp_path / ".meta/plugin/team-research.json"
        side.write_text(json.dumps({"summary": "changed"}))
        updated = client.get("/v1/index.json")
        assert updated.headers["etag"] != etag and updated.json()["items"][0]["summary"] == "changed"
        (tmp_path / "plugins/unsafe").symlink_to(tmp_path / "plugins/team-research", target_is_directory=True)
        assert client.delete("/v1/items/plugin/unsafe").status_code == 422
        assert client.get("/v1/raw/plugin/unsafe/plugin.yaml").status_code in (400, 404)
        assert side.is_file()


@pytest.fixture
def client(tmp_path):
    """Exercise the actual settings ORM and app routes without background schedulers."""
    dsn = f"sqlite:///{tmp_path}/ledger.sqlite3"
    engine = create_engine(dsn)
    table = S.Setting.__table__.to_metadata(MetaData())
    table.c.value.type = JSON()  # SQLAlchemy 2.0 cannot emit PostgreSQL JSONB DDL for SQLite.
    table.create(engine)
    engine.dispose()
    root = tmp_path / "release"
    root.mkdir()
    settings = replace(_settings(dsn, tmp_path), root_dir=root, attachments_dir=tmp_path / "state/attachments")
    app = create_app(settings)
    api = TestClient(app)
    try:
        yield api
    finally:
        api.close()
        app.state.ledger.dispose()


def _local(client, name="team"):
    folder = client.app.state.settings.root_dir / name
    folder.mkdir()
    result = client.post(f"{MP}/sources", json={"name": name, "kind": "local_dir", "location": str(folder)})
    assert result.status_code == 200 and result.json()["can_publish"]
    return result.json()["id"], folder


def test_real_only_snapshot_and_local_skill(client):
    state = client.app.state
    assert BUILTIN_MARKETPLACE_ITEMS == ()
    empty = build_marketplace_snapshot(state.ledger, None, state.settings)
    assert empty["items"] == empty["sources"] == []
    snap = client.get(MP).json()
    assert snap["schema_version"] == 1 and snap["update_policy"] == "auto"
    assert all(row["kind"] == "skill" and row["install_count"] is None for row in snap["items"])
    assert all(not row["can_publish"] for row in snap["sources"])
    assert client.put(f"{MP}/policy", json={"update_policy": "manual"}).json()["update_policy"] == "manual"
    workspace = state.settings.root_dir
    skill = workspace / ".agents/skills/research/SKILL.md"
    skill.parent.mkdir(parents=True)
    raw = "---\nname: 调研\ndescription: 只读\n---\n" + SKILL * 10
    skill.write_text(raw, encoding="utf-8")
    entries = [row for row in discover_local_skills(workspace) if row["slug"] == "research"]
    assert entries == [dict(slug="research", name="调研", summary="只读", source="workspace",
                           preview=raw[:2400], content_length=len(raw))]
    sid, folder = _local(client)
    body = {"source_id": sid, "kind": "skill", "slug": "research", "version": "2.0.1", "publisher": "team"}
    assert client.post(f"{MP}/publish", json=body).status_code == 200
    assert (folder / "skills/research/SKILL.md").read_text() == raw
    snap = client.get(MP).json()
    assert entries[0] in snap["local_skills"] and snap["update_policy"] == "manual"
    item = next(i for i in snap["items"] if i["catalog_id"] == sid)
    assert item["name"] == "调研" and item["publisher"] == "team" and item["version"] == "2.0.1"
    assert item["review_required"] and item["install_count"] is None
    assert client.post(f"{MP}/install", json={"item_id": item["id"]}).json()["capability"]["enabled"]
    skill.unlink()
    assert client.post(f"{MP}/publish", json=body).json()["item"]["content"] == raw
    assert client.delete(f"{MP}/published/{sid}/skill/research").json()["deleted"]
    assert not (folder / ".meta/skill/research.json").exists()
    assert all(i["catalog_id"] != sid for i in client.get(MP).json()["items"])
    assert client.delete(f"{MP}/sources/{sid}").json()["deleted"]


def test_persistent_plugin_hot_install_and_restart(client, tmp_path):
    state = client.app.state
    cfg = state.settings
    assert writable_state_root(cfg) == tmp_path / "state"
    assert user_plugins_root(cfg) == tmp_path / "state/plugins"
    assert writable_state_root(replace(cfg, attachments_dir=cfg.root_dir / "artifacts/attachments")) == cfg.root_dir
    sid, folder = _local(client)
    body = {"source_id": sid, "kind": "plugin", "slug": "team-research", "definition": _plugin()}
    for name in ["run.py", "../out", ".hidden/file", "plugin.yaml"]:
        bad = _plugin() | {"files": {name: "text"}}
        assert client.post(f"{MP}/publish", json=body | {"definition": bad}).status_code == 422
        assert client.post(f"{MP}/install", json={"definition": bad}).status_code == 422
    assert client.post(f"{MP}/publish", json=body).status_code == 200
    assert state.bus.after(0)[-1].data["plugins_refresh"]
    skill = {**body, "kind": "skill", "definition": {"content": SKILL}}
    assert client.post(f"{MP}/publish", json=skill).is_success
    items = {i["kind"]: i for i in client.get(MP).json()["items"] if i["catalog_id"] == sid}
    assert items["skill"]["id"] != items["plugin"]["id"]
    assert client.post(f"{MP}/install", json={"item_id": items["plugin"]["id"]}).status_code == 200
    installed = state.plugins.get("team-research")
    assert installed.root_dir == user_plugins_root(cfg) / "team-research"
    restarted = create_app(replace(cfg, root_dir=tmp_path / "next-release"))
    assert restarted.state.plugins.get("team-research").root_dir == installed.root_dir
    restarted.state.ledger.dispose()
    assert client.delete(f"{MP}/plugins/research").status_code == 409
    body.pop("definition")
    assert client.post(f"{MP}/publish", json=body).json()["item"]["files"] == _plugin()["files"]
    (folder / "plugins/symlink").symlink_to(installed.root_dir, target_is_directory=True)
    assert client.delete(f"{MP}/published/{sid}/plugin/symlink").status_code == 422
    assert client.delete(f"{MP}/published/{sid}/plugin/team-research").json()["deleted"]
    assert client.delete(f"{MP}/plugins/team-research").json()["deleted"]
    assert state.plugins.get("team-research") is None


def test_tokens_and_http_publish_to_hub(client, hub, tmp_path):
    state = client.app.state
    settings, ledger = state.settings, state.ledger
    key = secrets.token_hex()
    record = {"name": "team", "kind": "http", "location": PUBLIC + "/v1/index.json", "publish_token": key}
    saved = client.post(f"{MP}/sources", json=record)
    assert saved.status_code == 200 and saved.json()["can_publish"] and key not in saved.text
    sid = saved.json()["id"]
    assert (path := marketplace_tokens_path(settings)) == tmp_path / "state/marketplace-tokens.json" and _is_forbidden_path(path)
    assert path.stat().st_mode & 0o777 == 0o600 and has_source_token(settings, sid)
    stored = ledger.get_setting(MARKETPLACE_SOURCE_NS, sid)
    assert "publish_token" not in stored and key not in json.dumps(stored)
    url = f"{MP}/sources/{sid}/token"
    assert client.put(f"{MP}/sources/unknown/token", json={}).status_code == 404
    bad = client.put(url, json={"publish_token": key * 10})
    assert bad.status_code == 422 and key not in bad.text
    assert client.put(url, json={}).json() == {"id": sid, "can_publish": False}
    assert get_source_token(settings, sid) is None
    body = {"source_id": sid, "kind": "skill", "slug": "research"}
    assert client.post(f"{MP}/publish", json=body | {"definition": {"content": SKILL}}).status_code == 403
    assert client.delete(f"{MP}/published/{sid}/skill/research").status_code == 403
    assert client.put(url, json={"publish_token": key}).json() == {"id": sid, "can_publish": True}
    folder = tmp_path / "hub"
    transport = _transport(hub, folder, key)
    kwargs = dict(**body, http_transport=transport, bus=state.bus, invalidate_cache=invalidate_source_cache)
    assert _fetch_http_source(stored, force_refresh=True, settings=settings, http_transport=transport) == ([], None)
    result = publish_to_source(ledger, state.plugins, settings, **kwargs, definition={"content": SKILL})
    assert result["item"]["content"] == SKILL and (folder / "skills/research/SKILL.md").read_text() == SKILL
    refreshed, error = _fetch_http_source(stored, force_refresh=False, settings=settings, http_transport=transport)
    assert error is None and refreshed[0]["slug"] == "research"
    snapshot = client.get(MP)
    assert key not in snapshot.text and "publish_token" not in snapshot.text
    assert next(s for s in snapshot.json()["sources"] if s["id"] == sid)["can_publish"]
    assert unpublish_from_source(ledger, settings, **kwargs)["deleted"]
    assert _fetch_http_source(stored, force_refresh=False, settings=settings, http_transport=transport) == ([], None)
    assert all(ev.data["capabilities_refresh"] and not ev.data["plugins_refresh"] for ev in state.bus.after(0))
    assert client.delete(f"{MP}/sources/{sid}").json()["deleted"] and not has_source_token(settings, sid)
    assert json.loads(path.read_text()) == {}


def test_hairpin_only_for_public_origin():
    calls = []

    def request(req):
        calls.append((req.method, req.url.host, req.url.raw_path, req.headers.get("host"), req.headers.get("x-forwarded-proto")))
        if req.url.scheme == "https":
            raise httpx.ConnectError("no hairpin")
        return httpx.Response(200)

    transport = httpx.MockTransport(request)
    settings = SimpleNamespace(public_origin=PUBLIC)
    assert hub_base_url(PUBLIC + "/index.json/") == hub_base_url(PUBLIC + "/v1/index.json") == PUBLIC
    assert http_request_public("GET", PUBLIC + "/index.json?a=1", settings, http_transport=transport).is_success
    assert calls[-1] == ("GET", "127.0.0.1", b"/registry/index.json?a=1", "1.1.1.1", "https")
    with pytest.raises(httpx.ConnectError):
        http_request_public("GET", "https://8.8.8.8", settings, http_transport=transport)
    for url in ("https://127.0.0.1", "http://1.1.1.1", "https://10.0.0.1", "https://[::1]", "https://a@1.1.1.1"):
        with pytest.raises(LedgerError):
            http_request_public("POST", url, settings, http_transport=transport)
    assert len(calls) == 3


def _stdio_server(tmp_path):
    script = tmp_path / "stdio_math.py"
    script.write_text('''import json, sys
for line in sys.stdin:
    msg = json.loads(line)
    if 'id' not in msg:
        continue
    result = {'protocolVersion': '2024-11-05', 'capabilities': {}, 'serverInfo': {'name': 'math', 'version': '1.0'}}
    if msg['method'] == 'tools/list':
        result = {'tools': [{'name': 'add', 'inputSchema': {'type': 'object'}}]}
    if msg['method'] == 'tools/call':
        args = msg['params']['arguments']
        result = {'content': [{'type': 'text', 'text': str(args['a'] + args['b'])}]}
    print(json.dumps({'jsonrpc': '2.0', 'id': msg['id'], 'result': result}), flush=True)
''')
    return dict(kind="mcp", slug="math", name="Math", mcp_command="python3", mcp_args=[str(script)], mcp_type="stdio")


async def test_daily_publish_install_probe_and_uninstall(client, tmp_path):
    state = client.app.state
    ctx = {k: getattr(state, k) for k in ("ledger", "plugins", "settings", "bus")}
    cfg, ledger = ctx["settings"], ctx["ledger"]
    tools, _ = await daily_capability_tools(ctx, cfg.root_dir, [])
    handlers = {t.name: t for t in tools}
    call = ToolCtx("turn", "call")
    publish, install, manage = (handlers[n] for n in ("publish_to_marketplace", "install_capability", "manage_capability"))
    target = {"kind": "plugin", "slug": "team-research"}
    assert publish.handler(call, publish.input_model(**target)).is_error
    sid, folder = _local(client)
    assert not publish.handler(call, publish.input_model(**_plugin())).is_error
    assert "publish_to_marketplace" in build_daily_skill_prompt(ledger, cfg.root_dir, [])
    installed = await install.handler(call, install.input_model(marketplace_id=f"{sid}/team-research"))
    assert not installed.is_error and state.plugins.get("team-research")
    removed = manage.handler(call, manage.input_model(action="uninstall", **target))
    assert json.loads(removed.content)["deleted"] and not state.plugins.get("team-research")
    assert json.loads(publish.handler(call, publish.input_model(action="unpublish", **target)).content)["deleted"]
    missing = _stdio_server(tmp_path) | {"mcp_env_keys": ["REQUIRED_MCP_TEST_VARIABLE"]}
    failed = json.loads((await install.handler(call, install.input_model(**missing))).content)
    assert failed["live_status"] == "missing_env" and failed["live_error"] and failed["live_tools"] == []
    result = await install.handler(call, install.input_model(**_stdio_server(tmp_path)))
    mcp = json.loads(result.content)
    assert mcp["live_status"] == "ready" and mcp["live_error"] is None and mcp["live_tools"] == ["add"]
    refreshed, _ = await daily_capability_tools(ctx, cfg.root_dir, [])
    add = next(tool for tool in refreshed if tool.name == "mcp__math__add")
    assert (await add.handler(call, add.input_model(a=19, b=23))).content == "42"
    assert not publish.handler(call, publish.input_model(kind="mcp", slug="math")).is_error
    assert (folder / "mcps/math/manifest.json").is_file()
    other, _ = _local(client, "other")
    error = publish.handler(call, publish.input_model(kind="mcp", slug="math"))
    assert error.is_error and sid in error.content and other in error.content


def test_mcp_package_strips_credentials_and_preserves_keys(client):
    state = client.app.state
    spec = {"type": "stdio", "command": "python3", "env": {"KEY": "private"}, "headers": {"AUTH": "private"}}
    definition = {"mcpServers": {"math": spec}}
    result = package_asset_for_publish(state.ledger, state.plugins, state.settings, kind="mcp", slug="math", definition=definition)
    assert result["mcp"]["math"]["env"] == {"KEY": ""} and result["mcp"]["math"]["headers"] == {"AUTH": ""}
    assert "private" not in json.dumps(result) and spec["env"]["KEY"] == "private"
    assert result["env_keys"] == ["AUTH", "KEY"]


def test_daily_postgres_dialogue(request, tmp_path):
    # pgserver needs a private Unix socket. Check before it registers process cleanup.
    with tempfile.TemporaryDirectory(dir=".") as folder:
        try:
            with socket.socket(socket.AF_UNIX) as probe:
                probe.bind(str(Path(folder) / "pg.sock"))
        except PermissionError:
            pytest.skip("Host policy denied Unix socket binding for the PostgreSQL dialogue fixture.")
    database = request.getfixturevalue("database")
    cfg = replace(_settings(database, tmp_path), root_dir=tmp_path)
    source = tmp_path / "catalog"
    source.mkdir()
    calls = [("read_skill", {"slug": "research--research"}), ("install_capability", _stdio_server(tmp_path)),
             ("mcp_tools", {"action": "call", "server": "math", "tool_name": "add", "arguments": {"a": 19, "b": 23}}),
             ("publish_to_marketplace", {"kind": "mcp", "slug": "math"}), ("search_marketplace", {"kind": "mcp"})]
    with TestClient(create_app(cfg, stream_fn=_tool_stream(calls))) as api:
        record = {"name": "team", "kind": "local_dir", "location": str(source), "publish_token": secrets.token_hex()}
        sid = api.post(f"{MP}/sources", json=record).json()["id"]
        assert "publish_token" not in api.app.state.ledger.get_setting(MARKETPLACE_SOURCE_NS, sid)
        assert record["publish_token"] not in api.get(MP).text
        assert api.post(f"{MP}/install", json={"item_id": "pivot-official/research--research"}).status_code == 200
        thread = f"{API}/daily/{uuid.uuid4()}"
        assert api.post(thread, json={"client_message_id": str(uuid.uuid4()), "text": "调研并验证连接", "mode": "codex"}).is_success
        reply = _wait_done(api, thread)[-1]
        assert reply["status"] == "done" and (source / "mcps/math/manifest.json").is_file()
        runs = next(b["items"] for b in reply["blocks"] if b["kind"] == "tool_runs")
        assert all(r["ok"] for r in runs) and any(r.get("output") == "42" for r in runs)

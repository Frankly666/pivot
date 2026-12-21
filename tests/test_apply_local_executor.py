"""Owner-only local Worker setup; test fixtures use no real model or user files."""

from contextlib import contextmanager
from dataclasses import replace
import json
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from pivot_app import AppSettings, create_app, onboarding
from pivot_app.api.executors import register_executor_routes
from pivot_ledger import schema as S
from pivot_ledger.types import utcnow
from pivot_app import local_worker as managed

ROOT = Path(__file__).resolve().parents[1]
SERVER = "http://127.0.0.1:19653"
GATEWAY = "http://127.0.0.1:19654"
COOKIE = "fixture-owner-private-cookie-not-a-used-secret"
SETUP = "/api/v1/user/executor-local-setup"
REQUEST = {"classes": ["claude-code"], "target": "control-host"}
HEADERS = {"Origin": SERVER, "X-Command-Id": "cfg-1"}


class LedgerFixture:
    # A minimal store fixture; persistence and lease delivery are separately tested.
    def __init__(self):
        self.profile = SimpleNamespace(key="claude-code", value=onboarding.default_profile())
        self.workers = {}

    @contextmanager
    def readonly(self):
        yield self

    def get(self, table, key):
        if table is S.Setting:
            return self.profile if key == ("executor", "claude-code") else getattr(self, "preference", None)
        return self.workers.get(key)

    def scalars(self, _):
        return SimpleNamespace(all=lambda: [self.profile])

    def upsert_setting(self, _, _key, data):
        self.profile.value = data

    def issue_join_code(self, **values):
        return {"code_id": values["code_id"], "expires_at": utcnow().isoformat()}

    def enroll(self, *_):
        assert not self.workers
        wid, secret = "wrk_fixture", "synthetic-worker-key"
        self.workers[wid] = SimpleNamespace(secret=secret, revoked=False, paused=False, labels={},
                                           created_at=utcnow(), last_seen_at=utcnow())
        return SimpleNamespace(worker_id=wid, secret=secret)

    def verify_worker_secret(self, wid):
        return self.workers[wid].secret

    def update_worker_presence(self, wid, labels):
        row = self.workers[wid]
        row.labels, row.last_seen_at = labels, utcnow()


@contextmanager
def _client(tmp_path, monkeypatch, database=None):
    settings = replace(AppSettings.from_env(root_dir=ROOT, database_url=database),
                       port=19653, host="127.0.0.1", public_origin="",
                       terminal_cookie=COOKIE, coding_projects=None, use_fake_router=True,
                       feedback_publish=False, super_agent=None,
                       model_gateway_url=GATEWAY, model_api_key="synthetic-magpie-key")
    state = tmp_path / "worker"
    monkeypatch.setattr(onboarding, "LOCAL_WORKER_STATE", state)
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "must-not-copy")
    monkeypatch.setenv("SSH_AUTH_SOCK", "/never-read")
    monkeypatch.setattr(onboarding, "bind_magpie", lambda *a, **k: pytest.fail("global binding"))
    binary = tmp_path / "claude"
    binary.write_text("fixture")
    binary.chmod(0o700)
    monkeypatch.setattr(managed, "shutil", SimpleNamespace(which=lambda _: str(binary)))
    launches = []
    def run(cmd, **kwargs):
        assert cmd == [str(binary), "--version"]
        assert kwargs["env"]["HOME"] != os.environ.get("HOME")
        assert "ANTHROPIC_AUTH_TOKEN" not in kwargs["env"]
        assert "PIVOT_MAGPIE_TOKEN" not in kwargs["env"]
        return SimpleNamespace(returncode=0, stdout="2.1.337 (Claude Code)")
    class Process:
        def __init__(self, command, **args):
            assert command[1:4] == ["-m", "pivot_worker", "run"]
            assert "synthetic-magpie-key" not in " ".join(command)
            assert args["env"]["PIVOT_MAGPIE_TOKEN"] == "synthetic-magpie-key"
            assert "SSH_AUTH_SOCK" not in args["env"]
            self.fd = os.dup(args["pass_fds"][0])
            self.returncode = None
            launches.append(self)
        def poll(self):
            return self.returncode
        def terminate(self):
            os.close(self.fd); self.returncode = -15
        def wait(self, timeout=None):
            return self.returncode
    monkeypatch.setattr(managed, "subprocess", SimpleNamespace(
        run=run, Popen=Process, DEVNULL=-3))
    if database:
        app = create_app(settings)
        # The temporary database fixture may live in /tmp. Trusted binary path
        # validation is covered by the independent fixture; this one tests the wire.
        monkeypatch.setattr(managed, "_trusted_binary", lambda value: value)
        app.state.ledger.upsert_setting("executor", "claude-code", onboarding.default_profile())
        manager = None
    else:
        app = FastAPI()
        router = APIRouter(prefix="/api/v1/user")
        app.state.ledger = LedgerFixture()
        app.state.model_catalog = SimpleNamespace()
        manager = managed.LocalWorkerSetup()
        register_executor_routes(router, app.state.ledger, settings, app.state.model_catalog, manager)
        app.include_router(router)
    app.state.settings = settings
    monkeypatch.setattr(app.state.model_catalog, "refresh", lambda: SimpleNamespace(
        state="verified", models=[SimpleNamespace(id="workbuddy/hy4std")]), raising=False)
    try:
        with TestClient(app, base_url=SERVER, client=("127.0.0.1", 45454), headers=HEADERS,
                        cookies={"pivot_owner": COOKIE}) as c:
            c.launches = launches
            yield c, state.with_name("managed-worker")
    finally:
        if manager is not None:
            manager.close()


@pytest.fixture()
def cli(tmp_path, monkeypatch):
    # Keep the purely synthetic contract tests portable to /tmp.
    monkeypatch.setattr(managed, "_trusted_binary", lambda value: value)
    with _client(tmp_path, monkeypatch) as bundle:
        yield bundle


def test_postgres_setup_and_signed_worker_presence(database, tmp_path, monkeypatch):
    from pivot_worker.protocol import WorkerHttpClient

    with _client(tmp_path, monkeypatch, database) as (client, state):
        response = client.post(SETUP, json=REQUEST)
        assert response.status_code == 200
        assert response.json()["stage"] == "waiting_for_worker"
        identity = json.loads((state / "enrollment.json").read_text())
        worker = WorkerHttpClient(SERVER, identity["worker_id"], identity["secret"])
        path = "/api/v1/worker/claim"
        data = {"free_slots": 1, "labels": {"coordinator_v1": True, "os": "linux"},
                "executors": [{"name": "claude-code", "version": "2.1.337"}],
                "capabilities": {"readonly_only": True}}
        body = json.dumps(data).encode()
        claim_headers = worker._signed_headers("POST", path, body, {"Content-Type": "application/json"})
        assert client.post(path, content=body, headers=claim_headers).status_code == 204
        current = client.post(SETUP, json=REQUEST).json()
        assert current["stage"] == "online_unverified"
        assert current["worker_id"] == response.json()["worker_id"]
        assert len(client.launches) == 1
        with client.app.state.ledger.readonly() as db:
            worker_rows = db.query(S.Worker).all()
            assert len(worker_rows) == 1
            assert worker_rows[0].labels.get("readonly_only") is True


def test_local_setup_is_idempotent_and_reports_observed_status(cli):
    client, state = cli
    first = client.post(SETUP, json=REQUEST)
    assert first.status_code == 200, first.text
    assert first.json()["stage"] == "waiting_for_worker"
    assert "synthetic-magpie-key" not in first.text
    identity = (state / "enrollment.json").read_bytes()
    config = (state / "pivot2.toml").read_text()
    assert GATEWAY in config and "synthetic-magpie-key" not in config and "readonly_only = true" in config
    assert (state / "enrollment.json").stat().st_mode & 0o777 == 0o600
    assert client.post(SETUP, json=REQUEST).json() == first.json()
    assert client.post(SETUP, json=REQUEST, headers={"X-Command-Id": "new"}).json() == first.json()
    assert len(client.launches) == 1
    wid = json.loads(identity)["worker_id"]
    assert first.json()["worker_id"] == wid
    client.app.state.ledger.update_worker_presence(wid, {
        "coordinator_v1": True, "readonly_only": True, "executor:claude-code": "2.1.337",
    })
    assert client.post(SETUP, json=REQUEST).json()["stage"] == "online_unverified"
    assert (state / "enrollment.json").read_bytes() == identity
    client.launches[0].terminate()
    assert client.post(SETUP, json=REQUEST).json()["stage"] == "waiting_for_worker"
    assert client.post(SETUP, json=REQUEST).json()["stage"] == "waiting_for_worker"
    assert len(client.launches) == 2
    assert (state / "enrollment.json").read_bytes() == identity


@pytest.mark.parametrize(("header", "value"), [
    ("Origin", ""), ("Origin", "https://elsewhere.test"),
    ("X-Forwarded-Proto", "http"), ("X-Forwarded-Host", "127.0.0.1:19653"),
    ("Host", "elsewhere.test"),
])
def test_rejects_untrusted_origin_and_forwarding(cli, header, value):
    client, state = cli
    assert client.post(SETUP, json=REQUEST, headers={header: value}).status_code == 403
    assert not state.exists() and not client.launches


def test_requires_owner_even_with_other_headers(cli):
    client, state = cli
    client.cookies.clear()
    assert client.post(SETUP, json=REQUEST).status_code == 403
    assert not state.exists()


@pytest.mark.parametrize("body", [
    {"classes": ["goose"], "target": "control-host"},
    {"classes": ["claude-code"], "target": "another-host"},
    {"classes": ["claude-code"], "target": "control-host", "gateway": "http://elsewhere.test"},
])
def test_only_explicit_supported_target_and_class(cli, body):
    client, state = cli
    assert client.post(SETUP, json=body).status_code == 422
    assert not state.exists()


def test_codex_pi_and_cursor_adapters_and_honest_cursor_auth(tmp_path, monkeypatch):
    from pivot_worker.cli_adapters import CodexExecutor, CursorExecutor, PiExecutor, managed_version_for, materialize_codex_config, materialize_pi_config
    assert managed_version_for("codex", "codex-cli 0.179.0") == "0.179.0"
    assert managed_version_for("pi", "0.84.3") == "0.84.3"
    assert managed_version_for("cursor", "2026.11.19-f005e9d") == "2026.11.19-f005e9d"

    codex_dir = tmp_path / "codex"
    materialize_codex_config(codex_dir, job_model="workbuddy/hy4std", gateway=(GATEWAY, "tok"))
    codex_toml = (codex_dir / "config.toml").read_text(encoding="utf-8")
    assert 'wire_api = "responses"' in codex_toml and "tok" not in codex_toml and "CODEX_API_KEY" in codex_toml
    cmd = CodexExecutor(binary="/usr/bin/codex").build_cmd({"goal": "check", "model": "workbuddy/hy4std", "access": "readonly"}, tmp_path)
    assert cmd[:4] == ["/usr/bin/codex", "exec", "--json", "--sandbox"] and "read-only" in cmd
    parsed = list(CodexExecutor().parse(iter([
        json.dumps({"type": "thread.started", "thread_id": "thr_1"}),
        json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "all good"}}),
        json.dumps({"type": "turn.completed"}),
    ])))
    assert parsed[0].session_id == "thr_1" and parsed[-1].kind == "completed" and parsed[-1].report == "all good"

    pi_dir = tmp_path / "pi"
    materialize_pi_config(pi_dir, job_model="workbuddy/hy4flash", gateway=(GATEWAY, "tok"))
    pi_models = json.loads((pi_dir / "models.json").read_text(encoding="utf-8"))
    assert pi_models["providers"]["pivot"]["apiKey"] == "$PIVOT_MAGPIE_TOKEN"
    assert "tok" not in json.dumps(pi_models)
    pi_cmd = PiExecutor(binary="/usr/bin/pi").build_cmd({"goal": "check", "model": "workbuddy/hy4flash", "access": "readonly"}, tmp_path)
    assert "--tools" in pi_cmd and "read,grep,find,ls" in pi_cmd and "--no-approve" in pi_cmd
    pi_parsed = list(PiExecutor().parse(iter([
        json.dumps({"type": "session", "id": "ses_1"}),
        json.dumps({"type": "message_end", "message": {"role": "assistant", "content": [{"type": "text", "text": "pi done"}]}}),
        json.dumps({"type": "agent_end"}),
    ])))
    assert pi_parsed[0].session_id == "ses_1" and pi_parsed[-1].kind == "completed" and pi_parsed[-1].report == "pi done"

    monkeypatch.delenv("CURSOR_API_KEY", raising=False)
    monkeypatch.setattr(managed, "cursor_authenticated", lambda *_a, **_k: False)
    cursor_parsed = list(CursorExecutor().parse(iter([
        json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "cursor ok"}]}}),
        json.dumps({"type": "result", "result": "cursor ok"}),
    ])))
    assert cursor_parsed[-1].kind == "completed" and cursor_parsed[-1].report == "cursor ok"
    with _client(tmp_path, monkeypatch) as (client, state):
        cursor_bin = tmp_path / "cursor-agent"
        cursor_bin.write_text("fixture")
        cursor_bin.chmod(0o700)
        monkeypatch.setattr(managed, "shutil", SimpleNamespace(which=lambda name: str(cursor_bin) if name == "cursor-agent" else None))
        orig_get = client.app.state.ledger.get
        client.app.state.ledger.get = lambda table, key: (
            SimpleNamespace(key="cursor", value=onboarding.default_profile()) if (table is S.Setting and key == ("executor", "cursor"))
            else orig_get(table, key)
        )
        resp = client.post(SETUP, json={"classes": ["cursor"], "target": "control-host"})
        assert resp.status_code == 200
        assert resp.json()["ok"] is False and resp.json()["error"] == "CURSOR_AUTH_REQUIRED"
        assert not state.exists()


def test_install_if_missing_runs_official_installer_before_configuring(cli, monkeypatch):
    client, state = cli
    installed = {"codex": False}
    codex_bin = state.parent / "codex"
    codex_bin.write_text("fixture")
    codex_bin.chmod(0o700)
    monkeypatch.setattr(managed, "shutil", SimpleNamespace(which=lambda name: str(codex_bin) if name == "codex" and installed["codex"] else None))
    calls = []
    def fake_install(cls):
        calls.append(cls)
        installed[cls] = True
        return {"cmd": "install codex", "ok": True, "stderr_excerpt": ""}
    monkeypatch.setattr(managed, "_install_cli", fake_install)
    orig_run = managed.subprocess.run
    monkeypatch.setattr(managed.subprocess, "run", lambda cmd, **kw: (
        SimpleNamespace(returncode=0, stdout="codex-cli 0.179.0") if cmd == [str(codex_bin), "--version"] else orig_run(cmd, **kw)
    ))
    orig_get = client.app.state.ledger.get
    client.app.state.ledger.get = lambda table, key: (
        SimpleNamespace(key="codex", value=onboarding.default_profile()) if (table is S.Setting and key == ("executor", "codex"))
        else orig_get(table, key)
    )
    resp = client.post(SETUP, json={"classes": ["codex"], "target": "control-host", "install_if_missing": True})
    assert resp.status_code == 200
    assert calls == ["codex"]
    assert resp.json()["ok"] is True and resp.json()["classes"] == ["codex"]
    toml_text = (state / "pivot2.toml").read_text(encoding="utf-8")
    assert 'executors = ["codex"]' in toml_text and "[managed_bins]" in toml_text


def test_missing_cli_or_model_never_enrolls(cli, monkeypatch):
    client, state = cli
    with monkeypatch.context() as patch:
        patch.setattr(managed.shutil, "which", lambda _: None)
        assert client.post(SETUP, json=REQUEST).json()["error"] == "CLI_MISSING"
    monkeypatch.setattr(client.app.state.model_catalog, "refresh",
                        lambda: SimpleNamespace(state="verified", models=[SimpleNamespace(id="other/model")]))
    assert client.post(SETUP, json=REQUEST).json()["error"] == "MODEL_NOT_AVAILABLE"
    assert not state.exists() and not client.launches


def test_legacy_configuration_is_not_overwritten(cli):
    client, state = cli
    legacy = state.with_name("worker")
    legacy.mkdir()
    (legacy / "pivot2.toml").write_text("keep")
    assert client.post(SETUP, json=REQUEST).json()["error"] == "LOCAL_CONFIG_CONFLICT"
    assert (legacy / "pivot2.toml").read_text() == "keep"
    assert not state.exists()


def test_explicit_profile_is_not_replaced_by_default(cli):
    client, state = cli
    ledger = client.app.state.ledger
    profile = {**onboarding.default_profile(), "model": "another/provider"}
    ledger.upsert_setting("executor", "claude-code", profile)
    assert client.post(SETUP, json=REQUEST).json()["error"] == "MODEL_NOT_AVAILABLE"
    assert not state.exists() and not client.launches


def test_prefers_actual_dispatch_model_without_overwriting_preference(cli, monkeypatch):
    client, _ = cli
    ledger = client.app.state.ledger
    ledger.preference = SimpleNamespace(value={"value": "workbuddy/hy4flash"})
    monkeypatch.setattr(client.app.state.model_catalog, "refresh", lambda: SimpleNamespace(
        state="verified", models=[SimpleNamespace(id="workbuddy/hy4flash")]))
    assert client.post(SETUP, json=REQUEST).json()["models"] == {"claude-code": "workbuddy/hy4flash"}
    assert ledger.profile.value["model"] == "workbuddy/hy4std"
    assert ledger.preference.value == {"value": "workbuddy/hy4flash"}


def test_no_setup_without_configured_gateway_auth(cli):
    client, state = cli
    settings = replace(client.app.state.settings, model_api_key="")
    def must_not(*_a):
        pytest.fail("must not call catalog or enroll without reusable authorization")
    result = managed.LocalWorkerSetup().apply(client.app.state.ledger, settings,
                                              SimpleNamespace(refresh=must_not), "workbuddy/hy4std", must_not)
    assert result["error"] == "GATEWAY_AUTH_REQUIRED"
    assert not state.exists()


def test_atomic_setup_guard_does_not_wait_or_duplicate(cli, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    client, state = cli
    ready, continue_ = Event(), Event()
    original = client.app.state.model_catalog.refresh
    def delayed():
        ready.set()
        assert continue_.wait(timeout=2)
        return original()
    monkeypatch.setattr(client.app.state.model_catalog, "refresh", delayed)
    with ThreadPoolExecutor() as pool:
        first = pool.submit(client.post, SETUP, json=REQUEST)
        try:
            assert ready.wait(timeout=2)
            response = client.post(SETUP, json=REQUEST)
            assert response.json()["stage"] == "configuring"
            assert not state.exists()
        finally:
            continue_.set()
        assert first.result(timeout=3).json()["stage"] == "waiting_for_worker"
    assert len(client.launches) == 1


def test_catalog_excludes_competitor_product_names():
    """The public executor catalog is KNOWN_CLASSES only; no competitor product ids."""
    from pathlib import Path as _Path
    text = (_Path(ROOT) / "frontend" / "src" / "features" / "settings" / "executorCatalog.ts").read_text(encoding="utf-8")
    for banned in ("t3", "aionui", "orca", "workbuddy"):
        assert f"id: '{banned}'" not in text
    assert set(onboarding.KNOWN_CLASSES) <= {"claude-code", "codex", "pi", "cursor"}
    assert onboarding.MAGPIE_AGENTS["cursor"] == "cursor"
    assert onboarding.CLASS_LABELS["cursor"] == "Cursor CLI"
    assert onboarding.CLASS_VERSION_CHECKS["cursor"] == "cursor-agent --version"
    assert onboarding.validate_classes(list(onboarding.KNOWN_CLASSES)) == list(onboarding.KNOWN_CLASSES)
    with pytest.raises(ValueError):
        onboarding.validate_classes(["t3"])
    with pytest.raises(ValueError):
        onboarding.validate_classes(["aionui"])
    assert "magpie cursor workbuddy/hy4std" in onboarding.render_local_command("http://127.0.0.1:8441", "jc_x", ["cursor"])
    assert "cursor-agent --version" in onboarding.render_remote_prompt("http://127.0.0.1:8441", "jc_x", ["cursor"])


def test_join_code_remote_path_still_works(cli):
    client, _ = cli
    r = client.post("/api/v1/user/join-codes", json={"classes": ["codex"]})
    assert r.status_code == 200
    body = r.json()
    assert "magpie codex workbuddy/hy4std" in body["command"]
    assert body["prompt"]
    assert "Not Found" not in body["prompt"]


def test_friendly_model_label_hides_vendor():
    assert onboarding.friendly_model_label("workbuddy/hy4std") == "hy4std"
    assert onboarding.friendly_model_label("workbuddy/hy4flash") == "hy4flash"
    assert "workbuddy" not in onboarding.friendly_model_label("workbuddy/other")
    assert onboarding.friendly_model_label("acme/secret-model") == "自定义模型"


def test_openapi_includes_executor_local_setup(cli):
    client, _ = cli
    paths: dict[str, Any] = client.app.openapi()["paths"]
    assert "/api/v1/user/executor-local-setup" in paths
    assert "post" in paths["/api/v1/user/executor-local-setup"]
    assert "/api/v1/user/executor-profiles/{executor_class}/apply-local" not in paths
    assert len(paths) <= 54

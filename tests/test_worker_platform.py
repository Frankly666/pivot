"""Cross-OS onboarding and signed claim, with only SQL rows, PATH and process probes substituted."""

import json
from shutil import copytree
from subprocess import CompletedProcess
from unittest.mock import Mock, patch

import httpx
import pytest
from fastapi import APIRouter, FastAPI
from sqlalchemy.dialects import postgresql

from pivot_app.api import worker
from pivot_app.api.executors import _mint_local_enrollment
from pivot_app.plugin import PluginRegistry, validate_plugin_dir
from pivot_app.plugin.loader import _labels_ok, _pack_plugin_dir
from pivot_app.turns import make_plan
from pivot_ledger import schema as S
from pivot_ledger.jobs import available_executors, spawn
from pivot_ledger.placement import _candidates, _labels_match
from pivot_ledger.types import utcnow
from pivot_worker.cli import _enroll, _setup
from pivot_worker.config import WorkerConfig
from pivot_worker.executors import ClaudeCodeExecutor
from pivot_worker.host import WorkerHost
from tests.test_turn_priority import API, BODY, MODEL, REGISTRY, ROOT, TASK, user_api
from tests.test_worker_capability import NAME, Store

PORTABLE = "os=linux|darwin"
URL = "http://synthetic.invalid"
VERSION = "2.1.346 (Claude Code)"


def configured(tmp_path, os_name, has_git):
    path = tmp_path / "pivot2.toml"
    path.write_text(
        'name = "portable"\n[labels]\nos="linux"\nroom="east"\nterminal=true\n'
        'input_only_v1=true\n"executor:obsolete"="1"\n'
    )
    with patch("sys.platform", os_name), patch("shutil.which", return_value="git" if has_git else None):
        return WorkerConfig.from_env_and_toml(path)


@pytest.mark.parametrize("real", ["darwin", "linux"])
def test_enroll_and_local_setup_use_the_target_runtime(real, tmp_path):
    with patch("sys.platform", real), patch("pivot_worker.cli.WorkerHttpClient") as http:
        http.return_value.enroll.return_value = ("synthetic", "private-test")
        assert _enroll(URL, "once", "example", tmp_path) == 0
        assert http.return_value.enroll.call_args.args[2]["os"] == real
        ledger = Mock()
        _mint_local_enrollment(ledger, [NAME])
        assert ledger.enroll.call_args.args[2] == {"os": real, "source": "executor-local-setup"}
        cfg = configured(tmp_path, real, False)
        assert cfg.labels["os"] == real and cfg.labels["room"] == "east"
        assert not cfg.labels.get("git")
        old = (tmp_path / "pivot2.toml").read_bytes()
        assert _setup(URL, "", [NAME], tmp_path) != 0
        assert (tmp_path / "pivot2.toml").read_bytes() == old


def test_git_not_assumed_and_operator_disabled_git_stays_off(tmp_path):
    with patch("shutil.which", return_value=None):
        assert not WorkerConfig.from_env_and_toml().labels.get("git")
    path = tmp_path / "custom.toml"
    path.write_text("[labels]\ngit=false\n")
    with patch("shutil.which", return_value="/synthetic/git"):
        assert not WorkerConfig.from_env_and_toml(path).labels.get("git")
        assert WorkerConfig.from_env_and_toml().labels.get("git")


@pytest.mark.parametrize("real", ["darwin", "linux", "mac", "macos", "", "unsupported", None])
def test_one_exact_portable_requirement_and_unchanged_strict_tags(real):
    labels = {"os": real}
    accepted = real in ("linux", "darwin")
    effective = REGISTRY.get("research").manifest.requires
    assert effective == [PORTABLE]
    assert _labels_ok(effective, labels) is accepted
    assert _labels_match([PORTABLE], labels) is accepted
    assert _labels_match(["os=linux"], labels) is (real == "linux")
    assert not _labels_match(["os=linux|windows"], labels)
    for name in ("code-change", "external-publish", "ide-review-sync"):
        assert "os=linux" in REGISTRY.get(name).manifest.requires


@pytest.mark.parametrize("machine", ["darwin", "mac", "macos", "unsupported", None])
def test_legacy_or_forged_labels_never_opt_a_non_linux_node_into_special_modes(machine):
    labels = worker._claim_labels(
        worker.ClaimReq(
            free_slots=1,
            labels={"os": machine, "terminal": True, "input_only_v1": True},
            capabilities={"terminal": True, "input_only_v1": True},
            executors=[{"name": NAME, "version": "2.1.332"}],
        )
    )
    assert not labels.get("input_only_v1")
    # macOS darwin supports readonly terminal resume (7f110b87); unrecognized OS labels never opt in.
    assert bool(labels.get("terminal")) == (machine == "darwin")


class SignedStore(Store):
    used = None

    def verify_worker_secret(self, worker_id):
        return "mock-key" if worker_id == self.node.id else None

    def check_worker_nonce(self, worker_id, nonce):
        if nonce == self.used:
            return False
        self.used = nonce
        return True


async def web_claim_store():
    db, _, client = user_api()
    async with client:
        tid = (await client.post(API + "/messages", json={**BODY, "worker_model": MODEL})).json()["turn_id"]
    claimed = db.claim_turn(tid, "a")
    plan = make_plan(tid, claimed.owner, claimed.attempt, TASK, REGISTRY, ledger=db, message=claimed.message)
    db.commit_turn(plan)
    claims = SignedStore()
    (claims.task,) = db.of(S.Task)
    claims.job = spawn(
        db, claims.task, {"step_id": "read", "role_label": "核对", "goal": "合成资料"}, "work", 0
    )
    claims.job.attempts, claims.job.fencing_token = 0, 1
    return claims


def signed_request(tmp_path, real):
    cfg = WorkerConfig(
        URL,
        "w",
        "mock-key",
        "example",
        labels={
            "os": "linux",
            "sample": "yes",
            "terminal": True,
            "input_only_v1": True,
            "executor:missing": "1",
        },
        state_dir=tmp_path,
        readonly_only=True,
    )
    host = WorkerHost(cfg, executors={NAME: ClaudeCodeExecutor()})
    with (
        patch("sys.platform", real),
        patch("shutil.which", return_value="synthetic"),
        patch("pivot_worker.executors.subprocess.run", return_value=CompletedProcess([], 0, VERSION)),
        patch("pivot_worker.protocol.urllib.request.urlopen") as send,
    ):
        send.return_value.__enter__.return_value.status = 204
        assert host._claim(0) is None
        return send.call_args.args[0]


@pytest.mark.parametrize("real", ["darwin", "linux"])
async def test_real_web_plan_and_hmac_claim_apply_worker_os_not_controller(real, tmp_path):
    db = await web_claim_store()
    req = signed_request(tmp_path, real)
    payload = json.loads(req.data)
    assert payload["labels"]["os"] == real and payload["labels"]["sample"] == "yes"
    assert "executor:missing" not in payload["labels"]
    assert PORTABLE in db.job.requires and db.job.envelope["model"] == MODEL
    app, router = FastAPI(), APIRouter(prefix="/api/v1/worker")
    worker._register_claim_and_events(router, db, Mock(), Mock())
    app.include_router(router)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=URL) as c:
        args = {"content": req.data, "headers": dict(req.header_items())}
        result = await c.post(req.selector, **args)
        assert result.status_code == 200 and result.json()["job_id"] == db.job.id
        assert (await c.post(req.selector, **args)).status_code == 401
    assert db.node.labels["os"] == real and db.job.attempts == 1 and not db.node.labels.get("input_only_v1")
    assert bool(db.node.labels.get("terminal")) == (real in ("linux", "darwin"))
    assert NAME in available_executors(db, db.task)


def test_trusted_new_tasks_only_legacy_archive_and_external_requirements_stay_unchanged(tmp_path):
    builtin = ROOT / "plugins"
    raw, errors, _ = validate_plugin_dir(builtin / "research")
    assert not errors and raw.requires == ["os=linux"]
    archive, sha = _pack_plugin_dir(builtin / "research")
    fresh = PluginRegistry([builtin])
    assert fresh.get_archive("research", sha) == archive
    assert next(v for v in fresh.list_views() if v["name"] == "research")["requires"] == [PORTABLE]
    copy = copytree(builtin, tmp_path / "custom")
    override = PluginRegistry([builtin, copy])
    assert override.get("research").manifest.requires == ["os=linux"]
    assert override.get_archive("research", sha) == archive
    # Explicit deployment root is allowed; a changed manifest needs new approval.
    selected = PluginRegistry([copy], builtin_root=copy)
    assert selected.get("research").manifest.requires == [PORTABLE]
    with (copy / "research/plugin.yaml").open("a") as f:
        f.write("\n# new version\n")
    selected.reload()
    assert selected.get("research").manifest.requires == ["os=linux"]


@pytest.mark.parametrize(
    "os_name,first",
    [
        ("linux", "linux-only"),
        ("darwin", "portable"),
        ("macos", "untagged"),
        ("other", "untagged"),
        (None, "untagged"),
    ],
)
def test_sql_filters_incompatible_jobs_before_twenty_row_window(os_name, first):
    labels = {"os": os_name}
    query = _candidates("w", utcnow(), False, labels).compile(dialect=postgresql.dialect())
    excluded = [v[0] for k, v in query.params.items() if k.startswith("requires_")]
    sql = str(query)
    assert sql.count("requires @>") == len(excluded) >= 1
    assert sql.index("requires @>") < sql.index("LIMIT")
    order = [("linux-only", ["os=linux"])] * 21 + [("portable", [PORTABLE]), ("untagged", [])]
    candidates = [name for name, req in order if not set(req).intersection(excluded)][:20]
    assert candidates[0] == first
    for _, req in order:
        assert _labels_match(req, labels) is (not set(req).intersection(excluded))


def test_unsupported_host_never_enrolls_or_polls(tmp_path):
    host = WorkerHost(
        WorkerConfig(URL, "w", "test", "fake", state_dir=tmp_path),
        client=Mock(),
        executors={NAME: ClaudeCodeExecutor()},
    )
    with patch("sys.platform", "unsupported"), patch("pivot_worker.cli.WorkerHttpClient") as transport:
        assert _enroll(URL, "once", "example", tmp_path) != 0
        transport.assert_not_called()
        assert host._claim(0) is None
        host.client.claim.assert_not_called()


@pytest.mark.parametrize("reason", ["custom-model", "old-server", "missing-identity"])
def test_setup_idempotent_but_preserves_nonstandard_config_and_foreign_identity(reason, tmp_path):
    assert _setup(URL, "", [NAME], tmp_path) == 0
    assert _setup(URL, "", [NAME], tmp_path) == 0
    cfg, identity = tmp_path / "pivot2.toml", tmp_path / "enrollment.json"
    if reason == "custom-model":
        with cfg.open("a") as stream:
            stream.write('readonly_model="custom"\n')
    else:
        original = {"worker_id": "test", "secret": "test", "server_url": URL + "/other"}
        if reason == "missing-identity":
            original = {"server_url": URL}
        identity.write_text(json.dumps(original))
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    with patch("pivot_worker.cli.WorkerHttpClient") as transport:
        assert _setup(URL, "unused", [NAME], tmp_path) != 0
        transport.assert_not_called()
    assert before == {p.name: p.read_bytes() for p in tmp_path.iterdir()}


async def test_older_signed_poll_cannot_borrow_another_hosts_linux_report(tmp_path):
    db = await web_claim_store()
    db.job.requires = ["os=linux" if r == PORTABLE else r for r in db.job.requires]
    db.job.state = "blocked"
    app, router = FastAPI(), APIRouter(prefix="/api/v1/worker")
    worker._register_claim_and_events(router, db, Mock(), Mock())
    app.include_router(router)
    clock = Mock()
    clock.monotonic.return_value = 1
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=URL) as c:

        async def claim(real, wait):
            req = signed_request(tmp_path, real)
            return await c.post(
                req.selector, params={"wait_s": wait}, content=req.data, headers=dict(req.header_items())
            )

        async def on_retry(delay):
            clock.monotonic.return_value = 5
            assert (await claim("linux", 0)).status_code == 204
            db.job.state = "pending"

        with patch.object(worker, "time", clock), patch.object(worker.asyncio, "sleep", on_retry):
            # Signature checks and the signed timestamp still use the real clock.
            import time

            clock.time = time.time
            assert (await claim("darwin", 1)).status_code == 204
        assert db.node.labels["os"] == "linux" and db.job.attempts == 0
        assert (await claim("linux", 0)).status_code == 200
        assert db.job.attempts == 1

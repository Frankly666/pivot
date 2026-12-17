"""Onboarding regression with disposable state, a synthetic package and no live services."""
import json
import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from pivot_app import onboarding as ob
from pivot_app.api import executors

SERVER = "https://testserver"
CLASSES = ["claude-code"]


def _existing(state: Path) -> None:
    ob.write_local_worker_config(SERVER, CLASSES, state_dir=state, worker_id="test", secret="fixture")


@pytest.mark.parametrize("case", ["labels", "server", "other", "missing", "invalid", "identity", "symlink", "pid"])
def test_refuse_conflict_before_new_registration_or_magpie(tmp_path, monkeypatch, case):
    state = tmp_path / "local"
    config, identity = state / "pivot2.toml", state / "enrollment.json"
    _existing(state)
    if case == "labels":
        config.write_text(config.read_text() + '[labels]\nos="darwin"\nteam="demo"\n')
    elif case == "server":
        config.write_text(config.read_text().replace(SERVER, "https://other.invalid"))
    elif case == "other":
        config.write_text(config.read_text() + 'readonly_model="demo"\n')
    elif case == "missing":
        identity.unlink()
    elif case == "invalid":
        config.write_text("invalid=\n")
    elif case == "identity":
        identity.write_text(identity.read_text().replace(SERVER, "https://other.invalid"))
    elif case == "symlink":
        config.rename(state / "custom")
        config.symlink_to("custom")
    else:
        identity.unlink()
        config.unlink()
        (state / "worker.pid").write_text("125")
    before = {p.name: p.read_bytes() for p in state.iterdir()}
    mint, bind = Mock(side_effect=AssertionError), Mock(side_effect=AssertionError)
    monkeypatch.setattr(ob, "LOCAL_WORKER_STATE", state)
    monkeypatch.setattr(ob, "bind_magpie", bind)
    monkeypatch.setattr(executors, "_seed_profiles", lambda _: {})
    monkeypatch.setattr(executors, "_mint_local_enrollment", mint)
    app, router = FastAPI(), APIRouter()
    executors._register_profile_routes(router, Mock())
    app.include_router(router, prefix="/api/v1/user")
    with TestClient(app, base_url=SERVER) as client:
        r = client.post("/api/v1/user/executor-local-setup",
                        json={"classes": CLASSES, "target": "control-host"}, headers={"X-Command-Id": "cmd_demo"})
    assert r.status_code == 403
    assert not mint.called and not bind.called
    assert {p.name: p.read_bytes() for p in state.iterdir()} == before


def test_merge_same_host_generated_preset_keeps_identity(tmp_path):
    state = tmp_path / "local"
    _existing(state)
    enrollment = (state / "enrollment.json").read_bytes()
    ob.write_local_worker_config(SERVER, ["pi"], state_dir=state)
    assert ob.check_local_config(state, SERVER) == ["claude-code", "pi"]
    assert (state / "enrollment.json").read_bytes() == enrollment
    with pytest.raises(ob.LocalSetupError):
        ob.write_local_worker_config(SERVER, ["pi"], state_dir=state, worker_id="other", secret="other")
    assert (state / "enrollment.json").read_bytes() == enrollment


def test_remote_platform_copy():
    prompt = ob.render_remote_prompt(SERVER, "jc_sample", CLASSES)
    assert "macOS" in prompt and "Linux" in prompt and "首次" in prompt and "不重启" in prompt
    assert "不要单独登录" in prompt and "自动上报" in prompt


def test_macos_new_directory_only_and_no_setsid_binary(tmp_path, monkeypatch):
    # Run the public script on a tiny stub, with the network and Worker replaced by fixtures.
    home, tools, src = tmp_path / "host with spaces", tmp_path / "tools", tmp_path / "pivot_worker"
    home.mkdir()
    tools.mkdir()
    src.mkdir()
    (src / "__init__.py").write_text("")
    (src / "__main__.py").write_text(
        "from pathlib import Path\nimport os,sys,json\n"
        "if sys.argv[1]=='run':\n"
        "    info = [os.getpid(),os.getsid(0),sys.stdin.read(),sys.argv[1:]]\n"
        "    Path(os.environ['HOME'], 'probe').write_text(json.dumps(info))\n"
    )
    pkg, digest = ob.worker_package(str(tmp_path))
    (home / "fixture").write_bytes(pkg)
    monkeypatch.setattr(ob, "package_sha256", lambda: digest)
    for name, body in [("uname", "echo Darwin"), ("curl", 'cp "$HOME/fixture" "$4"')]:
        tool = tools / name
        tool.write_text("#!/bin/sh\n" + body + "\n")
        tool.chmod(0o700)
    (tools / "python3").symlink_to(sys.executable)
    env = {"PATH": f"{tools}:/usr/bin:/bin", "HOME": str(home), "LANG": "C"}
    args = ["/bin/bash", "-s", "--", "--server", SERVER, "--join-code", "jc_sample"]
    script = ob.render_bootstrap_script()
    result = subprocess.run(args, cwd=home, input=script, capture_output=True, text=True, env=env, timeout=15)
    assert result.returncode == 0, result.stderr
    state = home / ".config" / "pivot2" / "worker"
    pid = int((state / "worker.pid").read_text())
    for _ in range(100):
        if (home / "probe").is_file() and (home / "probe").stat().st_size:
            break
        time.sleep(.02)
    assert json.loads((home / "probe").read_text()) == [pid, pid, "", ["run", "--config", str(state / "pivot2.toml")]]
    assert (state / "worker.log").stat().st_mode & 0o777 == 0o600
    assert state.stat().st_mode & 0o777 == 0o700
    (state / "worker.pid").write_text("not-a-pid")
    again = subprocess.run(args, cwd=home, input=script, capture_output=True, text=True, env=env, timeout=15)
    assert again.returncode != 0 and "existing setup unchanged" in again.stderr
    assert (state / "worker.pid").read_text() == "not-a-pid"

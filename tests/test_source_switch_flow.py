"""Local two-revision flow: real HTTP, Pivot, PostgreSQL, Git, admission and slot lifecycle.

Only GitHub metadata/transport and the package build are replaced. These tests
do not authenticate against a deployed gateway or contact a live release.
"""
import multiprocessing
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import time
from contextlib import contextmanager

import httpx
import psycopg
import pytest

from tools import source_release_monitor as monitor
from tools import source_update_runtime as runtime
from tools import source_update_stage as stage

pytestmark = pytest.mark.skipif(
    not sys.platform.startswith("linux") or os.geteuid() == 0 or not shutil.which("git"),
    reason="Source switching requires Linux, Git and a non-root service owner",
)
_API = "/pivot2/api/v1/user/"
_STATUS = _API + "release-status"
_UPDATE = _API + "source-update/"
_OLD, _NEW = "v1.0.0", "v1.1.0"
_MESSAGE = "Pivot-Update: non_breaking\nUpdate notes"


def _git(root, *args):
    return subprocess.check_output(
        ["git", "-C", str(root), "-c", "user.name=Fixture", "-c", "user.email=test@example.invalid",
         "-c", "core.hooksPath=/dev/null", *args], timeout=10, text=True, stderr=subprocess.DEVNULL,
        env=dict(PATH=os.defpath, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                 GIT_ALLOW_PROTOCOL="file"),
    ).strip()


def _revisions(root):
    source = Path(__file__).resolve().parents[1]
    root.mkdir(mode=0o700)
    for item in (".gitignore", *stage._PINNED, "agent", "plugins", "tools",
                 "pivot_ai", "pivot_app", "pivot_im", "pivot_ledger", "pivot_loop", "pivot_tools",
                 "pivot_worker"):
        path = source / item
        if path.is_dir():
            shutil.copytree(path, root / item, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        else:
            (root / item).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, root / item)
    _git(root, "init", "--template=")
    _git(root, "remote", "add", "origin", stage._ORIGIN)
    for tag in (_OLD, _NEW):
        with (root / "pivot_app/main.py").open("a") as stream:
            stream.write(f"\n# Fixture revision {tag}\n")
        _git(root, "add", ".")
        _git(root, "commit", "-m", tag)
        _git(root, "tag", "-a", tag, "-m", _MESSAGE)
    _git(root, "checkout", "--detach", _OLD)
    return _git(root, "rev-parse", "HEAD"), _git(root, "rev-parse", _NEW + "^{commit}")


def _build(root):
    dist = root / "frontend/dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text('<script type="module" src="/pivot2/assets/main.js"></script>')
    (dist / "assets/main.js").write_text("// " + _git(root, "rev-parse", "HEAD"))


@contextmanager
def _serve(tmp_path, database, *, build=_build, broken=False):
    root = tmp_path / "installed"
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    old, new = _revisions(root)
    build(root)
    initial = dict(root=str(root), tag=_OLD, commit=old, assets_sha256=stage._asset_pin(root))
    tag_id = _git(root, "rev-parse", _NEW)
    ref = "refs/tags/" + _NEW
    docs = {
        "": dict(id=monitor.REPO_ID, full_name=monitor.REPO, private=False, archived=False, visibility="public"),
        "/releases/latest": dict(tag_name=_NEW, draft=False, prerelease=False, immutable=True,
                                 published_at="2025-01-01T00:00:00Z",
                                 html_url=f"https://github.com/{monitor.REPO}/releases/tag/{_NEW}"),
        "/git/ref/tags/" + _NEW: dict(ref=ref, object=dict(type="tag", sha=tag_id)),
        "/git/tags/" + tag_id: dict(tag=_NEW, sha=tag_id, message=_MESSAGE + "\n",
                                    object=dict(type="commit", sha=new)),
    }

    def fetch(dest, tag):
        assert tag == _NEW
        _git(dest, "init", "--template=")
        _git(dest, "remote", "add", "origin", stage._ORIGIN)
        _git(dest, "fetch", "--no-tags", str(root), ref + ":" + ref)

    def candidate_build(dest):
        build(dest)
        if broken:
            (dest / "frontend/dist/index.html").unlink()

    def launch():
        # Do not reuse the API modules loaded by other pytest cases.
        for key in tuple(sys.modules):
            if key.startswith("pivot_"):
                del sys.modules[key]
        sys.dont_write_bytecode = True
        monitor._read = docs.__getitem__
        stage._fetch = fetch
        stage._build = candidate_build
        runtime.supervise(listener=listener, home=home, settings=settings, origin=origin,
                          owner_key=owner_key, initial=initial, binding={"port": port})

    owner_key = secrets.token_urlsafe(36)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        origin = f"http://127.0.0.1:{port}"
        settings = dict(database_url=database, admin_token=secrets.token_hex(24), port=port,
                        artifacts_dir=home / "artifacts", attachments_dir=home / "attachments",
                        model_gateway_url="http://127.0.0.1:1", model_api_key="", router_model="",
                        use_fake_router=False)
        controller = multiprocessing.get_context("fork").Process(target=launch)
        controller.start()
    try:
        with httpx.Client(base_url=origin, timeout=2, trust_env=False) as client:
            _wait(client, controller=controller, state="available", installed_commit=old, update_enabled=True)
        yield origin, owner_key, old, new
    finally:
        if controller.is_alive():
            controller.terminate()
        controller.join(12)
        if controller.is_alive():
            controller.kill()
            controller.join(5)
        assert controller.exitcode == 0


def _wait(client, *, controller=None, **expected):
    deadline = time.monotonic() + 40
    status = None
    while time.monotonic() < deadline:
        if controller:
            assert controller.is_alive(), "Controller stopped before startup"
        try:
            response = client.get(_STATUS)
            if response.status_code == 200:
                status = response.json()
                if expected.items() <= status.items():
                    return
        except httpx.TransportError:
            pass  # old keep-alive sockets can close during retirement
        time.sleep(0.1)
    pytest.fail(f"Expected {expected}; last release status: {status}")


@pytest.mark.parametrize("broken", [False, True], ids=["approved-switch", "bad-build-keeps-old"])
def test_source_switch(tmp_path, database, broken):
    dsn = database.replace("postgresql+psycopg://", "postgresql://", 1)
    with psycopg.connect(dsn) as conn:
        conn.execute("INSERT INTO settings(namespace,key,value,updated_at) "
                     """VALUES ('fixture','sentinel','{"ok":true}',now())""")
    with _serve(tmp_path, database, broken=broken) as (origin, key, old, new), \
            httpx.Client(base_url=origin, timeout=3, trust_env=False) as client:
        headers = {"Origin": origin, "X-Pivot-Owner-Session": "local-owner"}
        assert client.post(_UPDATE + "prepare", json={}, headers=headers).status_code == 401
        headers["X-Pivot-Update-Key"] = key
        ticket = client.post(_UPDATE + "prepare", json={}, headers=headers).raise_for_status().json()
        assert ticket["preview"]["target_commit"] == new
        assert client.get("/pivot2/assets/main.js").text == "// " + old
        reply = client.post(_UPDATE + "confirm", json={"id": ticket["id"]}, headers=headers)
        assert reply.status_code == 202 and reply.json()["update_started"] is True
        if broken:
            _wait(client, phase="failed", installed_commit=old)
        else:
            _wait(client, state="current", installed_commit=new)
        selected = old if broken else new
        assert client.get("/pivot2/api/health").json()["contract"] == "pivot2"
        assert client.get("/pivot2/assets/main.js").text == "// " + selected
        assert client.post(_UPDATE + "confirm", json={"id": ticket["id"]}, headers=headers).status_code == 409
        with psycopg.connect(dsn) as conn:
            assert conn.execute("SELECT value FROM settings WHERE namespace='fixture' "
                                "AND key='sentinel'").fetchone() == ({"ok": True},)


def test_source_listener_resume_after_health_check():
    from tools.launch_managed_web import web_listener

    with socket.socket() as reserved:
        reserved.bind(("127.0.0.1", 0))
        address = reserved.getsockname()
    with web_listener(address[1], None) as first:
        with pytest.raises(OSError), web_listener(address[1], None):
            pytest.fail("Two active listeners")
        with socket.create_connection(address, timeout=2) as client:
            accepted, _ = first.accept()
            accepted.close()
            assert client.recv(1) == b""
    with web_listener(address[1], None) as resumed:
        assert resumed.getsockname() == address

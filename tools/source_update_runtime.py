"""Single-listener Pivot updates for one dedicated Linux instance.

The controller holds the existing listener and lease. A candidate checks its
actual ASGI health, database and assets *before* it may start its lifespan.
The old service is the only writer until it has drained and exited.
"""
from __future__ import annotations

import asyncio
import hashlib
import importlib
import json
import multiprocessing
import os
import signal
import socket
import sys
import threading
from contextlib import contextmanager
from pathlib import Path

from . import activation_receipt as receipt
from . import source_release_monitor as discovery
from . import source_service as service
from . import source_update_stage as staging
from .stage_release import canonical, private_root, require

_RECORD = "source-active.json"
_DRAIN_SECONDS = 60


def _identity(preview):
    return hashlib.sha256(receipt.encode([
        preview.target_tag, preview.target_commit, preview.notes, preview.risk,
    ])).hexdigest()


class UpdateSession:
    """One in-memory admission gate; no network-facing supervisor endpoint."""

    def __init__(self, monitor, control):
        self.monitor, self.control = monitor, control
        self.lock = threading.Lock()
        self.phase = "idle"
        self.writers = 0

    def snapshot(self):
        return dict(self.monitor.snapshot(), update_enabled=True,
                    installed_commit=self.monitor.installed[1], phase=self.phase)

    def running(self, main_file):
        return self.monitor.running(main_file)

    def submit(self, preview):
        with self.lock:
            if self.phase not in ("idle", "failed"):
                return False
            self.phase = "preparing"
            try:
                self.control.sendall(_identity(preview).encode("ascii"))
            except OSError:
                self.phase = "failed"
                return False
            return True

    def guard(self, app):
        async def guarded(scope, receive, send):
            if scope["type"] not in {"http", "websocket"}:
                return await app(scope, receive, send)
            path = scope["path"].removeprefix("/pivot2")
            write = scope.get("method") not in {"GET", "HEAD", "OPTIONS"}
            if not write:
                return await app(scope, receive, send)
            # Let leased workers upload results while refusing *new* claims.
            finishing = path == "/api/v1/worker/events" or path.startswith("/api/v1/worker/artifacts/")
            if self.phase == "switching" or (self.phase == "draining" and not finishing):
                if scope["type"] == "websocket":
                    return await send({"type": "websocket.close", "code": 1013})
                from fastapi.responses import JSONResponse
                return await JSONResponse({"detail": "更新切换中，请稍后重试。"}, status_code=503,
                                          headers={"Retry-After": "3"})(scope, receive, send)
            self.writers += 1
            try:
                return await app(scope, receive, send)
            finally:
                self.writers -= 1
        return guarded

    async def drain(self, app):
        # Check and close admission on the same event loop. The sole serving
        # process has paused maintenance/recovery and HTTP claim admission.
        from sqlalchemy import text
        self.phase = "draining"
        app.state.source_draining = True
        deadline = asyncio.get_running_loop().time() + _DRAIN_SECONDS
        while asyncio.get_running_loop().time() < deadline:
            if not (self.writers or app.state.source_maintenance or app.state.runner._active):
                with app.state.ledger.readonly() as db:
                    db.execute(text("SET LOCAL statement_timeout = '2s'"))
                    busy = db.scalar(text(
                        "SELECT EXISTS(SELECT 1 FROM jobs WHERE state='leased') "
                        "OR EXISTS(SELECT 1 FROM messages WHERE status='processing')"))
                if not busy:
                    self.phase = "switching"
                    return True
            await asyncio.sleep(0.2)
        return False


async def _preflight(app, content, entry):
    # ASGITransport does not run lifespan. In particular it cannot start the
    # candidate's recovery loop while the old child is still processing tasks.
    import httpx
    from sqlalchemy import text

    with app.state.ledger.readonly() as db:
        db.execute(text("SET TRANSACTION READ ONLY"))
        db.execute(text("SET LOCAL statement_timeout = '2s'"))
        require(db.scalar(text("SELECT version_num FROM public.alembic_version")) == "0002",
                "Incompatible schema")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1",
                                 trust_env=False) as client:
        response = await client.get("/pivot2/api/health")
        require(response.status_code == 200 and response.json().get("ok") is True
                and response.json().get("contract") == "pivot2", "Candidate not healthy")
        for path, key in (("/pivot2/", "index.html"), (entry, entry.removeprefix("/pivot2/"))):
            response = await client.get(path)
            require(response.status_code == 200 and response.content == content[key],
                    "Candidate assets differ")


async def _run(listener, control, settings, origin, owner_key, pin, instance):
    import uvicorn

    root = Path(pin["root"])
    service.checkout(root, pin["tag"], pin["commit"])
    content, entry = service.assets(root, pin["assets_sha256"])
    sys.path.insert(0, str(root))
    module = importlib.import_module("pivot_app.main")
    require(Path(module.__file__).resolve() == root / "pivot_app/main.py", "Incorrect Web application")
    from .source_update_gate import make_router
    # The credential file is the same private instance-owned path bound before
    # the fork; every monitor poll revalidates it before any API read.
    credential = importlib.import_module(".github_read_credential", __package__)
    credential.reload()
    monitor = discovery.SourceReleaseMonitor(checkout=root, installed_tag=pin["tag"],
                                              installed_commit=pin["commit"])
    state = UpdateSession(monitor, control)
    router = make_router(monitor=monitor, origin=origin, owner_key=owner_key, instance_id=instance,
                         submit=state.submit)
    cfg = module.AppSettings(**(settings | {"root_dir": root, "worker_package_root": root,
                                            "public_origin": origin}))
    app = module.create_app(cfg, release_monitor=state, source_updates=router)
    service.web_app(app, content)
    await _preflight(app, content, entry)
    control.sendall(b"ready")
    if control.recv(32) != b"activate":
        return

    class Server(uvicorn.Server):
        async def startup(self, sockets=None):
            await super().startup(sockets=sockets)
            if self.started and not self.should_exit:
                await asyncio.to_thread(service.check_local, listener.getsockname()[1], content, entry)
                control.sendall(b"serving")

    server = Server(uvicorn.Config(state.guard(app), host="127.0.0.1", port=listener.getsockname()[1],
                                   access_log=False, proxy_headers=False, log_config=None,
                                   timeout_graceful_shutdown=4, lifespan="on"))
    loop = asyncio.get_running_loop()

    async def commands():
        while True:
            message = await asyncio.to_thread(control.recv, 32)
            if message == b"drain":
                try:
                    drained = await state.drain(app)
                except Exception:
                    drained = False
                control.sendall(b"drained" if drained else b"busy")
            elif message == b"failed":
                app.state.source_draining = False
                state.phase = "failed"
            else:  # retired or supervisor gone
                server.should_exit = True
                return

    task = loop.create_task(commands())
    try:
        await server.serve(sockets=[listener])
    finally:
        task.cancel()
        control.shutdown(socket.SHUT_RDWR)


def _child(listener, control, other, settings, origin, owner_key, pin, instance):
    other.close()
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        asyncio.run(_run(listener, control, settings, origin, owner_key, pin, instance))
    except Exception:
        # The parent records a bounded state, never application exceptions.
        raise SystemExit(1) from None
    finally:
        control.close()


class _Slot:
    def __init__(self, listener, pin, settings, origin, owner_key, instance):
        self.pin = pin
        self.socket, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        self.process = multiprocessing.get_context("fork").Process(
            target=_child, args=(listener, child, self.socket, settings, origin, owner_key, pin, instance))
        self.process.start()
        child.close()

    def wait(self, expected, seconds=35):
        self.socket.settimeout(seconds)
        require(self.socket.recv(64) == expected, "Source child did not complete phase")

    def retire(self):
        self.socket.sendall(b"retire")
        self.process.join(12)
        require(self.process.exitcode == 0, "Could not retire previous source child")

    def close(self):
        self.socket.close()
        self.process.join(1)
        if self.process.is_alive():
            self.process.terminate()
            self.process.join(6)
        if self.process.is_alive():
            self.process.kill()
            self.process.join()
        self.process.close()


@contextmanager
def _standby(listener, pin, settings, origin, owner_key, instance):
    child = _Slot(listener, pin, settings, origin, owner_key, instance)
    try:
        child.wait(b"ready")
        yield child
    except BaseException:
        child.close()
        raise


def _fresh(request):
    tag, commit, notes, risk = discovery.latest_source_details()
    require(hashlib.sha256(receipt.encode([tag, commit, notes, risk])).hexdigest().encode() == request,
            "Approved source release changed")
    return tag, commit


def _activate(child, home, binding):
    # After persisting this decision, a new lifespan can write data: even if
    # readiness reporting is lost, never silently select the earlier version.
    receipt.replace(home, _RECORD, receipt.encode({"binding": binding, "active": child.pin}))
    child.socket.sendall(b"activate")
    child.wait(b"serving", 120)
    print(json.dumps({"state": "local-ready", "port": binding.get("port"), "tag": child.pin["tag"],
                      "commit": child.pin["commit"], "ingress_verified": False}), flush=True)


def supervise(*, listener, home, settings, origin, owner_key, initial, binding, credential=None):
    """Run in the single-threaded, trusted Linux launcher holding the instance lease."""
    credential = credential or importlib.import_module(".github_read_credential", __package__)
    slots = home / "source-slots"
    slots.mkdir(mode=0o700, exist_ok=True)
    private_root(slots)
    instance = hashlib.sha256(receipt.encode(binding)).hexdigest()

    def stop(*_):
        raise KeyboardInterrupt

    credential.reload()
    signal.signal(signal.SIGTERM, stop)
    with _standby(listener, initial, settings, origin, owner_key, instance) as active:
        _activate(active, home, binding)
    try:
        while True:
            active.socket.settimeout(None)
            request = active.socket.recv(128)
            require(request, "Serving child disconnected")
            retiring = False
            try:
                credential.reload()
                tag, commit = _fresh(request)
                current = Path(active.pin["root"])
                require(discovery._version(tag) > discovery._version(active.pin["tag"])
                        and commit != active.pin["commit"], "Not a newer release")
                root, table = staging.stage_release(current_root=current, slots=slots, tag=tag, commit=commit)
                pin = dict(root=str(root), tag=tag, commit=commit, assets_sha256=table)
                with _standby(listener, pin, settings, origin, owner_key, instance) as candidate:
                    credential.reload()
                    _fresh(request)
                    active.socket.sendall(b"drain")
                    active.wait(b"drained", _DRAIN_SECONDS + 5)
                    retiring = True
                    active.retire()
                    _activate(candidate, home, binding)
            except Exception:
                if retiring:
                    raise
                active.socket.sendall(b"failed")
                continue
            active.close()
            active = candidate
    except KeyboardInterrupt:
        return
    finally:
        active.close()


def active_pin(home, binding, initial):
    record = home / _RECORD
    if not os.path.lexists(record):
        return None
    obj = canonical(service.launch.read_private(record, 8192, service.source))
    require(obj.get("binding") == binding, "Different source installation")
    pin = obj["active"]
    root = Path(pin["root"])
    require(pin == initial or (root.parent == home / "source-slots"
            and root.resolve(strict=True) == root and private_root(root) == root
            and discovery._version(pin["tag"]) > discovery._version(initial["tag"])),
            "Invalid active source slot")
    return pin

"""The first-install provisioned AppSettings must reach its loopback Magpie gateway.

The private instance profile, provision() and AppSettings/TurnRunner are real.
Only the dedicated loopback gateway is a local HTTP fixture that refuses the
request, so a genuine call is observable without any simulated model result.
"""

from __future__ import annotations

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from pivot_app import AppSettings
from pivot_app.runner import TurnRunner
from pivot_app.sse import EventBus
from tools import launch_managed_web as launch
from tools import stable_source as pinned

ROOT = Path(__file__).resolve().parents[1]
_IDENTITY = "e" * 24


class _RefusingGateway(BaseHTTPRequestHandler):
    requests: list[tuple[str, str | None]] = []

    def do_POST(self):
        self.requests.append((self.path, self.headers.get("Authorization")))
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.send_response(401)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"type":"error","error":{"type":"authentication_error","message":"fixture"}}')

    def log_message(self, *_args):
        pass


def _provisioned(tmp_path: Path, port: int) -> AppSettings:
    """Real private profile and real provision()/check_foundation validation."""
    tmp_path.chmod(0o700)
    state = tmp_path / "home" / ("instance-" + _IDENTITY)
    state.mkdir(parents=True, mode=0o700)
    (state.parent).chmod(0o700)
    profile = state / "web.json"
    record = {"profile": str(profile), "http_port": 26001, "db_port": 26002,
              "magpie_port": port, "magpie_web_port": 26004,
              "db_password": "d" * 48, "admin_token": "a" * 48}
    profile.write_bytes(json.dumps(record, sort_keys=True, separators=(",", ":")).encode())
    profile.chmod(0o600)
    payload = tmp_path / "payload"
    payload.mkdir()
    _, settings = launch.provision(pinned, profile, payload)
    return AppSettings(**settings)


def test_provisioned_runner_calls_dedicated_loopback_gateway(tmp_path: Path):
    server = ThreadingHTTPServer(("127.0.0.1", 0), _RefusingGateway)
    port = server.server_address[1]
    _RefusingGateway.requests = []
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        settings = _provisioned(tmp_path, port)
        assert settings.model_gateway_url == f"http://127.0.0.1:{port}"
        assert settings.model_api_key == "pivot-local-loopback"
        assert settings.use_fake_router is False
        runner = TurnRunner(None, None, EventBus(), settings)
        # An empty key used to stop here with the exact live runner error below.
        stream_fn, config_error = runner._turn_stream("workbuddy/hy4flash")
        assert config_error is None, config_error
        # Real Anthropic stream function; no fake router and no simulated model result.
        assert stream_fn is not None
        events = asyncio.run(asyncio.wait_for(_collect(stream_fn), 10))
        assert [event.error for event in events] == ["AuthenticationError"]
        assert _RefusingGateway.requests == [("/v1/messages", "Bearer pivot-local-loopback")]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(10)


async def _collect(stream_fn):
    return [event async for event in stream_fn("sys", [{"role": "user", "content": "hi"}], [])]

"""Local PostgreSQL lifecycle, private browser access and the legacy test harness."""

from __future__ import annotations

import argparse
import json
import os
import secrets
import socket
import threading
import time
from pathlib import Path

import pgserver
import psycopg
import uvicorn
from alembic import command
from alembic.config import Config
from fastapi import HTTPException, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse
from starlette.requests import HTTPConnection
from starlette.websockets import WebSocket

from pivot_app import AppSettings, create_app
from pivot_app.api.coding_projects import private_web

ROOT = Path(__file__).resolve().parents[1]
DEV = ROOT / ".artifacts/dev"
LOGIN = ".artifacts/dev/login.sock"  # relative to ROOT to fit macOS socket path limits
DEV_SESSION = DEV / "dev-session.json"


def _load_or_create_dev_secrets(path: Path = DEV_SESSION) -> tuple[str, str]:
    """Persist loopback-only dev credentials (0600, no symlinks) across restarts."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.exists():
        if path.is_symlink():
            raise RuntimeError("refusing symlinked dev session file")
        data = json.loads(path.read_text(encoding="utf-8"))
        admin, cookie = data.get("admin_token", ""), data.get("terminal_cookie", "")
        if isinstance(admin, str) and isinstance(cookie, str) and len(admin) >= 32 and len(cookie) >= 32:
            return admin, cookie
    admin, cookie = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    tmp = path.with_suffix(".tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(tmp, flags, 0o600)
    try:
        os.write(fd, json.dumps({"admin_token": admin, "terminal_cookie": cookie}).encode("utf-8"))
    finally:
        os.close(fd)
    os.replace(tmp, path)
    return admin, cookie


def ensure_pg_and_migrate(pgdata: Path, db_name: str = "pivot2_dev", *, cleanup_mode=None):
    """The legacy installer keeps PostgreSQL resident. Development opts into stop."""
    pgdata.mkdir(parents=True, exist_ok=True)
    server = pgserver.get_server(pgdata, cleanup_mode=cleanup_mode)
    try:
        info = server.get_postmaster_info()
        if not info.socket_dir or info.hostname or info.pgdata.resolve() != pgdata.resolve():
            raise RuntimeError("expected a private Unix-socket PostgreSQL cluster")
        with psycopg.connect(server.get_uri(), autocommit=True) as conn:
            if not conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (db_name,)).fetchone():
                conn.execute(psycopg.sql.SQL("CREATE DATABASE {}").format(psycopg.sql.Identifier(db_name)))
        dsn = server.get_uri(database=db_name).replace("postgresql://", "postgresql+psycopg://", 1)
        cfg = Config(str(ROOT / "alembic.ini"))
        cfg.set_main_option("sqlalchemy.url", dsn.replace("%", "%%"))
        command.upgrade(cfg, "head")
        return server, dsn
    except BaseException:
        server.cleanup()
        raise


# The short-lived ticket travels in the URL fragment only. Neither Vite nor
# Uvicorn logs a credential. A second use of the link is rejected.
LOGIN_PAGE = """<!doctype html><meta charset=utf-8><title>Pivot</title>
<body>正在登录…<script>
const ticket = location.hash.slice(1)
history.replaceState(null, '', location.pathname)
fetch(location.pathname, {method:'POST',body:ticket}).then(r => {
  if (r.ok) location.replace('/pivot2/')
  else document.body.textContent = '登录链接已失效。请重新运行 ./pivot login'
})
</script>"""


class Login:
    def __init__(self):
        self.ticket = ""
        self.until = 0.0
        self.lock = threading.Lock()

    def listen(self):
        with socket.socket(socket.AF_UNIX) as sock:
            Path(LOGIN).unlink(missing_ok=True)
            sock.bind(LOGIN)
            sock.listen()
            while True:
                client, _ = sock.accept()
                with client, self.lock:
                    self.ticket = secrets.token_urlsafe(32)
                    self.until = time.monotonic() + 60
                    try:
                        client.sendall(self.ticket.encode())
                    except OSError:
                        pass

    def redeem(self, token: bytes):
        with self.lock:
            if time.monotonic() >= self.until or not secrets.compare_digest(token, self.ticket.encode()):
                return False
            self.until = 0
            return True


def owner_app(cfg: AppSettings, login: Login | None = None):
    """Keep the kernel's owner/worker checks, including for Vite WebSocket upgrades."""
    if len(cfg.terminal_cookie) < 32 or cfg.public_origin or cfg.cloud_origin:
        raise ValueError("expected a private loopback owner")
    app = create_app(cfg)
    if cfg.model_gateway_url.rstrip("/") not in {"", "http://127.0.0.1:1"} and login is not None:
        threading.Thread(target=app.state.model_catalog.refresh, daemon=True).start()
    host = f"127.0.0.1:{cfg.port}"

    async def entry(scope, receive, send):
        if scope["type"] == "lifespan":
            return await app(scope, receive, send)
        conn = HTTPConnection(scope)
        headers, path = conn.headers, scope["path"]
        ws = scope["type"] == "websocket"
        if not ws and path == "/api/health" and scope["method"] == "GET":
            return await app(scope, receive, send)
        if (not ws and path.startswith("/api/v1/worker/") and "origin" not in headers
                and "sec-fetch-site" not in headers):
            return await app(scope, receive, send)
        if (headers.getlist("host") == [host] and "forwarded" not in headers
                and not any(k.startswith("x-forwarded-") for k in headers)
                and ("origin" not in headers or headers.getlist("origin") == [f"http://{host}"])):
            if login and not ws and path == "/api/dev/login":
                if scope["method"] == "GET":
                    return await HTMLResponse(LOGIN_PAGE, headers={
                        "Cache-Control": "no-store", "X-Frame-Options": "DENY",
                        "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; connect-src 'self'",
                    })(scope, receive, send)
                if (scope["method"] == "POST" and "origin" in headers
                        and headers.get("content-length") == "43"
                        and login.redeem(await Request(scope, receive).body())):
                    response = Response(status_code=204)
                    response.set_cookie("pivot_owner", cfg.terminal_cookie, path="/pivot2/api",
                                        max_age=30 * 86400, httponly=True, samesite="strict")
                    return await response(scope, receive, send)
                return await Response(status_code=403)(scope, receive, send)
            try:
                private_web(conn, cfg)
            except HTTPException as exc:
                if not ws and exc.status_code == 403 and exc.detail == "请从本机工作台重新进入":
                    return await JSONResponse(
                        {"detail": "当前浏览器尚未登录本机工作台，请运行 ./pivot login 完成登录。"},
                        status_code=403,
                    )(scope, receive, send)
            else:
                return await app(scope, receive, send)
        if ws:
            return await WebSocket(scope, receive, send).close(code=1008)
        return await Response(status_code=403)(scope, receive, send)

    return entry


def local_app():
    from scripts.dev_stack import identity, save

    save(DEV / "asgi.json", identity(os.getpid()))
    login = Login()
    app = owner_app(AppSettings.from_env(), login)
    threading.Thread(target=login.listen, daemon=True).start()
    return app


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pgdata", type=Path, default=ROOT / ".artifacts/pgdata_dev")
    parser.add_argument("--port", type=int, default=8441)
    parser.add_argument("--dev", action="store_true")
    args = parser.parse_args()
    srv, dsn = ensure_pg_and_migrate(DEV / "pg" if args.dev else args.pgdata, cleanup_mode="stop")
    try:
        os.environ["PIVOT_DATABASE_URL"] = dsn
        if args.dev:
            admin_token, terminal_cookie = _load_or_create_dev_secrets()
            os.environ.update(PIVOT_ADMIN_TOKEN=admin_token, PIVOT_TERMINAL_COOKIE=terminal_cookie, PIVOT_TERMINAL_ENABLED="1")
            uvicorn.run("scripts.dev_server:local_app", factory=True, host="127.0.0.1", port=args.port,
                        proxy_headers=False, access_log=False, reload=True, timeout_graceful_shutdown=2,
                        reload_dirs=[str(p) for p in ROOT.glob("pivot_*") if p.is_dir()] + ["scripts"])
        else:
            uvicorn.run(create_app(AppSettings.from_env(root_dir=ROOT, database_url=dsn)),
                        host="127.0.0.1", port=args.port, log_level="warning")
    finally:
        srv.cleanup()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

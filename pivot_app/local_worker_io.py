"""Config rendering, private filesystem IO, and host-boundary guards for local managed workers."""

from __future__ import annotations

import json
import os
import stat
import tempfile
import tomllib
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import HTTPException, Request

from pivot_app.api.coding_projects import private_web
from pivot_app.executor_catalog import DEFAULT_EXECUTORS

SUPPORTED_LOCAL_CLASSES: tuple[str, ...] = DEFAULT_EXECUTORS.local_ids()


def _worker_env(home: Path, token: str, extra_bins: dict[str, str] | None = None) -> dict[str, str]:
    # No user HOME, Git settings, SSH credentials or control-plane environment.
    parts = [os.defpath]
    for candidate in (extra_bins or {}).values():
        parent = str(Path(candidate).parent)
        if parent and parent not in parts:
            parts.insert(0, parent)
    return {
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / "config"),
        "XDG_DATA_HOME": str(home / "data"),
        "XDG_CACHE_HOME": str(home / "cache"),
        "PATH": os.pathsep.join(parts),
        "LANG": "C.UTF-8",
        "PIVOT_MAGPIE_TOKEN": token,
    }


def _parse_managed_config(raw: str | None, server: str, directory: Path, gateway: str) -> tuple[list[str], dict[str, str]] | None:
    if raw is None:
        return [], {}
    try:
        data = tomllib.loads(raw)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    allowed_keys = {
        "server_url", "name", "state_dir", "executors", "readonly_only",
        "capacity", "heartbeat_interval_s", "managed_claude_bin", "managed_gateway_url", "managed_bins",
    }
    if (set(data.keys()) - allowed_keys
            or data.get("server_url") != server
            or data.get("name") != "worker-local"
            or data.get("state_dir") != str(directory)
            or data.get("readonly_only") is not True
            or data.get("managed_gateway_url") != gateway):
        return None
    executors = data.get("executors")
    if not isinstance(executors, list) or not all(isinstance(c, str) and c in SUPPORTED_LOCAL_CLASSES for c in executors):
        return None
    bins_raw = data.get("managed_bins") or {}
    if not isinstance(bins_raw, dict) or not all(isinstance(k, str) and k in SUPPORTED_LOCAL_CLASSES and isinstance(v, str) for k, v in bins_raw.items()):
        return None
    bins = dict(bins_raw)
    claude_bin = data.get("managed_claude_bin")
    if isinstance(claude_bin, str) and claude_bin:
        bins.setdefault("claude-code", claude_bin)
    return list(executors), bins


def _render_managed_config(server: str, directory: Path, gateway: str, executors: list[str], bins: dict[str, str]) -> str:
    ordered = [c for c in SUPPORTED_LOCAL_CLASSES if c in executors]
    lines = [
        f"server_url = {json.dumps(server)}",
        'name = "worker-local"',
        f"state_dir = {json.dumps(str(directory))}",
        f"executors = {json.dumps(ordered)}",
        "readonly_only = true",
        "capacity = 1",
        "heartbeat_interval_s = 5.0",
    ]
    if "claude-code" in bins:
        lines.append(f"managed_claude_bin = {json.dumps(bins['claude-code'])}")
    lines.append(f"managed_gateway_url = {json.dumps(gateway)}")
    extra = {k: bins[k] for k in ordered if k != "claude-code" and k in bins}
    if extra:
        lines.append("")
        lines.append("[managed_bins]")
        for key, value in extra.items():
            lines.append(f"{key} = {json.dumps(value)}")
    lines.append("")
    return "\n".join(lines)


def require_control_host(request: Request, settings) -> None:
    # Do not infer the target from browser location, Host or a reverse proxy.
    # private_web also rejects forwarded headers and verifies the owner cookie.
    if (settings is None or len(settings.terminal_cookie) < 32 or request.client is None
            or request.client.host not in {"127.0.0.1", "::1"}
            or request.url.scheme != "http"
            or request.headers.get("host") not in {f"localhost:{settings.port}", f"127.0.0.1:{settings.port}"}):
        raise HTTPException(403, "请在控制服务所在机器打开受信任的主人工作台。")
    private_web(request, settings)


def target_gateway(raw: str) -> str:
    parsed = urlsplit(raw)
    if (parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "::1"}
            or parsed.port is None or parsed.username or parsed.password or parsed.query
            or parsed.fragment or parsed.path not in {"", "/"}):
        raise ValueError("not a same-host gateway")
    return raw.rstrip("/")


def _private_directory(path: Path) -> None:
    if path.is_symlink():
        raise OSError("unexpected link")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o077:
        raise OSError("unexpected directory owner or mode")


def _private_read(path: Path) -> str | None:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    with os.fdopen(fd) as file:
        props = os.fstat(file.fileno())
        if not stat.S_ISREG(props.st_mode) or props.st_uid != os.getuid() or props.st_mode & 0o077:
            raise OSError("unexpected file owner or mode")
        return file.read(8192)


def _private_write(path: Path, text: str) -> None:
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".setup-")
    try:
        with os.fdopen(fd, "w") as file:
            file.write(text)
            file.flush()
            os.fsync(file.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)

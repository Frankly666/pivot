"""Lightweight pure-Python MCP client bridge (Streamable HTTP + stdio JSON-RPC 2.0)."""
from __future__ import annotations

import asyncio, json, logging, os, signal, time
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import select

from pivot_app.capabilities import RESERVED_ENV_NAMES, RESERVED_ENV_PREFIXES
from pivot_app.executor_catalog import augmented_path
from pivot_ledger import schema as S
from pivot_ledger.equipment import CAPABILITY_NS
from pivot_ledger.redact import redact_text

_LOG = logging.getLogger(__name__)
_PROTOCOL_VERSION = "2024-11-05"
_CLIENT_INFO = {"name": "pivot2", "version": "0.1.50"}
_CACHE_TTL_S = 60.0
_MAX_OUTPUT_CHARS = 16_000
_TOOLS_CACHE: dict[tuple[str, str], tuple[float, list[dict[str, Any]]]] = {}


def invalidate_mcp_cache(slug: str | None = None) -> None:
    if slug is None:
        _TOOLS_CACHE.clear()
        return
    for key in [k for k in _TOOLS_CACHE if k[0] == slug]:
        _TOOLS_CACHE.pop(key, None)


def _is_reserved_env(name: str) -> bool:
    return name.startswith(RESERVED_ENV_PREFIXES) or name in RESERVED_ENV_NAMES


def _server_env(declared: dict[str, Any]) -> tuple[dict[str, str], list[str]]:
    home = Path("/srv/workspace") if Path("/srv/workspace").is_dir() else Path.home()
    env = {
        "PATH": augmented_path(home),
        "HOME": str(home),
        "LANG": os.environ.get("LANG", "C.UTF-8"),
        "LC_ALL": "C.UTF-8",
        "TERM": "dumb",
    }
    if os.environ.get("USER"):
        env["USER"] = os.environ["USER"]
    missing: list[str] = []
    for name in sorted(declared or {}):
        if _is_reserved_env(name):
            continue
        value = os.environ.get(name)
        if value:
            env[name] = value
        else:
            missing.append(name)
    return env, missing


def _server_headers(declared: dict[str, Any], session_id: str | None) -> tuple[dict[str, str], list[str]]:
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    if session_id:
        headers["Mcp-Session-Id"] = session_id
    missing: list[str] = []
    for name in sorted(declared or {}):
        if _is_reserved_env(name):
            continue
        value = os.environ.get(name)
        if value:
            headers[name] = value
        else:
            missing.append(name)
    return headers, missing


def _parse_rpc_payload(text: str, content_type: str) -> dict[str, Any] | None:
    if "text/event-stream" in content_type.lower():
        last: dict[str, Any] | None = None
        for raw_line in text.splitlines():
            line = raw_line.strip()
            if not line.startswith("data:"):
                continue
            body = line[5:].strip()
            if not body or body == "[DONE]":
                continue
            try:
                parsed = json.loads(body)
            except ValueError:
                continue
            if isinstance(parsed, dict):
                last = parsed
        return last
    try:
        parsed = json.loads(text)
    except ValueError:
        return None
    return parsed if isinstance(parsed, dict) else None


async def _http_rpc(
    url: str,
    headers_decl: dict[str, Any],
    method: str,
    params: dict[str, Any],
    *,
    timeout_s: float,
    session_id: str | None = None,
) -> tuple[dict[str, Any] | None, str | None, str | None]:
    headers, _missing = _server_headers(headers_decl, session_id)
    payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    async with httpx.AsyncClient(timeout=timeout_s, follow_redirects=False) as client:
        resp = await client.post(url, headers=headers, json=payload)
    new_sid = resp.headers.get("mcp-session-id") or session_id
    if resp.status_code >= 400:
        return None, f"HTTP {resp.status_code}: {resp.text[:240]}", new_sid
    data = _parse_rpc_payload(resp.text, resp.headers.get("content-type", ""))
    if data is None:
        return None, "MCP HTTP 响应不是合法 JSON-RPC。", new_sid
    if data.get("error"):
        err = data["error"]
        msg = err.get("message") if isinstance(err, dict) else str(err)
        return None, str(msg)[:300], new_sid
    res = data.get("result")
    return (res if isinstance(res, dict) else {"value": res}), None, new_sid


async def _read_stdio_response(stdout: asyncio.StreamReader, req_id: int) -> dict[str, Any]:
    while True:
        raw = await stdout.readline()
        if not raw:
            raise EOFError("MCP 进程提前退出。")
        line = raw.decode("utf-8", errors="replace").strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        if isinstance(msg, dict) and msg.get("id") == req_id:
            return msg


async def _send_stdio(stdin: asyncio.StreamWriter, payload: dict[str, Any]) -> None:
    stdin.write((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))
    await stdin.drain()


async def _stdio_session_call(
    command: str,
    args: list[str],
    env: dict[str, str],
    method: str,
    params: dict[str, Any],
    *,
    timeout_s: float,
) -> tuple[dict[str, Any] | None, str | None]:
    proc = await asyncio.create_subprocess_exec(
        command,
        *args,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=env,
        start_new_session=True,
    )
    assert proc.stdin and proc.stdout
    try:
        async def _exchange() -> tuple[dict[str, Any] | None, str | None]:
            await _send_stdio(proc.stdin, {
                "jsonrpc": "2.0", "id": 1, "method": "initialize",
                "params": {"protocolVersion": _PROTOCOL_VERSION, "capabilities": {}, "clientInfo": _CLIENT_INFO},
            })
            init_resp = await _read_stdio_response(proc.stdout, 1)
            if init_resp.get("error"):
                return None, str(init_resp["error"])[:300]
            await _send_stdio(proc.stdin, {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})
            await _send_stdio(proc.stdin, {"jsonrpc": "2.0", "id": 2, "method": method, "params": params})
            resp = await _read_stdio_response(proc.stdout, 2)
            if resp.get("error"):
                err = resp["error"]
                return None, str(err.get("message") if isinstance(err, dict) else err)[:300]
            res = resp.get("result")
            return (res if isinstance(res, dict) else {"value": res}), None

        return await asyncio.wait_for(_exchange(), timeout=timeout_s)
    except TimeoutError:
        return None, f"MCP stdio 超时（{timeout_s:.0f}s）"
    except Exception as exc:
        return None, str(exc)[:300]
    finally:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        try:
            await asyncio.wait_for(proc.wait(), timeout=2.0)
        except Exception as exc:
            _LOG.debug("mcp stdio process wait failed: %s", exc)


def _server_spec(record: dict[str, Any]) -> dict[str, Any] | None:
    mcp_map = record.get("mcp")
    if not isinstance(mcp_map, dict) or not mcp_map:
        return None
    slug = str(record.get("slug") or "")
    raw = mcp_map.get(slug) if slug in mcp_map else next(iter(mcp_map.values()))
    return dict(raw) if isinstance(raw, dict) else None


def _format_tool_output(result: dict[str, Any]) -> str:
    blocks = result.get("content")
    parts: list[str] = []
    if isinstance(blocks, list):
        for item in blocks:
            if not isinstance(item, dict):
                parts.append(str(item))
            elif item.get("type") == "text":
                parts.append(str(item.get("text") or ""))
            elif item.get("type") == "image":
                parts.append(f"[image:{item.get('mimeType') or 'image'}]")
            else:
                parts.append(json.dumps(item, ensure_ascii=False))
    else:
        parts.append(json.dumps(result, ensure_ascii=False))
    text = "\n".join(parts).strip()
    if len(text) > _MAX_OUTPUT_CHARS:
        text = text[: _MAX_OUTPUT_CHARS - 32] + f"\n…（已截断，共 {len(text)} 字符）"
    try:
        return redact_text(text, field="mcp_output", max_chars=_MAX_OUTPUT_CHARS)
    except Exception:
        return text


async def list_server_tools(
    slug: str,
    server: dict[str, Any],
    *,
    sha256: str = "",
    timeout_s: float = 10.0,
    force: bool = False,
) -> tuple[list[dict[str, Any]], str | None]:
    cache_key = (slug, sha256)
    cached = _TOOLS_CACHE.get(cache_key)
    if not force and cached and cached[0] > time.monotonic():
        return cached[1], None
    stype = str(server.get("type") or "stdio")
    if stype == "http":
        url = str(server.get("url") or "")
        headers_decl = dict(server.get("headers") or {})
        _init, err, sid = await _http_rpc(
            url, headers_decl, "initialize",
            {"protocolVersion": _PROTOCOL_VERSION, "capabilities": {}, "clientInfo": _CLIENT_INFO},
            timeout_s=timeout_s,
        )
        if err:
            return [], err
        res, err, _sid = await _http_rpc(url, headers_decl, "tools/list", {}, timeout_s=timeout_s, session_id=sid)
    else:
        env, missing = _server_env(dict(server.get("env") or {}))
        if missing:
            return [], f"缺少环境变量：{', '.join(missing)}"
        res, err = await _stdio_session_call(
            str(server.get("command") or ""), [str(a) for a in (server.get("args") or [])],
            env, "tools/list", {}, timeout_s=timeout_s,
        )
    if err or res is None:
        return [], err or "无法获取工具列表"
    tools = [
        {
            "name": str(t.get("name") or ""),
            "description": str(t.get("description") or "")[:360],
            "inputSchema": t.get("inputSchema") if isinstance(t.get("inputSchema"), dict) else {"type": "object"},
        }
        for t in (res.get("tools") or [])
        if isinstance(t, dict) and t.get("name")
    ]
    _TOOLS_CACHE[cache_key] = (time.monotonic() + _CACHE_TTL_S, tools)
    return tools, None


async def call_server_tool(
    slug: str,
    server: dict[str, Any],
    tool_name: str,
    arguments: dict[str, Any],
    *,
    timeout_s: float = 35.0,
) -> tuple[bool, str]:
    stype = str(server.get("type") or "stdio")
    if stype == "http":
        url = str(server.get("url") or "")
        headers_decl = dict(server.get("headers") or {})
        _init, err, sid = await _http_rpc(
            url, headers_decl, "initialize",
            {"protocolVersion": _PROTOCOL_VERSION, "capabilities": {}, "clientInfo": _CLIENT_INFO},
            timeout_s=min(timeout_s, 10.0),
        )
        if err:
            return False, f"MCP {slug} 初始化失败：{err}"
        res, err, _sid = await _http_rpc(
            url, headers_decl, "tools/call", {"name": tool_name, "arguments": arguments},
            timeout_s=timeout_s, session_id=sid,
        )
    else:
        env, missing = _server_env(dict(server.get("env") or {}))
        if missing:
            return False, f"MCP {slug} 缺少环境变量：{', '.join(missing)}"
        res, err = await _stdio_session_call(
            str(server.get("command") or ""), [str(a) for a in (server.get("args") or [])],
            env, "tools/call", {"name": tool_name, "arguments": arguments}, timeout_s=timeout_s,
        )
    if err or res is None:
        return False, f"MCP {slug}.{tool_name} 调用失败：{err or '无响应'}"
    return not bool(res.get("isError")), _format_tool_output(res)


async def list_enabled_mcp_servers(ledger: Any, *, timeout_s: float = 6.0, force: bool = False) -> list[dict[str, Any]]:
    with ledger.readonly() as db:
        rows = [
            dict(r.value or {})
            for r in db.scalars(select(S.Setting).where(S.Setting.namespace == CAPABILITY_NS).order_by(S.Setting.key)).all()
            if (r.value or {}).get("kind") == "mcp" and (r.value or {}).get("enabled", True)
        ]

    async def _probe(rec: dict[str, Any]) -> dict[str, Any]:
        slug = str(rec.get("slug") or "")
        spec = _server_spec(rec)
        if spec is None:
            return {"slug": slug, "name": str(rec.get("name") or slug), "type": "unknown", "enabled": True,
                    "env_keys": [], "missing_env_keys": [], "status": "error", "error": "缺少 MCP 配置定义", "tools": []}
        stype = str(spec.get("type") or "stdio")
        decl_env = dict(spec.get("headers" if stype == "http" else "env") or {})
        env_keys = sorted(k for k in decl_env if not _is_reserved_env(k))
        missing = [k for k in env_keys if not os.environ.get(k)]
        base = {"slug": slug, "name": str(rec.get("name") or slug), "type": stype, "enabled": True,
                "env_keys": env_keys, "missing_env_keys": missing}
        if missing:
            return {**base, "status": "missing_env", "error": f"缺少环境变量：{', '.join(missing)}", "tools": []}
        tools, err = await list_server_tools(slug, spec, sha256=str(rec.get("sha256") or ""), timeout_s=timeout_s, force=force)
        return {**base, "status": "error" if err else "ready", "error": err, "tools": tools}

    if not rows:
        return []
    results = await asyncio.gather(*(_probe(r) for r in rows), return_exceptions=True)
    return [
        r if isinstance(r, dict) else {"slug": "unknown", "name": "unknown", "type": "unknown", "enabled": True,
                                      "env_keys": [], "missing_env_keys": [], "status": "error", "error": str(r), "tools": []}
        for r in results
    ]

"""Daily Codex tools for Skills, live MCP servers, plugins, and the marketplace."""
from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from pivot_app.capabilities import SLUG_PATTERN, CapabilityStore
from pivot_app.marketplace import (
    add_source, build_marketplace_snapshot, can_publish, install_marketplace_item, invalidate_source_cache, list_sources,
)
from pivot_app.marketplace_plugins import uninstall_marketplace_plugin
from pivot_app.marketplace_publish import local_skill_paths, parse_frontmatter, publish_to_source, unpublish_from_source
from pivot_app.mcp_client import _server_spec, call_server_tool, invalidate_mcp_cache, list_enabled_mcp_servers
from pivot_ledger import schema as S
from pivot_ledger.equipment import CAPABILITY_NS, capability_key
from pivot_loop import Tool, ToolCtx, ToolResult

_MAX_SKILL_CHARS = 24_000
_DIRECT_MCP_LIMIT = 24


class ReadSkillInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    slug: str = Field(min_length=1, max_length=80)


class SearchMarketplaceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(default="", max_length=120)
    kind: Literal["all", "skill", "mcp", "tool", "plugin"] = "all"


class _AssetFields(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(default="", max_length=60)
    summary: str = Field(default="", max_length=200)
    content: str = ""
    mcp_type: Literal["", "http", "stdio"] = ""
    mcp_url: str = Field(default="", max_length=400)
    mcp_command: str = Field(default="", max_length=64)
    mcp_args: list[str] = Field(default_factory=list, max_length=24)
    mcp_env_keys: list[str] = Field(default_factory=list, max_length=16)
    files: dict[str, str] = Field(default_factory=dict)


class InstallCapabilityInput(_AssetFields):
    marketplace_id: str = Field(default="", max_length=160)
    url: str = Field(default="", max_length=500)
    kind: Literal["", "skill", "mcp", "tool", "plugin"] = ""
    slug: str = Field(default="", max_length=40)
    category: str = Field(default="coding", max_length=40)
    access_tier: Literal["readonly", "worktree", "external"] = "readonly"
    content: str = Field(default="", max_length=120_000)
    plugin_yaml: dict[str, Any] | None = None


class PublishMarketplaceInput(_AssetFields):
    model_config = ConfigDict(hide_input_in_errors=True)
    action: Literal["publish", "unpublish"] = "publish"
    source_id: str = Field(default="", description="只有一个可发布目录源时可以省略。")
    kind: Literal["skill", "mcp", "plugin"]
    slug: str = Field(pattern=SLUG_PATTERN)
    version: str = ""
    category: str = ""
    publisher: str = ""
    plugin_yaml: dict[str, Any] | str | None = None


class ManageCapabilityInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["list", "enable", "disable", "toggle_auto_attach", "uninstall", "add_source"]
    kind: Literal["", "skill", "mcp", "tool", "plugin"] = ""
    slug: str = Field(default="", max_length=80)
    auto_attach: bool | None = None
    source_name: str = Field(default="", max_length=48)
    source_kind: Literal["http", "local_dir"] = "http"
    source_location: str = Field(default="", max_length=500)


class McpGatewayInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["list", "call"] = "list"
    server: str = Field(default="", max_length=64)
    tool_name: str = Field(default="", max_length=128)
    arguments: dict[str, Any] = Field(default_factory=dict)


class DynamicMcpArgs(BaseModel):
    model_config = ConfigDict(extra="allow")


def _record(runs: list[dict[str, Any]], kind: str, label: str, ok: bool, t0: float, **fields: Any) -> None:
    runs.append({"id": f"tr_{len(runs) + 1}", "kind": kind, "label": label, "ok": ok,
                 "duration_ms": int((time.monotonic() - t0) * 1000), **{k: v for k, v in fields.items() if v is not None}})


def discover_all_skills(ledger: Any, workspace: Path) -> list[dict[str, Any]]:
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    with ledger.readonly() as db:
        rows = db.scalars(select(S.Setting).where(S.Setting.namespace == CAPABILITY_NS).order_by(S.Setting.key)).all()
    for row in rows:
        rec = dict(row.value or {})
        if rec.get("kind") != "skill" or not rec.get("enabled", True):
            continue
        slug = str(rec.get("slug") or "")
        if slug and slug not in seen:
            seen.add(slug)
            out.append({"slug": slug, "name": str(rec.get("name") or slug), "summary": str(rec.get("summary") or "")[:120],
                        "source": "library", "sha256": str(rec.get("sha256") or "")})
    for _, md in local_skill_paths(workspace):
        slug = md.parent.name
        if slug in seen:
            continue
        with md.open(encoding="utf-8", errors="replace") as stream:
            fm_name, fm_desc = parse_frontmatter(stream.read(4096))
        out.append({"slug": slug, "name": fm_name or slug, "summary": fm_desc[:120], "source": "local", "path": str(md)})
    return out


def build_daily_skill_prompt(ledger: Any, workspace: Path, live_mcps: list[dict[str, Any]]) -> str:
    skills = discover_all_skills(ledger, workspace)
    lines = ["## 可直接调用的能力库与工具箱（与全站 Worker 同步）"]
    if skills:
        lines.append("已启用 Skills（匹配需求时先调用 `read_skill(slug)` 读取完整规范再执行）：")
        for s in skills[:30]:
            hint = f"：{s['summary']}" if s["summary"] else ""
            lines.append(f"- `{s['slug']}`（{s['name']}）{hint}")
    else:
        lines.append("- 当前尚无已启用 Skill；可随时用 `search_marketplace` 或 `install_capability` 安装。")
    if live_mcps:
        lines.append("已连接 MCP 服务：")
        for m in live_mcps[:16]:
            if m["status"] == "ready":
                lines.append(f"- `{m['slug']}`（{m['name']}，{len(m['tools'])} 个工具可用）")
            else:
                lines.append(f"- `{m['slug']}`（{m['name']}，{m['error'] or m['status']}）")
        lines.append("调用 MCP 可直接使用暴露的 `mcp__<slug>__<tool>` 工具，或通过 `mcp_tools(action='list'|'call', ...)` 实时访问。")
    lines.append(
        "用 `search_marketplace` 查找能力，用 `install_capability` 安装商城条目或内联定义。安装 MCP 后按实时连接结果汇报。"
        "用 `manage_capability` 启用、停用或卸载能力，插件支持卸载。"
        "用 `publish_to_marketplace` 发布已安装的能力、本地 Skill 或内联定义，传 action='unpublish' 可撤回。"
        "只有一个可发布目录源时可以省略 source_id。"
    )
    return "\n".join(lines)


def _inline_asset(inp: InstallCapabilityInput | PublishMarketplaceInput) -> dict[str, Any]:
    if inp.kind == "skill":
        return {"content": inp.content}
    if inp.kind == "mcp":
        if inp.mcp_type == "http":
            srv = {"type": "http", "url": inp.mcp_url, "headers": {k: "" for k in inp.mcp_env_keys}}
        else:
            srv = {"type": "stdio", "command": inp.mcp_command, "args": list(inp.mcp_args), "env": {k: "" for k in inp.mcp_env_keys}}
        return {"mcp": {inp.slug: srv}}
    if inp.kind == "plugin":
        return {"plugin_yaml": inp.plugin_yaml or {}, "files": inp.files}
    return {"command": inp.mcp_command, "args": list(inp.mcp_args)}


def _inline_definition(inp: InstallCapabilityInput) -> dict[str, Any]:
    return {"kind": inp.kind, "slug": inp.slug, "name": inp.name or inp.slug, "summary": inp.summary,
            "category": inp.category, "access_tier": inp.access_tier, **_inline_asset(inp)}


def _publish_definition(inp: PublishMarketplaceInput) -> dict[str, Any] | None:
    if inp.kind == "skill" and "content" in inp.model_fields_set and not inp.content.strip():
        raise ValueError("Skill 正文不能为空。发布已安装的 Skill 时请省略 content。")
    supplied = {"skill": bool(inp.content), "plugin": inp.plugin_yaml is not None or bool(inp.files),
                "mcp": any((inp.mcp_type, inp.mcp_url, inp.mcp_command, inp.mcp_args, inp.mcp_env_keys))}
    if not any(supplied.values()):
        return None
    if any(present and kind != inp.kind for kind, present in supplied.items()):
        raise ValueError("内联定义字段必须与 kind 一致。")
    if inp.kind == "mcp":
        transport = inp.mcp_type or ("http" if inp.mcp_url else "stdio")
        if transport == "http" and (not inp.mcp_url or inp.mcp_command or inp.mcp_args):
            raise ValueError("HTTP MCP 需提供 mcp_url，不能包含命令或参数。")
        if transport == "stdio" and (not inp.mcp_command or inp.mcp_url):
            raise ValueError("stdio MCP 需提供 mcp_command，不能包含 URL。")
        inp = inp.model_copy(update={"mcp_type": transport})
    return {"kind": inp.kind, "slug": inp.slug, **_inline_asset(inp)}


def _publish_source_id(ctx: dict[str, Any], inp: PublishMarketplaceInput) -> str:
    if inp.source_id.strip():
        return inp.source_id.strip()
    sources = list_sources(ctx["ledger"])
    candidates = [s for s in sources if s.get("enabled", True) and can_publish(ctx["settings"], s)]
    if len(candidates) == 1:
        return candidates[0]["id"]
    choices = "、".join(f"{s['name']}（{s['id']}）" for s in candidates or sources) or "无"
    if not candidates:
        raise ValueError(f"可发布目录源：无。已订阅目录源：{choices}。请添加本机目录源，或为 HTTP 目录源配置发布令牌。")
    raise ValueError(f"有多个可发布目录源，请指定 source_id。候选目录源：{choices}")


def _handle_publish(ctx: dict[str, Any], inp: PublishMarketplaceInput) -> str:
    target = {"source_id": _publish_source_id(ctx, inp), "kind": inp.kind, "slug": inp.slug}
    hooks = {"bus": ctx.get("bus"), "invalidate_cache": invalidate_source_cache}
    if inp.action == "unpublish":
        result = unpublish_from_source(ctx["ledger"], ctx["settings"], **target, **hooks)
        return json.dumps({**target, "ok": result["ok"], "deleted": result["deleted"]}, ensure_ascii=False)
    metadata = inp.model_dump(include={"name", "version", "summary", "category", "publisher"})
    result = publish_to_source(ctx["ledger"], ctx["plugins"], ctx["settings"], **target, **hooks,
                               **metadata, definition=_publish_definition(inp))
    return json.dumps({**target, "ok": result["ok"]}, ensure_ascii=False)


def _read_skill_text(ctx: dict[str, Any], workspace: Path, slug: str) -> str:
    for item in discover_all_skills(ctx["ledger"], workspace):
        if item["slug"] != slug:
            continue
        if item["source"] == "library" and item.get("sha256"):
            raw = CapabilityStore(ctx["ledger"], ctx["settings"]).read(item["sha256"]).decode("utf-8", errors="replace")
            return raw[:_MAX_SKILL_CHARS]
        if item.get("path"):
            return Path(item["path"]).read_text(encoding="utf-8", errors="replace")[:_MAX_SKILL_CHARS]
    raise FileNotFoundError(f"未找到已启用的 Skill：{slug}")


def _handle_manage(ctx: dict[str, Any], inp: ManageCapabilityInput) -> str:
    ledger = ctx["ledger"]
    if inp.action == "list":
        with ledger.readonly() as db:
            rows = [dict(r.value or {}) for r in db.scalars(select(S.Setting).where(S.Setting.namespace == CAPABILITY_NS).order_by(S.Setting.key)).all()]
        compact = [{"kind": r.get("kind"), "slug": r.get("slug"), "name": r.get("name"), "enabled": bool(r.get("enabled", True)),
                    "auto_attach": bool(r.get("auto_attach", True)), "access_tier": r.get("access_tier")} for r in rows]
        return json.dumps({"installed": compact}, ensure_ascii=False)
    if inp.action == "add_source":
        src = add_source(ledger, ctx["settings"], name=inp.source_name, kind=inp.source_kind, location=inp.source_location)
        if ctx.get("bus") is not None:
            ctx["bus"].publish("runtime", {"capabilities_refresh": True}, session_id="user:primary", channel="web")
        return json.dumps({"added_source": src}, ensure_ascii=False)
    if not inp.kind or not inp.slug:
        raise ValueError("enable/disable/toggle_auto_attach/uninstall 必须提供 kind 和 slug。")
    if inp.kind == "plugin":
        if inp.action != "uninstall":
            raise ValueError("插件仅支持 uninstall 操作。")
        result = uninstall_marketplace_plugin(ledger, ctx["plugins"], ctx["settings"], slug=inp.slug, bus=ctx.get("bus"))
        return json.dumps({"kind": "plugin", **result}, ensure_ascii=False)
    key = capability_key(inp.kind, inp.slug)
    if inp.action == "uninstall":
        ok = ledger.delete_setting(CAPABILITY_NS, key)
        invalidate_mcp_cache(inp.slug if inp.kind == "mcp" else None)
        if ctx.get("bus") is not None:
            ctx["bus"].publish("runtime", {"capabilities_refresh": True}, session_id="user:primary", channel="web")
        return json.dumps({"deleted": ok, "kind": inp.kind, "slug": inp.slug}, ensure_ascii=False)
    with ledger.readonly() as db:
        row = db.get(S.Setting, (CAPABILITY_NS, key))
        rec = dict(row.value or {}) if row is not None else None
    if rec is None:
        raise FileNotFoundError(f"能力不存在：{key}")
    if inp.action == "enable":
        rec["enabled"] = True
    elif inp.action == "disable":
        rec["enabled"] = False
    elif inp.action == "toggle_auto_attach":
        rec["auto_attach"] = (not bool(rec.get("auto_attach", True))) if inp.auto_attach is None else bool(inp.auto_attach)
    ledger.upsert_setting(CAPABILITY_NS, key, rec)
    invalidate_mcp_cache(inp.slug if inp.kind == "mcp" else None)
    if ctx.get("bus") is not None:
        ctx["bus"].publish("runtime", {"capabilities_refresh": True}, session_id="user:primary", channel="web")
    return json.dumps({"updated": True, "kind": inp.kind, "slug": inp.slug, "enabled": rec.get("enabled"), "auto_attach": rec.get("auto_attach")}, ensure_ascii=False)


def _read_and_search_tools(ctx: dict[str, Any], workspace: Path, runs: list[dict[str, Any]]) -> list[Tool]:
    def read_skill(_c: ToolCtx, inp: ReadSkillInput) -> ToolResult:
        t0 = time.monotonic()
        try:
            text = _read_skill_text(ctx, workspace, inp.slug)
        except Exception as exc:
            _record(runs, "read_file", f"读取技能失败：{inp.slug}", False, t0, summary=str(exc))
            return ToolResult(str(exc), is_error=True)
        _record(runs, "read_file", f"已读取技能 {inp.slug}", True, t0, summary=f"{len(text)} 字符")
        return ToolResult(text)

    def search_mp(_c: ToolCtx, inp: SearchMarketplaceInput) -> ToolResult:
        snap = build_marketplace_snapshot(ctx["ledger"], ctx["plugins"], ctx["settings"])
        needle = inp.query.strip().lower()
        hits = [
            {"id": i["id"], "kind": i["kind"], "slug": i["slug"], "name": i["name"], "summary": i["summary"],
             "verified": i["verified"], "review_required": i["review_required"], "installed": i["installed"], "env_keys": i["env_keys"]}
            for i in snap["items"]
            if (inp.kind == "all" or i["kind"] == inp.kind)
            and (not needle or needle in f"{i['name']} {i['slug']} {i['summary']} {i['category']}".lower())
        ][:16]
        return ToolResult(json.dumps({"matches": hits, "total": len(hits)}, ensure_ascii=False))

    return [
        Tool("read_skill", "读取已启用 Skill 的完整 SKILL.md 正文（支持能力库与本机 .agents/skills）。", ReadSkillInput, read_skill, read_only=True),
        Tool("search_marketplace", "搜索 Pivot 多源能力商城中的 Skill、MCP 与插件目录。", SearchMarketplaceInput, search_mp, read_only=True),
    ]


async def _live_install_status(ledger: Any, slug: str) -> dict[str, Any]:
    try:
        servers = await list_enabled_mcp_servers(ledger, force=True)
        for server in servers:
            if server["slug"] == slug:
                return {"live_status": server["status"], "live_tools": [t["name"] for t in server["tools"]],
                        "live_error": server["error"]}
        error = "在已启用的 MCP 服务中未找到刚安装的服务。"
    except Exception as exc:
        error = str(exc) or type(exc).__name__
    return {"live_status": "error", "live_tools": [], "live_error": error}


def _marketplace_tools(ctx: dict[str, Any], runs: list[dict[str, Any]]) -> list[Tool]:
    async def install_cap(_c: ToolCtx, inp: InstallCapabilityInput) -> ToolResult:
        t0 = time.monotonic()
        try:
            res = await asyncio.to_thread(
                install_marketplace_item,
                ctx["ledger"], ctx["plugins"], ctx["settings"],
                item_id=inp.marketplace_id or None, url=inp.url or None,
                definition=_inline_definition(inp) if inp.kind and inp.slug else None,
                auto_enable=True, bus=ctx.get("bus"),
            )
        except Exception as exc:
            _record(runs, "config", "安装能力失败", False, t0, summary=str(exc))
            return ToolResult(str(exc), is_error=True)
        cap = res["capability"]
        result = {"installed": True, **{k: cap[k] for k in ("kind", "slug", "name", "enabled")}}
        summary = cap["name"]
        if cap["kind"] == "mcp":
            result.update(await _live_install_status(ctx["ledger"], cap["slug"]))
            summary = f"{cap['name']} · {result['live_status']}"
        _record(runs, "config", f"已安装 {cap['kind']}:{cap['slug']}", True, t0, summary=summary)
        return ToolResult(json.dumps(result, ensure_ascii=False))

    def manage_cap(_c: ToolCtx, inp: ManageCapabilityInput) -> ToolResult:
        t0 = time.monotonic()
        try:
            out = _handle_manage(ctx, inp)
        except Exception as exc:
            _record(runs, "config", f"管理能力失败：{inp.action}", False, t0, summary=str(exc))
            return ToolResult(str(exc), is_error=True)
        _record(runs, "config", f"能力管理：{inp.action}", True, t0, summary=f"{inp.kind}:{inp.slug}" if inp.slug else inp.action)
        return ToolResult(out)

    def publish_to_marketplace(_c: ToolCtx, inp: PublishMarketplaceInput) -> ToolResult:
        t0 = time.monotonic()
        label = "撤回商城条目" if inp.action == "unpublish" else "发布商城条目"
        try:
            out = _handle_publish(ctx, inp)
        except Exception as exc:
            _record(runs, "config", f"{label}失败", False, t0, summary=str(exc))
            return ToolResult(str(exc), is_error=True)
        _record(runs, "config", label, True, t0, summary=f"{inp.kind}:{inp.slug}")
        return ToolResult(out)

    return [
        Tool("install_capability", "从商城 ID、HTTPS URL 或内联定义安装能力，并检查 MCP 实时连接。", InstallCapabilityInput, install_cap, read_only=False),
        Tool("manage_capability", "列出、启用、停用、切换自动装配、卸载能力，或订阅新的商城目录源。", ManageCapabilityInput, manage_cap, read_only=False),
        Tool("publish_to_marketplace", "发布或撤回 Skill、MCP 或插件。省略内联定义时发布已安装的能力或本地 Skill。",
             PublishMarketplaceInput, publish_to_marketplace, read_only=False),
    ]


def _mcp_gateway_tool(ctx: dict[str, Any], runs: list[dict[str, Any]]) -> Tool:
    async def mcp_gateway(_c: ToolCtx, inp: McpGatewayInput) -> ToolResult:
        t0 = time.monotonic()
        if inp.action == "list":
            live = await list_enabled_mcp_servers(ctx["ledger"])
            return ToolResult(json.dumps({"servers": live}, ensure_ascii=False))
        with ctx["ledger"].readonly() as db:
            row = db.get(S.Setting, (CAPABILITY_NS, capability_key("mcp", inp.server)))
            rec = dict(row.value or {}) if row is not None else None
        spec = _server_spec(rec) if rec else None
        if spec is None or not rec or not rec.get("enabled", True):
            return ToolResult(f"MCP 服务不可用或未启用：{inp.server}", is_error=True)
        ok, out = await call_server_tool(inp.server, spec, inp.tool_name, inp.arguments)
        _record(runs, "config", f"MCP {inp.server}.{inp.tool_name}", ok, t0, output=out[:3000])
        return ToolResult(out, is_error=not ok)

    return Tool("mcp_tools", "列出已启用 MCP 服务的实时工具清单，或动态调用任意 MCP 工具。", McpGatewayInput, mcp_gateway, read_only=False)


def _make_direct_mcp_tool(ctx: dict[str, Any], slug: str, tool_meta: dict[str, Any], runs: list[dict[str, Any]]) -> Tool:
    tname = str(tool_meta["name"])
    exposed = f"mcp__{slug}__{tname}"[:64]
    desc = f"[MCP:{slug}] {tool_meta.get('description') or tname}"[:380]

    async def _call(_c: ToolCtx, inp: DynamicMcpArgs) -> ToolResult:
        t0 = time.monotonic()
        with ctx["ledger"].readonly() as db:
            row = db.get(S.Setting, (CAPABILITY_NS, capability_key("mcp", slug)))
            rec = dict(row.value or {}) if row is not None else None
        spec = _server_spec(rec) if rec else None
        if spec is None:
            return ToolResult(f"MCP 服务已移除：{slug}", is_error=True)
        ok, out = await call_server_tool(slug, spec, tname, inp.model_dump())
        _record(runs, "config", f"MCP {slug}.{tname}", ok, t0, output=out[:3000])
        return ToolResult(out, is_error=not ok)

    return Tool(exposed, desc, DynamicMcpArgs, _call, read_only=False)


async def daily_capability_tools(ctx: dict[str, Any], workspace: Path, runs: list[dict[str, Any]]) -> tuple[list[Tool], list[dict[str, Any]]]:
    live_mcps = await list_enabled_mcp_servers(ctx["ledger"])
    tools = [*_read_and_search_tools(ctx, workspace, runs), *_marketplace_tools(ctx, runs), _mcp_gateway_tool(ctx, runs)]
    discovered = [(m["slug"], t) for m in live_mcps if m["status"] == "ready" for t in m["tools"]]
    if 0 < len(discovered) <= _DIRECT_MCP_LIMIT:
        for slug, tool_meta in discovered:
            tools.append(_make_direct_mcp_tool(ctx, slug, tool_meta, runs))
    return tools, live_mcps


def capability_tool_label(name: str, data: dict[str, Any] | None, *, done: bool = False, failed: bool = False) -> str | None:
    d = data or {}
    if name.startswith("mcp__"):
        target = name[5:].replace("__", ".")
        return f"调用 MCP 失败：{target}" if failed else f"已调用 MCP：{target}" if done else f"正在调用 MCP：{target}…"
    mapping = {
        "read_skill": ("读取技能", str(d.get("slug") or "")),
        "search_marketplace": ("搜索能力商城", str(d.get("query") or "")),
        "install_capability": ("安装能力", str(d.get("marketplace_id") or d.get("slug") or d.get("url") or "")[:36]),
        "manage_capability": ("管理能力", str(d.get("action") or "")),
        "publish_to_marketplace": ("撤回商城条目" if d.get("action") == "unpublish" else "发布商城条目", str(d.get("slug") or "")),
        "mcp_tools": ("访问 MCP 工具", f"{d.get('server') or ''}.{d.get('tool_name') or ''}".strip(".")),
    }
    if name not in mapping:
        return None
    verb, detail = mapping[name]
    suffix = f"：{detail}" if detail else ""
    return f"{verb}失败{suffix}" if failed else f"已{verb}{suffix}" if done else f"正在{verb}{suffix}…"

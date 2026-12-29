"""Daily Codex direct access to all Skills, live MCP tools, and the Skill/MCP Marketplace."""
from __future__ import annotations

import json, time
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from pivot_app.capabilities import CapabilityStore
from pivot_app.marketplace import add_source, build_marketplace_snapshot, install_marketplace_item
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


class InstallCapabilityInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    marketplace_id: str = Field(default="", max_length=160)
    url: str = Field(default="", max_length=500)
    kind: Literal["", "skill", "mcp", "tool", "plugin"] = ""
    slug: str = Field(default="", max_length=40)
    name: str = Field(default="", max_length=60)
    summary: str = Field(default="", max_length=200)
    category: str = Field(default="coding", max_length=40)
    access_tier: Literal["readonly", "worktree", "external"] = "readonly"
    content: str = Field(default="", max_length=120_000)
    mcp_type: Literal["", "http", "stdio"] = ""
    mcp_url: str = Field(default="", max_length=400)
    mcp_command: str = Field(default="", max_length=64)
    mcp_args: list[str] = Field(default_factory=list, max_length=24)
    mcp_env_keys: list[str] = Field(default_factory=list, max_length=16)
    plugin_yaml: dict[str, Any] | None = None
    files: dict[str, str] = Field(default_factory=dict)


class ManageCapabilityInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["list", "enable", "disable", "toggle_auto_attach", "uninstall", "add_source"]
    kind: Literal["", "skill", "mcp", "tool"] = ""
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


def _frontmatter(text: str) -> tuple[str, str]:
    lines = text.splitlines()
    name = desc = ""
    if lines and lines[0].strip() == "---":
        for line in lines[1:35]:
            if line.strip() == "---":
                break
            key, sep, val = line.partition(":")
            if sep and key.strip() == "name":
                name = val.strip().strip("\"'")
            elif sep and key.strip() == "description":
                desc = val.strip().strip("\"'")
    return name, desc


def _local_skill_dirs(workspace: Path) -> list[Path]:
    dirs = [workspace / ".agents" / "skills"]
    home_dir = Path.home() / ".agents" / "skills"
    if home_dir != dirs[0]:
        dirs.append(home_dir)
    return dirs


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
    for base in _local_skill_dirs(workspace):
        if not base.is_dir():
            continue
        for md in sorted(base.glob("*/SKILL.md"))[:40]:
            slug = md.parent.name
            if slug in seen:
                continue
            seen.add(slug)
            fm_name, fm_desc = _frontmatter(md.read_text(encoding="utf-8", errors="replace")[:4096])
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
        "工具箱与商城：当用户想查找、安装、编写、启用、停用或卸载 Skill / MCP 时，直接调用 "
        "`search_marketplace`、`install_capability` 或 `manage_capability` 完成并汇报结果（新安装的能力在当前会话与后续看板任务中立即共用）。"
    )
    return "\n".join(lines)


def _inline_definition(inp: InstallCapabilityInput) -> dict[str, Any]:
    if inp.kind == "skill":
        return {"kind": "skill", "slug": inp.slug, "name": inp.name or inp.slug, "summary": inp.summary,
                "category": inp.category, "access_tier": inp.access_tier, "content": inp.content}
    if inp.kind == "mcp":
        if inp.mcp_type == "http":
            srv = {"type": "http", "url": inp.mcp_url, "headers": {k: "" for k in inp.mcp_env_keys}}
        else:
            srv = {"type": "stdio", "command": inp.mcp_command, "args": list(inp.mcp_args), "env": {k: "" for k in inp.mcp_env_keys}}
        return {"kind": "mcp", "slug": inp.slug, "name": inp.name or inp.slug, "summary": inp.summary,
                "category": inp.category, "access_tier": inp.access_tier, "mcp": {inp.slug: srv}}
    if inp.kind == "plugin":
        return {"kind": "plugin", "slug": inp.slug, "name": inp.name or inp.slug, "summary": inp.summary,
                "category": inp.category, "access_tier": inp.access_tier, "plugin_yaml": inp.plugin_yaml or {}, "files": inp.files}
    return {"kind": inp.kind, "slug": inp.slug, "name": inp.name or inp.slug, "summary": inp.summary,
            "category": inp.category, "access_tier": inp.access_tier, "command": inp.mcp_command, "args": list(inp.mcp_args)}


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
        return json.dumps({"added_source": src}, ensure_ascii=False)
    if not inp.kind or not inp.slug:
        raise ValueError("enable/disable/toggle_auto_attach/uninstall 必须提供 kind 和 slug。")
    key = capability_key(inp.kind, inp.slug)
    if inp.action == "uninstall":
        ok = ledger.delete_setting(CAPABILITY_NS, key)
        invalidate_mcp_cache(inp.slug if inp.kind == "mcp" else None)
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


def _install_and_mcp_tools(ctx: dict[str, Any], runs: list[dict[str, Any]]) -> list[Tool]:
    def install_cap(_c: ToolCtx, inp: InstallCapabilityInput) -> ToolResult:
        t0 = time.monotonic()
        try:
            res = install_marketplace_item(
                ctx["ledger"], ctx["plugins"], ctx["settings"],
                item_id=inp.marketplace_id or None, url=inp.url or None,
                definition=_inline_definition(inp) if inp.kind and inp.slug else None,
                auto_enable=True, bus=ctx.get("bus"),
            )
        except Exception as exc:
            _record(runs, "config", "安装能力失败", False, t0, summary=str(exc))
            return ToolResult(str(exc), is_error=True)
        cap = res["capability"]
        _record(runs, "config", f"已安装 {cap['kind']}:{cap['slug']}", True, t0, summary=cap.get("name"))
        return ToolResult(json.dumps({"installed": True, "kind": cap["kind"], "slug": cap["slug"], "name": cap["name"], "enabled": cap["enabled"]}, ensure_ascii=False))

    def manage_cap(_c: ToolCtx, inp: ManageCapabilityInput) -> ToolResult:
        t0 = time.monotonic()
        try:
            out = _handle_manage(ctx, inp)
        except Exception as exc:
            _record(runs, "config", f"管理能力失败：{inp.action}", False, t0, summary=str(exc))
            return ToolResult(str(exc), is_error=True)
        _record(runs, "config", f"能力管理：{inp.action}", True, t0, summary=f"{inp.kind}:{inp.slug}" if inp.slug else inp.action)
        return ToolResult(out)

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

    return [
        Tool("install_capability", "从商城 ID、HTTPS URL 或内联定义安装 Skill、MCP 或插件，立即热生效。", InstallCapabilityInput, install_cap),
        Tool("manage_capability", "列出、启用、停用、切换自动装配、卸载能力，或订阅新的商城目录源。", ManageCapabilityInput, manage_cap),
        Tool("mcp_tools", "列出已启用 MCP 服务的实时工具清单，或动态调用任意 MCP 工具。", McpGatewayInput, mcp_gateway),
    ]


def _core_cap_tools(ctx: dict[str, Any], workspace: Path, runs: list[dict[str, Any]]) -> list[Tool]:
    return [*_read_and_search_tools(ctx, workspace, runs), *_install_and_mcp_tools(ctx, runs)]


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

    return Tool(exposed, desc, DynamicMcpArgs, _call)


async def daily_capability_tools(ctx: dict[str, Any], workspace: Path, runs: list[dict[str, Any]]) -> tuple[list[Tool], list[dict[str, Any]]]:
    live_mcps = await list_enabled_mcp_servers(ctx["ledger"])
    tools = _core_cap_tools(ctx, workspace, runs)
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
        "mcp_tools": ("访问 MCP 工具", f"{d.get('server') or ''}.{d.get('tool_name') or ''}".strip(".")),
    }
    if name not in mapping:
        return None
    verb, detail = mapping[name]
    suffix = f"：{detail}" if detail else ""
    return f"{verb}失败{suffix}" if failed else f"已{verb}{suffix}" if done else f"正在{verb}{suffix}…"

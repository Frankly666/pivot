"""Codex-grade Daily agent: workspace files, guarded shell commands, tasks, and Pivot config."""
from __future__ import annotations

import asyncio, json, os, re, signal, subprocess, tempfile, time, uuid
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from pivot_app.actions import publish_task
from pivot_app.daily_capabilities import build_daily_skill_prompt, capability_tool_label, daily_capability_tools
from pivot_app.daily_config import (InspectInput, ProposeInput, _DailyLiveEmitter, _config_snapshot, _tool_status_label, build_proposal)
from pivot_app.executor_catalog import ALL_EXECUTOR_IDS, augmented_path
from pivot_app.turns import plugin_task_spec
from pivot_ledger import schema as S
from pivot_ledger.memory import excerpt, memory, recent_history, summary_context
from pivot_ledger.turn_commit import TurnCommit
from pivot_loop import Tool, ToolCtx, ToolResult, run_turn

_IGNORED_DIRS = frozenset({".git", "node_modules", "__pycache__", ".venv"})
_FORBIDDEN_NAMES = frozenset({"owner.key", "console.key", "gateway.key", "postgres.key", "enrollment.json", "worker.toml", "shadow", "marketplace-tokens.json"})
_FORBIDDEN_PREFIXES = ("/srv/pivot-prod/state", "/var/lib/pivot2-agent", "/etc/shadow")
_BLOCKED_CMD_RE = re.compile(
    r"(rm\s+-[a-zA-Z]*[rf][a-zA-Z]*\s+/(\s|$|\*)|\bmkfs\b|\b(shutdown|reboot|halt|poweroff)\b"
    r"|dd\s+.*of=/dev/|:\(\)\s*\{|(owner|console|gateway|postgres)\.key"
    r"|/srv/pivot-prod/state|pivot2-agent/env|enrollment\.json|worker\.toml|marketplace-tokens[^/]*\.json)", re.IGNORECASE)
_MODEL_OUT_LIMIT, _BLOCK_OUT_LIMIT, CODEX_SOFT_BUDGET_S = 12_000, 4_000, 180.0


class RunCommandInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    command: str = Field(min_length=1, max_length=2000); cwd: str = Field(default="", max_length=500); timeout_s: int = Field(default=25, ge=1, le=90)
class ReadFileInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(min_length=1, max_length=500); start_line: int = Field(default=1, ge=1); end_line: int = Field(default=200, ge=1, le=1000)
class WriteFileInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(min_length=1, max_length=500); content: str = Field(max_length=512_000); mode: Literal["overwrite", "append"] = "overwrite"
class ListFilesInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(default=".", max_length=500); pattern: str = Field(default="*", max_length=120); max_entries: int = Field(default=80, ge=1, le=200)
class SearchFilesInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=1, max_length=200); path: str = Field(default=".", max_length=500); max_matches: int = Field(default=40, ge=1, le=100)
class ManageTasksInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["list", "create"]; title: str = Field(default="", max_length=200); goal: str = Field(default="", max_length=4000)
    plugin: str = Field(default="", max_length=80); limit: int = Field(default=12, ge=1, le=30)


class AutoConfigureInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    include_worktree: bool = True; prefer_flash_main: bool = True


def resolve_workspace(settings: Any) -> Path:
    srv = Path("/srv/workspace")
    if srv.is_dir():
        return srv.resolve()
    return Path(settings.root_dir).resolve()


def _is_forbidden_path(path: Path) -> bool:
    text = str(path.resolve(strict=False))
    if path.name.startswith(".marketplace-tokens-") or Path(text).name.startswith(".marketplace-tokens-"):
        return True
    if path.name in _FORBIDDEN_NAMES or Path(text).name in _FORBIDDEN_NAMES:
        return True
    if any(text == p or text.startswith(p + "/") for p in _FORBIDDEN_PREFIXES):
        return True
    return "/state/" in text and text.endswith(".key")


def _resolve_target(workspace: Path, raw: str, *, must_stay_inside: bool) -> Path:
    candidate = Path(raw)
    target = candidate.resolve(strict=False) if candidate.is_absolute() else (workspace / raw).resolve(strict=False)
    if must_stay_inside and not target.is_relative_to(workspace):
        raise ValueError("路径必须位于工作区内。")
    if _is_forbidden_path(target):
        raise ValueError("拒绝访问受保护的密钥或系统路径。")
    return target


def _sanitized_env(workspace: Path) -> dict[str, str]:
    env = {"PATH": augmented_path(workspace), "HOME": str(workspace), "LANG": os.environ.get("LANG", "C.UTF-8"), "LC_ALL": "C.UTF-8", "TERM": "dumb", "PIVOT_WORKSPACE": str(workspace)}
    if os.environ.get("USER"): env["USER"] = os.environ["USER"]
    return env


def _clip(text: str, limit: int) -> str:
    if len(text) <= limit: return text
    suffix = f"\n…（已截断，共 {len(text)} 字符）"
    return text[:max(0, limit - len(suffix))] + suffix


def _fit_daily_blocks(blocks: list[dict[str, Any]], budget: int = 48_000) -> list[dict[str, Any]]:
    if len(json.dumps(blocks, ensure_ascii=False)) <= budget: return blocks
    current = list(blocks)
    for cap in (1_200, 400, 160):
        current = [
            {**b, "items": [{**it, "output": _clip(it["output"], cap)} if isinstance(it.get("output"), str) else dict(it) for it in b["items"]]}
            if b.get("kind") == "tool_runs" and isinstance(b.get("items"), list) else b for b in current
        ]
        if len(json.dumps(current, ensure_ascii=False)) <= budget: return current
    return [{**b, "items": [{k: v for k, v in it.items() if k != "output"} for it in b["items"]]}
            if b.get("kind") == "tool_runs" and isinstance(b.get("items"), list) else b for b in current]


def _record(runs: list[dict[str, Any]], kind: str, label: str, ok: bool, started: float, **fields: Any) -> None:
    runs.append({"id": f"tr_{len(runs) + 1}", "kind": kind, "label": label, "ok": ok,
                 "duration_ms": int((time.monotonic() - started) * 1000), **{k: v for k, v in fields.items() if v is not None}})


def _exec_shell(workspace: Path, inp: RunCommandInput, cancel: asyncio.Event | None) -> tuple[bool, int | None, str, str]:
    if _BLOCKED_CMD_RE.search(inp.command):
        return False, None, str(workspace), "安全策略已拦截危险命令或敏感文件访问。"
    run_dir = _resolve_target(workspace, inp.cwd or ".", must_stay_inside=False)
    if not run_dir.is_dir():
        return False, None, str(run_dir), f"工作目录不存在：{run_dir}"
    deadline = time.monotonic() + inp.timeout_s
    with tempfile.TemporaryFile(mode="w+b") as sink:
        proc = subprocess.Popen(
            ["/bin/bash", "-lc", inp.command], cwd=str(run_dir), env=_sanitized_env(workspace),
            stdout=sink, stderr=subprocess.STDOUT, start_new_session=True,
        )
        aborted = timed_out = False
        while proc.poll() is None:
            if cancel is not None and cancel.is_set():
                aborted = True
                break
            if time.monotonic() > deadline:
                timed_out = True
                break
            time.sleep(0.1)
        if aborted or timed_out:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait(timeout=5)
        sink.seek(0)
        output = sink.read(256_000).decode("utf-8", errors="replace")
    if aborted:
        return False, proc.returncode, str(run_dir), output + "\n[已停止]"
    if timed_out:
        return False, proc.returncode, str(run_dir), output + f"\n[超时：{inp.timeout_s}s]"
    return proc.returncode == 0, proc.returncode, str(run_dir), output


def _read_file_lines(workspace: Path, inp: ReadFileInput) -> tuple[str, str]:
    target = _resolve_target(workspace, inp.path, must_stay_inside=False)
    if not target.is_file():
        raise FileNotFoundError(f"文件不存在：{target}")
    start, end = inp.start_line, max(inp.start_line, inp.end_line)
    lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
    picked = [f"{idx}: {lines[idx - 1]}" for idx in range(start, min(end, len(lines)) + 1)]
    return str(target), _clip("\n".join(picked), 16_000)


def _write_file_content(workspace: Path, inp: WriteFileInput) -> tuple[str, int]:
    target = _resolve_target(workspace, inp.path, must_stay_inside=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    data = inp.content.encode("utf-8")
    with target.open("ab" if inp.mode == "append" else "wb") as handle:
        handle.write(data)
    if str(workspace) == "/srv/workspace":
        try:
            os.chmod(target, 0o664)
        except OSError:
            pass
    return str(target), len(data)


def _list_dir(workspace: Path, inp: ListFilesInput) -> tuple[str, list[str]]:
    base = _resolve_target(workspace, inp.path, must_stay_inside=True)
    if not base.is_dir():
        raise FileNotFoundError(f"目录不存在：{base}")
    entries: list[str] = []
    for child in sorted(base.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
        if child.name in _IGNORED_DIRS or not child.match(inp.pattern):
            continue
        rel = str(child.relative_to(workspace))
        entries.append(f"[dir] {rel}" if child.is_dir() else f"{rel} ({child.stat().st_size} B)")
        if len(entries) >= inp.max_entries:
            break
    return str(base), entries


def _search_dir(workspace: Path, inp: SearchFilesInput) -> list[str]:
    base = _resolve_target(workspace, inp.path, must_stay_inside=True)
    needle, hits = inp.query.lower(), []
    for root, dirs, files in os.walk(base):
        dirs[:] = sorted(d for d in dirs if d not in _IGNORED_DIRS)
        for name in sorted(files):
            fp = Path(root) / name
            if _is_forbidden_path(fp) or fp.stat().st_size > 512_000:
                continue
            text = fp.read_text(encoding="utf-8", errors="replace")
            for idx, line in enumerate(text.splitlines(), 1):
                if needle in line.lower():
                    hits.append(f"{fp.relative_to(workspace)}:{idx}: {line.strip()[:160]}")
                    if len(hits) >= inp.max_matches:
                        return hits
    return hits


def _handle_tasks(ctx: dict[str, Any], inp: ManageTasksInput) -> tuple[str, str]:
    if inp.action == "list":
        with ctx["ledger"].readonly() as db:
            rows = list(db.scalars(
                select(S.Task).where(S.Task.session_id == "user:primary")
                .order_by(S.Task.updated_at.desc()).limit(inp.limit),
            ))
        data = [{"id": r.id, "goal": (r.goal or "")[:120], "state": r.state, "plugin": r.plugin,
                 "executor": (r.model_policy or {}).get("executor"), "updated_at": r.updated_at.isoformat()} for r in rows]
        return f"共 {len(data)} 条任务", json.dumps(data, ensure_ascii=False)
    if not inp.title.strip() or not inp.goal.strip():
        raise ValueError("创建任务必须提供 title 和 goal。")
    plugins = ctx["plugins"]
    chosen = plugins.get(inp.plugin) if inp.plugin else None
    if chosen is None and not inp.plugin:
        names = sorted(plugins.names()) if hasattr(plugins, "names") else []
        candidates = [plugins.get(n) for n in names if plugins.get(n) is not None]
        chosen = (
            next((p for p in candidates if p.manifest.access == "readonly" and p.manifest.runner.executor in ALL_EXECUTOR_IDS), None)
            or next((p for p in candidates if p.manifest.access == "readonly"), None)
            or (candidates[0] if candidates else None)
        )
    if chosen is None:
        raise ValueError(f"未找到可用插件：{inp.plugin or '默认插件'}")
    spec = plugin_task_spec(chosen, ctx["ledger"], title=inp.title.strip(), goal=inp.goal.strip(), session_id="user:primary")
    created = ctx["ledger"].create_task(f"daily_{uuid.uuid4().hex[:12]}", spec)
    publish_task(ctx["bus"], created)
    return f"已创建任务 {created.id}", json.dumps({"id": created.id, "title": inp.title.strip(), "goal": created.goal, "state": created.state}, ensure_ascii=False)


def _codex_label(name: str, data: dict[str, Any] | None, *, done: bool = False, failed: bool = False) -> str:
    d = data or {}
    cap_label = capability_tool_label(name, d, done=done, failed=failed)
    if cap_label is not None:
        return cap_label
    mapping = {
        "run_command": ("运行命令", str(d.get("command") or "")[:40]),
        "read_file": ("读取文件", str(d.get("path") or "")),
        "write_file": ("写入文件", str(d.get("path") or "")),
        "list_files": ("列出目录", str(d.get("path") or ".")),
        "search_files": ("搜索文件", str(d.get("query") or "")[:32]),
        "manage_tasks": ("管理任务", str(d.get("action") or "")),
        "auto_configure_pivot": ("一键自动配齐", ""),
    }
    if name not in mapping:
        return _tool_status_label(name, d, done=done, failed=failed)
    verb, detail = mapping[name]
    suffix = f"：{detail}" if detail else ""
    return f"{verb}失败{suffix}" if failed else f"已{verb}{suffix}" if done else f"正在{verb}{suffix}…"


def _file_tools(workspace: Path, cancel: asyncio.Event | None, runs: list[dict[str, Any]]) -> list[Tool]:
    def _run_tool(kind: str, label_err: str, fn, *args, **meta_err) -> ToolResult:
        t0 = time.monotonic()
        try:
            label, payload, fields = fn(*args)
        except Exception as exc:
            _record(runs, kind, label_err, False, t0, **{**meta_err, "summary": str(exc)})
            return ToolResult(str(exc), is_error=True)
        _record(runs, kind, label, True, t0, **fields)
        return ToolResult(payload)

    def cmd_tool(_c: ToolCtx, inp: RunCommandInput) -> ToolResult:
        t0 = time.monotonic()
        try: ok, code, cwd, out = _exec_shell(workspace, inp, cancel)
        except Exception as exc:
            _record(runs, "command", "运行命令失败", False, t0, command=inp.command, output=_clip(str(exc), _BLOCK_OUT_LIMIT))
            return ToolResult(str(exc), is_error=True)
        _record(runs, "command", f"命令退出码 {code}" if code is not None else "命令未执行", ok, t0,
                command=inp.command, cwd=cwd, exit_code=code, output=_clip(out, _BLOCK_OUT_LIMIT))
        return ToolResult(f"[cwd={cwd} exit={code}]\n{_clip(out, _MODEL_OUT_LIMIT)}", is_error=not ok)

    def read_tool(_c: ToolCtx, inp: ReadFileInput) -> ToolResult:
        return _run_tool("read_file", f"读取失败：{inp.path}",
                         lambda: (lambda p, c: (f"读取 {Path(p).name}", c, {"path": p, "summary": f"第 {inp.start_line}–{inp.end_line} 行"}))(*_read_file_lines(workspace, inp)), path=inp.path)

    def write_tool(_c: ToolCtx, inp: WriteFileInput) -> ToolResult:
        return _run_tool("write_file", f"写入失败：{inp.path}",
                         lambda: (lambda p, s: (f"写入 {Path(p).name}", f"已写入 {p}（{s} 字节）。", {"path": p, "summary": f"{inp.mode} · {s} B"}))(*_write_file_content(workspace, inp)), path=inp.path)

    def list_tool(_c: ToolCtx, inp: ListFilesInput) -> ToolResult:
        return _run_tool("list_files", f"列出失败：{inp.path}",
                         lambda: (lambda b, e: (f"列出 {Path(b).name}", "\n".join(e) or "（空目录）", {"path": b, "summary": f"{len(e)} 项"}))(*_list_dir(workspace, inp)), path=inp.path)

    def search_tool(_c: ToolCtx, inp: SearchFilesInput) -> ToolResult:
        return _run_tool("search", f"搜索失败：{inp.query}",
                         lambda: (lambda h: (f"搜索「{inp.query}」", "\n".join(h) or "（无匹配）", {"path": inp.path, "summary": f"{len(h)} 处匹配"}))(_search_dir(workspace, inp)))

    return [
        Tool("run_command", "在执行机上运行 bash 命令（默认工作区 cwd，禁止读取密钥）。", RunCommandInput, cmd_tool),
        Tool("read_file", "读取工作区或系统非敏感文本文件（带行号）。", ReadFileInput, read_tool, read_only=True),
        Tool("write_file", "在工作区内创建、覆盖或追加写入文件。", WriteFileInput, write_tool),
        Tool("list_files", "列出工作区目录内容。", ListFilesInput, list_tool, read_only=True),
        Tool("search_files", "在工作区内按子串搜索文件内容。", SearchFilesInput, search_tool, read_only=True),
    ]


def _ops_tools(ctx: dict[str, Any], runs: list[dict[str, Any]], traces: list[dict[str, Any]],
               proposals: list[dict[str, Any]]) -> list[Tool]:
    def task_tool(_c: ToolCtx, inp: ManageTasksInput) -> ToolResult:
        t0 = time.monotonic()
        try:
            summary, payload = _handle_tasks(ctx, inp)
        except Exception as exc:
            _record(runs, "tasks", f"任务操作失败：{inp.action}", False, t0, summary=str(exc))
            return ToolResult(str(exc), is_error=True)
        _record(runs, "tasks", summary, True, t0, summary=inp.title or summary)
        return ToolResult(payload)

    def inspect_tool(_c: ToolCtx, inp: InspectInput) -> ToolResult:
        traces.append({"tool": "inspect_pivot_config", "label": f"已检查 {inp.focus} 配置"})
        return ToolResult(json.dumps(_config_snapshot(ctx, inp.focus, include_acp=True), ensure_ascii=False))

    def propose_tool(_c: ToolCtx, inp: ProposeInput) -> ToolResult:
        if len(proposals) >= 5:
            return ToolResult("单回合最多提议 5 项变更，请先让用户确认。", is_error=True)
        proposal, err = build_proposal(ctx, inp)
        if err or proposal is None:
            return ToolResult(err or "无效提议", is_error=True)
        proposals.append(proposal)
        return ToolResult(json.dumps({"queued": True, "proposal_id": proposal["id"], "title": proposal["title"],
                                      "note": "变更确认卡已生成（尚未生效，需用户点击「应用变更」）。请立即用中文向用户总结并结束本轮，切勿重复检查或提议。"}, ensure_ascii=False))

    def auto_cfg_tool(_c: ToolCtx, inp: AutoConfigureInput) -> ToolResult:
        from pivot_app.agent_orchestration import auto_configure_environment
        t0 = time.monotonic()
        try:
            result = auto_configure_environment(ctx["ledger"], ctx["settings"], ctx["catalog"], include_worktree=inp.include_worktree, prefer_flash_main=inp.prefer_flash_main, bus=ctx.get("bus"))
        except Exception as exc:
            _record(runs, "config", "一键自动配齐失败", False, t0, summary=str(exc))
            return ToolResult(str(exc), is_error=True)
        _record(runs, "config", "已完成一键自动配齐", True, t0, summary=result.get("summary"))
        return ToolResult(json.dumps(result, ensure_ascii=False))

    return [
        Tool("manage_tasks", "查看当前看板任务列表，或创建并派发新任务。", ManageTasksInput, task_tool),
        Tool("auto_configure_pivot", "一次性自动完成主脑 Flash 模型选优、修复失效模型、启用所有已装官方 Agent 并开放工作区读写权限，直接生效无需逐张确认卡片。", AutoConfigureInput, auto_cfg_tool),
        Tool("inspect_pivot_config", "只读查看 Pivot 配置（主脑模型、全部 7 个执行器档案、工作机与能力库）。", InspectInput, inspect_tool, read_only=True),
        Tool("propose_config_change", "提交单条微调配置变更卡（仅用于用户明确指定的单项微调，勿用于一键初始化）。", ProposeInput, propose_tool, read_only=True),
    ]


def _codex_tools(ctx: dict[str, Any], workspace: Path, cancel: asyncio.Event | None,
                 runs: list[dict[str, Any]], traces: list[dict[str, Any]], proposals: list[dict[str, Any]]) -> list[Tool]:
    return [*_file_tools(workspace, cancel, runs), *_ops_tools(ctx, runs, traces, proposals)]


def _codex_transcript(ctx: dict[str, Any], message: Any) -> list[dict[str, Any]]:
    from pivot_app.attachments import load_message_content
    with ctx["ledger"].readonly() as db:
        memo = memory(db, message.session_id)
        history = recent_history(db, message.session_id, None, memo, limit=20)
    transcript = [{"role": m.role, "content": excerpt(m.text, 4000)} for m in history if m.text]
    if transcript and transcript[0]["role"] == "assistant":
        transcript.pop(0)
    prompt = ("历史摘要：" + summary_context(memo) + "\n\n" if summary_context(memo) else "") + message.text
    content = load_message_content(ctx["ledger"], ctx["settings"], message, prompt, ctx["catalog"])
    return [*transcript, {"role": "user", "content": [*content.blocks, {"type": "text", "text": prompt}]}]


def _codex_system(workspace: Path, extra_context: str = "") -> str:
    base = (
        f"你是 Pivot 的 Codex 级工作与机器助手。当前默认工作区：{workspace}。\n"
        "你可以直接调用 run_command 在机器上运行命令，用 read_file/write_file/list_files/search_files "
        "读写工作区文件、处理办公与开发任务，用 manage_tasks 查看或创建看板任务，"
        "用 inspect_pivot_config 检查主脑模型、全部 7 个官方 Agent（含 Gemini/OpenCode/Goose ACP）、节点与能力库，"
        "需要修改 Pivot 系统配置时用 propose_config_change 生成可确认变更卡。\n"
        "规则：\n"
        "1. 始终使用自然简体中文回复与说明，严禁输出英文开场白（如 I'll inspect...）。\n"
        "2. 当用户要求「一键检查并配置环境」或批量修复 Agent 时，直接调用 1 次 auto_configure_pivot 即可自动完成并立即生效，再用简明中文汇报结果，切勿生成多张碎配置卡片！仅在用户明确提出单项微调时才用 propose_config_change。\n"
        f"3. {workspace}/.local/bin 已加入 PATH 且 Pivot 会自动探测该目录；安装任何 CLI 并确认 --version 后，须立即调用 auto_configure_pivot 一次性启用并绑定模型与 worktree 权限（切勿让用户手动改 PATH 或为新装 CLI 生成单条确认卡）。\n"
        "4. propose_config_change 返回 queued: true 后须立即用中文总结并结束本轮，切勿重复提议；先查看真实结果再汇报，不要编造输出。"
    )
    return f"{base}\n\n{extra_context}" if extra_context else base


async def _finalize_codex_reply(stream: Any, system: str, runs: list[dict[str, Any]],
                                traces: list[dict[str, Any]], proposals: list[dict[str, Any]]) -> str:
    summary = {
        "tool_runs": [{"kind": r.get("kind"), "label": r.get("label"), "ok": r.get("ok"), "command": r.get("command"), "summary": r.get("summary")} for r in runs[-10:]],
        "traces": [t.get("label") for t in traces[-6:]],
        "proposals": [{"title": p.get("title"), "summary": p.get("summary")} for p in proposals],
    }
    prompt = (
        "工具调用已达本轮上限，请不再调用任何工具，直接基于以下真实执行记录用简洁简体中文总结结果与下一步建议：\n"
        + json.dumps(summary, ensure_ascii=False)
    )
    chunks: list[str] = []
    try:
        async for ev in stream(system, [{"role": "user", "content": prompt}], []):
            kind = ev.get("kind") if isinstance(ev, dict) else getattr(ev, "kind", "")
            if kind == "text_delta":
                chunks.append(str(ev.get("text") if isinstance(ev, dict) else getattr(ev, "text", "")))
    except Exception:
        chunks.clear()
    text = "".join(chunks).strip()
    if text:
        return text
    if proposals:
        titles = "、".join(str(p.get("title") or "配置变更") for p in proposals)
        return f"已完成检查并生成待确认变更卡：{titles}。请核对卡片后点击「应用变更」。"
    if runs or traces:
        return f"已完成 {len(runs)} 项操作与 {len(traces)} 项配置检查，详情见上方记录。"
    return "本轮工具调用较多，已为你收束，请补充更具体的目标后重试。"


async def answer_codex(runner: Any, message: Any, stream: Any, owner: str, attempt: int):
    started_at = time.monotonic()
    ctx = {"ledger": runner._ledger, "settings": runner._settings, "catalog": runner._catalog,
           "plugins": runner._plugins, "bus": runner._bus, "local_worker": getattr(runner, "_local_worker", None)}
    workspace = resolve_workspace(runner._settings)
    runs, traces, proposals, audit = [], [], [], []
    cap_tools, live_mcps = await daily_capability_tools(ctx, workspace, runs)
    system = _codex_system(workspace, build_daily_skill_prompt(ctx["ledger"], workspace, live_mcps))
    cancel = runner._aborts.setdefault(message.turn_id, asyncio.Event())
    live = _DailyLiveEmitter(runner._bus, message.session_id, message.turn_id, "codex", label_fn=_codex_label)
    live.publish("connecting", "正在连接模型并分析需求…", force=True)
    parts, usage, overflow, stopped = [], {}, False, False
    try:
        async for ev in run_turn(system, _codex_transcript(ctx, message),
                                 [*_codex_tools(ctx, workspace, cancel, runs, traces, proposals), *cap_tools],
                                 stream, cancel_event=cancel, max_rounds=14, max_tool_batch=24, on_live=live.on_live):
            if time.monotonic() - started_at >= CODEX_SOFT_BUDGET_S and (runs or traces or proposals):
                overflow = True; break
            if ev.kind == "text_delta" and ev.text: parts.append(ev.text)
            elif ev.kind == "tool_start": parts.clear(); audit.append({"name": ev.tool_name}); live.tool_start(ev)
            elif ev.kind == "tool_end": live.tool_end(ev)
            elif ev.kind == "thinking_duration" and ev.thinking_duration_ms is not None: live.duration_ms = ev.thinking_duration_ms
            elif ev.kind == "turn_end": usage, parts = ev.usage, parts or ([ev.text] if ev.text else [])
            elif ev.kind == "error":
                if cancel.is_set() or ev.error == "aborted": stopped = True; break
                if ev.error in {"max_rounds_exceeded", "tool_batch_limit"} or (ev.error in {"APITimeoutError", "TimeoutError"} and (runs or traces or proposals)):
                    overflow = True; break
                raise RuntimeError(ev.error)
    except TimeoutError:
        if not (runs or traces or proposals): raise
        overflow = True
    if stopped: return TurnCommit(message.turn_id, owner, attempt, "本回合已停止。", stopped=True), usage, None
    live.flush_text()
    reply = (await _finalize_codex_reply(stream, system, runs, traces, proposals)) if overflow else (
        "".join(parts).strip() or ("已生成配置变更卡，请核对后点击「应用变更」。" if proposals else "已完成操作，详情见上方记录。" if runs else "已完成检查。"))
    meta = [{"kind": "turn_meta", "worked_seconds": max(0, int(time.monotonic() - started_at))}]
    blocks = _fit_daily_blocks(meta + ([{"kind": "tool_runs", "items": runs}] if runs else []) + ([{"kind": "config_trace", "items": traces}] if traces else []) + proposals)
    reasoning = {"kind": "reasoning", "text": "".join(live.thinking), "duration_ms": live.duration_ms} if live.thinking else None
    return TurnCommit(message.turn_id, owner, attempt, reply, tool_calls=audit, daily_blocks=blocks), usage, reasoning

"""Curated zero-server Skill & MCP marketplace seed catalog (Registry v1)."""
from __future__ import annotations

import hashlib
from typing import Any

BUILTIN_CATALOG_ID = "pivot-official"
BUILTIN_CATALOG_NAME = "Pivot 精选官方目录"

MARKETPLACE_CATEGORIES: tuple[dict[str, str], ...] = (
    {"id": "coding", "label": "研发编码"},
    {"id": "ops", "label": "运维诊断"},
    {"id": "office", "label": "办公文档"},
    {"id": "integration", "label": "外部集成"},
    {"id": "data", "label": "数据分析"},
    {"id": "design", "label": "设计交互"},
    {"id": "builtin", "label": "内置能力"},
)

_RAW_ITEMS: tuple[dict[str, Any], ...] = (
    {
        "id": "pivot/code-review-rigorous",
        "kind": "skill",
        "slug": "code-review-rigorous",
        "name": "深度代码评审",
        "version": "1.2.0",
        "publisher": "pivot-official",
        "verified": True,
        "category": "coding",
        "featured": True,
        "summary": "按正确性、边界条件、并发安全、性能回归与可维护性输出分级评审报告。",
        "access_tier": "readonly",
        "permissions": ["只读"],
        "source_url": "https://github.com/pivot-official/marketplace",
        "added_at": "2026-12-28T08:00:00Z",
        "content": (
            "---\nname: code-review-rigorous\ndescription: 分级代码评审与风险定位\n---\n"
            "# 深度代码评审规范\n\n"
            "1. 先定位本次改动的核心行为边界与调用链，不要只做表面风格点评。\n"
            "2. 按严重程度分级：`[P0 阻断]`（崩溃/安全/数据损坏）、`[P1 严重]`（逻辑错误/回归）、`[P2 建议]`（性能/可读性）。\n"
            "3. 每条问题给出精确文件与行号、触发条件、影响范围与最小修复建议。\n"
            "4. 重点检查：空值与越界、并发竞态、异常吞没、密钥/路径安全、未清理的资源或定时器。\n"
            "5. 最后给出「是否建议合入」与必须补充的验证测试清单。\n"
        ),
    },
    {
        "id": "pivot/cvm-ops-diagnose",
        "kind": "skill",
        "slug": "cvm-ops-diagnose",
        "name": "CVM 运维巡检与排障",
        "version": "1.1.0",
        "publisher": "pivot-official",
        "verified": True,
        "category": "ops",
        "featured": True,
        "summary": "一键排查 Linux 服务状态、端口监听、磁盘/内存负载、journald 日志与重启链路。",
        "access_tier": "readonly",
        "permissions": ["只读"],
        "source_url": "https://github.com/pivot-official/marketplace",
        "added_at": "2026-12-28T07:30:00Z",
        "content": (
            "---\nname: cvm-ops-diagnose\ndescription: CVM 主机与 systemd 服务故障诊断\n---\n"
            "# CVM 运维巡检与排障\n\n"
            "1. 依次检查核心指标：`uptime`、`free -h`、`df -h`、`ss -tlnp`。\n"
            "2. 使用 `systemctl status <unit>` 与 `journalctl -u <unit> -n 80 --no-pager` 定位失败原因。\n"
            "3. 严禁输出或读取密钥文件内容（如 `*.key`、`shadow`、令牌环境变量）。\n"
            "4. 按「现象 → 根因证据 → 影响范围 → 最小止血/修复步骤 → 复核命令」五段输出中文结论。\n"
        ),
    },
    {
        "id": "pivot/weekly-report-craft",
        "kind": "skill",
        "slug": "weekly-report-craft",
        "name": "结构化周报与汇报",
        "version": "1.0.0",
        "publisher": "pivot-official",
        "verified": True,
        "category": "office",
        "featured": True,
        "summary": "基于事实和 Git/任务记录生成结果导向、量化清晰的周报与管理层摘要。",
        "access_tier": "readonly",
        "permissions": ["只读"],
        "source_url": "https://github.com/pivot-official/marketplace",
        "added_at": "2026-12-27T10:00:00Z",
        "content": (
            "---\nname: weekly-report-craft\ndescription: 将零散进展整理为结果导向的周报\n---\n"
            "# 结构化周报编写\n\n"
            "1. 严禁编造数据或夸大进度，全部结论基于用户提供的事实或真实记录。\n"
            "2. 固定结构：\n"
            "   - **本周核心结果**（3–5 条，动词开头 + 量化收益/链接）\n"
            "   - **关键风险与阻塞**（原因 + 需要谁协助 + 预计解决时间）\n"
            "   - **下周计划**（按优先级排列，明确交付物）\n"
            "3. 语气简洁克制，每条尽量控制在 1–2 行，避免流水账。\n"
        ),
    },
    {
        "id": "pivot/frontend-ui-polish",
        "kind": "skill",
        "slug": "frontend-ui-polish",
        "name": "前端视觉走查与验收",
        "version": "1.1.0",
        "publisher": "pivot-official",
        "verified": True,
        "category": "design",
        "featured": True,
        "summary": "检查深浅双主题对比度、对齐留白、响应式断点、减少动效适配与零闪烁交互。",
        "access_tier": "readonly",
        "permissions": ["只读"],
        "source_url": "https://github.com/pivot-official/marketplace",
        "added_at": "2026-12-26T16:00:00Z",
        "content": (
            "---\nname: frontend-ui-polish\ndescription: 前端 UI/UX 质感与动效走查\n---\n"
            "# 前端视觉与交互走查\n\n"
            "1. 检查浅色与深色模式下的背景层级、文字对比度、焦点环与边框细腻度。\n"
            "2. 核查关键布局：溢出裁剪、窄屏换行、按钮对齐、悬停状态与空/错/加载三态。\n"
            "3. 性能与动效：优先使用 `transform`/`opacity` 合成动画，避免每帧触发布局属性的过渡。\n"
            "4. 确认支持 `prefers-reduced-motion: reduce` 与自定义减少动效开关。\n"
        ),
    },
    {
        "id": "pivot/arch-rfc-author",
        "kind": "skill",
        "slug": "arch-rfc-author",
        "name": "技术方案与架构 RFC",
        "version": "1.0.0",
        "publisher": "pivot-official",
        "verified": True,
        "category": "coding",
        "featured": False,
        "summary": "输出包含背景目标、非目标、架构权衡、接口契约、灰度回滚与验收标准的 RFC。",
        "access_tier": "readonly",
        "permissions": ["只读"],
        "source_url": "https://github.com/pivot-official/marketplace",
        "added_at": "2026-12-25T12:00:00Z",
        "content": (
            "---\nname: arch-rfc-author\ndescription: 起草严谨的技术设计 RFC\n---\n"
            "# 技术方案 RFC 模板\n\n"
            "包含以下章节：1. 背景与目标（含非目标）；2. 备选方案对比与选型理由；"
            "3. 核心数据流与模块边界；4. API/Schema 契约；5. 风险、监控与回滚方案；6. 分阶段实施与验证标准。\n"
        ),
    },
    {
        "id": "pivot/sql-perf-audit",
        "kind": "skill",
        "slug": "sql-perf-audit",
        "name": "SQL 慢查询与索引诊断",
        "version": "1.0.0",
        "publisher": "pivot-official",
        "verified": True,
        "category": "data",
        "featured": False,
        "summary": "解读 EXPLAIN 执行计划，识别全表扫描、索引失效、N+1 查询并给出改写建议。",
        "access_tier": "readonly",
        "permissions": ["只读"],
        "source_url": "https://github.com/pivot-official/marketplace",
        "added_at": "2026-12-24T09:00:00Z",
        "content": (
            "---\nname: sql-perf-audit\ndescription: PostgreSQL/MySQL 慢查询诊断与索引优化\n---\n"
            "# SQL 性能审计步骤\n\n"
            "1. 检查 `EXPLAIN (ANALYZE, BUFFERS)` 中的估算行数与实际行数偏差、Seq Scan 与高成本 Sort/Hash。\n"
            "2. 排查隐式类型转换、函数包裹索引列、前置通配符 `LIKE '%x'`、过大 OFFSET 分页。\n"
            "3. 给出复合索引列顺序建议（等值优先 → 排序/范围其次）与风险评估（写入放大/锁表）。\n"
        ),
    },
    {
        "id": "pivot/meeting-action-notes",
        "kind": "skill",
        "slug": "meeting-action-notes",
        "name": "会议纪要与行动项拆解",
        "version": "1.0.0",
        "publisher": "pivot-official",
        "verified": True,
        "category": "office",
        "featured": False,
        "summary": "将会议速记提炼为已定决策、待确认分歧与带负责人/截止日的行动项清单。",
        "access_tier": "readonly",
        "permissions": ["只读"],
        "source_url": "https://github.com/pivot-official/marketplace",
        "added_at": "2026-12-23T11:00:00Z",
        "content": (
            "---\nname: meeting-action-notes\ndescription: 结构化会议纪要与 TODO 提取\n---\n"
            "# 会议纪要输出规范\n\n"
            "按四块提炼：1. 一句话总结；2. 已拍板决策；3. 行动项（表格：事项 | 负责人 | 截止日 | 依赖）；4. 未决问题。\n"
        ),
    },
    {
        "id": "pivot/context7-mcp",
        "kind": "mcp",
        "slug": "context7",
        "name": "Context7 实时文档",
        "version": "1.0.0",
        "publisher": "context7",
        "verified": True,
        "category": "coding",
        "featured": True,
        "summary": "通过远程 HTTPS MCP 实时检索主流框架与开源库的最新官方文档与示例。",
        "access_tier": "readonly",
        "permissions": ["外部网络"],
        "source_url": "https://github.com/upstash/context7",
        "added_at": "2026-12-29T06:00:00Z",
        "mcp": {"context7": {"type": "http", "url": "https://mcp.context7.com/mcp", "headers": {}}},
    },
    {
        "id": "pivot/filesystem-mcp",
        "kind": "mcp",
        "slug": "filesystem",
        "name": "Filesystem 工作区文件",
        "version": "1.0.0",
        "publisher": "modelcontextprotocol",
        "verified": True,
        "category": "coding",
        "featured": True,
        "summary": "通过标准 MCP 协议安全读写 /srv/workspace 目录树与批量搜索文件内容。",
        "access_tier": "worktree",
        "permissions": ["工作区读写", "本机命令"],
        "source_url": "https://github.com/modelcontextprotocol/servers",
        "added_at": "2026-12-29T05:00:00Z",
        "mcp": {"filesystem": {"type": "stdio", "command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem", "/srv/workspace"], "env": {}}},
    },
    {
        "id": "pivot/github-mcp",
        "kind": "mcp",
        "slug": "github",
        "name": "GitHub 仓库与 PR",
        "version": "1.2.0",
        "publisher": "modelcontextprotocol",
        "verified": True,
        "category": "integration",
        "featured": True,
        "summary": "读取仓库代码、检索 Issue/PR、查看提交记录与创建评审注释（需本机 Token）。",
        "access_tier": "external",
        "permissions": ["外部网络", "本机命令", "需环境变量"],
        "source_url": "https://github.com/modelcontextprotocol/servers",
        "added_at": "2026-12-29T04:00:00Z",
        "mcp": {"github": {"type": "stdio", "command": "npx", "args": ["-y", "@modelcontextprotocol/server-github"], "env": {"GITHUB_PERSONAL_ACCESS_TOKEN": ""}}},
    },
    {
        "id": "pivot/playwright-mcp",
        "kind": "mcp",
        "slug": "playwright",
        "name": "Playwright 浏览器自动化",
        "version": "1.0.0",
        "publisher": "microsoft",
        "verified": True,
        "category": "ops",
        "featured": True,
        "summary": "驱动无头浏览器执行页面打开、DOM 审查、交互测试与截图验证。",
        "access_tier": "worktree",
        "permissions": ["工作区读写", "本机命令"],
        "source_url": "https://github.com/microsoft/playwright-mcp",
        "added_at": "2026-12-28T20:00:00Z",
        "mcp": {"playwright": {"type": "stdio", "command": "npx", "args": ["-y", "@playwright/mcp@latest"], "env": {}}},
    },
    {
        "id": "pivot/postgres-mcp",
        "kind": "mcp",
        "slug": "postgres",
        "name": "PostgreSQL 数据查询",
        "version": "1.0.0",
        "publisher": "modelcontextprotocol",
        "verified": True,
        "category": "data",
        "featured": False,
        "summary": "连接指定 PostgreSQL 实例查看表结构与执行只读分析查询（需本机连接串）。",
        "access_tier": "readonly",
        "permissions": ["本机命令", "需环境变量"],
        "source_url": "https://github.com/modelcontextprotocol/servers",
        "added_at": "2026-12-27T18:00:00Z",
        "mcp": {"postgres": {"type": "stdio", "command": "npx", "args": ["-y", "@modelcontextprotocol/server-postgres"], "env": {"POSTGRES_MCP_URL": ""}}},
    },
    {
        "id": "pivot/fetch-mcp",
        "kind": "mcp",
        "slug": "fetch",
        "name": "Web Fetch 网页读取",
        "version": "1.0.0",
        "publisher": "modelcontextprotocol",
        "verified": True,
        "category": "integration",
        "featured": False,
        "summary": "抓取公开网页并转换为干净的 Markdown 正文，便于总结与引用。",
        "access_tier": "external",
        "permissions": ["外部网络", "本机命令"],
        "source_url": "https://github.com/modelcontextprotocol/servers",
        "added_at": "2026-12-26T12:00:00Z",
        "mcp": {"fetch": {"type": "stdio", "command": "uvx", "args": ["mcp-server-fetch"], "env": {}}},
    },
    {
        "id": "pivot/memory-mcp",
        "kind": "mcp",
        "slug": "memory",
        "name": "Memory 知识图谱",
        "version": "1.0.0",
        "publisher": "modelcontextprotocol",
        "verified": True,
        "category": "office",
        "featured": False,
        "summary": "维护跨会话的本地实体与关系知识图谱，沉淀项目背景与偏好。",
        "access_tier": "worktree",
        "permissions": ["工作区读写", "本机命令"],
        "source_url": "https://github.com/modelcontextprotocol/servers",
        "added_at": "2026-12-25T15:00:00Z",
        "mcp": {"memory": {"type": "stdio", "command": "npx", "args": ["-y", "@modelcontextprotocol/server-memory"], "env": {}}},
    },
)


def _plugin_item(slug: str, name: str, summary: str, when: str, category: str) -> dict[str, Any]:
    manifest = {"apiVersion": "pivot.plugin/v1", "name": slug, "version": "1.0.0", "summary": summary,
                "when_to_use": when, "inputs": {"goal": {"type": "string", "required": True}},
                "outputs": ["report"], "requires": [], "access": "readonly",
                "runner": {"executor": "claude-code", "model": "sonnet", "timeout_s": 900}, "skills": [],
                "followups": [{"id": "refine", "label": "继续优化", "plugin": slug, "goal": "基于上一轮结果继续优化：{goal}", "on": ["done"]}]}
    return {"id": f"pivot/{slug}", "kind": "plugin", "slug": slug, "name": name, "version": "1.0.0",
            "publisher": "pivot-official", "verified": True, "category": category, "featured": True,
            "summary": summary, "access_tier": "readonly", "permissions": ["只读"],
            "source_url": "https://github.com/pivot-official/marketplace", "plugin_yaml": manifest}


_PLUGIN_ITEMS: tuple[dict[str, Any], ...] = (
    _plugin_item("pr-review-flow", "PR 评审工作流", "收集变更、分级风险并整理可执行评审结论。", "提交 PR 或合并前需要系统评审时使用。", "coding"),
    _plugin_item("incident-triage-flow", "事故分诊工作流", "汇总告警、日志与影响面，生成分级处置清单。", "线上告警或故障需要快速分诊时使用。", "ops"),
    _plugin_item("release-notes-flow", "发布说明工作流", "从提交与任务记录提炼准确、可读的发布说明。", "准备版本发布或变更公告时使用。", "office"),
    _plugin_item("daily-brief-flow", "每日简报工作流", "汇总今日任务、风险与待办，形成简洁工作简报。", "开始工作或需要同步今日重点时使用。", "office"),
)


def _digest_item(item: dict[str, Any]) -> dict[str, Any]:
    raw = str(item.get("content") or "") if item["kind"] == "skill" else repr(item.get("mcp") or item.get("plugin_yaml") or {})
    return {**item, "sha256": hashlib.sha256(raw.encode("utf-8")).hexdigest()}


BUILTIN_MARKETPLACE_ITEMS: tuple[dict[str, Any], ...] = tuple(_digest_item(item) for item in (*_RAW_ITEMS, *_PLUGIN_ITEMS))

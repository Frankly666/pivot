# ADR-0007 · 模板化 Worker 预设体系 v1

| 项 | 内容 |
| --- | --- |
| 状态 | Draft（设计已对齐，待审阅拆卡） |
| 日期 | 2026-12-30 |
| 范围 | 仅设计方案文档，不改动业务代码 |
| 关联 | [adr-0005-worker-system.md](adr-0005-worker-system.md)、[architecture-microkernel.md](architecture-microkernel.md) |

## 保留不变量

- 不新增核心数据库表：模板配置沿用现有 `settings` 表的新命名空间。
- 不新增 `PIVOT_*` 环境变量，不新增 SSE 事件种类。
- `pivot_worker` 继续保持 Python 标准库零依赖。
- 控制面不保存凭据或密钥，MCP/工具凭据仍留在执行机本机。
- 对外写操作（推送代码、创建/更新 MR、发 MR 评论等）一律走现有 `external` 审批门禁，未经用户点击同意不得执行。

## 1. 核心定位与概念边界

- **执行机保持通用算力池**：`pivot_worker` 节点不和某个岗位绑死。Worker 模板是按单个作业（Job）动态装配的「角色蓝图」，每次派工时临时注入到任意满足条件的在线执行机上运行。
- **编排层级（Job 级积木 + 任务入口直达）**：
  - 保留现有少数底层 `plugins/`（`research`、`code-change`、`external-publish`）作为权限档位、审批门禁和前端产物渲染外壳，不破坏既有账本的 `Task.plugin` 契约。
  - Worker 模板作为面向业务岗位的核心积木：
    1. **任务入口直达**：用户或前台主脑可以直接指名启动某个模板，系统自动映射到对应权限外壳开卡，并让首跳作业直接套用该模板。
    2. **单卡混编协作**：单卡协调器（`pivot_app/coordinator.py`）可以在同一张任务卡里混用多个模板接力完成任务（例如先派「写代码」，再派「检查 MR」）。

## 2. 模板蓝图结构与存储（标准角色包）

模板持久化在既有 `settings` 表中：`namespace="worker_template"`、`key=<slug>`（JSONB），零新表、零数据库迁移。

### 字段清单

| 分组 | 字段 | 类型 / 约束 | 说明 |
| --- | --- | --- | --- |
| 基础标识 | `slug` | 字符串，`^[a-z][a-z0-9-]{1,39}$` | 模板唯一标识 |
| 基础标识 | `name` | 字符串 | 中文显示名（如「写代码」） |
| 基础标识 | `summary` | 字符串 | 一句话简介 |
| 基础标识 | `when_to_use` | 字符串 | 适用场景说明，供主脑和协调器选人 |
| 角色与能力 | `instructions` | 字符串 | 角色工作规范或检查清单正文，复用现有凭据脱敏检查 |
| 角色与能力 | `equipment` | 字符串数组 | 预设能力键列表，如 `["skill:...", "mcp:...", "tool:..."]` |
| 角色与能力 | `inherit_global_auto_attach` | 布尔，默认 `false` | 是否同时继承全局 `auto_attach=true` 的能力 |
| 权限与执行 | `access_tier` | `readonly` \| `worktree` \| `external` | 模板默认权限档位 |
| 权限与执行 | `executor` | 可选字符串或 `null` | 如 `claude-code` / `codex`；留空走默认路由 |
| 权限与执行 | `model` | 可选字符串或 `null` | 可选覆盖模型 |
| 权限与执行 | `effort` | `low` \| `medium` \| `high` \| `null` | 可选思考强度覆盖 |
| 权限与执行 | `timeout_s` | 可选整数或 `null` | 可选超时秒数覆盖 |
| 自动接力 | `handoff.review_template` | 可选字符串或 `null` | 完成后自动触发的复核模板 `slug` |
| 自动接力 | `handoff.auto_rework_on_findings` | 布尔，默认 `true` | 发现阻塞性问题时是否自动打回修改 |
| 自动接力 | `handoff.max_review_rounds` | 整数，默认 `2`，上限 `3` | 自动审查与返工的最大轮次，防止死循环 |
| 元信息 | `builtin` | 布尔 | 是否为出厂内置模板 |
| 元信息 | `enabled` | 布尔，默认 `true` | 是否启用 |
| 元信息 | `updated_at` | ISO 时间戳 | 最近更新时间 |

### 内置模板机制

- 出厂默认定义放在代码常量中。
- 用户可以直接修改内置模板，改动会覆盖写入 `settings` 表，不必额外复制出冗余副本。
- 对已改动的内置模板提供一键「恢复默认」，重置回出厂定义。

## 3. 技能隔离与解析优先级

### 能力装配规则

在 `pivot_ledger/equipment.py` 的 `resolve_task_equipment()` 中扩展模板装配逻辑：

- **默认白名单隔离（`inherit_global_auto_attach=false`）**：套用模板的作业只装载模板 `equipment` 里声明、且满足 `may_carry(access, executor)` 的能力，避免无关的全局 `auto_attach` 技能挤占上下文和消耗 token。
- **可选继承（`inherit_global_auto_attach=true`）**：合并模板声明的能力与全局 `auto_attach=true` 的能力并去重。
- **单次任务覆盖**：继续支持单卡 `task_overrides` 临时增删能力。
- **向后行为不变**：不指定模板的普通作业维持现有装配逻辑。

### 执行器与模型优先级

从高到低依次为：

1. 单次请求显式指定
2. 模板自身的覆盖项（`executor` / `model` / `effort` / `timeout_s`）
3. 工具类全局档案（`settings(namespace="executor")`）
4. 默认路由策略

### 缺项校验

派工前核对三件事：模板所需的 Skill / MCP 是否已安装、所需环境变量（`missing_env_keys`）是否齐备、当前在线执行机是否满足权限与执行器要求。如果有缺失，直接给出缺哪一项以及补齐指引，不静默跳过或拖到运行后才失败。

## 4. 多执行器适配策略

- **全执行器通用注入**：Job `envelope` 增加可选 `template` 字段（包含 `slug`、`name`、`instructions`、`sha256`）。所有执行器适配器统一注入「模板角色指令 + 已校验 Skill 说明（`pivot_worker/skill_context.py`）」。
- **首期全能力打通 Claude Code + Codex**：
  - `claude-code`：沿用现有 `CLAUDE_CONFIG_DIR`（Skill + MCP）和 `worktree` 写入能力，补上 `template.instructions` 注入。
  - `codex`（`pivot_worker/cli_adapters.py`）：补齐三处：
    1. `access == "worktree"` 时切换为 `--sandbox workspace-write`（`readonly` 继续使用 `--sandbox read-only`）。
    2. `materialize_codex_config` 落地 Skill 与 `[mcp_servers.*]`（只写环境变量名，真实凭据留在执行机本机）。
    3. `build_cmd` 接入统一的角色指令与 Skill 注入。
    完成后即可支持「Claude 写代码 + Codex 审 MR」等双引擎交叉审查或任意互换。
  - `pi` / `cursor` / ACP：首期通过统一的指令与 Skill 注入支持只读模板，`worktree` 写入与 MCP 能力后续按需补齐。

## 5. 触发入口、协作闭环与安全边界

### 触发入口（自动 + 手动点名）

- **自动路由**：前台主脑（`agent/SYSTEM.md`、`pivot_app/runner.py`、`pivot_app/decision.py`）与单卡协调器（`pivot_app/coordinator.py`）的上下文都会附带已启用模板的简要清单；`Dispatch` 与协调器的 `Work` 增加可选 `template` 字段。用户用自然语言提需求时，系统自动挑选最合适的模板。
- **手动点名**：前端输入框提供模板选择器与 `@模板名` 快捷点名，透传显式 `requested_template`，自动映射到对应权限外壳开卡并锁定首跳模板；任务卡上为每个子作业展示所用模板徽章。

### 多模板协作与自动接力

- 日常情况由单卡协调器临场决定拆几个步骤、每步选哪个模板。
- 如果模板配置了 `handoff.review_template`（例如「写代码」指向「检查 MR」），前序作业完成后会自动触发复核模板检查本次改动或产物。
- 若复核发现阻塞性问题，且 `auto_rework_on_findings` 为 `true`、返工次数未超过 `max_review_rounds`（默认 2，硬上限 3），系统自动把审查意见写入 `rework_note` 打回原模板修改，闭环完成后再汇总交付结果。

### 安全边界

- 本地闭环自动完成：「写代码 → 检查 MR → 打回修改」在本地 `worktree` 与只读范围内自动跑完（受最大轮次限制），减少中途打断。
- 对外动作一律确认：凡涉及 `git push`、创建/更新 MR、向 Git 平台发表评论等对外操作，一律归属 `external` 权限，必须通过现有审批门禁（`Gate(kind="approval")`）由用户点击同意后方可执行。

## 6. 首期内置标杆模板

- **`coder`（写代码）**：`access_tier: worktree`。负责按需求改动代码、遵守项目规范、跑通单测与快检；默认关联编码技能，支持按需开启 `handoff.review_template = "mr-reviewer"`。
- **`mr-reviewer`（检查 MR）**：`access_tier: readonly`。只读审查代码变更或 MR diff，按「阻塞问题 / 潜在风险 / 优化建议」输出结构化审查报告；默认只生成报告不外发评论，可按需指定不同执行器或模型做交叉复核。

> 说明：如首期想进一步收窄开箱范围，也可以先默认启用 `coder`，将 `mr-reviewer` 作为按需开启的搭配预设。

## 7. 管理方式与 API 契约

### 页面表单

在设置页新增「Worker 模板」管理面板（`frontend/src/features/settings/`，遵循单文件不超过 300 个非空行、CSS 总文件数保持 4/4 的约束），支持：

- 新增、编辑、删除自定义模板与启停切换。
- 编辑角色指令与适用场景。
- 勾选预设 Skill / MCP / Tool，设置「是否继承全局自动挂载能力」。
- 配置权限档位、可选执行器/模型/思考强度与自动接力参数。
- 对内置模板一键「恢复默认」。

### AI 对话帮配

复用 `pivot_app/daily_config.py` 现有的 Agent 配置模式：

- 在 `inspect_pivot_config` 中增加 `worker_templates` 视角，读取真实模板状态。
- 在 `propose_config_change` 中新增 `upsert_worker_template` 提案类型。
- 用户直接说「帮我建一个检查 MR 的预设」，即可生成变更确认卡，点击「应用变更」后才写入生效。

### 接口清单（`/api/v1/user/*`）

| 方法与路径 | 作用 |
| --- | --- |
| `GET /worker-templates` | 列出所有模板（含内置出厂状态、是否已修改、缺项检查提示） |
| `PUT /worker-templates/{slug}` | 新建或更新模板（内置模板直接覆盖保存） |
| `PATCH /worker-templates/{slug}` | 快捷切换启停等局部字段 |
| `POST /worker-templates/{slug}/reset` | 将已修改的内置模板一键恢复为出厂默认 |
| `DELETE /worker-templates/{slug}` | 删除自定义模板（内置模板不支持删除，仅支持停用或重置） |

## 8. 分阶段落地拆卡建议

1. **Phase 1（内核与存储）**：模板数据模型、`settings` 读写、内置模板常量与重置逻辑、`resolve_task_equipment` 白名单隔离、上述用户 API 及后端单元测试。
2. **Phase 2（编排与多执行器）**：前台主脑与单卡协调器接入模板清单和自动接力/轮次上限、`pivot_worker` 统一角色指令与 Skill 注入、Codex `worktree` / Skill / MCP 补齐及真机验证。
3. **Phase 3（前端与 AI 帮配）**：设置页「Worker 模板」管理面板、输入框模板选择与 `@模板名`、任务卡子作业模板徽章、`daily_config` 对话起草提案及前后端联调验证。

## 明确未做

本轮仅沉淀设计方案文档，未修改任何后端、前端或 Worker 业务代码，未新增数据库迁移，未改动 OpenAPI 契约，也未操作运行中的服务。

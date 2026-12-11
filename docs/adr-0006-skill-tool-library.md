# ADR-0006 · 技能库与工具库：「库—档—任务」三层装配

| 项 | 内容 |
| --- | --- |
| 状态 | **Implemented (kernel S0–S2), not accepted**（2026-12-10，SA-89；实现不是验收，不是交付） |
| 日期 | 2026-12-10 |
| 范围 | 只写内核：能力库存储与 `/user/capabilities` 接口、统一任务装备装配、Worker 物化。不含前端、不含设置弹窗、不含任务详情装备区 |
| 关联 | ADR-0002（composer）、ADR-0004（卡片动作）、ADR-0005（执行机体系）；方案 `/workspace/pivot-review/sa89-skill-tool-plan-2026-12-10/PLAN-neon.md` |
| 基线 | `feat/sa86-p0-fix` @ `dafa6a863e6d994693e1507bbd582c17d5a9046e` |
| 行号口径 | 以 `dafa6a8` 为准 |

保留的不变量：表仍 9 张、任务折叠字段仍 4 个、SSE 仍 6 种、`Decision` 仍 5 种且 `extra="forbid"`、主脑仍 `tools=[]`、`pivot_worker` 仍只用标准库、`UPDATE tasks` / `INSERT INTO events` 仍只在 `pivot_ledger/`、不新增 `PIVOT_*` 环境变量、不改 `scripts/shape_budget.json`。

## 0. 要解决的问题

技能目前只是插件附件：`PluginManifest.skills` 硬绑 `plugins/<name>/skills/<s>/SKILL.md`，没有独立技能库，用户无法自助增删。MCP 只剩半截线：`workspace.materialize_claude_config` 把 `mcp.json` 拷到 `config_root`，而 `ClaudeCodeExecutor.build_cmd` 读的是 `plugin_dir / "mcp.json"`，两处对不上，所以 MCP 从未生效；也没有 `--strict-mcp-config`。任务信封 `jobs.envelope` 不带任何技能/工具清单，续作与返工各自拼信封。

## 1. 三层模型

```
① 能力库   settings(namespace="capability", key="<kind>:<slug>")  + 内容寻址正文
② 任务装备 jobs.envelope["equipment"]                              （建单时冻结）
③ Worker   技能 → config_dir/skills/<slug>/SKILL.md
           MCP  → config_dir/mcp.json + --strict-mcp-config
```

主脑不参与挑选。它继续只看 4 个执行模式插件，输出既有 `Decision`；技能和 MCP 永远不进 `PluginRegistry.catalog_lines()`，也永远不伪装成 `plugin`——`plugin` 在 Pivot2 里绑定的是执行契约、权限档和渲染器（`derive_actions`、续作一致性校验、`approval_params` 都依赖它）。

## 2. 库存储（不加表）

| 内容 | 位置 | 说明 |
| --- | --- | --- |
| 元信息 | `settings` 行，`namespace="capability"`，`key="<kind>:<slug>"` | `kind ∈ {skill, mcp, tool}`；一行一个 JSON |
| 正文 | `<artifacts_dir>/<sha256>.blob`（未配置 `artifacts_dir` 时为 `<root_dir>/.artifacts/blobs/`） | 按 sha256 内容寻址，文件 `0600`，目录 `0700` |

`kind` 决定正文格式：

- `skill`：正文是 `SKILL.md` 的 UTF-8 文本（本轮不接收 tar 包）。
- `mcp` / `tool`：没有独立正文，元信息里的 `mcp` / `tool` 字段就是定义本身，`sha256` 是该定义规范 JSON 的摘要；两者都随引用一起冻结进信封（`definition`），只含环境变量名，不含值。

内容寻址的用意是版本冻结：库里改版或删除后，在途任务信封里的旧 `sha256` 仍指向原内容。因此**删除库条目不删正文**；本轮不做正文 GC（见 §12）。

## 3. 能力声明位置的扩展（对 `Agent.md` 规则 3 的裁决）

`Agent.md` 规则 3：「能力只能通过 `plugins/<name>/plugin.yaml` + `skills/` 声明，禁止写入内核代码」。

本 ADR 把「声明位置」从一种扩为两种，**约束本身不变**：

| 位置 | 谁写 | 装的是什么 |
| --- | --- | --- |
| `plugins/<name>/plugin.yaml` + `skills/` | 开发者，随代码走 | 执行模式：契约、权限档、渲染器 |
| `settings(namespace="capability")` + 内容寻址正文 | 用户，经 `/user/capabilities` | 扩展能力：技能文本、MCP 定义、工具声明 |

两种都是声明式数据，内核 Python 里不出现任何具体技能或 MCP。能力库条目不能定义执行模式，不能改变任务的 `plugin` 或 `access`。

## 4. 访问档位（`access_tier`）

每条能力声明一个 `access_tier ∈ {readonly, worktree, external}`，含义是**这条能力最低需要哪一档任务才能承载它**。装配时按 `tier_rank(cap.access_tier) <= tier_rank(task.access)` 硬裁剪。

- 只读技能 `readonly`：任何任务可带。
- 会产生写入或外部副作用的能力 `worktree` / `external`：只读任务永远不带。

这是一条保守的映射，不是对能力的证明：一条 MCP 实际能做什么取决于它背后的进程，控制面无法验证，所以档位由安装者声明并对其负责。**本轮不提供任何机制保证一条声明为 `readonly` 的 MCP 确实只读**——正因如此才有 §6 的默认规则。

## 5. `local_only`：无鉴权接口上的命令执行

`/api/v1/user/*` 目前没有鉴权（ADR-0005 §9）。一条 `transport=stdio` 的 MCP 或一条本地可执行 `tool` 就是一段会在 Worker 上执行的命令和参数。允许从公网写入它们，等于开放远程命令执行。

因此在 M3 鉴权落地前：

- **写入 `stdio` MCP 或本地可执行 `tool` 的 `PUT` 必须过 `local_only()`**（复用 `pivot_app/api/takeover.py` 的实现：仅回环部署、且同源检查）。
- `transport=http` 的 MCP 与 `skill` 可以从任何来源安装——它们不直接执行命令。
- `PATCH`（只切 `enabled` / `auto_attach`）与 `DELETE` 不需要 `local_only`：它们不能引入新的命令，且从公网把一条危险能力关掉应该是允许的。

`local_only` 是部署形态判断（`settings.host` 为回环且未设 `public_origin`），不是用户身份判断。它挡住的是「公网部署」，不区分同一台机器上的不同使用者。

## 6. 只读任务与 MCP

**只读任务（`access == "readonly"`）默认不挂任何 MCP。**

理由：只读档的边界靠 `--tools` 白名单加 `--permission-prompts none` 建立，这套边界约束的是 Claude Code 的内置工具。挂上一个 MCP 就等于给任务一组白名单之外的工具，其行为由 MCP 进程决定，不受该边界约束。在能够验证某条 MCP 确实只读之前，默认不挂是唯一安全的做法。

任务级覆写也**不能**给只读任务加 MCP：`resolve_task_equipment` 对只读任务一律丢弃 `kind == "mcp"` 的条目，无论来源是自动装配还是覆写。

Worker 侧无论是否挂 MCP，**一律传 `--strict-mcp-config`**：有 MCP 时附 `--mcp-config <config_dir>/mcp.json`；没有时不传 `--mcp-config`。这样宿主机的用户级、项目级 MCP 配置不会泄漏进任何任务。

## 7. 凭据

- **MCP 凭据只以 Worker 本机环境变量名引用的形式存在**：MCP 定义里用 `env` 声明键名，值不上传控制面、不进 `settings.value`、不进 `mcp.json`。
- 控制面**拒绝**任何在 `env` 里带非空值的 `stdio` MCP 定义（`422 capability_secret_like` / `invalid_capability`），而不是存下来再脱敏——`Ledger.upsert_setting` 不经过 `redact_payload`，存了就是明文。
- 控制面同样**拒绝** Worker 会从执行器环境里剥掉的键名（`PIVOT_*`、`MAGPIE_*`、`POSTGRES_*`，以及 `DATABASE_URL`、`PGPASSWORD` 等数据库变量）。这类键即使安装成功，到了 Worker 上也拿不到值，任务只会在缺少凭据的情况下失败；在安装时报错比在运行时静默失败好。控制面不能导入 Worker 包，这份名单在两边各有一份，由测试保证一致。**这意味着 PostgreSQL MCP 不能直接声明 `PGPASSWORD`**，需要用数据库角色名等 Worker 本机自有的变量名，或另行设计凭据来源——这是本轮已知的一个使用限制。
- `GET /user/capabilities` 只返回 `env` 的**键名列表**，永不返回值。
- Worker 物化 `mcp.json` 时，声明的键**一律不写值**：本机环境里有的，值通过执行器子进程的环境传给 MCP 进程，不进任何文件；本机没有的不写该键。缺失的键目前只打印在 Worker 本机的日志里（`mcp credentials not set on this machine: …`），**没有记进事件、也没有在控制面提示**——这是一个未决项。子进程环境已经过 `strip_control_plane_secrets`，所以以 `PIVOT_` / `MAGPIE_` / `POSTGRES_` 开头或属于数据库变量的键不会被带入，控制面凭据不外泄。

`http` 型 MCP 的 `headers` 同样只允许空值占位（值留空、由 Worker 本机环境变量提供），本轮 Worker 对 `http` 型不做凭据注入，`url` 必须是 `https`。

## 8. 任务装备

### 8.1 结构

装配结果冻结进 `jobs.envelope["equipment"]`（`TaskSpec` 不新增字段，调用方不能自带装备），每项：

```json
{"kind": "skill", "slug": "pdf-extract", "sha256": "<64hex>", "access_tier": "readonly", "source": "auto"}
```

`source ∈ {"auto", "override"}`。`mcp`/`tool` 引用另外带 `definition`（只含环境变量名，不含值），技能引用不带正文。`envelope_hash` 覆盖 `equipment`。

### 8.2 单一装配入口

`pivot_ledger/equipment.py::resolve_task_equipment` 是唯一装配函数，四条建单路径全部经过它（`pivot_ledger/tasks.py` 里只有这一个调用点 `_job_equipment`）：

| 路径 | 入口 | 装备来源 |
| --- | --- | --- |
| 首次派单 | `create_task_in_tx`（经 `make_plan` / `commit_turn`） | 自动装配 + 本任务覆写 |
| `followup`（卡片动作与 `/tasks/{id}/followup`） | 同上，`after_task` 指向父任务 | **重新装配**，不继承父任务装备 |
| `continue_task` | `_upsert_or_continue_task` 分支 | 继承上一轮信封装备 + 本任务最新覆写 |
| rework / answer 重跑 | `_spawn_rework_job` | 保留旧信封，合入最新覆写，重算 `envelope_hash` |

自动装配规则：`enabled && auto_attach && access_tier <= task.access`，且执行器在条目的 `executors` 内；只读任务再排除全部 `mcp`。

`followup` 之所以不继承：它建的是一个新任务，父任务的装备是父任务当时的事实；新任务按当下的库和它自己的权限档重新装配。

### 8.3 任务级覆写（不加表）

覆写存在 `settings(namespace="task_equipment", key=<task_id>)`，形如：

```json
{"items": [{"op": "add", "kind": "mcp", "slug": "pg-readonly"}, {"op": "remove", "kind": "skill", "slug": "pdf-extract"}]}
```

- 只影响该任务及其后续轮次，不改全局库。
- `items` 按先后顺序生效，后面的决定覆盖前面的同一条目。
- `add` 的条目仍受 §4 的档位裁剪和 §6 的只读规则约束：覆写不能让任务带上超出其权限档的能力。
- 本轮**只实现覆写的存储与装配**，不提供写入覆写的 HTTP 路由——任务详情装备区属于 S5。

## 9. 外部审批绑定装备摘要

`external` 任务的审批原本绑定 `(task_id, iteration, plugin, repo, goal, access)`。本轮把装备摘要加进去：`approval_params` 增加 `"equipment": <equipment 摘要或 null>`。

效果：审批卡打开之后，如果该任务的装备发生变化（例如通过覆写换入另一条 MCP），旧审批卡的 `params_hash` 不再匹配，`claim_job` 的 `_external_approved` 判定为未批准，任务不会被领走；`_spawn_rework_job` 重算 `envelope_hash` 的同时也重开与新装备对应的审批。

摘要取信封里 `equipment` 的规范 JSON 的 sha256；没有装备时为 `None`，且键只在有装备时出现——这样不改变现有无装备外部任务的审批哈希，在途的已审批任务不受影响。

## 10. Worker 物化

- 技能：按信封逐条拉取正文，校验 sha256，写到 `config_dir/skills/<slug>/SKILL.md`。`slug` 先过白名单正则，防止路径穿越。技能由 Claude Code 原生渐进披露，任务侧执行器按需读取。
- MCP：各来源（模板、插件、任务装备）按 `mcpServers` 的键做结构化合并，任务装备优先，写入 `config_dir/mcp.json`（`0600`）。
- `build_cmd` 改读 `config_dir / "mcp.json"`（修掉原先指向 `plugin_dir` 的断联）。
- **不在 Job 结束时删除 `configs/<job_id>`**：`TerminalPTY` 与交互接管依赖其中的 `session_id` 和 `settings.json`。

技能正文不新增路由：按内容摘要存为 `artifacts_dir/<sha256>.blob`，由既有 `GET /api/v1/worker/artifacts/{sha256}.blob`（Worker HMAC 鉴权）提供，Worker 取回后校验 sha256。没有新增路由的原因是 OpenAPI 路径数已到预算上限（46），而这条路由只多暴露内容寻址的技能正文——它不含凭据（入口拒绝），且只能凭完整摘要读取。代价是**没有逐租约校验**：一个持有效 Worker 凭据的客户端可以凭摘要读取任一技能正文，而不限于它正在跑的 Job 所引用的。这一点留待验收判断是否需要补上租约校验。

## 11. 主脑（S3，最小增量）

`build_router_prompt` 接受一个可选的 `equipment_labels`：一行 ≤200 字的「已装备扩展能力」标签摘要，附在「## 能力目录」之后。它只告诉主脑后台存在这些扩展能力、无需因此拒答，**不改变** `Decision` 契约、不占用插件目录、主脑 `tools` 仍为空。没有任何已启用能力时不加这一行。

## 12. 本轮明确不做

| 不做 | 原因 |
| --- | --- |
| 设置页「技能与工具」面板（S4） | 前端；`SettingsModal` 正由 Hy4 修改 |
| 任务详情装备区、覆写写路由、「小组长」改名（S5） | 前端与产品定名，本轮范围外 |
| 正文 GC | 需要先定义「没有在途任务引用」才能删，留待有清理需求时单独做 |
| 技能 tar 包与附属文件 | 本轮技能正文只支持单个 `SKILL.md` |
| `http` MCP 的凭据注入 | 需要另行设计 Worker 本机凭据来源 |
| 验证「声明为只读的 MCP 确实只读」 | 控制面无法验证第三方进程行为 |
| `shape_budget.json` 重校准 | 集成者专属；预算超标不作为停工理由 |

## 13. 否掉的方案

- **把技能/MCP 做成能力包，让主脑用 `plugin` 选**：装几十条能力后主脑提示暴涨；且 `plugin` 绑定执行契约与权限档，动态能力包伪装成 `plugin` 会破坏续作、渲染和审批。
- **关键词匹配挑技能**：会漏配错配；技能靠执行器原生渐进披露不需要挑选。
- **新建 `capabilities` 表**：9 表上限是硬门禁，`settings` 足够。
- **把技能/MCP 塞进插件目录**：会让 `catalog_lines()` 随用户安装而膨胀。
- **明文存 MCP 凭据、读取时脱敏**：`upsert_setting` 不脱敏，且明文会进备份。改为入口拒绝。
- **只读任务挂「声明为只读」的 MCP**：声明无法验证。等真机验证过再单独放开。
- **Job 结束时删 `configs/<job_id>`**：破坏 `TerminalPTY` 接管。

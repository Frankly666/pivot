# Pivot 独立二次架构审核与长期稳定架构方案（Phase 1）

日期：2026-12-23 · 阶段：Phase 1（只审核与立方案，不改产品代码、测试、迁移或部署）  
基线提交：`db1fcac1c4c217e2f4a06abd097aa98b66592d1b`（分支 `docs/gemini-carbon-handoff-52edb9b`，基于优化版 `d38a507401a84ee8a190cd08981b98a87e4d97da`）  
外部参照：`deepseek-ai/deepseek-harness@9e7a0955611d0ce6ad198b8b750cbb90ee1d120b`（本地完整检出源码核阅）

---

## 0. 核心裁决（TL;DR）

1. **当前版本裁决：暂缓上线（NO-GO），但理由与上一轮报告不同。**  
   - **推翻前序 QA 报告的 P0 误判**：经本机真实 PostgreSQL 17（Alembic 0001→0004）20 轮实跑证实，`pivot_app/daily_config.py::_apply_once` **并没有**把 `status=applied` 误判为 409；Q 的回归用例 `test_daily_apply_replay_returns_original_result` **20/20 全过**。官方测试 `test_daily_proposal_claim_is_durable_and_preserves_siblings` 出现 4/20 偶发 409，根因是测试行 `assert apply("a") == future.result()` 在 Python 从左到右求值时抢在工作线程提交 `finish` 之前重入（真实缺陷是 `applying/uncertain` 缺人工核销/恢复接口，属 P2，而非 P0）。
   - **真正阻断上线的是三件事**：① 4 条新增/漂移测试（3 条为测试替身/构造与新内核语义不匹配 + 1 条左值竞态）与 `shape` 门禁 191/190 回归；② 13+2 条历史红灯（含 OpenAPI 快照漂移、前端两处重构后旧断言）导致无法绿灯放行；③ **Mac 正式安装路径根本不存在**（`install/pivot.py` 硬编码 Linux x86_64/systemd，`deploy/production.py` 硬编码 Linux 进程组路径），CVM 云端模式与本地模式能力割裂且未实机闭环。
2. **长期稳定架构定调：保留唯一 Pivot Web + 极小强不变式 Ledger + 标准化 Worker，坚持 Python/React 模块化单体；拒绝将 Pivot 整体迁入 DSH 外壳，仅定向吸收 DSH 的 4 条微内核工程原则。**
3. **当前系统真正的“熵增元凶”不是代码不够碎，而是四座结构性违章建筑**：
   - **部署/发布四轨并存（17,788 行）**，几乎与核心业务代码（22,808 行）一样大；
   - **`check_shape.py` 的教条硬上限反向制造了系统性腐化**（为了绕过“9 表 / 5 JobState”红线，`feedback` 与 `schedules` 绕开 Alembic 写了运行时影子 DDL，`JobStateEnum` 故意漏掉生产正在读写的 `"blocked"`）；
   - **业务文案正则与插件存储反向污染 `pivot_ledger`**（`release_assessment.py` 被 5 个核心 ledger 模块引用，`feedback`/`schedules` 寄生在 ledger 内）；
   - **前端 `vendor/orca` 85,423 行（857 文件）仅被非 vendor 代码以 10 余个工具函数点状引用**，加上 `cloud_business.py`（1,022 行）与执行器 8 处硬编码重复。

---

## 1. 版本身份与本机实测证据链

### 1.1 远程对象核验（100% 吻合）

| 角色 | 固定 SHA | Tree SHA / 父提交核验 | 状态 |
|---|---|---|---|
| A 原始基线 `feat/ui-polish-orca` | `52edb9b8e55831928509fb446be9de71f68c8dd5` | tree `9dce960afbb34f8867eb2e0cdcf32b630ade2505` | 已核验 |
| B 优化版 `fix/kernel-reliability-52edb9b` | `d38a507401a84ee8a190cd08981b98a87e4d97da` | tree `a952e6889725240d4ebbaaa2ea0d4039d7d92c6f`, parent=A | 已核验 |
| H 交接文档 `docs/gemini-carbon-handoff-52edb9b` | `db1fcac1c4c217e2f4a06abd097aa98b66592d1b` | parent=B，仅增 1 份文档（+366 行） | 已核验 |
| Q 独立验收 `test/pivot-kernel-full-regression` | `a40ffc4ed8d35baff6fc30f3eb3784f61dd14de5` | parent=B，仅增 `tests/qa_kernel/` 17 文件 | 已核验 |
| D 外部参照 `deepseek-ai/deepseek-harness` | `9e7a0955611d0ce6ad198b8b750cbb90ee1d120b` | 完整浅克隆至 scratch 核阅源码与文档 | 已核验 |

### 1.2 本机真实运行证据（macOS Darwin arm64, Python 3.12.16, PostgreSQL 17, Node v24.18.1）

与上一位审查者（环境缺 PostgreSQL 和依赖、仅靠 AST 内存替身）不同，本轮在临时本地 PostgreSQL 17 实例上执行了完整 Alembic `0001→0004` 迁移与真实 SQL/并发实跑：

1. **Daily 幂等（BUG-01）真 PG 20 轮并发实测**：
   - `tests/test_daily_config.py::test_daily_proposal_claim_is_durable_and_preserves_siblings`：**16/20 通过，4/20 失败**，4 次失败全为 `LedgerError('变更正在执行或结果尚未确定，请核对实际配置。')`（409）。
   - Q 的 `test_daily_apply_replay_returns_original_result`（先 `result = future.result()` 再 `apply("a")`）：**20/20 全部通过**，外部 `execute` 严格仅调用 1 次，兄弟提案状态 `['applied', 'dismissed', 'pending']` 完全保真。
2. **`test_pinned_coding.py`（BUG-03 前两项）实跑**：
   - 2 项确定性失败于 `pivot_ledger/jobs.py:63 ValueError: 请先核对原作业的执行结果`。根因定位到 `GateRows.scalars()` 未过滤 `S.Gate` 条件，调用 `super().scalars(stmt)` 返回了已解决且无 `verify_effect` 的会话 Gate，触发假阳性。
3. **`test_scopes.py::test_probe_fuse`（BUG-03 第三项）真 PG 实跑**：
   - 确定性失败于 `AttributeError: 'NoneType' object has no attribute 'state'`（`test_scopes.py:130`）。根因定位到 `test_scopes.py:127` 手写 `first.state = 'leased'` 但未写 `lease_token_hash` / `lease_until`，被 `probes.py:14` 新增的 `current_lease(job, utcnow())` 正确拦截忽略。
4. **`scripts/check_shape.py` 完整实跑（含 ORM `check_concepts`）**：
   - 191/190 违规（+1 新回归），`core_total=20275`（预算警告 18308→20275），`tests_total=34564`，`frontend_src_total=55319`，`frontend_css_total=28883`，`frontend_css_files=79`。
   - 确认新增两处 62 行函数（阈值 60）：`pivot_app/main.py::_runtime` 与 `pivot_ledger/api.py::expire`。
5. **`tests/test_m20_contract.py` 实跑**：
   - `test_case01_runtime_openapi_matches_the_snapshot` 失败（`docs/contracts/openapi.json` 快照漂移），其余 2 项通过。
6. **`claim_job` 真 PG 17 `EXPLAIN (ANALYZE, BUFFERS)` 实跑**（1,000 tasks + 1,000 jobs + 10,000 messages）：
   - 完整执行计划暴露了 `messages` 表的全表顺序扫描（`Seq Scan on messages`，`Filter: status IN ('pending','processing') AND role = 'user'`），直接解释了 Q 报告中的 870ms 延迟断崖（详见 §4.5）。

---

## 2. 对上一位审查者结论的独立复核（维持 / 推翻 / 补正）

| 议题 | 上一位审查者（Gemini Carbon）结论 | 本轮二审独立判断 | 关键依据 |
|---|---|---|---|
| 是否整体迁入 DSH | 暂缓整体移进 DSH，保持 Pivot 模块化单体，DSH 仅作可选 headless 执行器候选 | **维持并强化** | 核阅 DSH 源码证实：DSH 是本地/单机优先的 Node/Cordis 微内核（`jobs-local` 明确声明进程内易失、不跨重启），无远程分布式 Lease/Fencing/审批账本；强行双壳或迁移会摧毁 Pivot 核心壁垒 |
| BUG-01 Daily 409 | 标为“高优先级待证”，怀疑测时序但未真 PG 实跑 | **部分推翻 Q 报告，定性降级** | 真 PG 17 实跑证实 Q 的 P0 归因错误（`claim` 对 `applied` 返回原块，Q 自己用例 20/20 通过）；官方测试确为左值求值竞态。但补正指出真正缺口：`applying/uncertain` 缺乏人工核销/恢复机制，且无客户端幂等键 |
| `check_shape.py` 治理 | 指出 `pivot_cloud`/`pivot_release_update` 漏检，建议消除两处 G6 | **推翻其“继续维持旧 shape 规则”前提** | `check_shape.py` 的“9 表上限 / 5 JobState 上限”已与 `AGENTS.md` 公开冲突，且直接迫使代码产生影子 DDL（`feedback_schema.py`/`schedule_schema.py`）和枚举造假（`JobStateEnum` 漏 `blocked`）。必须先修门禁语义，而非继续绕规 |
| 部署统一性 | 建议 `install/pivot.py`、`deploy/production.py`、`deploy/cloud_web.py` 共享步骤 | **推翻“保留并整合 `install/pivot.py`”思路** | 代码规模统计显示部署/发布/脚本占 **17,788 行**（`install/pivot.py` 单文件 4,526 行，旧发布脚本 `pivot_release_flow.py` 等 3,844 行已停用）。应**直接清退停用脚本、隔离/冻结 Linux V1 陌生人首装器**，基于一套精简跨平台（Mac launchd/进程 + CVM systemd/进程）发布内核统一 Mac 与 CVM |
| 前端 Orca 减量 | 建议后期评估切掉 4 条边（估约 812 文件） | **提升优先级并核实精准边界** | 实测 `vendor/orca` 共 857 文件 / **85,423 行**，非 vendor 代码仅通过 19 行 import 引用约 10 个纯工具函数（markdown/duration/reasoning/tool-sentence/terminal-theme/diff-pool/i18n/collapsible）。可安全抽离为极薄适配层并删除 95%+ 死代码，大幅降低维护和构建负担 |
| 执行器目录重复 | 识别了 4 处后端 + 前端严格解析拒收第 5 执行器 | **维持并补全至 8 处** | 实际查出 **8 处**硬编码执行器清单（含 `local_worker.py`、`daily_config_ops.py`、`pivot_worker/cli.py`、`workerReadiness.ts`），且 `executorCatalog.ts` 已发生漂移（漏 `cursor`） |
| 历史清单 5000/10000 上限 | 隔离验证超 5000 tasks / 10000 jobs 阻断升级 | **维持并补正架构定位** | `attestation.inventory` 问题属实，但在 `AGENTS.md` 明确冻结旧 GitHub 热更期间，应作为托管更新恢复前的前置条件，而非阻塞常规槽位发布的 P0 |
| `claim_job` 870ms 性能 | 认为需先复现再优化索引与过滤 | **定位到精确 SQL 根因** | `EXPLAIN ANALYZE` 证实 `ix_messages_pending` 仅索引 `status='pending'` 且缺 `task_id`，导致 `_candidates` 的 `~waiting` 子查询与循环内二次检查均触发 `messages` 全表扫描；补一个部分索引即可根治 |

---

## 3. DSH 架构与插件机制深度研究（基于 `9e7a095` 源码）

通过直接阅读 DSH 的 `AGENTS.md`、`docs/architecture.md`、`docs/cordis-primer.md`、`docs/cookbook/extension-cookbook.md`、`packages/client/ui-slots/README.md`、`packages/jobs/jobs-local/README.md` 与 `packages/bundle/headless/src/json-stream.ts`，对比两者的本质差异：

### 3.1 DSH 与 Pivot 的基因差异

| 维度 | DeepSeek Harness (DSH) | Pivot | 架构结论 |
|---|---|---|---|
| **核心抽象** | 单机/单会话 Agent Loop + Append-only JSONL Session Log + Cordis DI 插件树 | **多 Worker 分布式控制面 + PostgreSQL 强一致账本（Task/Job/Lease/Fencing/Gate）+ 唯一 Web 工作台** | **两者解决的不是同一层问题**：DSH 是强可扩展的 *Agent Runtime*，Pivot 是强一致的 *Control Plane & Orchestration Ledger* |
| **持久化与并发** | 文件级 JSONL Session Log；`jobs-local` 明确声明“进程内易失、重启即丢、不跨进程” | PostgreSQL 行锁 + Advisory Lock + Fencing Token + 幂等表 + 外部副作用核对门禁 | DSH **无法替代** Pivot 的远程 Worker 调度、租约回收、跨进程接管与高危审批账本 |
| **扩展机制** | 全插件化（Cordis Service + `inject` 依赖声明 + 5 种 Typed Event + `ctx.effect()` 可逆注册 + 前端 5 种声明式 UI Slots） | 后端声明式 `plugin.yaml`（禁 Python）+ 硬编码功能路由；前端已有轻量 `registry/plugins.ts`（`rail`/`settings`/`screen`/`renderer`） | Pivot **无需引入跨语言 Cordis 运行时**，但极度需要吸收 DSH 的 **Seam（能力接缝）与 Effect（可逆生命周期）** 纪律 |
| **Headless 协议** | `--json` 输出 `type=final, reason.kind=completed`（见 `json-stream.ts`） | 通用 TOML 解析器仅认顶层 `kind`；专用适配器（如 `claude-code`/`codex`）翻译为 `WorkerEventV2` | DSH 适合作为 Pivot Worker 侧的**又一个可选执行器适配器**（与 Claude Code / Codex 同级），而非宿主外壳 |

### 3.2 Pivot 真正应该向 DSH 借鉴的 4 条核心设计原则

不照搬 Node/Cordis，而是用 Python + TypeScript 原生落地 DSH 最有价值的 4 条工程规律：

1. **三角色能力接缝（Capability Seam = Contract + Provider + Consumer）**  
   - DSH 规定任何可扩展能力必须明确定义接口（Contract）、提供者（Provider）、消费者（Consumer），消费方只依赖注册表而非硬编码枚举。
   - **映射到 Pivot**：执行器目录（Executor Registry）、后端功能模块（Feature Plugin）、报告校验规则（Policy Hook）、前端工作台视图（UI Registry）各建唯一权威注册表，杜绝 8 处硬编码同步。
2. **可逆注册与统一生命周期（Registrations as Reversible Effects）**  
   - DSH 规定每个后台任务、监听器、UI 贡献必须返回 disposer，在启动半途失败或停机时按反向顺序完整清理。
   - **映射到 Pivot**：收拢 `pivot_app/main.py::_runtime` 的 5 个散落后台任务 + `local_worker` 为显式 `RuntimeLifecycle`（注册即配对 cleanup，任一启动点异常自动回滚已启任务，消除 G6 超长函数与停机泄漏）。
3. **Model-Visible ⟺ Logged 与纯投影原则（Pure Projections over Durable Ledger）**  
   - DSH 将所有模型可见事实记入持久事件流，前端卡片与历史视图纯从持久事实派生，避免临时内存态污染真相。
   - **映射到 Pivot**：保持 `pivot_ledger` 唯一写口与 `Event` 事实源，把 `release_assessment.py` 这类业务文案解析从 Ledger 写路径解耦为可插拔的纯规则校验器（纯输入→纯判定，无状态副作用）。
4. **声明式前端 Slot + 严格契约边界（Typed UI Registry, Zero Vendor Spill）**  
   - Pivot 已经有了很好的雏形：`frontend/src/registry/plugins.ts` 已定义 `rail / settings / screen / renderer` 四类槽位与懒加载边界！
   - **映射到 Pivot**：把 `plugins/*`（Daily、Capabilities、Feedback、Library）与 `features/schedules` 全部统一收归这一套声明式注册机制，前端只读后端能力声明（Capability Manifest），彻底切断 UI 对特定执行器名单和 `vendor/orca` 内部实现的隐式耦合。

---

## 4. 独立验收报告失败项逐条复核（BUG-01 ~ BUG-08）

| 编号 | 原报告定级 | 二审独立定性 | 实测根因 | 最小正确修复方向（不削弱断言/不制造假绿） |
|---|---|---|---|---|
| **BUG-01** | P0（内核缺陷） | **推翻原归因；拆为 P1 测试竞态 + P2 恢复缺口** | 真实 PG 17 证实 `_apply_once` 对 `applied` 正常返回原结果（Q 用例 20/20 通过）；官方测试 `assert apply("a") == future.result()` 存在 Python 左值先求值竞态（4/20 撞上 `applying` 返回预期 409）。真实业务缺口：进程崩溃后卡在 `applying/uncertain` 缺少显式人工核销/确认接口 | ① 官方测试拆分并发中（必须 409）与完成后（`result = future.result()` 后重放返回原结果）两段断言，保留全部原校验；② 后续补 `applying/uncertain` 的人工确认/标记失败接口与客户端 `command_id` |
| **BUG-02** | P1（门禁回归） | **确认（P1），且暴露门禁规则自身过期** | 实跑 `check_shape.py` 确为 191/190；新增 2 处 G6（`main._runtime` 62 行、`Ledger.expire` 62 行）。同时发现 `check_shape.py` 与 `AGENTS.md` 冲突（仍死卡 9 表/5 JobState，且对 `pivot_cloud`/`pivot_release_update` 盲检） | ① 先重构拆短 `_runtime` 与 `Ledger.expire`（保持原事务边界），使原基线降回 ≤189/190；② 按 `AGENTS.md` 更新 `check_shape.py`：纳入 `pivot_cloud`/`pivot_release_update` 边界检查，废弃反效果的 9 表/5 JobState 教条限制，改由 Alembic 迁移和状态机测试守护 |
| **BUG-03** | P1（3 条新增后端失败） | **确认（P1，测试契约未同步，产品内核逻辑更严格）** | ① `test_pinned_coding.py` 2 项：`GateRows.scalars()` 忽略 `awaiting_verification` 的 WHERE 条件，返回了已解决的无 `verify_effect` Gate；② `test_scopes.py::test_probe_fuse`：手写 `first.state = 'leased'` 缺少 `lease_token_hash`/`lease_until`，被 `probes.apply` 新增的 `current_lease` 正确拦截 | ① 补全 `GateRows.scalars()` 对 `S.Gate` 的真实 SQL 过滤语义（并增补真 PG 下 `awaiting_verification` 正反例测试）；② `test_probe_fuse` 改用真实 `claim_job` 或完整租约字段构造正例，并新增过期租约/旧 fence 被拒反例；③ 检查 `probes.apply` 返回值语义，区分“触发停止”与“忽略陈旧探针” |
| **BUG-04** | P2（`claim_job` 870ms） | **确认（P1/P2 性能隐患，根因已精确锁定）** | 真 PG 17 `EXPLAIN ANALYZE` 证实：`ix_messages_pending` 仅覆盖 `status='pending'` 且缺 `task_id`，导致 `_candidates` 的 `~waiting` 子查询与 `claim_job` 内循环二次查库均全表扫 `messages`；大表叠加未及时 ANALYZE 时退化为 Nested Loop Anti Join（~870ms） | 通过正常 Alembic `0005` 迁移新增部分索引 `ix_messages_task_inflight ON messages(task_id) WHERE task_id IS NOT NULL AND role='user' AND status IN ('pending','processing')`，并在 10k/100k 规模用 `EXPLAIN ANALYZE` 实测验证 P50/P95 |
| **BUG-05** | P2（前端 2 败） | **确认（P2，纯重构后测试漂移）** | ① `worker-readiness.test.ts:44` 仍断言 `localToolAvailable('codex') === false`，实际 `LOCAL_TOOLS` 已含 4 类；② `sa45-settings-multica.test.ts:106` 源码 grep `registry/settings.ts` 找 `loadSettingsBase()`，该函数已迁入 `registry/plugins.ts` | 核对产品预期后同步两处测试（把源码字符串 grep 改为行为验证，确保 4 类执行器与懒加载契约真实生效） |
| **BUG-06** | P2（后端 13 败） | **确认（P2，阻断全绿门禁）** | 本轮已直接复现 `test_m20_contract.py`（`docs/contracts/openapi.json` 漂移）；其余为既有平台/源码正则/TLS/色彩 token 漂移 | 在首个修复冲刺逐条归类清零：重导并审计 `openapi.json`，修复真缺陷，清理过时源码正则断言 |
| **BUG-07** | P3（开发树预检拒绝） | **确认（防护有效，属体验/文档问题）** | `deploy/production.py` 防止无 live slot 但有既有数据时覆盖数据，保护机制正确 | 统一发布入口改造时，明确区分“开发工作树”与“安装目标目录（`--root`）” |
| **BUG-08** | P1（Mac/CVM 实机缺失） | **升级为 P0 架构缺口** | **不止是“没测”**——源码核实 `install/pivot.py` 写死 Linux x86_64/systemd，`deploy/production.py` 写死 `/run/pivot2-runtime` 与 `.artifacts/pgdata_dev`，Mac 根本没有与 CVM 同源的正式安装与升级回滚入口 | 见 §5 与 §6：建设唯一跨平台部署核心（共用打包、槽位、迁移、健康检查、回滚；仅平台服务管理适配 `launchd` vs `systemd/process-group`） |

**额外核查发现的 3 个隐性架构缺陷（前序报告未充分定性）：**
1. **状态字典分裂**：`pivot_ledger/types.py` 中 `JobState` Literal 有 6 个态（含 `"blocked"`），`JobStateEnum` 仅 5 个态（缺 `"blocked"`），但 `guard.py`、`probes.py`、`placement.py` 均把 `"blocked"` 当正式持久态读写。
2. **数据库双轨迁移**：Alembic 仅管 9 张表，`feedback_inbox` 与 `schedules`/`schedule_runs` 各自在运行时跑 `CREATE TABLE IF NOT EXISTS` / `ALTER TABLE` / `create_all()`，破坏了部署预检、回滚安全与只读数据库账户权限模型。
3. **云端/本地 API 双轨分裂**：`pivot_app/cloud_business.py`（1,022 行）在 `/api/v1/user/cloud/*` 下平行实现了一套状态/验证/能力/Daily 端点，同时 `pivot_cloud/routes.py` 白名单禁用了 `actions`、`gates/resolve`、`followup` 等工作台核心能力，导致 CVM 与 Mac 本地行为不一致。

---

## 5. 代码治理矩阵：删除 / 合并 / 下沉 / 留核 / 插件化

### 5.1 立即可删或归档（零功能损失，大幅减重）

| 目标 | 体量 | 原因与处理 |
|---|---|---|
| `scripts/pivot_release_flow.py`、`scripts/pivot_github_native_release.py`、`scripts/pivot_release.py` 及对应旧发布测试/文档 | **3,844 行**（不含测试） | README 与 PLAN.md 均已声明停用；待解除 `.github/workflows/tag-candidate.yml` 引用后彻底删除，终结发布脚本三轨并存 |
| `frontend/src/vendor/orca/` 中不可达文件 | **857 文件 / 85,423 行**（预计可删 >90%） | 仅 19 处非 vendor import 引用 ~10 个工具函数。先将这 ~10 个纯能力抽为极简自研或最小 vendored 模块（~400–800 行），经构建+视觉快照+单测验证后删除剩余 800+ 死文件 |
| `deploy/initialize_github_update.py`、`deploy/prepare_github_update_profile.py`、`deploy/preview*.py`（待确认是否仍被本地预览使用） | ~1,200 行 | 与统一部署入口重复；先确认调用方，无调用即清理 |

### 5.2 必须合并为单一权威源（Single Source of Truth）

| 重复职责 | 当前分散点 | 合并目标 |
|---|---|---|
| **执行器目录与元数据** | 8 处（`onboarding.py`、`turns.py`、`local_worker.py`、`daily_config_ops.py`、`cloud_business.py`、`pivot_worker/cli.py`、`executorCatalog.ts`、`workerReadiness.ts`） | 后端唯一模块 `pivot_app/executors/catalog.py` 声明执行器定义与能力描述，经带版本 API 下发；前端 `CloudSetup`/`ExecutorsPane`/`workerReadiness` 只做展示与严格字段校验，不硬编码全集名单；未知类降级只读展示 |
| **部署、安装、升级与回滚引擎** | 4 套（`install/pivot.py` 4,526 行、`deploy/production.py` 814 行、`deploy/install.py` 477 行、`scripts/dev_stack.py` 296 行） | 抽出一套精简跨平台发布核心 `pivot_deploy/`（~600–900 行）：统一产物校验、版本槽位切换、Alembic 迁移守卫、健康检查、原子回滚；OS 适配层极薄隔离 Mac（`launchd` / 用户目录 / Homebrew 或 bundled PG）与 CVM Linux（`systemd` 或进程组 / nginx 模板）。旧 `install/pivot.py` 冻结隔离，不再叠加新逻辑 |
| **数据库 Schema 与迁移** | Alembic 9 表 + `feedback_schema.py` 手写 DDL + `schedule_schema.py` 运行时 `create_all` | 全部表结构纳入 Alembic 统一迁移（`0005` 补齐 `ix_messages_task_inflight` 并收纳 `feedback_inbox`/`schedules`/`schedule_runs` 幂等建表检查），删除运行时 DDL，确保只读/最小权限 DB 账号可稳定运行 |
| **云端与本地 API 能力差异** | `pivot_app/api/user.py` vs `pivot_app/cloud_business.py`（1,022 行）+ `pivot_cloud/routes.py` | 取消平行的 `/cloud/daily/*` 与 `/cloud/capabilities/*` 重复实现；所有功能走同一套 `/api/v1/user/*` 路由，运行模式差异统一收口为**声明式能力策略（Capability Policy / Auth Guard）**，前端按后端下发的 `capabilities` 开关显式渲染/禁用 |
| **后台任务生命周期管理** | `pivot_app/main.py::_runtime` 散落 5 个 `create_task` + `local_worker` | 抽象 30 行 `TaskSupervisor`（借鉴 DSH `ctx.effect`）：注册即绑定清理钩子，启动半途失败自动反向 cancel/await，彻底解决生命周期泄漏与 G6 超长函数 |

### 5.3 必须下沉或剥离出内核（让 `pivot_ledger` 真正瘦小稳定）

| 当前错位代码 | 现状问题 | 目标落点 |
|---|---|---|
| `pivot_ledger/release_assessment.py`、`source_reports.py`、`requirements.py`、`delivery.py`、`commitments.py`、`withdrawal.py` 中的中文业务文案/报告规则 | 特定验收报告措辞直接耦合进 `guard.py`、`coordination.py`、`placement.py`，导致每次改业务验收逻辑都要改 Ledger 内核 | 在 `pivot_ledger` 定义纯协议接口 `ReceiptPolicy`（入参：只读事件/产物摘要；出参：结构化 `accept | reject(reason) | hold(question)`），Ledger 仅执行状态转换与门禁开关；具体文案与规则实现迁至 `pivot_app/policies/`，默认注入保持 100% 现有行为 |
| `pivot_ledger/feedback.py`、`feedback_schema.py`、`schedules.py`、`schedule_schema.py`、`schedule_clock.py` | 业务插件存储寄生在核心账本包内 | 下沉为独立的扩展存储包（或 `pivot_extensions/feedback`、`pivot_extensions/schedules`），复用 `Ledger.session()` 事务连接池，与核心任务状态机零耦合 |

### 5.4 内核与插件的最终边界（什么留核，什么插件化）

```text
┌─────────────────────────────────────────────────────────────────────────┐
│                         唯一 Pivot Web (React)                          │
│  Shell / Store / Transport / SSE / Typed UI Registry (4 Slots)          │
│  ├─ 内核视图：工作台主会话、任务卡、审批门禁、产物/终端、设置外壳          │
│  └─ 插件视图：Daily、Capabilities、Feedback、Schedules、Plugin Library   │
├─────────────────────────────────────────────────────────────────────────┤
│                    应用编排层 (pivot_app, 薄而可扩展)                     │
│  HTTP/SSE 网关 · 统一认证与能力策略 · TurnRunner · Coordinator           │
│  Extension Host:                                                        │
│   ├─ Backend Feature Registry (路由 + 后台循环 + 生命周期钩子)           │
│   ├─ Receipt/Delivery Policy Hook (业务验收规则，与账本解耦)             │
│   ├─ Executor Catalog Registry (唯一权威执行器定义)                      │
│   └─ Declarative Task Plugins (plugins/*/plugin.yaml, 禁放 Python)       │
├─────────────────────────────────────────────────────────────────────────┤
│                  极小强一致内核 (pivot_ledger, 冻结不变式)                │
│  9 核心表 + Alembic 统一迁移                                             │
│  ① 消息幂等与作用域锁   ② Turn 租约与提交   ③ Task/Job 状态机与配额       │
│  ④ Placement & Lease & Fencing   ⑤ Gate 审批/澄清/核对   ⑥ Event 审计    │
│  （零业务文案、零具体执行器硬编码、零 UI 逻辑、零特定插件表）             │
├─────────────────────────────────────────────────────────────────────────┤
│                  标准化 Worker (pivot_worker, 零三方依赖)                 │
│  HMAC 鉴权 · 声明式能力探测 · 进程组隔离 · 持久回执 Outbox · Watchdog     │
│  Adapter 接口：claude-code | codex | cursor | pi | [未来可选 dsh-headless]│
└─────────────────────────────────────────────────────────────────────────┘
```

**内核准入铁律（满足任一才允许改 `pivot_ledger`）**：
- 改变并发锁序、幂等语义、租约/Fencing 不变量、门禁授权边界或数据持久化 Schema；
- **新增业务能力（新任务类型、新斜杠模式、新卡片渲染、新设置页、新执行器、新验收规则、新通知渠道）一律不改 `pivot_ledger`！**

---

## 6. 最终认可的实施顺序、风险、验收标准与回滚方案

严格遵循 **“先止血绿灯 → 再打通 Mac/CVM 一致部署 → 再做结构减法与扩展边界 → 最后探索可选增强”**，每阶段独立短分支、独立验收、独立可回滚，**绝不推倒重写，绝不长期维护两套并存实现**。

### Phase 2 · 止血与基线全绿（预计 2–3 天，上线前硬阻塞）
- **改动范围**：
  1. 修复 `tests/test_daily_config.py` 左值竞态（拆分并发中 409 与完成后重放相等两段断言），补足真实 PG 并发 50 轮压测。
  2. 修复 `tests/test_pinned_coding.py` 的 `GateRows` 过滤语义（并加真 PG 校验）与 `tests/test_scopes.py::test_probe_fuse` 的完整租约构造；明确 `probes.apply` 区分“执行停止”与“陈旧忽略”。
  3. 抽出 `RuntimeLifecycle` 收敛 `main.py::_runtime` 与拆分 `Ledger.expire` 辅助函数，**把 `shape` 违规从 191 降到 ≤188/190**（不改阈值、不改冻结基线）。
  4. 补齐 `JobStateEnum.BLOCKED` 与状态约束核对；清理 2 条前端漂移测试与 13 条基线后端失败（含重导审计 `docs/contracts/openapi.json`）。
  5. Alembic `0005` 新增 `ix_messages_task_inflight` 部分索引，解决 `claim_job` 大表扫描（BUG-04）。
- **验收标准**：`./pivot check`、`./pivot test backend`、`./pivot test frontend`、`./pivot test shape`、`./pivot test browser` **100% 全绿（0 failed）**；真实 PG 10k/100k 下 `claim_job` 候选 SELECT `EXPLAIN ANALYZE` 走索引且 P95 < 50ms。
- **风险与回滚**：仅 `0005` 索引迁移触及数据库（纯 `CREATE INDEX`，`downgrade` 即 `DROP INDEX`，完全可逆）；代码按功能点拆分独立 commit，任一异常可单 commit 回退。

### Phase 3 · 统一 Mac 与 CVM 正式安装/部署/回滚链路（预计 3–4 天，上线前硬阻塞）
- **改动范围**：
  1. 建立唯一精简跨平台发布核心 `pivot_deploy/`（统一打包、校验、版本槽位、Alembic 迁移、健康检查、失败自动回滚），命令收口到 `./pivot install` / `./pivot release` / `./pivot rollback`。
  2. 平台适配层仅保留最小差异：Mac 使用 `launchd`（或用户态守护）+ 本机 PG + 独立状态目录；CVM Linux 使用 `systemd`/进程组 + nginx 模板。
  3. 归档/删除已停用的 `pivot_release_flow.py`、`pivot_github_native_release.py`、`pivot_release.py`（先解耦 CI 引用）；明确冻结 `install/pivot.py`（不再作为演进主线）。
  4. 按用户拍板的 CVM 能力策略，对齐 CVM 与 Mac 的功能矩阵（消除不可解释的能力黑洞）。
- **验收标准**：在 **真实 Mac（Darwin arm64 隔离目录）** 与 **隔离 Linux/CVM 环境** 跑通同一套命令的完整四阶段实机证据：① 干净首装 → ② 真实工作流（消息/任务/审批/取消/重启恢复）→ ③ 含存量数据与未决门禁的槽位升级 → ④ 注入候选启动失败的自动/一键回滚（旧槽恢复、旧卡可读、副作用执行计数 = 1）。
- **风险与回滚**：高风险操作只在隔离槽位与测试库验证；槽位切换保持原子 symlink 与上一槽位只读保留，不覆盖现网运行槽位与数据库。

### Phase 4 · 架构减法与内核稳态化（上线后 1–2 周内，按单边界逐批交付）
按先后顺序，每批独立分支合并，合并即删旧实现：
1. **Batch 4A · 收敛执行器目录（8 处 → 1 处）**：先做前端读者兼容（支持带版本目录响应、未知类只读降级、保留旧 4 类协议兼容），再收敛后端常量与 Worker 清单；验收：新增一个纯只读模拟执行器不改 `pivot_ledger` 与前端状态机。
2. **Batch 4B · 校准架构守卫与统一 Alembic 迁移**：按 `AGENTS.md` 升级 `check_shape.py`（纳入 `pivot_cloud`、`pivot_release_update` 反向依赖检查，去除“9 表/5 态”反效果限制），把 `feedback_inbox`/`schedules`/`schedule_runs` 纳入 Alembic 幂等迁移管理，移除运行时 DDL。
3. **Batch 4C · 剥离 Ledger 中的业务规则与扩展存储**：抽出 `ReceiptPolicy` 协议，将 `release_assessment` 等业务规则迁出 `pivot_ledger` 至 `pivot_app/policies/`，用现有 `test_release_assessment.py` 与 `test_delivery_control.py` 100% 回归比对零行为变化；补齐 Daily `applying/uncertain` 的人工核销/恢复机制。
4. **Batch 4D · 合并 `cloud_business.py` 重复端点**：将云端模式与本地模式统一为同一路由 + 能力策略守卫，削减 1,022 行平行逻辑。
5. **Batch 4E · 清理 `vendor/orca` 死代码（85,423 行 → <1,000 行）**：抽取实际被 19 处 import 引用的最小工具集，删除不可达 vendor 文件，全量构建 + 浏览器视觉回归验收。

### Phase 5 · 证据达标后的可选演进（不作为上线前置条件）
- **可选执行器试点（如 DSH headless）**：仅在 Phase 4A 完成后，以 Worker 独立适配器形态（`pivot_worker/dsh.py`）接入只读任务试点，严格隔离于 Pivot Ledger 与主 Web 之外，随时可拔除。
- **托管网页热更新修复**：如后续重启网页热更新，按 4.2 节改造 `attestation.inventory` 为数据库侧分组去重查询，解除 5,000/10,000 历史总量阈值。

---

## 7. 需要您拍板的 3 个外部产品决策

1. **CVM 运行模式定位**：CVM 线上环境是否需要与 Mac 一致的完整工作台能力（含 Worker 派发、审批门禁 `gates/resolve`、卡片动作 `actions`），还是明确保持“受限云端模式”（只保留对话/审阅/日程/反馈，明确禁用远程 Worker 执行）？
2. **Mac 正式安装形态**：Mac 正式安装是否统一采用 `~/pivot`（或 `~/.pivot`）用户态槽位 + `launchd` 常驻 + 内置/Homebrew PG 的轻量正式安装，彻底放弃 4,526 行 Linux-only `install/pivot.py` 的双平台改造？
3. **非只读作业与 Daily 外部副作用失联后的核销权**：当有副作用的外部操作超时/失联进入 `uncertain` / `verify_effect` 时，允许用户通过界面提供核对确认后标记“已外部完成（附凭证）”或“确认未执行（允许重试）”，是否符合您的安全口径？

> 确认上述方向与这 3 项边界后，我将立即从固定基线开独立功能分支，按 **Phase 2 → Phase 3 → Phase 4** 稳步推进全部开发、真库/真浏览器验证与远程推送回读。

# t971 / t972 Pivot 内核优化完整独立验收报告

简体中文 · 独立验收方 · 2026-12-22（Asia/Shanghai）· 全程使用模型 `workbuddy/hy4std`

## 0. 失败三分类与异常点（报告开头）

### A 类：内核或 Worker 缺陷（真实复现）
1. **BUG-01（P0）** `pivot_app/daily_config.py::claim` 把 `status=applied/uncertain` 一律判为 409：同一 `command_id` 的幂等重放和「应用完成后再次点击」永久返回「核对」，官方新增测试 `test_daily_proposal_claim_is_durable_and_preserves_siblings` 失败；真实 PostgreSQL 独立最小回归 `tests/qa_kernel/test_qa_regressions.py::test_daily_apply_replay_returns_original_result` 复现。证据 `evidence/qa-reg-opt.log`、`evidence/opt-backend-2.log:191`。
2. **BUG-02（P1）** `./pivot test shape` 在优化树 FAIL（191/190 冻结，1 新回归）；基线 PASS（189/190）。`core_total 18308→20275`、`tests_total 33553→34564` 等 4 条预算警告。证据 `evidence/shape-base.json`、`evidence/shape-opt.json`、`evidence/opt-shape.log`。
3. **BUG-03（P1）** 优化树官方后端新增 4 个失败，其中 3 个为 `test_pinned_coding.py::test_formal_clarify_keeps_original_coding_pin`、`test_clarify_decision_replay_is_for_the_requested_gate_only[False]`、`test_scopes.py::test_probe_fuse`：新增 `awaiting_verification` / `current_lease` 断言与既有测试替身（`Store`/`GateRows` 无 SQL 语义）及 `apply()` 租约前置条件不兼容，需要更新测试替身或调整产品前置条件，不能静默忽略。证据 `evidence/opt-backend-2.log:325,367,543`，4 个失败单独重跑仍确定性失败 `evidence/qa-new-failures-opt.log`。
4. **BUG-04（P2）** 大规模 `claim_job` 候选 SELECT 在真实 PostgreSQL 上约 867–870 ms（10000/1000 与 100000/10000 规模），SQL 数量 7.13/op，P95/P99 约 0.9 s / 15.4 s；基线与优化树几乎相同，属既有性能债而非本轮新增，但「降低延迟」目标未达成。证据 `evidence/perf/opt-claim-probe.json`、`evidence/perf/opt-sqlprofile.json`。

### B 类：模型或网关波动
- 本轮未使用真实模型推理（受控离线环境，避免线上副作用）；`./pivot doctor` 记录 Magpie `http://127.0.0.1:3425`（serve 0.1.5899，69 模型）可用，但 `browser[live]` 明确 SKIP（需批准的本机 Magpie/WorkBuddy/Claude Code）。**无模型或网关波动导致的失败，也未测到该类问题**。状态 SKIP，不算通过。

### C 类：测试侧偏差或未覆盖
- `./pivot test backend` 首次在两树均因缺 `cryptography` 出现 7 个 collection error；按 `pyproject.toml` 的 `updater` extra 正式安装后消除（测试环境偏差，非产品缺陷）。证据 `evidence/opt-backend.log`、`evidence/pip-updater.log`。
- `./pivot test browser` 首次因 `frontend/dist/index.html` 不存在失败；`npm run build` 后消除。
- `./pivot test all` 的 browser 子套件在 `browser_env()` 未给 `PIVOT_ONBOARDING_CHROMIUM` 时报 `chromium_headless_shell-1260` 缺失；显式提供 `/usr/bin/google-chrome` 后 PASS。
- E2E 脚本首版误用 `/api/v1/user/events`、`POST /runtime`、body 内 `command_id`，产生 404/405/422；已按真实契约改为 `/stream?once=true&after=0`、`PUT /settings` + `X-Command-Id` 后 20/20 PASS。原始失败记录保留在 `evidence/qa-e2e-opt.log` 与 `evidence/screenshots/qa-e2e-network.json`。
- 基线 E2E 首版误连优化树 8441（未登录 403）；停止优化栈、重启基线栈后 20/20 PASS。
- 性能 `claim_job` 的 15 s P99 含 30 次串行申领共享全局 advisory lock 的等待，属测量口径；单语句剖析确认候选 SELECT 是真实瓶颈。
- **未覆盖**：真实 Mac（machine `25f1c307-0794-4003-b33e-2969a24a33e9`，Darwin arm64）与真实 CVM 主机；没有在那台 Mac 上隔离执行，未改 Mac 上 GPT 代码或用户现有安装。标 BLOCKED。
- **异常点**：`./pivot release --check --local` 在优化工作树返回 `preflight/existing_data_without_live_slot`，原因是本树 `.artifacts/blobs` 由 `./pivot build` 生成（新 guard 的保护性行为，非产品缺陷）；隔离空目录返回 `initial_install_required`，合成 `PG_VERSION` 后返回 `existing_data_without_live_slot`，均符合新 guard 设计。

## 1. 上线裁决（10 行以内，Mac 与 CVM 分开）
- **总体：NO-GO**；`./pivot test all` 与 `./pivot check` 均 FAIL，新增 4 个后端失败 + shape 棘轮回归 + P0 级 Daily 幂等重放缺陷。
- **Mac（本机安装/升级/回滚）：INSUFFICIENT EVIDENCE**（无真实 Darwin arm64 隔离执行，BLOCKED，不用 Linux 模拟声称通过）。
- **CVM（线上安装/升级/回滚）：NO-GO**（发布预检仅隔离验证 guard；未部署、未触碰线上 8441/nginx/生产库，且门禁未绿）。
- 前置条件：修复 BUG-01、澄清/修复 3 个新后端失败、把 shape 棘轮降回 190 或按规范更新基线，再重跑 `./pivot test all` 与 30 分钟稳定性。

## 2. 源码身份与环境
| 项 | 值 |
| --- | --- |
| 仓库 | https://github.com/Frankly666/pivot |
| 基线 | `52edb9b8e55831928509fb446be9de71f68c8dd5`，tree `9dce960afbb34f8867eb2e0cdcf32b630ade2505` |
| 优化提交 | `d38a507401a84ee8a190cd08981b98a87e4d97da`，tree `a952e6889725240d4ebbaaa2ea0d4039d7d92c6f`（父提交为基线） |
| **重要** | 用户指定的优化代码树 `a952e688...` 与 `d38a507` 的 tree **完全一致**，但**提交号不同**；原始最终提交 `52aa7dcf28786444d89ae6a4e30a1fc0cc0d2278` 及 `1f4d9303...`、`28f654af...` 的**提交对象在 GitHub 仍不可用**。测试对象按代码树认定，未用 main 或其他版本冒充。 |
| 相对基线 | 36 files changed, 880 insertions(+), 246 deletions(-)（实测 `git diff --stat` 一致） |
| 工作区隔离 | 原始克隆 `/workspace/pivot-kernel-qa-20261222/repo` 未修改/未重置/未清理/未提交；用 `git worktree` 建立 `wt/baseline`（detached 基线）与 `wt/optimized`（分支 `test/pivot-kernel-full-regression`，基于 d38a507） |
| OS/架构 | Linux `grok-bot-vm-411587830` 6.12.115+ x86_64 |
| Python | 3.12.16（`./pivot` 正式入口；系统 3.13.5 不满足 `>=3.11,<3.13`） |
| Node/npm | v24.24.0 / 11.21.2 |
| PostgreSQL | 客户端 17.12；系统服务未响应；`pgserver` 0.1.4 提供**真实 PostgreSQL 16.2 服务端**，每套件独立 pgdata（见 `evidence/doctor-*.txt`） |
| 依赖 | `pip install -e '.[im,test]'` 由 `./pivot test` 正式触发；另装 `.[updater]` 补 `cryptography`；`npm ci --prefer-offline --no-audit --no-fund` 在两树均成功（**未**需要 `--legacy-peer-deps --ignore-scripts`） |
| Alembic | 0001→0004 全部迁移在真实 PG 执行（`tests/conftest.py`、`tests/qa_kernel/conftest.py`） |
| Worker | `pivot_worker` 真实回执/outbox/心跳路径由单测与 F21 覆盖；未启动生产 Worker |
| 浏览器 | Google Chrome 157.0.8103.78 + `@playwright/test` 1.66.1，真实无头 Chromium |
| 模型服务 | Magpie 127.0.0.1:3425（69 模型，`workbuddy/hy4std` 在列）；离线受控，未发起真实模型推理 |
| Git 状态 | 优化工作树仅 `?? tests/qa_kernel/`；只推测试分支，无 force-push |

## 3. 执行概况表
| 阶段/命令 | 基线 | 优化 | 状态/证据 |
| --- | --- | --- | --- |
| `./pivot doctor` | PASS | PASS | `evidence/doctor-*.txt` |
| `./pivot check` | FAIL(frontend) | FAIL(shape,frontend) | `evidence/*-check.log` |
| `./pivot test fast` | FAIL(frontend) | FAIL(shape,frontend) | `evidence/*-fast.log` |
| `./pivot test backend` | 13 failed/2372 passed | **17 failed**/2382 passed | `evidence/base-backend-2.log`、`evidence/opt-backend-2.log` |
| `./pivot test frontend` | 2 failed/738 passed | 2 failed/738 passed | 两树相同既存失败：`sa45-settings-multica`、`worker-readiness` |
| `./pivot test typecheck` | PASS | PASS | |
| `./pivot test shape` | PASS(189/190) | **FAIL(191/190)** | `evidence/shape-*.json` |
| `./pivot test ruff` | PASS | PASS | |
| `./pivot test acceptance` | PASS | PASS | |
| `./pivot test touchstone` | PASS | PASS | `*-all-3.log` |
| `./pivot test browser` | PASS(2p/1s) | PASS(2p/1s) | 显式 `PIVOT_ONBOARDING_CHROMIUM=/usr/bin/google-chrome`，`*-browser-3.log` |
| `./pivot test all` | FAIL(backend,frontend) | **FAIL(backend,shape,frontend)** | `evidence/*-all-3.log` |
| `./pivot build` | PASS | PASS | `evidence/*-build.log`、发布清单 `evidence/release-inputs.json` |
| `./pivot release --check --local` | 不支持 `--local` | exit 2 `existing_data_without_live_slot` | `evidence/release-check-*.log`；隔离空目录 `initial_install_required` |
| A/B 差分（能力预过滤） | 71 passed+1 skip | 71 passed+1 skip | `evidence/qa-cap-*.log` |
| 新增 QA 套件 | 92 FAIL | **300 PASS** | `evidence/qa-all-*.log` |
| F01–F25 | 4 FAIL | 48 PASS | `evidence/qa-faults-*.log` |
| 10 条不变量（20 屏障周期） | 未单列 | 22 PASS | `evidence/qa-inv-opt.log` |
| Super Agent 55 个自然语言任务 | — | 135 PASS | `evidence/qa-super-opt.log` |
| 真实浏览器 20 场景 + SSE 注入 | 20/20 PASS | 20/20 PASS | `evidence/screenshots/qa-e2e-results.json`、`screenshots-baseline/` |
| 性能 3 规模 × 5 热点 | 完成 | 完成 | `evidence/perf/*.json` |
| 30 分钟稳定性 | SKIP | 运行中/见 7 | `evidence/perf/stability-opt.log` |
| Mac 安装/升级/回滚 | BLOCKED | BLOCKED | 静态审阅见 9 |
| CVM 安装/升级/回滚 | BLOCKED | BLOCKED | 未部署生产 |

## 4. 完整缺陷列表（见 `BUGS.csv`）
| ID | 级别 | 类别 | 摘要 | 状态 |
| --- | --- | --- | --- | --- |
| BUG-01 | P0 | 内核 | Daily 配置提议幂等重放永久 409，`_apply_once` 无条件走 `claim` | FAIL（已复现+最小回归） |
| BUG-02 | P1 | 内核/门禁 | shape 棘轮 189→191，`./pivot test shape` FAIL | FAIL |
| BUG-03 | P1 | 内核/测试契约 | 4 个新增后端失败（3 个与新增 guard/租约断言不兼容，1 个 P0 同因） | FAIL |
| BUG-04 | P2 | 性能 | 大规模候选 SELECT ~870ms，延迟目标未达成（基线同因） | FAIL（既存） |
| BUG-05 | P2 | 前端（既存） | `sa45-settings-multica`、`worker-readiness` 2 个前端失败，两树相同 | FAIL（既存） |
| BUG-06 | P2 | 后端（既存） | 13 个基线既存后端失败（OpenAPI 快照、frontend 源码正则、色彩 token、TLS 默认上下文、darwin 平台等） | FAIL（既存） |
| BUG-07 | P3 | 部署可测性 | `release --check --local` 在有 build 产物的开发树被新 guard 拒绝，需文档区分 | FAIL（环境） |
| BUG-08 | P1 | 验收覆盖 | 无真实 Mac / CVM 主机，安装升级回滚未实测 | BLOCKED |

**新增失败单独列出**：`tests/test_daily_config.py::test_daily_proposal_claim_is_durable_and_preserves_siblings`、`tests/test_pinned_coding.py::test_clarify_decision_replay_is_for_the_requested_gate_only[False]`、`tests/test_pinned_coding.py::test_formal_clarify_keeps_original_coding_pin`、`tests/test_scopes.py::test_probe_fuse`。基线 13 个失败无一个被修复。

**最小修复建议**（不修改已有断言、不降低标准）：
- BUG-01：`_apply_once` 在 `claim` 前先读当前 block；`status == "applied"` 直接返回原结果，`uncertain/applying` 才提示人工核对，`operation_id` 相同才允许幂等重放。验收标准：官方新增测试 + `qa_regressions` 两条同时 PASS，且 `execute` 只调用一次。
- BUG-02：按 `AGENTS.md` 棘轮规范或降低 `pivot_ledger/api.py`、`pivot_worker/host.py`、`pivot_app/runner.py` 等超长文件/函数，或经审批更新 `shape_baseline.json`（190→192），`./pivot test shape` 必须 PASS。
- BUG-03：让 `Store`/`GateRows` 替身实现 `awaiting_verification` 所需 SQL JSONB 语义，或让产品代码在非 SQL 替身下显式拒绝（不得吞异常）；`test_scopes.py` 补上真实 `lease_until/lease_token_hash` 再触发 `probe.apply`。验收标准：4 个测试确定性 PASS 且不改断言。
- BUG-04：给 `_candidates` 的 `jobs(state, available_at, requires)` 与 `tasks(state, priority)` 建复合索引，或缩小候选窗口；验收标准：10000/1000 规模 `claim_job` P50 < 100 ms、SQL 数不增加。

## 5. 本轮 AI 改动审计
审计 `git diff 52edb9b8 HEAD` 全部 36 文件（`evidence/kernel.diff`，1708 行产品改动）：
- 回合/所有权：`runner.py` 停回合只在用户意图下提交、心跳续租失败不再伪造 stop、`recoverable_entries` 单读携带 session/channel；`views.recent_messages/user_messages/preferences` 抽取减少重复查询。**审计结论：正向**，但 `runner.process` 函数 91 行触发 G6 棘轮。
- 调度/并发：`placement._eligible_requirements` + `Job.requires.contained_by(JSONB)` 前置过滤、`nulls_last()`、`skip_worker_wake` 减少无效唤醒；71 个参数化差分用例（5 组标签 × 14 组要求 + 3 个类型用例）在真实 PG 上与 Python `_labels_match` 完全一致。**审计结论：PASS（B 项）**。
- 回执/崩溃恢复：`pivot_worker/receipt.py` 新增持久化 outbox、原事件重放、`settle()` 处理 `source_report_mismatch`/`missing_required_report`；`host.py` 拒绝信号先发布再取消子进程。F21 与官方 `test_receipt_repair.py` 新增用例均 PASS。
- `verify_effect` 未知结果人工核对：`guard.RELEASE/awaiting_verification` + `jobs._enqueue`/`tasks._upsert_or_continue_task`/`placement` 三重拦截 + `RETRY_CONFIRMED` 精确回答。F20 与 `test_uncertain_coordinated_write_requires_explicit_verification` PASS。**审计结论：正向，且是基线真实并发 bug 的修复**。
- Daily 配置提案：`_find_proposal`→`_apply_once` 持久化 claim（`applying`/`uncertain` 状态）与 `frontend/src/contracts/daily.ts` 状态扩展。**审计结论：引入 P0 BUG-01**（新增官方测试自身即失败）。
- 审批/gate：`api.resolve_gate` 增加 `pg_advisory_xact_lock(hashtextextended(decision_id,1))`、答案绑定、`gate_expired` 前置；`expire()` 统一 task→gate 锁顺序并返回 `changed_cards`。**审计结论：正向**；基线 20 次并发重放 20/20 出现 `IntegrityError: duplicate key idempotency`，优化树 20/20 PASS（`evidence/qa-reg-base.log`、`qa-reg-opt.log`）。
- Super Agent/路由：`routing.check_plan` 只拒绝同计划内完全重复派单（保留并行合法派单）；`turns.plugin_task_spec`/`resolve_worker_model(requested=)` 统一执行器模型解析，减少 3 处重复逻辑。55 个自然语言任务 + 9 个路由优先级用例 PASS。**审计结论：正向**。
- 部署：`deploy/production.py` 增加 `inputs` 清单校验与「无 live slot 但有既有数据」保护；`scripts/dev.py` 让 `release --check` 走 stdlib-only 预检。**审计结论：静态正向，真实 Mac/CVM 未测**。
- **AI 改动总体**：无伪造通过、无删除断言；但 8 个新增官方测试中有 1 个自身失败（BUG-01），且 3 个既有测试被新增语义打破（BUG-03），shape 门禁回归（BUG-02）。

## 6. A/B 回归表（相同依赖、相同种子数据、相同离线模型响应、相同资源）
| 项目 | 基线 52edb9b | 优化 d38a507 | 差异 |
| --- | --- | --- | --- |
| 官方后端 | 13 failed/2372 passed | 17 failed/2382 passed | **+4 新增失败，0 修复** |
| 官方前端 | 2 failed/738 passed | 2 failed/738 passed | 持平 |
| shape | PASS 189/190 | FAIL 191/190 | 退化 |
| typecheck/ruff/acceptance/touchstone/browser/build | PASS | PASS | 持平 |
| 真实浏览器 20 场景 | 20/20 PASS | 20/20 PASS | 持平（SSE cursor 单调、事件种类 message/turn/heartbeat） |
| 能力预过滤参数化差分 | 71 PASS+1 SKIP | 71 PASS+1 SKIP | 持平（SQL 语义未改变 Python 判定） |
| 20 次 gate 并发重放 | 20/20 FAIL（IntegrityError） | 20/20 PASS | **优化修复真实并发缺陷** |
| F01–F25 | 4 FAIL（新 guard 缺失） | 48 PASS | 优化新增能力 |
| 10 条不变量 / 20 屏障周期 | 未单列 | 22 PASS | 优化覆盖 |
| 55 自然语言任务+路由 | 未单列 | 135 PASS | 优化覆盖 |

## 7. F01–F25（详见 `evidence/qa-faults-optimized.log`，优化树 48 个用例全 PASS）
| 编号 | 注入 | 优化 | 基线 |
| --- | --- | --- | --- |
| F01 | 重复 event_id | PASS | PASS |
| F02 | 旧 fencing token | PASS | PASS |
| F03 | 伪造 lease token | PASS | PASS |
| F04 | 非属主 Worker | PASS | PASS |
| F05 | 暂停时回执 | PASS | PASS |
| F06 | 暂停/恢复幂等 | PASS | PASS |
| F07 | 租约过期重排一次 | PASS | PASS |
| F08 | 过期后迟到回执 | PASS | PASS |
| F09 | transient_error 不卡死 | PASS | PASS |
| F10 | external 需审批 | PASS | PASS |
| F11 | 过期 gate 不可解析 | PASS | **FAIL** |
| F12 | 同 command_id 不同答案冲突 | PASS | **FAIL** |
| F13 | 取消后回执被拒 | PASS | PASS |
| F14 | 20 次屏障并发申领 | PASS×20 | PASS×20 |
| F15 | 20 个并发相同 terminal 回执 | PASS | PASS |
| F16 | 8 并发同 client_message_id | PASS | PASS |
| F17 | readonly_only 标签 | PASS | PASS |
| F18 | OS 不匹配 | PASS | PASS |
| F19 | intent_pending 不派发 | PASS | PASS |
| F20 | 未知副作用人工核对 | PASS | SKIP（基线无能力） |
| F21 | terminal outbox 重启重放 | PASS | **FAIL** |
| F22 | 停止/恢复/继续/重试状态机 | PASS | PASS |
| F23 | gate 过期变更卡频道 | PASS | **FAIL** |
| F24 | 空结论回执 | PASS | PASS |
| F25 | 幂等 create_task | PASS | PASS |

关键竞态：`F14` 20 次、gate 并发重放 20 次、不变量屏障 20 次、F15 20 并发、F16 8 并发，合计满足「关键竞态至少 20 次」；100 次未做（资源/时间）。

## 8. 性能（真实 PostgreSQL，5 热点路径，30 次/规模/树；原始结果 `evidence/perf/*.json`）
| 规模 (消息/任务) | 树 | accept_message P50/P95(ms) | snapshot | claim_job | project | expire | SQL/op |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 小 100/20 | 基线 | 2.27/3.16 | 17.98/27.26 | 1.43/7.86 | 4.04/4.45 | 1.68/3.21 | 7/46/7.13/6/4 |
| 小 100/20 | 优化 | 2.21/2.56 | 17.36/34.36 | 1.39/8.02 | 3.77/4.20 | 2.16/2.93 | 7/46/7.13/6/5 |
| 中 10000/1000 | 基线 | 2.23/2.89 | 44.70/54.22 | 1.47/901.9 | 7.23/13.05 | 2.07/2.81 | 7/106/7.13/6/4 |
| 中 10000/1000 | 优化 | 2.27/2.61 | 46.72/56.34 | 1.65/889.7 | 7.47/8.83 | 3.16/10.06 | 7/106/7.13/6/5 |
| 大 100000/10000 | 基线 | 2.20/2.84 | 120.99/134.11 | 1.42/15377 | 22.24/28.72 | 9.33/14.66 | 7/106/7.13/6/4 |
| 大 100000/10000 | 优化 | 2.14/2.64 | 119.09/163.52 | 1.52/15402 | 21.70/30.38 | 9.83/13.49 | 7/106/7.13/6/5 |

- 吞吐示例（优化/大）：accept 418.96 ops/s，snapshot 8.09，project 44.58，expire 96.65；资源 `max_rss_kb` 见各 JSON `resource` 字段（如小规模 78,848 KB）。
- `expire` SQL 数 4→5（新增 `changed_cards` 频道查询），`claim_job` P50 略升 1.42→1.52 ms，`snapshot` P95 大规格 134→164 ms；其余基本持平，未见显著提速。
- 单语句剖析：候选 `SELECT jobs ... FOR UPDATE SKIP LOCKED` 优化 867.085 ms / 基线 870.210 ms，为共同瓶颈（`evidence/perf/*-sqlprofile.json`）；`claim_probe` 中规模 P50 875.98/870.22 ms，证实为既存问题。
- **稳定性**：31 分钟真实 PG 循环（claim/ingest/expire/project + 租约/卡死不变量）已启动；运行日志 `evidence/perf/stability-opt.log`，最终结果 `evidence/perf/stability-opt.json`。中途一次测试脚本 `json.dumps(..., flush=True)` 笔误导致 92 秒中断（1200 cycles，0 leased / 0 stuck），已修复并重跑；报告保存时若尚未满 31 分钟，该项状态标 **UNKNOWN/进行中**，不冒充通过。2 小时未做（资源/时间）。

## 9. 功能完整性与 Mac/CVM 部署
- 功能清单覆盖 A–H 八组：`A` 回合/所有权（runner、messages.recoverable_entries）、`B` 调度并发（71 差分 + 20 屏障）、`C` 回执/崩溃/副作用（真实计数 HTTP 服务，readonly/worktree/external 三档，`tests/qa_kernel/test_qa_external_effects.py`）、`D` verify_effect 人工核对、`E` 真实 PG Daily 配置提案、`F` 审批/gate 生命周期、`G` 55 个自然语言任务、`H` 模型/执行器路由。事件流 + 20 浏览器场景 + SSE 注入均 PASS；截图 `evidence/screenshots/*.png`，网络记录 `qa-e2e-network.json`，复现步骤见脚本 `tests/qa_kernel/e2e_scenarios.mjs`。
- 静态审阅（不替代实测）：`README.md`、`AGENTS.md`、`install.sh`、`install/pivot.py`(4526 行，Linux V1 首装)、`deploy/install.py`、`deploy/production.py`(814 行)、`scripts/dev.py`、`scripts/pivot_production_release.py`、`packaging/install/README.md`、`AGENT-INSTALL.md`、`deploy/INSTALL.md`、`deploy/ROLLBACK.md`。
- 发布输入清单实测：`pyproject_sha256=8a0f...280b`、`frontend_lock_sha256=f2a7...6baca`、4 个迁移摘要，与 `./pivot build` 生成的 `production-release.json` 完全一致（`evidence/release-inputs.json`）。
- **Mac：BLOCKED**。无真实 Darwin arm64 隔离执行（用户 Mac machine `25f1c307-0794-4003-b33e-2969a24a33e9` 未被触碰），安装/升级/回滚三项均未测；Linux 结果不用于声称 Mac 通过。
- **CVM：BLOCKED/NO-GO**。未部署生产、未推原始/main/优化分支、未碰线上 8441 / any83 的 Magpie/QQVip nginx / 生产库；`./pivot release --check --local` 仅做只读预检，`--drill`/`--rollback`/`install` 均未执行。

## 10. 修复优先级
1. **P0（上线阻断）** BUG-01：修 `_apply_once` 幂等重放；否则用户重复点击配置提议永久卡「核对」。
2. **P1（上线前）** BUG-03：4 个新增后端失败全部清零（不改断言、不隐藏异常）。
3. **P1（上线前）** BUG-02：shape 棘轮回归与 `./pivot check`、`./pivot test all` 恢复为绿。
4. **P1（上线前）** BUG-08：在真实 Mac 与隔离 CVM 上完成安装/升级/回滚，补齐证据后再裁决。
5. **P2** BUG-04：候选 SELECT 索引/窗口优化，验证大规格 P95。
6. **P2** BUG-05/06：清理 13+2 个既存失败（非本轮引入，但阻塞全绿门禁）。
7. **P3** BUG-07：文档中区分开发树 build 产物与真实安装槽位。

## 11. 产物与测试分支
- 报告：`FINAL-REPORT.md`（本文件，最终原文）、`FINAL-REPORT.json`、`BUGS.csv`
- 原始证据：`evidence/`（含 `kernel.diff`、shape JSON、全部套件日志、失败日志、`screenshots/`、`perf/*.json`）
- 新增测试代码：`wt/optimized/tests/qa_kernel/`（同内容同步至 `wt/baseline/tests/qa_kernel/` 仅用于 A/B，不提交基线）
- 测试分支：`test/pivot-kernel-full-regression`，基于 `d38a507401a84ee8a190cd08981b98a87e4d97da`；远程 SHA 见 `evidence/remote-sha.txt`（推送后写回）。

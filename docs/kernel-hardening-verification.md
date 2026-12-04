# 内核硬化 · 账本与控制面侧验收报告

| 项 | 内容 |
| --- | --- |
| 日期 | 2026-12-04 |
| 仓库 | `/data/workspace/TencentProject/pivot2`，分支 `feat/console-visual-restoration`，未提交、未推送 |
| 范围 | H2 证据结案与产物绑定 + 进度上墙、H3 退避重试与门禁去重、H4 真实 PG 权限与鉴权、H1 补测、`runner.py` 两处小债 |
| 方式 | 隔离 Postgres（`pgserver` 临时实例）+ 假模型 + 假 Worker；**未调用真实模型、未跑真 Worker** |
| ADR | [`docs/adr-0003-kernel-hardening.md`](adr-0003-kernel-hardening.md) |
| 门禁 | `bash scripts/done.sh`，日志 `.artifacts/kernel-hardening/done.log` |

## 1. 结论

- 隔离门禁 `DONE 8/8`，`shape violations: 0`（原文见 `.artifacts/kernel-hardening/done.log`）。
- 9 张表、4 个任务折叠字段、6 `TaskState`、5 `JobState`、3 `GateKind`、6 `WorkerEventKind`、环境变量数均未变化；单文件 ≤400 行、单函数 ≤60 行。
- `DONE 8/8` 是基建回归，不是上线凭证。

## 2. H1–H4 测试清单

全部在 `tests/test_kernel_hardening.py`（22 项）与既有单元/验收套件中。

### H1 · 回合可恢复，提交只生效一次

| 用例 | 验证 |
| --- | --- |
| `test_h1_crash_after_accept_restarts_and_recovers_once` | 入库后中止：重启后无新请求自动恢复原回合，`tasks=1 / jobs=1 / replies=1`，模型只被调用 1 次；再重启不再重复 |
| `test_h1_crash_after_claim_restarts_and_recovers_once` | 领取后中止：过期执行租约被新进程接管，只产生 1 次派单、1 次回复 |
| `test_h1_crash_before_commit_restarts_and_recovers_once` | 提交前中止：过期 owner 的 `commit_turn` 返回 `stale_turn_owner` 且零副作用；重启后恢复仍是 1 次派单、1 次回复 |
| `test_h1_sse_reconnect_calibrates_from_snapshot` | 提交后断线：按旧 cursor 重连只重放断线后提交的事件；进程重启后 SSE 缓冲为空，只能靠账本快照校准 |

### H2 · 有证据才结案 + 进度上墙

| 用例 | 验证 |
| --- | --- |
| `test_h2_parsers_never_fabricate_completion` | 解析器：空流、仅进度后 EOF、无 `result` 都不产生 `completed`；`is_error` 转 `terminal_failure` |
| `test_h2_host_requires_exit_zero_and_final_receipt` | 宿主：缺终结回执 → `terminal_failure`；有完成回执但退出码非零 → `transient_error`；只有「合法回执 + 退出码 0」才报 `completed`，且产物先上传再随回执声明 |
| `test_h2_host_heartbeat_is_independent_of_stdout` | 静默任务靠独立心跳保活，看门狗只发信号，不替账本宣布成功 |
| `test_h2_host_cancel_during_silence` | 静默期间收到取消命令可及时终止，不产生 `completed` |
| `test_h2_watchdog_only_signals` | 看门狗只产出告警字符串 |
| `test_h2_ledger_rejects_empty_and_placeholder_conclusions` | 空结论、`已完成`、`done`、`完成`、裸 `无` 一律 `rejected_receipt`，Job 仍 `leased`、任务仍 `working`、无 `completed` 事件；写明检查项与原因的「无动作」结论可结案 |
| `test_h2_ledger_rejects_forged_or_foreign_artifacts` | 伪造句柄、借用别的 Job 的产物、合法产物里混入伪造句柄都被拒绝；合法产物通过 |
| `test_h2_redaction_failure_does_not_close_job` | 脱敏失败（私钥）走 `rejected_schema`，Job 不结案，原文不落 `events` / `messages` |
| `test_h2_readonly_done_and_change_review_gate` | 只读合格回执自动 `done`；变更任务停在 `waiting` 并开 `review` 门禁 |
| 控制面即席验证（未入库为用例） | 纯 `heartbeat` 事件不再推送 SSE `task`；`progress` 事件推送 `task` |

### H3 · 重试有边界，拍板不刷屏

| 用例 | 验证 |
| --- | --- |
| `test_h3_backoff_30_120_three_claims_and_restart` | 暂态失败后 `pending` + fencing 递增 + 租约清除；`available_at` 分别为 `+30s` / `+120s`；退避期内领不到；重启后退避仍在；第 3 次失败转 `failed`，全流程只通知 1 次；迟到回执 `rejected_stale_fencing` |
| `test_h3_lease_expiry_uses_same_transition` | 租约回收与失败回执走同一转换，同样 30s / 120s 与 3 次上限，终态只通知 1 次 |
| `test_h3_side_effect_retries_are_not_auto_redispatched` | `worktree` 暂态失败直接终态失败并提示核对，不再重派；新的外部任务必须重新批准 |
| `test_h3_missing_executor_capability_keeps_job_queued` | 缺执行器能力时 Job 保持 `pending`、任务保持 `queued`，不回落假执行器 |
| `test_h3_gate_dedup_and_single_final_notice` | 重复回执不产生第二张卡、不产生第二条 `completed`；同任务迭代 + 同门禁类型 + 同参数复用未决门禁，参数变化重新确认 |

### H4 · 原有边界

| 用例 | 验证 |
| --- | --- |
| `test_h4_least_privilege_role_cannot_write_ledger` | 在隔离 Postgres 真实建最小权限角色：可 `SELECT`，`UPDATE tasks` 与 `INSERT INTO events` 均抛 `42501`，且失败语句未落库 |
| `test_h4_worker_auth_negative_paths` | 重放 nonce、时间戳超窗、错签名、缺头部、吊销 Worker 均 401；无效租约 `rejected_identity`；暂停 Worker 领不到单 |
| `test_h4_pause_survives_restart` | A7：暂停状态跨进程重启保持，重启后 Worker 仍领不到单 |
| `test_h4_worker_process_physical_boundary` | **不代表 `pivot_worker` 的能力**：测试自己在 `unshare --user/--mount/--net` + `chroot` 里跑探针，证明「若执行器被关进命名空间，就看不到控制面凭据与外部文件、附件只读、控制面不可达」。`pivot_worker` 本身没有任何 namespace / 降权 / chroot 调用，所以这项**不构成 H4 物理隔离通过**（见 §6） |

### 控制面两处小债

| 项 | 验证 |
| --- | --- |
| `runner.py:30` 文案 | 改为「顶栏「Magpie 工作台 → Pivot2 主脑模型」」，旧文案已不存在于代码 |
| `runner.py:102` 插件校验 | `PluginRegistry.names()` + `find_unknown_plugins(decision, self._plugins.names())`：嵌套 `Answer.dispatches[*].plugin` 含未知插件时触发重试，即席验证模型被调用 2 次且未派非法单 |

## 3. 进度上墙状态

goal 要求 `guard.py` 收到 `PROGRESS`（不含 `HEARTBEAT`）时把脱敏 `headline` 折叠写入 `tasks.latest_result`。两半都已落地：

- 账本侧：`guard.py::_compute_next` 的 `PROGRESS` 分支写 `lr = headline`，`HEARTBEAT` 只续租约。
- 控制面侧：`pivot_app/api/worker.py` 纯 `heartbeat` 不再推送 SSE `task`，`progress` 仍推送。
- 用例：`tests/test_ledger.py::test_progress_headline_reaches_wall_but_heartbeat_does_not`（心跳后 `latest_result` 为 `None`；进度后为脱敏 headline；再心跳不覆盖）。

## 4. 包行数与概念预算

`scripts/check_shape.py --json` 实测（上限见 `scripts/shape_budget.json`）：

| 包 | 行数 | 上限 |
| --- | --- | --- |
| `pivot_ai` | 119 | 300 |
| `pivot_loop` | 158 | 400 |
| `pivot_ledger` | 1702 | 2500 |
| `pivot_tools` | 45 | 600 |
| `pivot_app` | 1729 | 2000 |
| `pivot_worker` | 731 | 2200 |
| 核心合计 | 4484 | 8000 |
| 测试合计 | 2991 | 9000 |
| 前端 TS+CSS | 2431（CSS 478 / 4 文件） | 8000（2000 / 4） |

| 概念 | 实测 | 上限 |
| --- | --- | --- |
| 表 | 9 | 9 |
| 任务折叠字段 | 4 | 4 |
| `TaskState` | 6 | 6 |
| `JobState` | 5 | 5 |
| `GateKind` | 3 | 3 |
| `Access` | 3 | 3 |
| `WorkerEventKind` | 6 | 6 |
| `CORE_TOOLS` | 1 | 2 |

本轮净增：核心 +273 行（`pivot_ledger` +119、`pivot_app` +4、`pivot_worker` +84 及其余），测试 +1194 行。新增概念只有 `jobs.available_at` 一列与 `ix_jobs_claimable` 部分索引；产物绑定复用 `events`，门禁去重复用 `gates.params_hash`。

## 5. 未执行、待另行授权

- **V 阶段真模型回放**：未执行。真实路由准确率仍为未验收。
- **真 Worker**：未启动。
- **H4 物理隔离：未通过。** `pivot_worker` 没有 namespace、不降权、不 chroot；子进程以宿主同一 uid 运行，给出绝对路径即可读写其他 Job 的工作区与附件。当前只有权限位、CLI 拦截与 git `pushurl` 三道防线，按 10 号文档 §7「仅有临时目录或 CLI 拦截不算隔离」的口径判为未通过。详见 `docs/worker-hardening-verification.md`。
- **旧库只读迁移**：未执行。`0002_jobs_available_at.py` 只在临时实例上跑过，未对任何既有库执行。
- **端口 8421 切流**：未执行。
- **提交与推送**：全部改动留在工作树，未 `git commit`、未 `git push`。

## 6. 已知偏差与待办

- **进度上墙的账本半边是本会话按 goal 文本补的**：`guard.py::_compute_next` 的 `PROGRESS` 分支一行（`lr = headline`）与 `tests/test_ledger.py` 末尾一个用例，由本会话在并行线跑完首次门禁后写入，并重跑门禁覆盖了 `done.log`。并行会话认为该条不在其 goal 文本内、未写这行，两者对 goal 范围的理解不一致，以用户 goal 原文为准。
- **产物句柄未绑定 `fencing_token`**：`artifact_registered` 只绑定 `(job_id, sha256, kind)`。同一 Job 重试后，旧租约上传的产物仍可被新回执引用；过期租约在 `put_artifact` 处已被拒绝，但跨重试的产物归属未区分。
- **控制面两项只有即席验证**：`heartbeat` 不推 SSE `task`、嵌套未知插件触发重试，均用临时 `pgserver` 脚本验证过，未固化为 `tests/` 下的用例。
- **结论判定是规则而非语义**：`完成` / `已完成` / `exit=0` 等占位与「无动作须写明检查项」由关键词规则判定，可能误拒合法结论或放过换一种写法的占位。
- **H4 物理隔离未通过**（见 §5）：`test_h4_worker_process_physical_boundary` 通过只说明命名空间方案可行，不说明 `pivot_worker` 用了它；该测试在 `unshare`/`chroot` 不可用时会跳过。
- **操作员凭据仍会被子进程继承**：`strip_control_plane_secrets` 按白名单只剥离 `PIVOT_*` / `MAGPIE_*` / `POSTGRES_*` / `PG*` / `DATABASE_URL`；本机实测子进程仍继承 `ANTHROPIC_*`（含 `ANTHROPIC_AUTH_TOKEN`、`ANTHROPIC_BASE_URL`）与 `CLAUDE_CODE_*`。是否一并剥离属范围决策，本轮未改，待用户决定。

# ADR-0003 · 内核硬化：证据结案、有界重试与门禁去重

| 状态 | Proposed |
| --- | --- |
| 日期 | 2026-12-04 |
| 批准人 | 待批准；本 ADR 不代表 Accepted |
| 范围 | `pivot_ledger/*`、`pivot_app/{api/worker,runner,plugin/loader}.py`、`migrations/versions/0002_jobs_available_at.py`、隔离测试与验收报告 |
| 关联 | ADR-0001（Magpie 选模）、ADR-0002（Composer 与持久回合）、`scripts/check_shape.py`、`docs/kernel-hardening-verification.md` |

## 背景

`DONE 8/8` 证明的是假模型、模拟 Worker 下的基建回归，不证明「办到底、能恢复、结果可信」。本轮只加固账本与控制面三处：

1. **空回执也会结案**：只要回执类型是 `completed` 就写 `done`，纯占位（`完成`、`已完成`、`exit=0`）与未上传的产物句柄都会被当成成功。
2. **重试没有退避与副作用判定**：租约过期或暂态失败会立刻回到 `pending`，写操作（`worktree` / `external`）也被无差别重派。
3. **门禁与通知会刷屏**：同一任务重复回执会重复开卡、重复通知。

## 决策

### H2 · 有证据才结案

- `put_artifact` 在 `events` 表内登记 `artifact_registered`（`job_id` + `detail.sha256` + `detail.kind`），把上传产物的 `sha256` 绑定到该 Job；同一 digest 重复上传仍只有一条登记。`pivot_app/api/worker.py` 先落盘再登记，保证登记过的产物一定存在。
- `ingest_event_in_tx` 在既有八步守卫之后增加回执校验，状态码 `rejected_receipt`：
  - 结论为空，或全部由占位词组成（`完成` / `已完成` / `成功` / `ok` / `done` / `exit=0` / `无` 等）→ 拒绝；
  - 声明「无需动作 / 无异常」但没有同时写明检查了什么、为什么 → 拒绝；
  - 声明的 `artifacts` 中有任何一个未登记到该 Job（伪造句柄、借用别的 Job 的产物）→ 拒绝。
- 被拒绝的回执不结案、不改 Job 状态，只写一条 `event_rejected` 审计事件。脱敏失败仍按原有 fail-closed 路径拒绝，原文不落库。
- 只读任务的合格回执自动 `done`；变更任务进 `review` 门禁，等用户采纳或返工。
- **进度上墙**：`progress` 事件把脱敏后的 `headline` 折叠写入 `tasks.latest_result`（仍是 4 个折叠字段，不加字段）；`heartbeat` 只续租约，不改墙面。`pivot_app/api/worker.py` 对纯 `heartbeat` 不再推送 SSE `task`。用例见 `tests/test_ledger.py::test_progress_headline_reaches_wall_but_heartbeat_does_not`。

### H3 · 安全重试与门禁去重

- `jobs` 新增可索引的 `available_at`（部分索引 `ix_jobs_claimable`，仅 `state = 'pending'`），表数仍为 9。迁移 `0002_jobs_available_at.py` 对新库幂等，对旧库补列并用 `created_at` 回填。
- 失败回执（`transient_error`）与租约回收（`expire`）走同一账本转换：
  - 原租约失效（清 `lease_token_hash` / `lease_until`）并递增 `fencing_token`，迟到回执只会得到 `rejected_stale_fencing`；
  - 同一 Job 最多领取 3 次（含首次），两次退避 `30s` / `120s` 持久化在 `available_at`，重启后仍然生效；
  - 默认只有 `readonly` 自动重试；`worktree` / `external` 无法确认零副作用，直接转终态失败并提示先核对外部状态，不继承过期或不匹配的批准。
- `claim_job` 只领 `available_at <= now` 且标签/执行器能力匹配的 Job；缺能力时保持排队，不回落假执行器。
- 外部批准按 `(task, iteration, plugin, repo, goal, access)` 精确匹配参数哈希，复用批准必须参数一致。
- **门禁去重**：同任务迭代、同门禁类型、同规范化参数复用未决门禁；参数变化则旧卡作废、重新确认。普通重试只记账不通知；终态失败对同一 Job 至多发一次通知。

### H4 / H1 · 边界实测与恢复

- 用隔离 Postgres 真实建最小权限角色，验证其无法 `UPDATE tasks` 或 `INSERT INTO events`（SQLSTATE `42501`）。
- Worker HMAC 负向：重放 nonce、时间戳超窗、错签名、吊销或暂停的 Worker、无效租约。脱敏失败不落原文；暂停状态跨重启保持。
- H1：入库后、领取后、提交前分别中止并重启，无新请求自动恢复原回合，最终只有 1 次派单与 1 次回复；提交后 SSE 断线重连以账本快照校准。

### 控制面两处小债

- `pivot_app/runner.py` 失效模型提示改为「顶栏「Magpie 工作台 → Pivot2 主脑模型」」。
- `PluginRegistry.names()` + `find_unknown_plugins(decision, self._plugins.names())` 同步校验 `Answer.dispatches[*].plugin`。

## 新增概念

仅新增 `jobs.available_at` 一列与其部分索引；产物绑定复用 `events`，门禁去重复用 `gates.params_hash`，回执拒绝新增一个 ack 状态字符串 `rejected_receipt`（不属于任务状态、Job 状态、门禁类型或 Worker 事件类型）。

## 删除概念

删除「`completed` 即成功」「失败后立刻无退避重派」「写操作自动重跑」「重复回执重复开卡与重复通知」「心跳刷屏推送」。

## 行数与回退

不提高 `scripts/shape_budget.json`。实测行数见 `docs/kernel-hardening-verification.md` §4。回退仅撤本轮账本与控制面改动：删除 `0002` 迁移与 `available_at` 列即可回到 ADR-0002 状态，不触碰旧仓、旧库与生产切流。

## 明确未做

V 阶段真模型回放、真 Worker、旧库只读迁移、端口 8421 切流均未执行，需另行授权。

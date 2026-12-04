# M1-F 验收 · M1 收口小修并上线（日期 / 取消迟停 / 门禁竞态 / 进度文案）

> 日期：2026-12-05 · 树 `pivot2-wt/m1-fix`（分支 `wip/m1-fix`）· 主树 `/data/workspace/TencentProject/pivot2` · 分支 `feat/console-visual-restoration`
> 授权：用户派发即授权（建树修复、本地合并、重启 8441 与 Worker、经本机 Magpie 复测）。未 push、未碰 `main` / 8421 / nginx / 旧仓 / Magpie 配置 / volcengine。

## 1. 结论

| 项 | 结果 |
| --- | --- |
| ① 主脑不知道当天日期 | 已修：`pivot_app/prompt.py` 在系统提示词里加一行 `当前时间：YYYY-MM-DD 星期X HH:MM（Asia/Shanghai）` |
| ② 取消后子进程迟停 | 已修：8441 Worker 的 TOML 设 `heartbeat_interval_s = 5`（代码默认值仍是 30）；复测 R2 见 §5 |
| ③ 门禁偶发失败 | 已修（改产品）：信号处理器同步结束进程组并删除记录后再退出；该用例连续 20 次全过 |
| ④ 进度显示原始工具调用 | 已修：`pivot_worker/executors.py` 把工具调用改写成人话 headline（无 JSON、≤60 字） |
| 门禁 | 树内与合并后临时树均 `DONE 8/8`、`shape violations: 0`（`.artifacts/m1f/done-card.log`、`.artifacts/m1f/done-merge.log`） |
| R1–R3 复测 | R1 / R2 / R3 全部通过（见 §6） |

## 2. 改法与理由

### 2.1 日期（白名单：`pivot_app/prompt.py`、`pivot_app/runner.py`）

- `prompt.py` 新增 `shanghai_now()` / `current_time_line(now)`；`build_router_prompt(..., now=None)` 把这一行拼进 system prompt。
  不传 `now` 时取真实的 Asia/Shanghai 时钟，测试可注入固定时间。
- `runner.py`：`TurnRunner(..., now_fn=None)`，默认 `shanghai_now`，`_execute_message` 每回合取一次时间传入。
  构造参数是新增可选参数，`pivot_app/main.py` 与既有测试无需改动。
- 口径：只告诉主脑「现在几点」，不替它回答；`tests/test_router_eval.py` 21 组**未改**且全绿
  （`test_case17` 的预算断言对 system 变长仍成立，因为投影预算按 `len(system_prompt)` 动态扣减）。

### 2.2 取消（只改 TOML，不改代码默认值）

- `.artifacts/m1/worker-8441/pivot2.toml` 增加 `heartbeat_interval_s = 5`。
- 机制核对（未改代码，只读确认）：
  - 取消路径：用户 `POST /tasks/{id}/cancel` → `cancel_task_in_tx` 把任务置 `cancelled`、Job `dead`、fencing+1。
  - 感知路径：Worker 的 `_Heartbeat` 每 `heartbeat_interval_s` 发一次 `heartbeat` 事件；`Ledger.ingest_event` 在同一事务里
    `mark_lease_commands` 把 `cancel` 指令挂进 ack（`ack.cancel=true`），Worker 收到后 `adapter.cancel(proc)` 结束整个进程组。
  - 租约续期：`pivot_ledger/guard.py::_compute_next` 对 `progress` / `heartbeat` 都执行 `job.lease_until = now + 120s`，
    即 5 秒心跳对 120 秒租约是 24 倍冗余，不会因心跳变密而失租。
  - 心跳事件量：每次心跳仍写 1 条 `events`（`kind=heartbeat`，`notify=false`），但 `pivot_app/api/worker.py` 对 heartbeat
    **不广播 SSE**，前端不会收到；心跳由 30 秒改 5 秒后，一个 60 秒的 Job 事件行由 2 条变 12 条（纯账本行，非通知）。

### 2.3 竞态（改产品，测试未改）

- 现象：`test_sigtermed_worker_ends_the_whole_process_group` 断言「有序停止不留记录」偶发失败——SIGTERM 处理器只杀进程组，
  记录要等 `execute_job` 线程走到 `_release_child` 才删，主线程先 `SystemExit` 就残留。
- 修法：`ChildGroupRegistry(on_release=...)`；`WorkerHost` 注入 `lambda child: self.child_records.remove(child.job_id)`。
  `kill_all()`（信号处理器与 `kill_children()` 共用）在杀组、停守护之后**同步**删除该 Job 的记录，然后才 `raise SystemExit`。
  产品行为更正确：有序停止的 Worker 不再给下一任留一条待 `reap_orphans` 判 `gone` 的记录。
- `tests/test_m1worker_stability.py` 未改（白名单允许改，但产品修好后无需改）；该用例连续跑 20 次全过。

### 2.4 进度文案（白名单：`pivot_worker/`）

- 新增 `tool_headline(name, input)`，在 `ClaudeCodeExecutor.parse` 的 `tool_use` 分支替代原来的
  `调用工具 {name}: {json}`。
- 映射：`Read/Write/Edit/NotebookEdit → 读取/写入/修改/修改笔记本 + 文件名`；`Grep/WebSearch → 搜索 "关键词"`；
  `LS/Glob → 列出/查找 <目录> 下文件`；`Bash → 运行命令`（不显示命令正文）；`WebFetch → 抓取网页 <url>`；
  其它 → `调用工具 <名> <首个文本参数>`。
- 约束：单行、去花括号、≤60 字（超长以 `…` 截断）；不取 `content` 等大字段，只取 `file_path/path/pattern/query/url/command` 之一。
- `summary` 与 `detail.headline` 同为这句人话；`tests/test_m1loop_executor.py` 的 3 处断言随之改为新人话
  （该文件断言的是本卡改动的行为，属必要同步；用例数不变）。

## 3. 新增离线测试

`tests/test_m1fix_nits.py`（11 项，全离线、无模型、无网络）：

| 用例 | 内容 |
| --- | --- |
| 01–03 | 固定时间 → `当前时间：2026-12-05 星期六 09:07（Asia/Shanghai）`；不注入时用真实上海时钟 |
| 04–05 | `TurnRunner(now_fn=...)` 与用户 API 两条路径的 system prompt 都带时间行；问日期不建任务 |
| 06–08 | Read/Write/Edit、Grep/WebSearch、LS/Glob、Bash、WebFetch、未知工具的人话 headline |
| 09 | 7 组超长/含敏感键输入：headline 非空、≤60 字、无 JSON 形态、不含未取字段 |
| 10–11 | progress 的 summary 与 headline 一致；录制的 3 份真实 stream 不再出现原始工具 JSON |

## 4. 门禁

| 阶段 | 日志 | 结果 |
| --- | --- | --- |
| 树内（`wip/m1-fix`） | `.artifacts/m1f/done-card.log` | `DONE 8/8`、`shape violations: 0` |
| 合并后（临时干净树） | `.artifacts/m1f/done-merge.log` | 见该日志 |
| 竞态用例 ×20 | 本文件 §2.3 | 20/20 通过 |

## 5. 合并与上线

- 合并：`git merge --no-ff wip/m1-fix` → `960814c`（`merge: M1-F close M1 nits (wip/m1-fix)`），无冲突；主树他人改动为 0（合并前 `git status --short` 为空）。
- 合并后门禁：临时干净树 `pivot2-wt/m1f-gate`（`wip/m1f-gate`）`DONE 8/8`、`shape violations: 0`
  → `.artifacts/m1f/done-merge.log`；门禁树已删。
- 备份：`pg_dump --format=custom pivot2_dev` → `.artifacts/m1f/pivot2_dev-before.dump`（118 KB）。
- 改 TOML：`.artifacts/m1/worker-8441/pivot2.toml` 加 `heartbeat_interval_s = 5`（`.artifacts/` 不入库）。
- 重启：`bash scripts/local-stack.sh down` → `up`。8441 PID `3298030`、Worker PID `3298109`（均从主树运行）；
  `/api/health` = `{"ok":true,"contract":"pivot2","plugins":4}`；Worker `wrk_6d83126360e8` `last_seen_at` 持续更新。
  Worker 日志：启动行 1 条，无 `orphan job=` 遗留清理行（上一任有序退出、未留记录）。

## 6. 复测（真模型经本机 Magpie，真 Worker `m1-worker-8441`；证据在 `.artifacts/m1f/`）

| # | 原话 | 结果 | 证据 |
| --- | --- | --- | --- |
| R1 | 今天几号，星期几 | **通过**。回「今天是 2026 年 12 月 5 日，星期六。」；`task_ids=[]`，未建任务；约 3 秒 | `result-R1.json`、`post-R1.json` |
| R2 | 逐行读 …/t6-long.md，每读一行都详细分析一遍再读下一行 | **通过**。`tsk_049e0bb8fbc543` 于 01:20:09 进 `working`，01:20:19 取消（HTTP 200，`cancelled`）；`claude -p` 取消前 1 → 取消后 1s=1、3s=0、5s=0、8s=0；终态 `cancelled` | `result-R2-retry.json`、`ps-R2-*.txt`、`task-R2-retry.json` |
| R3 | 读一下 …/t8-smoke.md，负责人是谁 | **通过**。`tsk_8d1bb6b7ce9f4c` `done`（约 12 秒）；结论「负责人是**周铭**」；进度事件 2 条：`读取 t8-smoke.md`、结论句——无人话以外的原始 JSON | `result-R3.json`、`task-R3.json` |

- 真 Job 数：3（R2 首次未派单，见 §7 F1；重试 1 次成功）≤ 3。结束后 `ps` 无残留 `claude -p`。
- R2 首次尝试（`m1f-r2-01`）：主脑对已取消的旧任务 `tsk_b4d6b19b27b749` 选了 `continue_task`，被 `pivot_app/turns.py`
  的守卫 `continuation must match explicit task reference` 拒绝，回合 `failed`、**未创建任务、未产生 Job**。
  按「原话各发一次 + 失败记录在案」自决：换 `client_message_id` 重发一次成功；首次证据保留为 `result-R2-attempt1.json`。
- 心跳事件量实测：R3（12 秒 Job）账本 `heartbeat` 2 条、R2（10 秒）2 条（30 秒心跳时这个长度的 Job 记 0 条）；
  `pivot_app/api/worker.py` 对 heartbeat 不广播 SSE，前端不受影响。R2 另有 1 条 `event_rejected`（取消后到达的心跳被 `rejected_terminal` 拒，属预期）。

## 7. 遗留

- **F1（新增，待办）**：主脑可能对「已取消 / 已结束」的历史任务选 `continue_task` 而被 `turns.py` 守卫拒掉，整回合 `failed`
  且不派单（R2 首次尝试）。守卫在 `pivot_app/turns.py`，不在本卡白名单，且 M2-0 正在改该文件，故未动。
  建议：投影里对不可续作的任务标注状态，或在 `runner` 侧把该错误降级为「新建任务」。
- **F2（新增，待办）**：主脑回合 `usage` 为空（`turn_recorded` 的 `detail.usage = {}`），主脑一侧 tokens / cost 无法统计。
- 既有遗留不变：L1 / L2 / L3 / L5 / L7 / L8；H4 进程物理隔离未通过；产物未绑 `fencing_token`；结论判定是词表规则；
  真 Worker 仅限本机 readonly；未 push、未部署。

## 8. 需决策

无。`tests/test_m1loop_executor.py` 的 3 行断言更新是本卡行为改动的直接后果，已在 §2.4 说明；其余白名单外文件未改。

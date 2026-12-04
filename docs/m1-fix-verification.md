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
| 门禁 | 树内 `DONE 8/8`、`shape violations: 0`（`.artifacts/m1f/done-card.log`）；合并后见 `.artifacts/m1f/done-merge.log` |
| R1–R3 复测 | 见 §5 |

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

## 5. 复测（见 `.artifacts/m1f/`）

见本文件末尾「复测结果」小节（复测完成后补写）。

## 6. 需决策

无。白名单外未改任何文件；`tests/test_m1loop_executor.py` 的 3 行断言更新是本卡行为改动的直接后果，已在 §2.4 说明。

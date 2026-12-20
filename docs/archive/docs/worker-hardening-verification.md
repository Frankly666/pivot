# Worker 侧内核硬化验收（H2 结案诚实性 · 独立心跳/看门狗 · H4 边界实测）

| 项 | 内容 |
| --- | --- |
| 日期 | 2026-12-04 |
| 仓库 | `/data/workspace/TencentProject/pivot2`（工作树，未 commit、未推送） |
| 范围 | `pivot_worker/*.py`、`scripts/done.sh` 第 40 行、`tests/test_worker_hardening.py`（新增） |
| 门禁 | `bash scripts/done.sh` → `DONE 8/8`，`shape violations: 0`；日志 `.artifacts/worker-hardening/done.log` |
| 未触碰 | 真实模型、真实 Worker、现网（8441 / nginx / 67 / 旧仓 `/pivot`）、`pivot_ledger/`、`pivot_app/`、`migrations/`、`frontend/` |

本轮所有场景都由 `FakeExecutor` 启动**真实子进程**实测；没有调用 `claude` CLI，没有连真实控制面，没有跑真 Worker。

## 1. 改动清单

| 文件 | 改动 |
| --- | --- |
| `pivot_worker/executors.py` | `ClaudeCodeExecutor.parse` 与 `load_toml_executor.parse` 只在收到明确合法终结回执时产出终结事件，空流 / 仅进度后 EOF 不再伪造 `completed`；`rework_note` 有值时拼入 `goal` 提示（消除 F841）；`FakeExecutor` 保留 `complete` / `sleep` / `blocked`，新增故障模式 `empty` / `progress_only` / `loop` / `nonzero` / `silent` / `script`，非法 `kind` 一律降级为 `progress` |
| `pivot_worker/host.py` | `_Heartbeat` 后台线程独立于 stdout 续租并上报看门狗信号；先 `proc.wait()` 核验退出码，`rc == 0` 且有合法终结回执才上传 `extra_artifacts` 并发 `completed`；收到 `cancel=True` 或任何 `rejected_*` 立即终止子进程；看门狗只发信号，不结案 |
| `pivot_worker/guardrails.py` | `strip_control_plane_secrets` 剥离全部 `PIVOT_*` / `MAGPIE_*` / `POSTGRES_*` 与 `DATABASE_URL` / `PG*`；宿主在剥离后按 Job 重设 `PIVOT_ALLOW_EXTERNAL_WRITE`；`gh` / `glab` 守卫与 git `pushurl` 封锁不变 |
| `pivot_worker/workspace.py` | 补 `from typing import Any`，去掉过时的 `# type: ignore[name-defined]`（消除 F821） |
| `scripts/done.sh:40` | `--extend-select E9,F821,F841` 从 `deploy` 扩到 `pivot_* deploy` |

## 2. 测试项与实际输出

`PYTHONPATH=. .venv/bin/python -m pytest tests/test_worker_hardening.py -q` → `.......... [100%]`（10/10）。

| 用例 | 实测结论 |
| --- | --- |
| `test_h2_parsers_never_fabricate_completion` | Claude / TOML 解析器：空流 → `[]`；仅进度 → 仅 `progress`；合法 `result` → `completed`；`is_error` → `terminal_failure`；空 `result` → `[]`；`rework_note` 进入 `goal` |
| `test_h2_empty_or_progress_only_eof_is_never_completed` | 空流 → 事件序列 `["terminal_failure"]`；仅进度后 EOF → `["progress", "terminal_failure"]`；重复输出 6 行 → 上报 `watchdog:repeated_output_loop` 且无 `completed` |
| `test_h2_nonzero_exit_turns_a_completion_receipt_into_failure` | 子进程打印 `completed` 后 `exit 3` → 只发 `transient_error`，`extra_artifacts` **未上传** |
| `test_h2_exit_zero_with_legal_receipt_uploads_then_completes` | `exit 0` + 合法回执 → 先上传产物再发 `completed`；`blocked` 模式行为不变（带 `question`） |
| `test_h2_heartbeat_and_watchdog_do_not_depend_on_stdout` | 子进程全程零输出：首条事件即 `heartbeat`；随后 `progress`（`watchdog:silence_timeout`）；事件种类只有 `heartbeat` / `progress`；服务端返回 `rejected_terminal` 后子进程被杀 |
| `test_h2_cancel_during_silence_kills_the_child_promptly` | 静默期首个心跳即被服务端 `cancel=True` → 返回 `cancel=True`，子进程已死，耗时 < 5s |
| `test_h2_cancel_on_progress_kills_the_child_promptly` | 进度事件被 `cancel=True` → 子进程已死，无 `completed` |
| `test_h4_child_environment_has_no_control_plane_or_magpie_secrets` | 父进程预置 12 个密钥变量后启动子进程：子进程环境里 `PIVOT_ADMIN_TOKEN` / `PIVOT_DATABASE_URL` / `DATABASE_URL` / `PIVOT_MAGPIE_TOKEN` / `PIVOT_MAGPIE_URL` / `PIVOT_MODEL_CONSOLE_KEY_FILE` / `MAGPIE_WEB_KEY` / `PIVOT_WORKER_SECRET` / `PGPASSWORD` / `PGHOST` / `POSTGRES_PASSWORD` 全部不存在；`PIVOT_ALLOW_EXTERNAL_WRITE` 被宿主重设为 `0`；`PATH` 首位为守卫目录 |
| `test_h4_unapproved_external_write_is_blocked` | 子进程内 `gh pr create` → 126，`glab mr create` → 126；`git remote get-url --push origin` → `disabled://blocked-by-pivot-worker-boundary-guard`；`git push` 失败；`access=external` 的 Job 才拿到 `PIVOT_ALLOW_EXTERNAL_WRITE=1`（未执行真实外部写） |
| `test_h4_child_sees_its_own_workspace_and_readonly_attachment` | 真实控制面 + 隔离库派单：子进程 cwd 为本 Job 的 `scratch/<job_id>`，读到本 Job 附件 `ATTACHMENT_BODY`，附件目录 `0700`、文件 `0400`；任务落 `done` 且产物可下载 |

既有 Worker 相关用例回归：`tests/test_worker.py` + `tests/test_composer.py` + `tests/touchstone/test_t1_t2_t3_t5.py` + `tests/test_kernel_hardening.py` 共 43 项全绿。

门禁实跑输出（`.artifacts/worker-hardening/done.log`，在最终代码上重跑）：

```
PASS unit
PASS shape
PASS budget
PASS accept (10/10 on http://127.0.0.1:58597)
PASS layer
PASS touch (6 tests)
PASS frontend
PASS writes
DONE 8/8
```

`shape violations: 0`；`ruff check --extend-select E9,F821,F841 pivot_* deploy` → `All checks passed!`。

## 3. 行数变化

`pivot_worker` 非空行：647（HEAD）→ 822，+175，预算 2200。

| 文件 | HEAD | 现在 |
| --- | --- | --- |
| `executors.py` | 180 | 240 |
| `host.py` | 118 | 228 |
| `guardrails.py` | 41 | 45 |
| `workspace.py` | 55 | 56 |
| 其余 6 个文件 | 253 | 253 |

`tests/test_worker_hardening.py` 新增 225 非空行。`core_total` 4575 ≤ 8000，`tests_total` 3216 ≤ 9000。

## 4. 未达标 / 需知悉

- **H4 物理隔离不成立。** `pivot_worker` 没有 namespace、不降权、不 chroot。子进程以宿主同一 uid 运行，cwd 落在本 Job 工作区，但只要给出绝对路径就能读到其他 Job 的工作区与附件目录（实测：root 下子进程可读到另一 Job 的 `OTHER_JOB_SECRET` 与 `OTHER_ATTACHMENT`，并可写自己的只读附件）。当前只有权限位、CLI 拦截和 git `pushurl` 三道防线，按 10 号文档 §7 的口径「仅有临时目录或 CLI 拦截不算隔离」，本项**未通过**。
- **操作员凭据仍会继承。** `strip_control_plane_secrets` 只处理 `PIVOT_*` / `MAGPIE_*` / `POSTGRES_*` / `PG*` / `DATABASE_URL`（目标清单所列）。本机实测子进程仍继承 25 个操作员变量：7 个 `ANTHROPIC_*`（含 `ANTHROPIC_AUTH_TOKEN`、`ANTHROPIC_BASE_URL`）、16 个 `CLAUDE_CODE_*`（含 `CLAUDE_CODE_MESSAGING_TOKEN`）、`CLAUDE_EFFORT`、`CLAUDE_PID`；`CLAUDE_CONFIG_DIR` 是宿主自己设的，不算继承。本机 `ANTHROPIC_AUTH_TOKEN` 的值是 6 字符占位串 `magpie`，不是有效凭据；但在真实操作员机器上它就是 Magpie 令牌。要不要一并剥离属于范围决策，本轮按白名单未改。
- **`transient_error` 的分类是宿主的判断，不是账本的。** 宿主按「无终结回执 + 非零退出 → `transient_error`」「有完成回执但非零退出 → `transient_error`」「exit 0 但无终结回执 → `terminal_failure`」上报；是否重试由账本按 `access` 与 `attempts` 裁决。
- **看门狗静默告警每个静默窗口只发一次**，重复输出告警由主流在收到输出时上报。
- **未做**：真实模型回放、真 Worker、旧库迁移、切流；均需另行授权。

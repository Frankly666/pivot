# M1-D · Worker 稳定性（防孤儿 / 重启自愈 / 模型告警）· 验证文档

- 卡号：`m1-worker`，分支 `wip/m1-worker`，工作树 `/data/workspace/TencentProject/pivot2-wt/m1-worker`
- 起始 commit：`c99e15f`（主树已出现 `merge: M1-A`，按正常路径 `scripts/wt.sh new m1-worker` 建树，未走超时兜底）
- 改动范围：`pivot_worker/`（新增 `procguard.py`，改 `host.py` / `cli.py`）、新增 `tests/test_m1worker_stability.py`、本文件
- 隔离栈：`scripts/dev_server.py --pgdata <树>/.artifacts/m1d/pgdata --port 37121`（随机端口；未触碰 8441 / 8421 / nginx / `pivot2_dev` / Magpie 配置）
- 门禁：树内 `bash scripts/done.sh` → `DONE 8/8`、`shape violations: 0`

## 1. 防孤儿（已实现 + 已测试）

`pivot_worker/procguard.py`，纯标准库。四层，互相覆盖各自看不到的死法：

| 层 | 机制 | 覆盖 |
| --- | --- | --- |
| 1 | 子进程 `preexec_fn` 里 `ctypes` 调 `prctl(PR_SET_PDEATHSIG, SIGKILL)`；fork 后若父已变（`getppid() != 父 pid`）直接 `os._exit(1)` | Worker 被 `SIGKILL` 时内核杀掉**直接**子进程 |
| 2 | 每个 Job 一个**守护哨**进程：Worker 持有管道写端，哨兵阻塞在读端；Worker 无论怎么死（含 `SIGKILL`）管道 EOF，哨兵整组 `killpg` | claude **自身再 fork 出的子孙进程**（第 1 层到不了） |
| 3 | `ChildGroupRegistry`：Worker 正常退出、收到 `SIGTERM`/`SIGINT` 时 `kill_all()` 整组结束 | 正常退出与优雅停止 |
| 4 | `ChildRecordStore`：每个 Job 在 `<state_dir>/children/<job>.json` 记 `{pgid, marker, workspace, owner_pid, owner_start}`；Worker 启动时 `reap_orphans()` | 极端情况下（哨兵也没了）由下一任 Worker 兜底 |

子进程一律 `start_new_session=True`（`pgid == pid`）。**所有整组 kill 之前都先做身份校验**，防止误杀：
组内某个存活成员的 cmdline 必须含记录的 `marker`（执行器可执行文件名，真机为 `claude`），
且记录的 Job workspace 出现在 cmdline 中或等于/位于某成员的 cwd 下；并拒绝 kill 自己的进程组。
记录里带 `owner_pid + owner_start`（`/proc/<pid>/stat` 字段 22），属主仍存活时判 `owned`，不动它。

`host.py`：`_spawn` 走 `spawn_contained` 并登记组 / 写记录 / 起哨兵；`execute_job` 的 `finally` 走 `_release_child`
（整组结束 → 停哨兵 → 删记录）。`cli.py`：`run` 启动先 `reap_orphans()`，再装 `install_signal_kill`，退出前 `kill_children()`。

离线测试 `tests/test_m1worker_stability.py`（10 项，全部真实子进程、不调模型）：

| 测试 | 结果 |
| --- | --- |
| `test_sigkilled_worker_takes_the_executor_and_its_descendants_within_3s` | 通过。Worker（真 `WorkerHost` 进程）`SIGKILL` 后，executor + 其孙进程 ≤3s 消失（实测 0.03s）；记录留存 |
| `test_sigtermed_worker_ends_the_whole_process_group` | 通过。`SIGTERM` 后整组结束（实测 0.07s），记录被清 |
| `test_pdeathsig_is_linux_only_and_kills_a_child_when_its_parent_is_sigkilled` | 通过 |
| `test_finished_job_kills_the_group_its_guardian_and_removes_its_record` | 通过。Job 结束后组、哨兵、记录三者都不留 |
| `test_registry_kill_all_never_touches_a_group_that_is_no_longer_that_job` | 通过。`kill_all` 不碰已不是该 Job 的组，也不碰自己的组 |
| `test_next_start_kills_the_leftover_executor_group_of_a_crashed_worker` | 通过。遗留组 `killed` |
| `test_leftover_cleanup_never_kills_an_unrelated_process` | 通过。pid 被无关进程复用 → `skipped`；workspace 对但执行器不对 → `skipped`；组已不存在 → `gone`；磁盘垃圾 → 删除且不杀任何进程；两个无关进程均存活 |
| `test_a_record_of_a_running_worker_is_not_an_orphan` | 通过。`owned` |
| `test_a_store_that_never_saw_a_job_creates_no_directory` | 通过 |
| `test_readonly_worker_refusal_names_the_permission_the_task_needs` | 通过（见 §4） |

既有 Worker 测试 `test_worker.py` / `test_worker_hardening.py` / `test_m1loop_executor.py` / `test_kernel_hardening.py` 50 项全绿。

### 自主决策

1. **加了任务书没写的「守护哨」层。** 实测 `PR_SET_PDEATHSIG` 只作用于直接子进程：Worker 被 `kill -9` 时 claude 自己起的子孙进程会残留
   （离线演练中构造的孙进程在只有第 1 层时存活）。哨兵靠管道 EOF 感知 Worker 死亡，是唯一能覆盖「子进程的子进程」的办法。
2. **`reap_orphans` 的 `owned` 判定**：多个 Worker 共用同一 `state_dir` 时，不能把仍在线的同伴的子进程当孤儿。
3. **`kill_all()` 全部走身份校验**（`kill_group_if_ours`），不用无条件 `killpg`：信号处理器可能在 Job 收尾的竞态窗口触发。
4. **`ChildRecordStore` 惰性建目录**：不跑 Job 的 Worker 不在仓库里留未跟踪目录。

## 2. 真机演练（隔离栈，已执行）

- 控制面：本树 `dev_server.py --port 37121`；主脑 `workbuddy/hy4flash`；`PIVOT_MAGPIE_TOKEN=pivot-local-loopback`（本机网关无鉴权，非真实令牌）。
- Worker：`m1d-worker`（`wrk_2fb88f0ca3a4`），`readonly_only=true`、`capacity=1`、`readonly_model=workbuddy/kimi-k3.1-pro`、`fallback_model=workbuddy/minimax-m4`、`heartbeat_interval_s=2`。
- 真 claude `2.1.336`，经本机 Magpie `127.0.0.1:3425`。真 Job 共 3 个（≤10）。

| 演练 | 结果 | 证据 |
| --- | --- | --- |
| 冒烟：只读任务 `tsk_748422110e1c40` | `done`，约 12s，答案正确（海燕 / 2026-12-20 / 林岚） | 本轮命令输出 |
| **运行中 `kill -9` Worker**（`tsk_b6a5323c2e7c4e`，`job_3b71c3699e6248`，executor pgid `2608597`） | **通过**。`kill -9` Worker（PID 2600696）后 **0.3s 内** executor 组已空，3s 快照仍为空；全机无本卡 `claude -p` 残留。记录留存供下一任清理 | `.artifacts/m1d/ps/before.txt`、`after-0.3s.txt`、`after-3s.txt` |
| 重启 Worker | 启动即 `orphan job=job_3b71c3699e6248 pgid=2608597 -> gone`，记录目录清空 | `.artifacts/m1d/worker/worker.log` |
| 租约过期后重派 | **通过**。`working` → 约 120s 后 `queued`（blocker=「执行租约超时」、next_action=「等待重试」）→ 同一 Job 重新领取（23:15:46）→ 23:19:11 `completed` → `done`。`jobs.attempts=2`、`fencing_token=4`，**同一条 Job 记录，未新建 Job** | `.artifacts/m1d/drill/tsk_b6a5323c2e7c4e.json` + 隔离库查询 |
| 只通知一次 | **通过**。`completed` 事件 1 条，`notify=true` 的事件仅 1 条（`completed`）；产物 1 份 `report`（8288 B） | 同上 |
| 运行中 `SIGTERM` Worker（`tsk_53322b38189d4e`，pgid `2641488`） | **通过**。3s 后 Worker、executor 组、哨兵全部消失，记录目录为空；日志 `signal 15: killing 1 child group(s)` | `.artifacts/m1d/ps/term-before.txt`、`term-after-3s.txt` |

`ps` 前后快照摘录（kill -9）：

```text
before:  2600696 1      2600696  .venv/bin/python -u -m pivot_worker run --config …/m1d/worker/pivot2.toml
         2608597 2600696 2608597 /usr/local/lib/dsh-stack/npm/bin/claude -p 只读调研：逐条读取 …
after 3s: (worker 空；executor group 2608597 空；本卡 state_dir 相关进程仅剩控制面与 pgserver)
```

## 3. L3 `[claude-code:unrecognized_model]`（结论；不改代码）

**来源**（Claude Code 2.1.336，`bin/claude.exe` 内定位）：
每次发请求前 `XYe(model, querySource)` 先判模型是否被本版识别（`Mbe` → 本版模型目录、`modelOverrides`、served catalog 任一命中即算识别），
未识别且未被 `unrecognized-model-signal:<model>` 去重过，就往 **stderr** 打一行
`[claude-code:unrecognized_model] {"model":…,"query_source":"sdk"}`，并上报遥测 `tengu_api_unrecognized_model`。
`workbuddy/*` 既不在 CLI 内置目录、也没有 `modelOverrides`，所以命中。

**实测影响**（真 CLI；假网关只回放固定 SSE、记录请求体，不调真模型；共 7 次 `claude -p`，不计入真 Job）：

| 项 | 结论 | 证据 |
| --- | --- | --- |
| 告警条数 | 每次运行 **1 行**（按模型去重），任务正常完成 | 真机探针 `stderr` 1 行 + `result.is_error=false` |
| 上下文窗口 | **不受影响**：CLI 自报 `contextWindow=1000000`；连不存在的 `workbuddy/no-such-model-xyz` 也报 1000000。继承的 `CLAUDE_CODE_AUTO_COMPACT_WINDOW=1000000` 是否生效：去掉该变量后自报值不变（两种情形都 1000000），**无法从 CLI 输出区分**，故「窗口由谁决定」未证实 | 假网关 `result.modelUsage` |
| max_tokens | **受影响**：未知模型请求体 `max_tokens=32000`（CLI 内置的假定默认 `kki=32000`），而已知模型 `claude-opus-4-8` 为 64000。`workbuddy/kimi-k3.1-pro` 网关侧 `max_output_tokens=32000`，故当前**没有实际损失**；若换用网关上限更高的模型（如 `workbuddy/minimax-m4` 128000）会被压到 32000 | 假网关请求体对比 |
| 工具搜索 | **不受影响**：未知/已知模型的 `tools`、`defer_loading`、`anthropic-beta` 头逐字节相同 | 同上 |
| 成本计价 | `costBasis=unknown`（已知模型为 `list`），`total_cost_usd` 仍由网关 usage 算出 | `result.modelUsage` |
| 能否在 `pivot_worker` 内低成本消除 | **能消除告警，但代价是把模型当成别的模型**：在 Job 的 `CLAUDE_CONFIG_DIR/settings.json` 写 `modelPicker.options:[{model, behavesAs}]`。实测告警消失，但 canonical、输出上限、提示词档案全跟「替身」走：`behavesAs=claude-opus-4-8` → max_tokens 64000、canonical 变成 `claude-opus-4-8`、系统提示词变成 Opus 档案；`behavesAs=claude-sonnet-4-6` → 告警消失但工具搜索被关、系统提示词从 6.7k 涨到 27.7k 字符；`behavesAs=claude-haiku-4-5` → 强制 budget thinking。**没有「只消告警、不改行为」的选项** | 假网关 7 组对比 |

**结论：不在 `pivot_worker` 内消除。** 告警只是 stderr 噪声（Worker 的解析器已把 `[claude-code:` 前缀的行丢弃，不上墙）；
唯一能消除它的手段会改变模型能力声明与提示词档案，风险大于收益。真正的修法在网关侧（Magpie 为这些 ID 提供
served catalog / `modelOverrides`）或换用 CLI 认识的模型 ID——两者都在本卡禁区外。
代码侧唯一相关的既有事实：`pivot_worker` 只把完整网关 ID 原样透传（`resolve_model`），未做任何映射，行为正确。

## 4. 拒收文案（已实现 + 已测试）

`host.execute_job` 在 `readonly_only` Worker 收到非 readonly 单时，`terminal_failure` 写明：

```text
summary : 本机 Worker 只接只读任务，该任务需要 worktree 权限的 Worker（access=worktree）
headline: 本机 Worker 只接只读任务，该任务需要 worktree 权限的 Worker
risks   : ["worker_readonly_only"]
```

`<access>` 取 Job 的 `access` 原值。测试 `test_readonly_worker_refusal_names_the_permission_the_task_needs` 断言全文，且断言被拒 Job 不创建任何子进程记录。
既有 `test_readonly_only_worker_refuses_a_non_readonly_job_without_starting_it` 仍绿（它断言 `access=worktree` 在 summary 中）。

## 5. 门禁

树内 `bash scripts/done.sh` → `DONE 8/8`（unit / shape / budget / accept 10/10 / layer / touch 6 / frontend / writes 全 PASS），`shape violations: 0`。
`pivot_worker` 971 → 1298 行（预算 2200）；`tests_total` 3482 → 3734（预算 9000）。

## 6. 需决策

1. **拒收改为「不领取」需要改账本，本次未做。** 现状是「领取 → `terminal_failure` → 任务 `failed`」。
   改成不领取需要让 Worker 在领单前按 `access` 过滤：`jobs.requires` 目前只有 `os=linux` / `git` / `executor:*` / `attachment_input`，
   不含 access；而 Worker 的 `labels` 是配对时写进 `workers` 表的、由 `claim_job` 按 `_labels_match` 匹配。
   可行路径是「Job `requires` 增加 `access=<access>`、Worker 上报对应 label」，属 `pivot_ledger/placement.py` + `pivot_app/api/worker.py` 改动（内核泳道），本卡白名单外。
2. **L3 的根治**（网关侧 served catalog / `modelOverrides`，或换 CLI 认识的模型 ID）不在本卡范围；见 §3。
3. **第 2 层守护哨与第 1 层 PDEATHSIG 是否都保留**：两者成本都很低（一个 `prctl`、一个阻塞在管道上的进程），建议都留；
   若要更简单可只留哨兵，但 `kill -9` 到哨兵生效之间 PDEATHSIG 是更快的第一道。
4. **孤儿兜底（第 4 层）在真机上未触发**：`kill -9` 后哨兵 0.3s 内已清场，下一任启动只看到 `gone`。`killed` 分支只有离线测试覆盖。
5. `CLAUDE_CODE_AUTO_COMPACT_WINDOW=1000000`（继承）对未知模型的作用未能证实（见 §3），若需要结论建议单独做一次带 `/context` 的真机对照。

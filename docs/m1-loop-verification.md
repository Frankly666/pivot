# M1-A · 本机第一次真闭环 · 验证文档（分阶段落盘，断线据此续跑）

- 卡号：`m1-loop`，分支 `wip/m1-loop`，工作树 `/data/workspace/TencentProject/pivot2-wt/m1-loop`
- 起始 commit：`b0856bf`（M0 收口）
- 门禁基线：`.artifacts/m1/baseline-done.log` → `DONE 8/8`
- 隔离栈：`scripts/dev_server.py --pgdata <树>/.artifacts/pgdata_m1 --port 58549`（未触碰 8421 / nginx / 旧仓 / 生产 Magpie）

## P1 隔离栈 + 真模型回答

| 项 | 结论 | 证据 |
| --- | --- | --- |
| 隔离栈启动 | 通过。`GET /api/health` → `{"ok":true,"contract":"pivot2","plugins":4}` | `.artifacts/m1/p1/health.json`、`.artifacts/m1/server.log` |
| 用户 API 发「你好」 | 通过。`POST /api/v1/user/messages` → 真模型回答「你好，我是 Pivot。需要我帮你改代码、调研问题，还是处理其他任务？」 | `.artifacts/m1/p1/messages-hello.json` |
| 主脑模型 | `cursor/grok-4.7@500k`（`PIVOT_ROUTER_MODEL`），经本机 Magpie `127.0.0.1:3425`，`/v1/messages` 实测 200 | `.artifacts/m1/p1/settings.json`、`/tmp/m1-probe.json`（一次性 curl，未入库） |
| 只加载 research 插件 | **未做到（配置层）**，改由 Worker 侧拒收非 readonly（见「自主决策」） | `.artifacts/m1/p1/plugins.json`（仍为 4 个插件） |

### 自主决策

1. **插件收窄走 Worker 侧，而非改 `scripts/dev_server.py`。** 目标要求「优先 `PIVOT_PLUGIN_PATHS` 等配置，做不到则 Worker 侧拒收非 readonly」。
   实测：`pivot_app/settings.py` 已支持 `PIVOT_PLUGIN_PATHS`，但 `scripts/dev_server.py:44` 用
   `AppSettings.from_env(root_dir=ROOT, ...)` 把 `root_dir` 写死为仓库根，`main.py:26` 的
   `search_dirs = [cfg.root_dir / "plugins", *cfg.plugin_paths]` 因此永远先扫到仓库自带 4 个插件；
   设置 `PIVOT_ROOT_DIR` 也无效（`from_env` 的显式参数优先）。`scripts/*` 属白名单外（可运行不可改），
   故按目标给出的备选路径在 Worker 侧拒收非 readonly。
2. **`PIVOT_MAGPIE_TOKEN` 取 `pivot-local-loopback`。** 本机 Magpie 3425 对 `/v1/models` 与 `/v1/messages`
   无鉴权也返回 200，带任意 Bearer 同样 200；未读取、未落盘任何真实令牌。

## P2 执行器真机探针（`ClaudeCodeExecutor`）

探针方法：在与 `host._spawn` 相同的环境下（`strip_control_plane_secrets` + 独立 `CLAUDE_CONFIG_DIR` + `cwd=scratch`）
直跑 `ClaudeCodeExecutor.build_cmd` 生成的命令，原始 stream-json 录在 `.artifacts/m1/p2/`。
探针脚本 `.artifacts/m1/p2/probe_stream.py`（一次性脚本，未入库）。

| # | 探针项 | 实测结论 | 证据 |
| --- | --- | --- | --- |
| ① | 插件 `model: sonnet` 经 Magpie 能否解析 | **不能可靠解析**。`--model sonnet` 是别名，经继承的 `ANTHROPIC_DEFAULT_SONNET_MODEL` 落到 `cursor/claude-fable-5-2@1m`；该模型在网关被封（`502 Cursor: Model Blocked`），CLI 进入 9 次 `api_retry` 后挂住，120s 超时被杀，无 `result`。 | `.artifacts/m1/p2/stream-raw.jsonl`（`system/init.model` + `system/api_retry`） |
| ② | `claude -p` 无权限参数时 Read/Grep/Glob 是否被拒 | **Read 放行；Grep/Glob 缺失；写工具被拒但靠提示词不可靠**。无参数时 `permissionMode=default`：Read 成功；Grep/Glob 因继承 `ENABLE_TOOL_SEARCH=true` 变成延迟工具，模型 `ToolSearch` 找不到，改用 Bash；`Bash`（含 `echo` 的复合命令）、`Write` 被拒（`permission_denials` 有记录）。显式 `--tools Read,Grep,Glob --allowedTools … --disallowedTools Write,Edit,NotebookEdit,Bash,WebFetch,WebSearch --permission-prompts none` 后：Grep/Glob 正常返回，Write/Bash 不在工具集内，scratch 目录零新增文件。 | `.artifacts/m1/p2/stream-perm.jsonl`、`stream-grep.jsonl`、`stream-write.jsonl`、`stream-allow.jsonl` |
| ③ | 新 `CLAUDE_CONFIG_DIR` 下鉴权来源 | **来自继承的环境变量**（`ANTHROPIC_AUTH_TOKEN` + `ANTHROPIC_BASE_URL`，指向 Magpie），`system/init.apiKeySource=none`，新配置目录下无 `.credentials.json`；去掉这两个变量即 `Not logged in · Please run /login`。`--setting-sources` 与否不影响鉴权。 | `.artifacts/m1/p2/stream-final.jsonl`、`.artifacts/m1/p2/stderr-final.log` |
| ④ | stream-json 的 `result` 能否被 `parse` 与 `_receipt_problem` 判为可结案 | **能**。`{"type":"result","subtype":"success","is_error":false,"result":"项目代号是**蓝鲸**，截止日期为 **2026-12-31**。"}`，`parse` 产出 `completed`；`_receipt_problem` 三个条件（占位结论 / 无动作无核查 / 产物未登记）均不触发。 | `.artifacts/m1/p2/stream-final.jsonl` |

### 探针过程中的其他事实

- Worker 候选模型经 Magpie `/v1/messages`（带 `tools`）实测 200 且返回 `tool_use`：`workbuddy/kimi-k3.1-pro`、`workbuddy/minimax-m4`、`workbuddy/deepseek-v4.1-flash`。
- `workbuddy/minimax-m4`、`cursor/claude-sonnet-5-5`、`workbuddy/claude-sonnet-5-5` 纯文本 200。
- `--fallback-model workbuddy/minimax-m4` 对被封模型有效：`system/model_fallback` 后 `result.is_error=false`，`modelUsage` 为 fallback 模型。
- 附件目录在只读工具集下可直接 `Read`（绝对路径），无需 `--add-dir`；为最小改动不加。
- 真实回执 `result` 含 `usage`（`input_tokens`/`output_tokens`/`cache_read_input_tokens`）与 `modelUsage`（按模型）、`total_cost_usd`、`num_turns`，可满足 DoD 的 token 记录。
- 夹具敏感串扫描：`stream-final.jsonl` / `stream-raw.jsonl` 仅命中 `served_by_anthropic` 字段名，无令牌。

### 自主决策

3. **Worker 默认模型取 `workbuddy/kimi-k3.1-pro`（目标指定的首选），备选 `workbuddy/minimax-m4`**（目标指定的次选）。
   `--model` 一律传完整网关 ID：完整 ID 原样透传；裸别名（`sonnet` 等）只在显式映射时使用，否则替换为默认 ID 并配 `--fallback-model`。
4. **readonly Job 强制工具白名单**（`Read,Grep,Glob`）+ 写/外网工具黑名单 + `--permission-prompts none`。
   依据是探针 ②：无参数时「能写」只靠模型自觉与默认权限位，不构成边界。
5. **不改 `ANTHROPIC_*` / `CLAUDE_CODE_*` 继承策略**（目标硬禁区）。探针 ③ 的鉴权依赖继承，已如实记录为遗留风险，不在本卡处理。

## P2 修复（`pivot_worker/`，全部配离线测试，不调真模型）

| 探针项 | 修复 | 代码 | 离线测试 |
| --- | --- | --- | --- |
| ① 模型别名 | `resolve_model`：完整网关 ID（`provider/name`）原样透传；裸别名只在显式 `model_map` 命中时使用，否则替换为 `workbuddy/kimi-k3.1-pro`，并加 `--fallback-model workbuddy/minimax-m4` | `executors.py` | `test_alias_model_is_never_passed_through_to_the_gateway`、`test_readonly_job_gets_tool_allowlist_denylist_and_fallback_model` |
| ② 只读边界 | readonly Job 追加 `--tools Read,Grep,Glob --allowedTools 同上 --disallowedTools Write,Edit,NotebookEdit,Bash,WebFetch,WebSearch --permission-prompts none`；非 readonly 不加 | `executors.py` | `test_non_readonly_job_keeps_the_full_tool_set` |
| ③ 鉴权来源 | 未改继承策略（硬禁区）。仅记录：鉴权来自继承的 `ANTHROPIC_AUTH_TOKEN` + `ANTHROPIC_BASE_URL` | — | — |
| ④ 回执可结案 | 解析器补：工具调用上墙（`调用工具 <name>: <input>`）、`system/api_retry` 与 `system/model_fallback` 上墙、`result` 附 `用量 in=… out=… cache_read=… turns=… cost_usd=… model=…` 与权限拒绝次数；所有上墙文本折叠为单行 | `executors.py` | `test_recorded_success_stream_parses_to_progress_then_completed_with_usage`、`test_recorded_write_denied_stream_reports_denials_and_still_completes`、`test_recorded_blocked_model_stream_never_completes_and_surfaces_the_retry` |

附带修复（均为闭环阻断项）：

- **产物上传**：`host._report` 在 exit 0 + 合法 `completed` 后把完整结论作为 `report` 产物上传（账本摘要只留 180 字）。测试 `test_host_uploads_the_full_report_as_an_artifact_before_completing`。
- **Worker 侧拒收非 readonly**：`WorkerConfig.readonly_only`（默认 `False`，本卡 Worker 的 TOML 显式开启）+ `host.execute_job` 拒收并回 `terminal_failure`；执行器无法启动也回 `terminal_failure` 而非挂住或杀掉宿主。测试 `test_readonly_only_worker_refuses_a_non_readonly_job_without_starting_it`。
- **执行器清单**：`WorkerHost._discover` 只上报 `enabled_executors`（默认仅 `claude-code`），不再把 `fake` 报给控制面。
- **CLI**：`enroll` 把凭据写 0600 文件、不打印 secret；`run` 校验已配对、捕获 SIGTERM/SIGINT、claim 失败不退出。测试 `test_enroll_writes_a_private_credential_file_and_never_prints_the_secret`。

证据：`.artifacts/m1/done-p2.log` → `DONE 8/8`；`tests/test_m1loop_executor.py` 12 项通过；夹具 `tests/fixtures/m1_claude_stream_{success,write_denied,blocked_model}.jsonl`（录自真实 CLI，已扫无令牌）。

### 自主决策（续）

6. **`readonly_only` 默认 `False`**：既有测试 `test_h4_unapproved_external_write_is_blocked` 用 `access="worktree"` 走 host 验证 git 边界，默认 `True` 会误拒。最小改动 = 默认关闭、本卡 Worker 显式开启。
7. **模型设置只走 TOML**：新增 `PIVOT_WORKER_*` 环境变量会顶破 shape 门禁的 25 个上限（`scripts/*` 不可改），故 `model_map` / `readonly_model` / `fallback_model` 只从 `pivot2.toml` 读。
8. **不传 `--add-dir`**：探针实测附件目录在只读工具集下可按绝对路径直接 `Read`，少一个参数少一处越权面。

## P3 配对上岗

| 步骤 | 结果 | 证据 |
| --- | --- | --- |
| admin 发配对码 | `POST /api/v1/admin/join-codes`（`ttl_s=600, uses=1`）→ 200 | `.artifacts/m1/worker/`（配对码未落盘） |
| `python -m pivot_worker enroll` | 通过。新增 `pivot_worker/__main__.py`（原先包内无 `__main__`，该命令不可用）；凭据写 0600 文件、不打印 secret | `.artifacts/m1/worker/state/enrollment.json`（权限 600） |
| `python -m pivot_worker run` 常驻 | 通过。`readonly_only=True executors=['claude-code']` | `.artifacts/m1/worker/worker.log` |
| 心跳 | 通过。`GET /user/workers` 的 `last_seen_at` 连续 3 次采样（8s 间隔）均在更新；标签含 `executor:claude-code=2.1.336`、`attachment_input=true` | 本轮命令输出 |
| 领单 | 通过。首个真实任务由该 Worker 领取（`job_leased` 事件 actor=`wrk_5a57d7ae80e4`） | 见 P4 |
| 看门狗 | **真机未触发**（默认 30s 心跳 / 120s 静默）；离线测试覆盖（`tests/test_worker_hardening.py`）。阈值现可由 TOML 配置（`heartbeat_interval_s` / `silence_timeout_s`），P5 用它做真机演练 | `tests/test_m1loop_executor.py::test_worker_toml_controls_heartbeat_and_watchdog_cadence` |

Worker 配置：`.artifacts/m1/worker/pivot2.toml`（`capacity=1`、`readonly_only=true`、`readonly_model=workbuddy/kimi-k3.1-pro`、`fallback_model=workbuddy/minimax-m4`）。

### 自主决策（续）

9. **`python -m pivot_worker` 入口缺失**：新增 5 行 `pivot_worker/__main__.py`，不改 `pyproject.toml`（集成者专属）。
10. **Worker 凭据只落 0600 文件**，`run` 直接读该文件，secret 不进命令行、不进 TOML、不进日志。

## P4 三个真实任务 + 1 次返工

派发方式：全部经用户 API `POST /api/v1/user/messages`（自然语言）；材料只来自 `.artifacts/m1/scratch/` 与用户上传附件。
主脑：`cursor/grok-4.7@500k`（任务 1）→ `workbuddy/deepseek-v4.1-flash`（任务 2/3/返工，见「自主决策 11」）。
Worker：`workbuddy/kimi-k3.1-pro`（`workbuddy/minimax-m4` 备选，未触发降级）。

| # | task_id | 目标 | 材料 | 轮次 | 终态 | 耗时 | token（in / out / cache_read） | cost_usd | 产物 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `tsk_8493899f51c84f` | 汇总蓝鲸项目进展与待办 | scratch `t1-scratch.md` | 1 | `done` | 14.2s | 4051 / 285 / 3584 | 0.0445 | `report` 503 B |
| 1 返工 | `tsk_8493899f51c84f` | 补负责人 + 待办按紧急度排序 | 同上 | 2 | `done` | 17.2s | 2161 / 515 / 5632 | 0.0390 | `report` 1350 B |
| 2 | `tsk_44000d6053194c` | 比较 A/B/C 三家供应商报价并推荐 | **附件** `供应商报价单.txt`（311 B） | 1 | `done` | 65.3s | 4506 / 2192 / 7424 | 0.1252 | `report` 3267 B |
| 3 | `tsk_a5c9ef5f78e244` | 梳理 checkout-api 故障时间线与未解决风险 | scratch `t3-incident.md` | 1 | `done` | 21.8s | 2012 / 774 / 5632 | 0.0482 | `report` 2362 B |

每次都观察到：进度上墙（`latest_result` 随工具调用变化）→ 产物上传登记（`artifact_registered`）→ `completed` → readonly 自动 `done`（无 review 门禁）。

事件序列（任务 2 为例，完整见 `.artifacts/m1/p4/tsk_44000d6053194c.json`）：
`task_created → job_leased → progress(Glob) → progress(Read 附件) → heartbeat ×2 → progress(结论) → artifact_registered → completed`

返工证据：第 2 轮 Job `job_3e1a8f5057c74b` 的 `envelope.rework_note` = 「只读读取 …/t1-scratch.md，汇总蓝鲸项目 11 月下旬到 12 月初的进展，并列出仍然待办的事项。」（原 goal）+ 用户返工指令；`iteration=2`；旧 Job `done`、新 Job `pending→done`。

证据文件：`.artifacts/m1/p4/{tsk_*.json, tasks.json, messages.json, tsk_*-report.md}`。

### 自主决策（续）

11. **主脑模型中途从 `cursor/grok-4.7@500k` 换成 `workbuddy/deepseek-v4.1-flash`**（目标指定的第 2 顺位）。
    原因：任务 2（分析附件）用 grok-4.7 时主脑自己直接回答（`kind=answer`，把附件内容算了一遍），没有派给 Worker；
    这违反「Worker 真执行」。换模型后同一请求仍然 `answer`，说明是提示词问题而非模型问题：
    `agent/rules/routing.md` 的「附件」规则要求把附件 URI 写进 `goal`，但主脑实际收到的投影只有标题（路径由 Worker 侧下发），
    规则与现实不符。**未改提示词**（避免动已提交的 21 组离线评测基线，且 `agent/` 不在白名单）；改用真实用户会说的自然语言
    （「把这份…交给后台 Worker 做只读分析」）后，主脑正确 `dispatch`。任务 3 与返工同样带「派后台 Worker」措辞。
12. **返工走 `continue_task`（用户消息带 `task_ref`）而非 review 门禁 `rework`**：readonly 任务按设计自动 `done` 且不开 review 门禁
    （验收 A4 断言），因此 P4 的返工是「用户引用已完成任务 + 新指令」，由 `pivot_ledger/tasks.py` 把原 goal + 新指令组装成
    `rework_note`（与门禁返工同形）。这属于 `pivot_ledger` 的阻断闭环 bug 修复（不加表/字段/状态/迁移）。

### 遗留

- L4：主脑对「分析/比较附件」类请求倾向自己回答而不派单（grok-4.7 与 deepseek-v4.1-flash 均如此）。需改 `agent/rules/routing.md`
  的附件规则（附件只给标题、不给 URI）并重跑离线评测；本卡未动提示词。P9 runbook 会写明「派后台」措辞。
- L5：产物标题取自主脑改写后的 `goal`（`title` 字段未进 Job 信封），不是用户原话；任务 1 第 1 轮标题是旧代码生成的
  （取报告开头）。已在 `host._report` 改为取 `goal` 前 40 字，仍是主脑措辞。

## P5 故障演练

| 演练 | 结果 | 证据 |
| --- | --- | --- |
| ① 运行中取消 | **通过**。`tsk_af94e7b3582b4d` 运行中（子进程 PID 1992680）调 `POST /tasks/{id}/cancel` → 响应 `cancelled`；子进程 5s 内消失；终态 `cancelled`；`completed` 事件数 **0**；产物 0；Worker 迟到事件被 fencing 拒绝（`event_rejected: expected=3,got=2`） | `.artifacts/m1/p5/tsk_af94e7b3582b4d.json` |
| ② 运行中 kill Worker | **通过**。`tsk_bc08c82a2c7041` 运行中 `kill -9` Worker（PID 1966087）→ 任务停在 `working` 约 120s → `21:15:13` 租约过期退回 `queued`（blocker=「执行租约超时」、next_action=「等待重试」）→ 重启 Worker → `21:15:43` 重新领取 → `21:15:59` `completed`、终态 `done`。同一条 Job 记录 `attempts=2`（退避重派，非新建 Job）；`completed` 事件数 **1**；`notify=true` 的事件只有 1 条 | `.artifacts/m1/p5/tsk_bc08c82a2c7041.json` |

### 自主决策（续）

13. **P5 用默认阈值**（30s 心跳 / 120s 静默 / 120s 租约 TTL），未为演练改小：等满一个 TTL 即可验证，少一处改动。
14. **P6 不改前端代码**：构建产物把 API 基址写死为 `/pivot2/api/v1`（`frontend/vite.config.ts` 的 `define`，属白名单外），
    而隔离栈没有 nginx 路由。做法：本树 `npm run build` → `vite preview --port 4176`（`PIVOT_API_BASE=http://127.0.0.1:58549`，
    `/api` 代理到隔离栈）→ Playwright 用 `page.route(...).continue({url})` 把 `/pivot2/api/*` 同源重写为 `/api/*`
    （不拦截响应体，SSE 正常流）。截图后已停掉 preview（4176 空闲）。
15. **Playwright 用本机已装 Chromium**（`/root/.cache/ms-playwright/chromium-1148`，`executablePath` 指定）：缓存的
    `playwright@1.65.2` 要的浏览器版本 1255 本机没有，未执行 `playwright install`（不装未登记依赖）。

## P6 界面证据

| 场景 | 1440×900 | 390×844 |
| --- | --- | --- |
| 任务墙 · 完成态（5 张卡） | `done-wall-1440.png` | `done-wall-390.png` |
| 任务详情 · 完成态 | `done-detail-1440.png` | `done-detail-390.png` |
| 任务墙 · 进行中（1 运行中 + 5 已完成） | `running-wall-1440.png` | `running-wall-390.png` |
| 任务详情 · 进行中 | `running-detail-1440.png` | `running-detail-390.png` |

两个视口均：卡片数 5/6、横向溢出 0px、`pageerror` 与 `console.error` 为 0、详情弹窗可打开（标题与卡片一致）。
进行中卡片显示实时 `latest_result`（工具调用）与「中断」按钮；完成态卡片显示结论与产物链接。
截图目录：`.artifacts/m1/p6/`（Playwright 脚本 `/tmp/m1-pw/shot.mjs`，一次性，未入库）。

## P7 门禁

树内 `bash scripts/done.sh` → `DONE 8/8`（unit / shape / budget / accept 10/10 / layer / touch 6 / frontend / writes 全 PASS），
`shape violations: 0`。日志：`.artifacts/m1/done-p7.log`。

## P8 切换 8441

**结论：8441 已跑本卡代码，冒烟通过，未触发回滚。**

| 步骤 | 结果 | 证据 |
| --- | --- | --- |
| ① 记录旧进程 | 旧 8441 = PID 501716（父 501712），`cd /data/workspace/TencentProject/pivot2 && .venv/bin/python -u scripts/dev_server.py --port 8441`，已运行 6h20m。环境变量只记名字与长度（无值）；旧进程**未设** `PIVOT_MAGPIE_URL` / `PIVOT_ROUTER_MODEL` / `PIVOT_ADMIN_TOKEN` | `.artifacts/m1/p8/8441-before.txt` |
| ② 备份 + 回滚脚本 | `pg_dump --format=custom` → 71,489 B（9 表、alembic=0001、66 任务 / 330 事件 / 42 Worker）。备份已实测可恢复；在恢复出的克隆上验证 `0002` 升级→降级可逆、数据零丢失。回滚脚本含「停 8441 → 恢复库 → 按原命令拉起旧进程 → 健康检查」 | `.artifacts/m1/p8/pivot2_dev-before.dump`、`.artifacts/m1/p8/rollback-8441.sh` |
| ③ 本树代码重启 8441 | 新 PID 2046366，cwd = 本工作树，`--pgdata` 仍指主树 `.artifacts/pgdata_dev`；`/api/health` 200；库自动迁移到 `alembic=0002`（`jobs.available_at` + `ix_jobs_claimable`），66 任务 / 330 事件零丢失。前端 `src/` 与主树逐文件一致（本卡未改前端），构建产物 hash 相同，nginx `/pivot2/` 无需改动 | `.artifacts/m1/p8/new-8441.log`、`ps` 输出 |
| ④ 真 Worker 改连 8441 | 停掉连隔离栈的 Worker；8441 上重新配对（`m1-worker-8441` / `wrk_6d83126360e8`），常驻并心跳 | `.artifacts/m1/worker-8441/` |
| ⑤ 冒烟 | **通过**。见下 | — |

冒烟三项：

1. **8441 健康**：`GET /api/health` → `{"ok":true,"contract":"pivot2","plugins":4}`；公网 `https://…/pivot2/` 200、`/pivot2/api/health` 200。
2. **用户 API 派 1 个只读任务并证据结案**：`tsk_30f52d9d7d2744`（读 `t8-smoke.md`，答 order-api 版本与负责人）→
   `task_created → job_leased(Worker m1-worker-8441) → progress ×3 → artifact_registered → completed`，终态 `done`；
   产物 `report` 81 B；用量 `in=3938 out=208 cache_read=3584 turns=2 cost_usd=0.0405 model=workbuddy/kimi-k3.1-pro`；答案正确（v2.3.1 / 周铭）。公网 `/pivot2/api/v1/user/tasks` 可见该任务。
3. **Magpie 工作台入口可用**：`GET /api/v1/user/workbench`（同源）→ `state=ready, embed_url=/magpie/`；公网同源请求 200。
   公网裸 `/magpie/` 返回 401 = 官方工作台要求登录（未带会话 cookie），符合设计。

### 自主决策（续）

16. **按「原参数 + 补齐主脑凭据」启动 8441**：旧进程未设 `PIVOT_MAGPIE_URL` / `PIVOT_MAGPIE_TOKEN`，主脑处于「凭据未配置」状态
    （`runner._turn_stream` 无 token 即返回配置错误），冒烟 ⑤ 必然失败。补了 `PIVOT_MAGPIE_URL=http://127.0.0.1:3425`
    与 `PIVOT_MAGPIE_TOKEN=pivot-local-loopback`（本机网关无鉴权，非真实令牌）；其余参数与旧进程一致。
    主脑模型沿用库内设置 `workbuddy/hy4flash`，未设 `PIVOT_ROUTER_MODEL`。
17. **回滚脚本用 dump 恢复整库**（drop + create + `pg_restore`），而非 `alembic downgrade`：更简单、已实测；`0002` 可逆性另行验证过。
18. **8441 的 Worker 重新配对**（`m1-worker-8441`）：隔离栈的 `m1-worker` 凭据不在 8441 库里；用 8441 默认 admin token（`test-admin-token`，旧进程未设 `PIVOT_ADMIN_TOKEN`）发配对码。

### 遗留（续）

- L6：**Worker 被 SIGKILL 后子进程 `claude -p` 成为孤儿并继续运行**（本次约 30s 后自行退出，未产生事件；旧 fencing token 使其事件被拒）。
  若孤儿长时间运行会占资源。修法属 `pivot_worker`（如 `prctl(PR_SET_PDEATHSIG)` 或 cgroup / pid namespace），本卡未做——归入 M3「H4 真隔离」。
- L1：插件收窄只能靠 Worker 侧；主脑仍能看到 4 个插件并可能派 `code-change` / `external-publish` / `ide-review-sync`。Worker 拒收后这些任务会停在 `queued`，需用户介入。
- L2：Worker 子进程仍继承 `ANTHROPIC_*` / `CLAUDE_CODE_*`（含 `ANTHROPIC_AUTH_TOKEN`）；H4 进程物理隔离仍未做。
- L3：`workbuddy/*` 模型名在 CLI 侧报 `[claude-code:unrecognized_model]`（仅 stderr 提示，不影响执行），说明 CLI 不识别这些 ID，能力声明可能不准确。

---

# M1-B · 合并 m1-loop 并转为主树常驻（集成者卡）

- 卡号：`m1b`，执行位置：主树 `/data/workspace/TencentProject/pivot2`，分支 `feat/console-visual-restoration`
- 预检：`git status --short` 为空（主树干净，无他人未提交改动需避让）；并行 worktree `m1-route` / `m1-worker` 全程未碰
- 未做：未 stash / checkout / reset 任何文件；未 push；未碰 `main`；未碰 8421、nginx、旧仓、生产 Magpie 配置

## 1 合并

| 步骤 | 结果 | 证据 |
| --- | --- | --- |
| `git merge --no-ff wip/m1-loop -m "merge: M1-A first real loop (wip/m1-loop)"` | 一次成功（`ort` 策略，12 文件 / +944 −34），无需重试 | merge 提交 `c99e15f` |
| 临时干净树门禁 `wt.sh new m1b-gate` → `bash scripts/done.sh` | `DONE 8/8`（unit / shape / budget / accept 10/10 / layer / touch 6 / frontend / writes 全 PASS），`shape violations: 0` | `.artifacts/m1b/done-merge.log` |
| `wt.sh rm m1b-gate` | 成功，临时树与分支已删 | — |

门禁在临时树跑，主树未跑 `done.sh`、未跑 `npm run build`（nginx `/pivot2/` 读主树 `frontend/dist`）。

## 2 搬证据

`cp -a ../pivot2-wt/m1-loop/.artifacts/m1/ .artifacts/m1/`（3.0 MB）。逐目录核对文件数与源一致
（p1=4 / p2=43 / p4=8 / p5=2 / p6=8 / p8=6 / scratch=6 / worker=52），`pivot2_dev-before.dump` 71,489 B。
`worker-8441/state/enrollment.json` 与 `worker/state/enrollment.json` 权限保持 `0600`。
`worker-8441/pivot2.toml` 的 `state_dir` 由 worktree 路径改为主树路径。

## 3 常驻脚本 `scripts/local-stack.sh`（up / down / status）

- `up`：pid 文件已存活则拒绝重复启动；端口被非本脚本启动的进程占用也拒绝。
  环境文件缺失时，先从**当时正在跑的** 8441 进程 `/proc/<pid>/environ` 抄 `PIVOT_MODEL_CONSOLE_*` /
  `PIVOT_MAGPIE_URL` / `PIVOT_MAGPIE_TOKEN` 写入 `~/.config/pivot2/local-stack.env`（0600，不打印值），再提示先停旧进程。
  `PIVOT_ADMIN_TOKEN` 读 `~/.config/pivot2/admin-token`，不存在则生成 32 字节随机值（0600）。未新增任何 `PIVOT_*` 变量名。
- 8441：主树 `.venv/bin/python -u scripts/dev_server.py --pgdata <主树>/.artifacts/pgdata_dev --port 8441`，`PYTHONPATH=主树`。
- Worker：主树 `.venv/bin/python -u -m pivot_worker run --config <主树>/.artifacts/m1/worker-8441/pivot2.toml`。
- 两者均 `setsid nohup`，日志 `.artifacts/local-stack/{8441,worker}.log`，pid 文件 `.artifacts/local-stack/{8441,worker}.pid`。
- `down`：只对 pid 文件记录的进程组发 `TERM`（超时补 `KILL`）。
- `status`：两进程 PID + 存活、`/api/health`、每个 Worker 的 `last_seen_at`。

### 自主决策

19. **首次 `up` 只做「抄环境」不启动**：抄环境必须有一个正在跑的 8441，而那个进程正占着端口。
    故 `up` 在环境文件缺失时抄完就返回并提示「先停旧进程再 `up`」；第二次 `up` 才真正拉起。最小改动、不杀未知进程。
20. **`status` 直接打 `/api/v1/user/workers` 全文投影**：该接口是用户面、无鉴权，不涉及令牌。

## 4 切换与冒烟

| 步骤 | 结果 | 证据 |
| --- | --- | --- |
| 切换前快照 | 旧 8441 = PID 2046366（cwd = worktree `pivot2-wt/m1-loop`），旧 Worker = PID 2048365（同 cwd，cmdline 含 `worker-8441/pivot2.toml`） | `.artifacts/m1b/switch-before.txt` |
| 停旧进程 | `SIGTERM` 两个 PID，均在数秒内退出，8441 端口释放 | — |
| `local-stack.sh up` | 8441 = PID **2257084**，Worker = PID **2257182**，两者 cwd 均为 `/data/workspace/TencentProject/pivot2` | `.artifacts/local-stack/*.pid` |
| 生成 admin 令牌 | `~/.config/pivot2/admin-token`（0600，值未打印） | — |

冒烟（全部通过，未触发回滚）：

| # | 项 | 结果 |
| --- | --- | --- |
| 1 | 本机 `GET /api/health` | `200`，`{"ok":true,"contract":"pivot2","plugins":4}` |
| 2 | 公网 `GET /pivot2/api/health` | `200` |
| 3 | admin 无令牌 / 旧默认令牌 `test-admin-token` / 新令牌 | `401` / `401` / `200`（`GET /api/v1/admin/channels`） |
| 4 | 用户 API 派 1 个只读任务并证据结案 | `tsk_56cc81657b0f40`（读主树 `.artifacts/m1/scratch/t8-smoke.md`）→ `research` / `readonly` / `iteration=1` / 终态 `done`，耗时 9.4s。事件 `task_created → job_leased → progress(Read) → progress(结论) → artifact_registered → completed`，actor 全为 `wrk_6d83126360e8` |
| 5 | 产物 | `report` 142 B，sha256 `35ed2c05…6fdf82`，下载内容答对 `v2.3.1` / `周铭` |
| 6 | Worker `last_seen_at` 在更新 | `22:03:28` → `22:04:04` → `22:05:59` |
| 7 | 公网 `/pivot2/api/v1/user/tasks/tsk_56cc81657b0f40` | `200` |

证据：`.artifacts/m1b/smoke-task.json`、`.artifacts/m1b/smoke-report.md`、`.artifacts/m1b/smoke-post.json`。

## 5 清理

| 项 | 结果 |
| --- | --- |
| 隔离栈 `pgdata_m1` 的 postgres（PID 1617100） | 已 `SIGTERM` 结束；`58549` 本就无监听 |
| 残留 postgres（数据目录在 `*/pytest-of-root/*` 且启动早于 2026-12-04 19:00） | 结束 4 个：PID 1183883 / 2415210 / 2429628 / 2790476 |
| 其余 postgres | **只列出、未动**（7 个，含主树 `pgdata_dev`、集成栈、composer live-runtime、m1-route 门禁栈、两个 `/data/tmp` 临时栈） |
| 删 worktree | 确认无进程 cwd 在 `pivot2-wt/m1-loop`、证据已核对搬迁后，`scripts/wt.sh rm m1-loop` 一次成功（未触发 `--force`），分支 `wip/m1-loop` 一并删除 |
| 回滚脚本重写 | `.artifacts/m1/p8/rollback-8441.sh`：`local-stack down` → 恢复 `pivot2_dev-before.dump` → `git worktree add /tmp/pivot2-rollback c3f063f` → 从该目录按旧参数起 8441 → 健康检查。**只做 `bash -n`，未实跑** |

清单：`.artifacts/m1b/stray-postgres.txt`。

## 6 文档

- `docs/m1-loop-runbook.md`：标题与状态改为 M1-A 已合并；路径全部指主树；启停改用 `scripts/local-stack.sh`；
  admin 令牌改为读 `~/.config/pivot2/admin-token`；R6、R8 标「已修」；回滚小节改为新脚本。
- `docs/BOARD.md`：补 M1-A、M1-B 两行；在途卡登记 M1-C、M1-D、m2-ui。
- `docs/ROADMAP.md`：M1 状态改「本机已跑通，待用户亲手验收」。
- `AGENT_CONTEXT.md`：刷新 HEAD、8441 从主树运行、`local-stack.sh`、遗留 L3/L4/L6。

### 遗留（承接 M1-A，本卡未处理）

- L1 / L2 / L3 / L6 与 M1-A 相同（插件收窄、H4 进程隔离、模型 ID 能力声明、Worker 孤儿进程）。
- L4：主脑对「分析 / 比较附件」倾向自己回答而不派单；需改 `agent/rules/routing.md` 并重跑 21 组离线评测。
- L7（本卡新增）：回滚脚本 `.artifacts/m1/p8/rollback-8441.sh` 只做语法检查，未实跑；实跑会丢弃 21:20 之后的全部库数据。

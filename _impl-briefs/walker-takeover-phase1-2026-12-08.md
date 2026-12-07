# 任务：Walker 接管 Phase 1（旁路交互会话 + 嵌入终端）

Date: 2026-12-08 Asia/Shanghai  
Repo: `/workspace/pivot-agent-console`  
Branch: `feat/console-visual-restoration`（本地 ahead，**禁止 push**）  
模型：只用 Magpie `workbuddy/hy4std`（本进程即 Hy4）。禁止其他模型做实现。  
禁止 CloudAgent。禁止杀 Vite 4174 / Magpie 3425·3430 / control plane 8441 / heartbeat。  
计划权威：`/workspace/pivot-review/walker-takeover/PLAN.md` + `magpie-advice.md`。


## COURSE CORRECTION (2026-12-08 ~00:13 Asia/Shanghai) — READ THIS

Verification will be done by a **different agent** (also Magpie Hy4 / `workbuddy/hy4std`).  
**Do NOT** run Codex CLI or Pi review cycles yourself. **Do NOT** write CODEX-REVIEW.md / PI-REVIEW.md.  
After implementation + your own tests + local commit + `/workspace/pivot-review/walker-takeover/PHASE1-NOTES.md`, stop and print the Chinese summary. Parent handles cross-agent review.


## 用户要什么

出事时 1～2 次点击进入任务对应 walker 的交互现场。静默卡面**不要**审批按钮（拍板仍在 320×240 弹层）。新增跳转「进入工作机…」。多 walker 先选再进。界面嵌终端可键入。离开只杀旁路 PTY，不 cancel 原 Job。

## 技术裁决（必须遵守）

- **路径 B**：旁路交互会话（同 job cwd + 同 per-job `CLAUDE_CONFIG_DIR`），**不是**附加到 live `claude -p`。
- 诚实文案：**「打开与该任务相同工作区的交互会话」**。禁止写「已附加到正在执行的进程」。
- Worker **尽量零入站端口**：`open_terminal` / `close_terminal` 走 claim/events ack 的 `commands` 槽；PTY 字节走 Worker **出站**帧通道。
- 继承 Job `access` / `readonly_only`，不放松。PTY env 走 `strip_control_plane_secrets`。
- 终端仅 session + 短 TTL ticket。若存在预览域名模式，终端 WS 默认 404/401（本机 loopback/session 除外）。
- 前端 CSS 文件数预算 **4**；现已有 5 个（含 `board-motion.css`）。**禁止再新增 CSS 文件**。新样式追加到 `mission.css` 或 `shell.css` 末尾标记段。勿重写 composer/picker 或 board-motion 块。
- 勿回归：`b667fca` 双栏、`3f39fca`/`333dc8c` 舱、`34021c5` FLIP、`bad6a25` ExecutorsPane。
- `git add` **只**加本任务路径；勿 commit 无关 `_impl-briefs/*`。
- 产品 UI 禁止竞品名（T3/Orca/Stop）；无 Stop 按钮。

## Phase 1 成功标准

1. `GET /api/v1/user/tasks/{task_id}/walkers`  
   字段：`job_id`, `worker_id`, `worker_name`, `executor`, `state`, `iteration`, `access`, `readonly_only`, `takeover_ready`, `reason?`。鉴权同 `_owned_task`。
2. 终端生命周期：  
   - `POST /api/v1/user/tasks/{task_id}/terminals` body `{ job_id?, worker_id? }` → `{ terminal_id, ws_url, expires_at }`  
   - `WS /api/v1/user/terminals/{terminal_id}?ticket=…`  
   - `DELETE` 结束会话  
   ticket：短 TTL，绑定 session + job/worker。
3. Worker：stdlib `pty` 在该 job cwd + `CLAUDE_CONFIG_DIR` 跑交互 `claude`；有可解析/已存 `session_id` 则 `--resume`，否则 sibling 交互 `claude`。登记进 children store；job 终态 / cancel / pause·revoke / ticket 过期 → 杀 PTY。enroll/heartbeat 可报 `capabilities.terminal=true`（或等价）。**强烈建议同批**：从 Claude 输出解析并持久化 `session_id`（今日 parse 丢弃 `system/init`）。
4. 前端：静默卡 EntryCapsule 保留；**不加**批准/采纳 CTA。新增「进入工作机…」（tone default，Lucide `Terminal` 或 `Monitor` 12px）。单 walker 直开面板；多 walker 先 chooser（≈320 宽 sheet 或紧凑菜单：executor · worker 名 · job state · iteration）。终端在主区右侧或底部大面板（**不是** 320×240 confirm overlay）。顶栏：goal 截断 · walker 名 · executor ·「离开」。离开关 WS + 杀接管 PTY，**不** cancel Job。依赖：`@xterm/xterm` + FitAddon。
5. 测试：readonly 边界、PTY env 无密钥泄漏、job 结束/DELETE/ticket 过期后 PTY 回收、静默面无批准 CTA 回归、walkers 列表 + length>1 chooser。typecheck + 现有测试保持绿。勿留下 scratch 测试文件进 commit。
6. 本地 commit（conventional）；写 `/workspace/pivot-review/walker-takeover/PHASE1-NOTES.md`；**不要**自己跑 Codex/Pi 审阅；写 NOTES + 本地 commit 后 stdout 中文摘要即可，交叉验证由另一 agent 做。

## 不做（Phase 2+）

- Job 改 tmux/`--bg` 真附加  
- Codex/Pi Job 适配器、远程 Worker、W-4 nginx、AGPL 终端栈、wetty/gotty 产品壳  
- 假 executor、强开 external-publish 门禁、伪造登录 session  
- 若隔离 `CLAUDE_CONFIG_DIR` 未登录：诚实报错，不要假装成功

## 建议架构（可微调，但须满足上列 API）

### A. 控制面 in-memory `TerminalRegistry`（`pivot_app/terminals.py` 新文件）

- 会话：`terminal_id`, `ticket_hash`, `session_id`, `task_id`, `job_id`, `worker_id`, `expires_at`, `access`, `readonly_only`, `claude_session_id?`, `state`
- 每 worker 待下发 commands 队列：`open_terminal` / `close_terminal`（payload 含 terminal_id、job_id、cwd hint、config_dir hint、access、resume session_id、readonly 标志）
- 浏览器→Worker 输入缓冲、Worker→浏览器输出缓冲（或直接 fan-out 到 WS）
- `expire()` 可被 lifespan 15s 循环顺带调用：过期杀会话并排队 `close_terminal`

### B. User API（挂在现有 `user.py` 或拆 `terminals` 注册函数）

- `GET .../walkers`：按 `Job.task_id` 查近期 jobs（至少 pending/leased + 最近一轮终态），join `Worker.name`；`executor` 从 envelope；`takeover_ready`：有 worker_id 且 worker 未 revoked 且（leased 或终态可开 sibling）则为 true，否则 `reason`
- `POST .../terminals`：校验 ownership + walker 归属；建 session；入队 `open_terminal`；返回 `ws_url`（相对或绝对同源路径）+ `expires_at`
- `WS .../terminals/{id}?ticket=`：验 ticket；双向 JSON 或二进制帧：`{type: output|input|resize|exit|ready|error, data?...}`
- `DELETE .../terminals/{id}`：关 WS、入队 close、杀登记
- 预览/公网：若 `settings.host` 非 loopback 且无明确 local session 模式，WS/POST 返回 401/404（用现有 host/`public_origin` 判断即可，保持简单）

### C. Worker 指令与帧通道

1. **下发**：扩展 `mark_lease_commands` **或** 在 `ingest_event` ack 合并 `TerminalRegistry.pop_commands(worker_id)`；另外增加  
   `POST /api/v1/worker/terminals/sync`（HMAC）：body 可带 `frames_out`（PTY 输出）与 `acks`；响应含 `commands` + `frames_in`（键入/resize）。这样无活 Job 时 Worker 主循环也能取到 `open_terminal`。  
2. **WorkerHost**：  
   - 主循环（`cli._run` / `run_once` 空转时）周期性 `terminals_sync`  
   - 处理 `open_terminal`：复用该 job 的 workspace 路径约定（`prepare_workspace` 同规则）+ `state_dir/configs/{job_id}` 作 `CLAUDE_CONFIG_DIR`；`pty.openpty`/`pty.spawn` 或 `subprocess`+PTY 跑 `claude`（有 session 则 `claude --resume <id>`，否则交互 `claude`；readonly 时附加与 `-p` 同构的 tools 限制若可行，否则至少不放宽 access）  
   - 把 PTY 登记为 JobChild（可用 `job_id` 后缀 `-term-{terminal_id}` 或独立 store，但必须能被 `kill_children` / reap 清掉）  
   - 处理 `close_terminal` / 会话结束：杀组、unregister  
3. **session_id 持久化**：`ClaudeCodeExecutor.parse` 在 `system`+`subtype=init`（或实际 CLI 字段）提取 `session_id`，经 progress/detail 或独立字段传到 host，写入 job 旁文件如 `state_dir/configs/{job_id}/session_id` 或 ledger detail；`open_terminal` 时读取。

### D. 前端

- `contracts/api.ts`：WalkerDto / TerminalSessionDto  
- `transport.ts`：`fetchWalkers`, `openTerminal`, `closeTerminal`；WS URL 用 `resolveApiBase` 转 `ws:`/`wss:`  
- `MissionCard`：`card__entry-row` 旁加「进入工作机…」按钮（`stopPropagation`）；回调 `onEnterWalker?.(item)`  
- `MissionControlStage`：状态机 — idle | chooser | panel；chooser 列 walkers；panel 挂 `TakeoverPanel`  
- 新组件（建议）：`TakeoverPanel.tsx` + `XtermHost.tsx`（动态 import xterm，FitAddon，resize observer）  
- 样式：追加到 `mission.css` 末尾 `/* walker-takeover phase1 */`  
- `npm install @xterm/xterm @xterm/addon-fit`（锁版本进 package.json / package-lock）

### E. 测试建议文件

- `tests/test_walker_takeover.py`：walkers 鉴权 404、创建 terminal ticket、未授权 WS、readonly 不放松标志、env strip 单测（可单测 `strip` + registry expire）、DELETE 后 close command、多 job walkers length>1  
- 前端：扩展现有 `test_m22_frontend.py` / vitest：静默面无「批准执行」「采纳」；有「进入工作机」；多 walker chooser（若用 vitest 组件测）  
- Worker：PTY open/close 可用 Fake 或 mock binary（`script`/`cat`）避免真 claude；证明登记与回收

## 落地后

1. `cd frontend && npm run typecheck && npm test`；`cd .. && .venv/bin/pytest` 相关子集 + 不破坏全量关键测  
2. 若后端改动需要：软重启 **仅** 8441（`pkill` 对应 python 后按现有方式拉起）；**不要**动 4174/Magpie  
3. Commit：`feat(walker): phase1 bypass interactive terminal takeover`（或拆 2 个清晰 commit）  
4. 写 `PHASE1-NOTES.md`：落地内容、预览步骤（http://127.0.0.1:4174/pivot2/）、限制（sibling 非 live attach）、测试数、Codex+Pi 结果、commit hash、8441 是否重启  
5. **跳过** Codex/Pi 自审（另一 agent 验证）  
6. stdout 中文摘要给父代理

## 关键现状锚点（只读核实后再改）

- 静默面：`frontend/src/features/mission/MissionCard.tsx`（EntryCapsule only）  
- 批准 CTA：仅 `CardSheet.tsx`  
- User API：`pivot_app/api/user.py` `_owned_task` / `_register_task_routes`  
- Worker events→commands：`pivot_ledger/api.py` `ingest_event` + `mark_lease_commands`  
- Spawn/env：`pivot_worker/host.py` `_spawn`；`guardrails.strip_control_plane_secrets`  
- Claude parse：`pivot_worker/executors.py` `ClaudeCodeExecutor.parse`（`system` 分支今日忽略 init）  
- 无现成 WebSocket；FastAPI 0.165 可用 `fastapi.WebSocket`  
- 前端网络边界：仅 `lib/transport.ts`（F1）  
- CSS：`styles/{tokens,shell,mission,board-motion,model-settings}.css` — **勿新增文件**

## 预览手测（实现后自测）

1. 打开 http://127.0.0.1:4174/pivot2/  
2. 有进行中/已有 walker 的任务卡 → 点「进入工作机…」  
3. 面板打开，可见诚实说明；xterm 可键入（若 claude 未登录则看到诚实错误）  
4. 点「离开」→ 面板关，原任务状态不变  
5. 静默面仍无「批准执行」「采纳」

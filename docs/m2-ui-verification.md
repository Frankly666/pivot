# m2-ui · 新前端接入真实内核 · 验收

- 分支：`wip/m2-ui`（基线 `9884514`），工作树 `/data/workspace/TencentProject/pivot2-wt/m2-ui`，**未合并、未推送**
- 泳道：前端。只改 `frontend/`；新增测试 `tests/test_m2ui_frontend.py` 与 `frontend/tests/m2-ui-*.test.ts`；本文件是唯一文档
- 门禁：`bash scripts/done.sh` → `DONE 8/8`，`shape violations: 0`（在卡工作树内执行；主树 `frontend/dist` mtime 始终为 `2026-12-04 19:44:52`，未被写入）

## 提交

| commit | 内容 |
| --- | --- |
| `0fec673` | 自动重连（先快照后订阅）、`CardAction` 契约类型、`resolveHref`、过渡期执行器 |
| `9773c1f` | Figma 设计落地（token / 顶栏 / 方案 03 卡片 / 输入舱 / 对话流 / 设置外壳 / `report` 渲染器） |
| `07f5d09` | 流看门狗、link 走 transport 解析、取消按钮、回合条状态、测试与本文件 |

## 卡片动作（已接）

统一结构 `CardAction = {id, kind, label, tone, input?, confirm?, href?}`（`src/contracts/api.ts`）。组件 `src/ui/CardActionBar.tsx` 只按 `kind / tone / input / confirm` 渲染，自身不含「批准 / 驳回 / 采纳 / 返工 / 中断」任何字样（有测试断言）。

| 动作 | id | kind | tone | input / confirm | 过渡期执行 |
| --- | --- | --- | --- | --- | --- |
| 批准执行 | `gate:approve` | command | primary | — | `POST /user/gates/{id}/resolve` |
| 驳回 | `gate:reject` | command | default | confirm「驳回后任务取消，确认驳回？」 | 同上 |
| 采纳 | `gate:accept` | command | primary | — | 同上 |
| 返工 | `gate:rework` | command | default | input（必填） | 同上，`text` 为输入内容 |
| 回答 | `gate:answer` | command | primary | input（必填） | 同上 |
| 中断 | `cancel` | command | danger | confirm「中断后无法恢复，确认中断？」 | `POST /user/tasks/{id}/cancel` |
| 产物 | `artifact:{sha256}` | link | default | `href` | `transport.resolveHref` 后新窗口打开 |
| 追加指令 | `followup` | followup | default | input（必填） | 带 `task_ref` 的消息，同一 `client_message_id` 重试 |

- 投影函数 `cardActions(item, gates)` 在 `src/features/mission/cardActions.ts`；`WorkItemDto.actions?` 已预留，M2-0 合并后改为 `item.actions ?? cardActions(...)` 并删掉投影与映射分支。
- 快速批阅：`runCardActionBatch`（`src/lib/cardActionRunner.ts`）对多张卡循环调用，单张失败不阻断其余，返回 `{ok, failed}`。本卡未在界面上放批量入口（设计稿没有）。
- 409：提示「按钮已过期，已刷新最新状态。」并立即重连（重新拉快照）。

## 连接韧性（实测）

- 每次（重）连都先 `fetchSnapshot` + `fetchSettings`，再从 `cursorRef` 订阅 `/stream`；失败或断流后指数退避 1s → 30s（带抖动）。
- **看门狗**：仅靠 `onerror` 不够——8441 被 KILL 后，经 vite 代理的 `EventSource` 45 秒仍不报错（代理保持下游响应）。加了 `STREAM_STALE_MS = 40000`（服务端 15s 心跳）：超时无事件即判死并重连。
- 实测（`local-stack.sh down` → 10s → `up`）：28s 检测到离线，卡片保留、输入禁用、离线横幅出现；恢复后自动重连、快照校准、横幅消失、输入恢复；断线期间与恢复后 `console.error` 均为 0。

## 真实浏览器验收

`bash scripts/local-stack.sh` 常驻 8441；卡工作树 `VITE_PIVOT_API_BASE=/api/v1 npm run dev -- --port 4274 --strictPort`（**必须带该环境变量**：dev 下 `base` 为 `/pivot2/`，回落 `/api/v1` 会被 vite 当成前端路由返回 HTML）。

- `.artifacts/m2-ui/shots.py`（`/tmp/pw_venv/bin/python -I`，本机已装 Chromium，未新增依赖）：**30/30**，含 1440×900 与 390×844 零横向溢出、零 `console.error`、顶栏 48 / 墙 1260 / 卡片 20·22·16 / 输入舱 820 / 设置 960×680·导航 202。
- 门禁卡实测：真派一条 `external-publish` 任务（创建即 `waiting` + approval），截图后经界面「驳回 → 确认」清理；内核中任务 `cancelled`、`blocker: 用户拒绝`。**未批准任何外部发布。**
- 截图在 `.artifacts/m2-ui/screenshots/`（gitignored）：`01`–`13` 任务墙 / 脉搏 / 便签 / 对话 / 详情 / 设置 × 浅深 × 1440·390，`14` 离线，`15`–`18` 真实门禁卡，`19` 驳回二次确认。

## 测试

- `frontend/tests/console.test.ts`：原有 4 个用例一行未改，全绿；只追加 2 个用例（`resolveHref`、退避上限）。
- 新增 `m2-ui-actions.test.ts` / `m2-ui-stream.test.ts` / `m2-ui-design.test.ts`；前端共 30 个用例通过。
- `tests/test_m2ui_frontend.py`：6 个守卫（注册表驱动、网络边界、动作通用性、看门狗与快照优先、`report` 渲染器、无后端 / 插件名泄漏）。
- 体量：TS/TSX 2663 行（上限 8000），CSS 632 行 / 4 个文件（上限 2000 / 4），最大文件 257 行（上限 300）。

## 需决策

| # | 事项 | 本卡做法 |
| --- | --- | --- |
| 1 | `docs/contracts/openapi.json` 在任何分支都不存在（`wip/m2-0` 为空树），`src/contracts/kernel.ts` 无法生成 | 手工在 `api.ts` 对齐 `CardAction`；M2-0 产出后用 `npx openapi-typescript` 生成，`api.ts` 改再导出 |
| 2 | `POST /tasks/{id}/actions/{action_id}` 不存在 | 过渡期映射到 `resolveGate` / `cancelWorkItem` / 带 `task_ref` 的消息 |
| 3 | 无任务 clarify 门禁（`turn_commit.py:73`，无 `task_id`）没有 actions 端点可映射 | 留在墙上方横幅，仍用 `resolveGate`；请内核在 M2-0 给它归属 |
| 4 | `followup` 过渡期走消息通道，与后端已有 `POST /tasks/{id}/followup`（需 plugin + goal）语义不同 | 用消息；是否改用 followup 端点由内核定 |
| 5 | 卡内输入在哪些状态可用 | 只在 done / waiting / failed / cancelled 显示（后端 `continue_task` 只允许这些，`turns.py:42`）；进行中的卡只有「中断」 |
| 6 | 主题「跟随系统」 | 本版只做浅 / 深；跟随系统要改 `lib/prefs.ts` 类型并写 ADR |
| 7 | 设置第一页标题 | 用注册表真实标题「外观」，不写没有内容的「通用」 |
| 8 | 对比度（设计稿浅色元信息 2.54:1 低于 AA） | 照用设计稿原值 |
| 9 | 上线方式 | 不合并、不重建主树 dist；上 `https://…/pivot2/` 需授权合并并重建 |
| 10 | dev 预览必须带 `VITE_PIVOT_API_BASE=/api/v1` | 属 `vite.config.ts` 的 `base` / 代理不匹配（`scripts/` 为集成者专属，本卡未改）；建议后续卡给 dev 模式补 `/pivot2/api` 代理或默认回落 |

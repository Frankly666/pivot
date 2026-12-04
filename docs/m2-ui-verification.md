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
| `91269fb` | 文档哈希修订 |
| `730c3dc` | M1 验收反馈 5 项：已归档列、状态徽标、产物标签、390 模型胶囊与设置按钮、4 列布局 |

## M1 验收反馈（5 项）

| # | 反馈 | 处理 | 验证 |
| --- | --- | --- | --- |
| 1 | 已取消 / 已失败不要进「最近已完成」，卡片要有明确状态标记 | 新增第 4 个桶 `archived`（「已归档」）：`failed` / `cancelled` 归入，`waiting` 仍在「待拍板」；卡片标题右侧加 `已取消` / `已失败` 徽标（`data-outcome`），不再套用 `card--done` 的弱化样式；顶栏筛选加「已归档」 | 真实数据下已完成列只含 `done`（41 条），归档列含 `cancelled` 8 + `failed` 1；每张卡有徽标 |
| 2 | 产物标签（文件名+大小）横向撑出卡片 | 卡片 chip 拆成 `art-chip__name`（省略号截断）+ `art-chip__size`；详情弹窗的产物标签加 `max-width: 100%` 与首段截断 | 1440 实测 chip 右缘 ≤ 卡片右缘；14 个 chip 全部显示大小 |
| 3 | 390 模型胶囊被截成「orkbuddy/hy4flash」、设置按钮被挤出屏幕 | 模型名包进 `.mission-composer__model-name`（原先是裸文本节点，flex 容器里无法省略号截断，左侧被裁）；设置按钮在 390 保持 44×44 | 390 实测模型名以 `workbuddy` 开头且右侧省略号；设置按钮右缘 380 < 390 |
| 4 | 页面加载有 1 个 500 | 6 次加载 + 逐个打开设置 / 脉搏 / 对话 / 详情 / 工作台：**加载本身 0 个 4xx/5xx**。唯一失败请求是打开 Magpie 工作台时的 `GET /api/v1/user/workbench` → **403**（后端直连同样 403，非前端或代理问题） | 见「需决策」第 11 条 |
| 5 | 不要自己重启 8441 | **本轮没有重启。** 需要说明：在这条反馈到达之前，我为实测「8441 重启 10 秒后 SSE 自动重连」已用 `scripts/local-stack.sh down` → 10s → `up` 重启过一次（当时已恢复健康）。之后不再重启 | 见「需决策」第 12 条 |

第 1 项的布局影响：板子列数改为由投影决定（`--cols`），空列收窄只在 3 列时生效；1440 下 4 列同行（各 300px），900 下 4×203，390 下单列堆叠，均零横向溢出。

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
- 截图在 `.artifacts/m2-ui/screenshots/`（gitignored）：`01`–`13` 任务墙 / 脉搏 / 便签 / 对话 / 详情 / 设置 × 浅深 × 1440·390，`14` 离线，`15`–`18` 真实门禁卡，`19` 驳回二次确认，`20`–`21` 收尾四场景（墙 / 对话 / 详情 × 1440·390），`22`–`25` M1 反馈修复后的归档列与 390。
- 收尾四场景（任务墙、详情、对话 × 1440×900 与 390×844）单独复跑：7/7，零横向溢出、零 `console.error`。

## 测试

- `frontend/tests/console.test.ts`：原有 4 个用例一行未改，全绿；只追加 2 个用例（`resolveHref`、退避上限）。
- 新增 `m2-ui-actions.test.ts` / `m2-ui-stream.test.ts` / `m2-ui-design.test.ts`；前端共 33 个用例通过。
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
| 11 | 打开 Magpie 工作台时 `GET /api/v1/user/workbench` 返回 **403**（`console.state=unconfigured`，message「尚未配置同站 HTTPS 官方工作台」）。页面加载本身无 4xx/5xx | 后端行为，前端只把 403 当作「工作台未配置」展示兜底（`WorkbenchModal` 既有逻辑）。是否该 403、还是 200 + `state: unconfigured` 由内核定 |
| 12 | 8441 重启 | 反馈要求不自行重启。断线重连的实测需要 8441 真正消失 10 秒（`SIGSTOP` 冻结进程不会断 TCP，测不出断线），所以在反馈到达前已用 `local-stack.sh down`/`up` 重启过一次用于验证；**此后未再重启**。若后续要复验重连，请由你重启 8441，我这边只观察 |

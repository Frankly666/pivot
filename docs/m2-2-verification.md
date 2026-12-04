# M2-2 · 详情能看证据（前端，接现有真实接口）· 验收

- 卡号：`m2-2`，分支 `wip/m2-2`，工作树 `/data/workspace/TencentProject/pivot2-wt/m2-2`，基线 `15a7205`（`scripts/wt.sh new m2-2`，开工时主树 HEAD）
- 泳道：前端。改动只在 `frontend/`；新增 `tests/test_m22_frontend.py` 与 `frontend/tests/m2-2-evidence.test.ts`；本文件是唯一文档
- 门禁：卡树内 `bash scripts/done.sh` → **`DONE 8/8`**，`shape violations: 0`（日志 `.artifacts/m2-2/done-final.log`）
- 全程只读：未派任务、未点批准 / 驳回 / 中断、未发消息、未重启 8441 / Worker（8441 PID `3515504`、Worker PID `3515717` 前后不变）、未在主树 build、未改 nginx / `/etc` / `scripts/`、未合并、未 push

## 结论一览

| 项 | 状态 |
| --- | --- |
| 已实现 | 功能点 1–9 全部写在磁盘上（`frontend/` 21 个文件） |
| 已测试 | 卡树 `DONE 8/8`；前端 5 文件 / 45 用例；`tests/test_m22_frontend.py` 7 守卫；真实 8441 截图验收 **228/228**（零横向溢出、零 `console.error`、零非 2xx）；对比度脚本实测 |
| 已接线生效 | **否**。只在卡工作树的 vite dev（4274）上连本机 8441 验证过；`/pivot2/` 现网仍是 M2-I2 的包 |
| 已提交 | 见文末「提交」（在 `wip/m2-2`，未合并、未推送） |
| 已部署 | 否 |

## 功能点逐条对照

### 1. 进度时间线

| 要求 | 实现 | 验证 |
| --- | --- | --- |
| 打开详情时调 `GET /api/v1/user/tasks/{id}` | `transport.fetchTaskDetail()`（`lib/transport.ts`）；`useTaskEvents` 在详情打开时读 | 真实任务 `tsk_934ca865aef843`（29 条非心跳事件）实测 |
| 按时间正序 | `sortEvents`（`lib/labels.ts`）：按 `occurred_at` 升序，同时间戳保持账本顺序 | 截图验收断言 `timeline is time ordered`（4 视口 × 4 任务全过） |
| 滤掉纯 heartbeat | `isHeartbeatEvent` | 断言 `timeline has no heartbeat`；6 条事件的任务显示 6 步 |
| kind 显示成中文，未知显示「事件」 | `eventLabel`：20 个已知 kind 的中文表，其余回落「事件」 | 路由模拟未知 kind `future_kind` → 实测显示「事件」 |
| SSE task 推送自动刷新，不闪屏 | 详情不再持有任务副本，改按 `selectedId` 从 `view.items` 取当前行；行戳（`id\|updated_at\|state\|iteration\|artifacts`）变化即重读；同任务重读期间保留旧步骤 | 在页面自己的 EventSource 上投递一帧 `task` 事件：详情重读 1 次、新步骤出现；rAF 逐帧采样 130+ 帧，时间线最少仍为原步骤数（`timeline never blanked during refresh`） |
| 默认最近 8 条 + 「展开全部」 | `TIMELINE_COLLAPSED = 8`，折叠时取**最近** 8 条（仍按时间正序），按钮「展开全部 N 条 / 收起」 | 29 条 → 折叠 8 条、展开 29 条（1440 与 390 均实测） |

### 2. 报告内联

| 要求 | 实现 | 验证 |
| --- | --- | --- |
| report 产物经 transport 取 `/artifacts/{sha256}`，详情里显示正文 | `ReportArtifactCard` 用 `transport.fetchArtifact()` 取字节后本地解码；仍由 `registry/renderers.ts` 的 `report` 渲染器渲染，调用点只传 `transport` | 真实任务 6.0 KiB 报告：标题 / 大小 / 正文 / 「打开原文」全部在详情内（截图 `*-02-detail-done.png`） |
| >256KB 只显示前 256KB + 「打开原文」 | `REPORT_PREVIEW_BYTES = 256 * 1024`，按**字节**截断；被切断的多字节字符（解码为 U+FFFD）去掉 | 单测（600 KB UTF-8 → 截断、尾部完整）；路由模拟 282.5 KiB 报告：显示开头、看不到结尾标记、出现「只显示前 256 KB。打开原文」（截图 `*-05b-report-truncated-模拟.png`） |
| 加载中 / 加载失败有明确状态 | `data-report-state=loading\|ready\|failed`；加载中「正在读取报告…」，失败「报告读取失败：…。可用上方『打开原文』查看。」 | 真实失败：任务 `tsk_30f52d9d7d2744` 的产物行在、blob 已删，内核真实返回 404 → 失败态 + 保留「打开原文」（截图 `*-02c-report-load-failed.png`）。该 404 是唯一预期非 2xx，也是唯一一条浏览器自带 `console.error`，均单列断言后剔除 |

### 3. 轻量 Markdown

| 要求 | 实现 | 验证 |
| --- | --- | --- |
| 最新结果、卡片摘要、报告正文都按 Markdown 显示 | `lib/markdown.tsx`：详情「最新结果 / 受阻原因 / 下一步」用块级 `Markdown`；报告正文用块级；卡片摘要用 `SummaryMarkdown` | 真实数据 `负责人是**周铭**…` 不再露出 `**` 与反引号（截图 `*-01-wall.png`、`*-02-detail-done.png`） |
| 支持粗体、行内代码、代码块、标题、列表、链接 | 另加 GFM 管道表格（真实报告里就有表格，不加会露出 `\|--\|--\|`） | 路由样例（截图 `*-05-markdown-*.png`）：标题 2、粗体 2、行内代码 2、代码块 1、无序 3、有序 2、表格 4 格 |
| 链接只认 http/https，新窗口，`rel=noreferrer` | `isSafeLink` 只匹配 `^https?://`；其余（`javascript:`、`//host`、`/relative`）保持纯文本 | 断言 2 个链接均为 `http(s)` + `_blank` + `noreferrer`；`javascript:alert(1)` 只剩文字「不跳转」 |
| React 元素拼，不用 innerHTML，不加依赖 | 全部返回 React 节点；`package.json` 依赖未变 | 守卫测试断言无 `dangerouslySetInnerHTML` / `innerHTML`；代码块内容按文本转义 |
| 卡片摘要只渲染行内样式 | `SummaryMarkdown` 先剥块级标记（标题 `#`、列表符号、围栏、表格分隔行、引用），再渲染行内 | 断言卡片摘要内无 `md-paragraph`、无 `**` / 反引号 / `#` |

### 4. 390 任务流

- 根因：`.scroll` 底部按输入区高度做了 170px 遮罩（输入区其实是 flex 兄弟节点、从不重叠），加上 hero 标题、未决提问横幅、卡片内边距各占一块，首屏只剩 1 张卡。
- 处理（只改 390 断点）：去掉遮罩、隐藏 hero 标题、路由提问横幅收成一行可点开的条（点「回答」展开完整输入框）、收紧卡片内边距与字号。
- 实测（390×844，真实数据）：「全部」与「已完成」筛选下**首屏均为 3 张完整卡片 + 第 4 张露头**（改前 1 张 + 约 400px 空白）；可连续滚动；滚到底最后一张卡完整位于输入区之上（`last card above dock`）；零横向溢出。
- 截图：`390x844-*-01-wall.png`、`390x844-*-06-390-scrolled-bottom.png`。

### 5. 用词

| 要求 | 实现 | 验证 |
| --- | --- | --- |
| `readonly` 等原始值改中文 | `ACCESS_LABELS`：`readonly→只读`、`worktree→改代码`、`external→对外发布`；顶栏插件列表同步 | 详情「权限」行实测为「只读 / 改代码」；全页无 `readonly` 字样 |
| 插件 id 不再作标题旁标签，挪到底部元信息行 | 详情：标题行只剩标题 + 仓库/轮次，元信息行只有状态 + 时间，插件 id 放底部 `mission-task-facts`「插件」行；卡片：插件 id 只出现在底部 `card__meta-text` | 断言 `title has no plugin tag`、`plugin id in bottom row`（4 视口 × 3 任务） |
| 同一任务卡片与详情状态词一致 | 状态词表、门禁词（待验收 / 待批准 / 等你回答）统一到 `lib/labels.ts`，卡片与详情都引用 | 卡片徽标与详情徽标同为「已取消」「已失败」「已完成」 |

### 6. 对比度

只改 `tokens.css` 的值。脚本 `.artifacts/m2-2/contrast.py` 在真实页面上遍历每个可见文字节点，解析实际前景色、逐层合成实际背景（含半透明徽标底），按 WCAG 2.x 计算。

| 视口 / 主题 / 页面 | 改前：低于 4.5 的文字节点 | 改前最低 | 改后：低于 4.5 | 改后最低 |
| --- | --- | --- | --- | --- |
| 1440 浅色 · 任务墙 | 95 / 196 | 2.31 | **0** | 5.07 |
| 1440 深色 · 任务墙 | 0 / 196 | 4.79 | **0** | 5.98 |
| 390 浅色 · 任务墙 | 90 / 190 | 2.31 | **0** | 5.07 |
| 390 深色 · 任务墙 | 0 / 190 | 4.79 | **0** | 5.98 |
| 1440 浅色 · 详情（含时间线、报告） | — | — | **0** / 442 | 5.07 |
| 1440 深色 · 详情 | — | — | **0** / 442 | 4.76 |
| 390 浅色 · 详情 | — | — | **0** / 433 | 5.07 |
| 390 深色 · 详情 | — | — | **0** / 433 | 4.76 |

改动的 token（浅色）：`--text-secondary #6B7280→#525A66`、`--text-muted #9CA3AF→#5B626E`、`--text-placeholder #858D9A→#5F6672`、`--state-archived-ink #6B7280→#525A66`、`--state-done-ink #059669→#03705A`、`--state-danger-ink #C43F3F→#B33535`、`--decision-ink #A58045→#7E5F2B`；深色：`--text-muted #929DAE→#A3AEBF`、`--text-placeholder #929EB0→#A6B1C2`、`--state-danger-ink #E0806F→#EA9888`。原始数据 `.artifacts/m2-2/contrast.json`。

### 7. 390 宽度补 Magpie 工作台入口

二选一里选了**顶栏溢出菜单**：`≤900px` 显示「更多」按钮（`topbar-more`），菜单项「Magpie 工作台」走与桌面同一个 `onOpenWorkbench`。实测 390 下菜单存在且可打开（截图 `390x844-*-07-390-magpie-menu.png`）。

### 8. 卡内快速输入的 id 改名

`cardActions.ts` 里该动作 id 由 `followup` 改为 `quick`；`kind` 仍为 `followup`（过渡期走消息通道，语义未变），`followup` 这个 id 留给插件声明的「派新任务」。`contracts/api.ts` 的 `CardActionKind` 未改。

### 9. 修 vite dev 代理

`vite.config.ts` 的 dev / preview 代理由单一 `/api` 改为同时代理 `/pivot2/api`（生产路径，默认用它）与 `/api`（`VITE_PIVOT_API_BASE=/api/v1` 时用它），前者重写掉 `/pivot2` 前缀。实测：

| 启动方式 | 请求路径 | 结果 |
| --- | --- | --- |
| `VITE_PIVOT_API_BASE=/api/v1 npm run dev` | `/api/v1/user/snapshot` | 200 `application/json`（改前可通，但 `/pivot2/api/*` 返回 HTML） |
| 同上 | `/pivot2/api/v1/user/snapshot` | 200 `application/json`（改前 200 `text/html`） |
| `npm run dev`（不带环境变量） | `/pivot2/api/v1/user/snapshot` | 200 `application/json`（改前 200 `text/html`，即 m2-ui「需决策 10」的根因） |
| 同上 | `/api/v1/user/snapshot` | 200 `application/json` |

SSE 经代理实测 52 秒不掉线（服务端 15s 心跳）。

## 硬约束核对

| 约束 | 结果 |
| --- | --- |
| F1–F6、G8-T6 全绿 | `done.sh` 第 7 项 `PASS frontend`（`typecheck` + 45 用例 + `build` + `check_frontend` 0 violations） |
| 单个 TS/TSX ≤300 行；前端总量 ≤8000 行 | 最大 `MissionControlStage.tsx` 280 行；TS/TSX 3,176 行 + CSS 724 行 = 3,900 行 |
| CSS 只改现有 4 个文件；颜色只在 tokens.css | 改 `mission.css` / `shell.css` / `tokens.css`；`model-settings.css` 未动；`check_frontend` F4 = 0 |
| 只有 `lib/transport.ts` 发请求；不出现后端包名 | F1 = 0 violations |
| 产物渲染走 `registry/renderers.ts` | 是；`ReportArtifactCard` 只多收一个 `transport` prop |
| 按钮仍由 `cardActions.ts` 投影，不改动作逻辑 | `cardActions` / `cardActionRunner` / `CardActionBar` 逻辑未动（仅改 id 字符串）；未切到 `item.actions` |

## 测试

- `frontend/tests/m2-2-evidence.test.ts`（11 项）：词表、时间线（过滤 / 排序 / 折叠 8 / 展开）、Markdown（块级、行内、链接安全、摘要压平）、报告（加载态、256 KB 截断）、卡片与详情用词。
- `frontend/tests/m2-ui-design.test.ts`：仅把旧断言里的 id `'followup'` 换成 `'quick'`，并加 1 项「插件 id 在底部元信息行 + 摘要按行内 Markdown」。
- `tests/test_m22_frontend.py`（7 守卫）：时间线走现有详情接口、报告走注册表且 256 KB 上限、Markdown 无 innerHTML 且只链 http(s)、用词统一、quick id、390 流与 Magpie 入口、颜色只在 tokens.css 且 dev 代理两种路径。
- 截图验收脚本 `.artifacts/m2-2/shots.py`：**228/228**（1440×900 与 390×844 × 浅 / 深），45 张截图 + `acceptance.json` 在 `.artifacts/m2-2/shots/`。
- 对比度脚本 `.artifacts/m2-2/contrast.py`，结果 `.artifacts/m2-2/contrast.json`。

截图清单（`<视口>-<主题>-NN-*.png`）：`01` 任务墙、`02` 已完成详情、`02b` 390 详情滚到底、`02c` 报告读取失败（真实 404）、`03` 已取消详情、`04` 已失败详情（真实失败任务）、`05` Markdown 样例卡片与详情（模拟数据）、`05b` 超大报告截断（模拟）、`05c` SSE 推送后时间线刷新（模拟）、`06` 390 滚到底、`07` 390 Magpie 入口。

## 需决策（只写不做）

| # | 事项 | 本卡做法 |
| --- | --- | --- |
| 1 | 插件没有中文名（`/user/plugins` 只给 `name` / `summary` / `when_to_use`） | 底部元信息行照实显示插件 id（`research` 等）；中文名需内核或插件 manifest 提供，未自造映射 |
| 2 | `item.actions`（M2-0 已上线）与 `cardActions.ts` 投影并存 | 按硬约束仍用投影；后端 `actions` 里插件声明的「据此再深挖」等动作目前不显示。切到 `item.actions` 另开卡 |
| 3 | 详情与卡片目前**不显示**后端 `actions` 中的 followup | 与第 2 条同源；`quick` 与插件 followup 的执行入口都仍走消息通道 |
| 4 | 事件 kind 的中文表在前端（20 项） | 新增 kind 会先显示「事件」再等前端补词；是否由内核下发 kind 的中文名由内核定 |
| 5 | 事件 `actor` 只显示「主脑 / 你 / Worker」 | 未知的 actor id 不显示，避免露出 `wrk_…` 内部 id |
| 6 | `report` 之外的产物类型没有内联渲染 | 仍走 `GenericArtifactCard` 链接；新增渲染器需另开卡 |
| 7 | 报告读取失败时浏览器会打一条 `console.error`（真实 404） | 该场景单列断言后剔除；其余场景零 `console.error` |
| 8 | 390 下隐藏了 hero 标题「把注意力，留给重要的决定。」 | 为首屏 3 张卡让位；文案是否需要手机版替代由你定 |
| 9 | 390 下路由提问横幅收成一行可展开 | 完整问题与输入框在点开后显示；点开前只显示一行摘要 |
| 10 | dev 下 `GET /user/workbench` 仍 403（`state: blocked`） | 与 m2-ui「需决策 11」同因：内核 `same_origin_request` 校验 `Sec-Fetch-Site`，vite 代理转发后不是 `same-origin`。属后端 / 部署链路，本卡未改；现网入口为 200 |
| 11 | 浅色 `--state-archived` 圆点仍是 `#9CA3AF` | 圆点不是文字，无对比度要求，未动 |
| 12 | 对比度调整改变了设计稿原值 | 设计稿浅色元信息为 2.54:1，低于 AA；按本卡要求改为 ≥4.5:1，若要回到设计稿原值需你决定 |

## 证据位置

- 卡工作树：`.artifacts/m2-2/`（`done-final.log`、`shots/`、`contrast.json`、`shots.py`、`contrast.py`）
- 主树副本（`.artifacts/` 被 gitignore，故放主树供合并后查看）：`/data/workspace/TencentProject/pivot2/.artifacts/m2-2/`
- 复跑：`cd frontend && VITE_PIVOT_API_BASE=/api/v1 npm run dev -- --port 4274 --strictPort`，然后 `/tmp/pw_venv/bin/python -I .artifacts/m2-2/shots.py http://127.0.0.1:4274`

## 提交

见本分支 `wip/m2-2` 的 HEAD。未合并、未 push。

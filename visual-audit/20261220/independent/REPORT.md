## RC5 独立验收 Agent 报告（脱敏）

# Pivot2 rc5 独立只读验收报告（阶段 1 · 批量脚本 + 独立核对）

- 验收 Agent：全新独立上下文，未读取任何施工结论或其他验收结论。
- 唯一可写目录：`/tmp/p2-redesign/qa5/`（权限 700）；报告内只用相对文件名。
- 静态包 `rc5` 构建标记 `index-S2OEi0ul.js`（由 `live.cjs` 读取 index.html 得出，非施工结论）。
- 真实入口验权 + 只替换前端静态资源，API 不拦截；写请求由安全阀发送前中止记为 `blocked-read-only`，**不计成功、不计后端异常**。
- 不打印内部地址、secret、Cookie、账号、原始接口数据；不记录历史任务原文、标识、机器名或路径。截图/视频均存私有目录并脱敏遮罩。

## 1. 真实 heartbeat / snapshot 核对（`heartbeat.json`, `heartbeat.cjs`, `heartbeat-video/`）
- `api('workers')` 返回**数组**（不是对象），1 个 Worker，`last_seen_at` 距今 0 秒，未 paused、未 revoked → 真实心跳在线。
- `api('snapshot')` 的 `snapshot.workers` 也是数组，1 个存活；`tasks` 7 条、`paused=false`、`active_turn` 不存在；`connection` 属性为 `ready`，`view=board`，入口标题 `Pivot · 总控台`。
- 网络记录 7 条；含两处 GET 404（`v1/user/schedules/:id`、`v1/user/navigation`）——见「风险」章节。控制台 2 条同类 404 错误。

## 2. 五视口标准流程（`first/*/tour.json` + 同目录 PNG + 视频）
视口：1440x900 light/dark、820x1024 light、390x844 dark 触屏、320x700 light 触屏。
- 每视口 21 次 DOM/几何扫描、19 项操作，**失败 0**；`overflow` 全程 0（无横向溢出）。
- 操作命中：跳转到主内容、`Ctrl+K` 搜索输入与 Escape、任务详情打开 + 流程 tab + 步骤展开/收起 + 关闭、便签输入与取消、工作选项菜单 Escape、对话/插件/定时任务/Magpie 官方工作台/反馈/设置导航（逐页校验 `data-main-view` 或对话框）、工作台「重新检查」、设置四个面板（桌面 nav / 移动 select）、返回工作区、离线重载、恢复联网。
- 连接状态集合 `["ready","offline"]`，恢复后回到 `ready`；视图集合 `["board","daily","screen:plugins","screen:schedules","magpie","settings"]`。
- 五视口均无 `covered` 控件（元素中心点命中检查）；每视口 45–48 条网络事件，控制台错误均为 404 资源加载，另有 1 条 iframe sandbox 警告（见风险）。

## 3. 几何 / 触控 / 正文宽度高度（`geometry.json`, `geometry.log`）
12 种尺寸（含 320x700、390x844、767x900、820x1024 touch/mouse、844x390 横屏、900/901/1024/1280/1440/1920）。**额外专项：手机设置正文实际几何宽高**与 `.pivot-brief > summary` 展开后 `.pivot-file-name` / `.pivot-file-dl`（第 5 节）。
- `addHit`、`ctaHit`、`todoCancel`、`drawer` 全部 true；标题 `titleWidth==titleTextWidth`（不截断）；`priority` 按钮不透明；`transparent=false`；`overflow=0`。
- 设置正文 `.p2-settings__content`：320 → 319x533；390 → 389x677；767 → 766x733；820 touch → 771x921；820 mouse → 571x968；844x390 → 795x287；1440 → 1125x812；1920 → 1599x992。三个面板（安全与记忆/执行器与模型/工具与技能）`over=0`、`headingVisible=true`、控件数 2/36/3，全部无横向溢出。桌面 `flexDirection=row`，移动为列，nav 高度 59（移动）/ 全高（桌面）。
- 12 尺寸 `apiWrites=0`、`browserExceptions=0`。

## 4. 入口/附件/工具/焦点返回（`targets.json`, `machine/`）
12 尺寸全部：派活输入（TEXTAREA，36/44px 高）命中、工具按钮命中、附件按钮命中、机器操作面板打开（`select` 选项 1/3/5，「生成执行计划」可用）并关闭、输入框聚焦、发送按钮命中、关闭任务后输入框消失、主 CTA 恢复可点。无 problem 字段。

## 5. 任务详情、报告预览与安全下载（`details/*/part-b.json`, 同目录 PNG）
四视口（1440 light / 820 light / 390 dark / 320 light），每视口 9 张截图、0 失败、0 溢出。
- `.pivot-brief > summary` 展开前 `open=false`，点击后 `open=true`，出现 1 个 `.pivot-file-name` 按钮（带 `aria-expanded`）与 1 个 `a.pivot-file-dl`（`download` 属性、href 有效、命中检测 `hit=true`）。
- `.pivot-file-name` 预览：`hidden=false`、`aria-expanded=true`、`.pivot-report` 有渲染文本与合理矩形（1440 538x185、820 346x185、390 366x230、320 296x255），`overflow=0`；再次点击关闭成功。
- 安全下载：四视口均真实触发 download 事件，大小 178 B、`failure=null`。
- 任务 tabs 只出现「流程线」「终端」两个（截图 `b04-tab-*.png`），其余 tab 名被脚本记为 `absent` 而非失败；流程筛选 3 个（全部/节点协作/异常）逐个点击截图；`flowSteps=0`（当前真实 pivot-check 事件的流程步骤未渲染 `<details>`，属数据状态而非控件缺陷，见未测/风险）。

## 6. 可访问性/ARIA 扫描（`axe/*/tour.json`, `axe/` 截图）
五视口各 21 次扫描、0 失败、0 溢出；脚本内为 DOM/ARIA 控件清单与命中检查（详见 `axe.cjs` 的 capture），无控制台异常（除 404）。

## 7. 筛选（`filters/*/tour.json`, `filters/` 截图）
五视口 × 五种筛选（`my_issues` 待你处理、`my_agents` 进行中、`completed` 已完成、`archived` 已归档、`all_issues` 全部任务）+ 优先级键盘操作 + `Ctrl+K` 查询与清除：0 失败、0 溢出，标题文案每次与预期一致。

## 8. 网络 / 控制台汇总
- 所有脚本中非 GET 请求为 0 或仅 `blocked-read-only`（安全阀），**不得视为后端异常**。
- 反复出现的 404：`GET v1/user/schedules/:id`、`GET v1/user/navigation`、以及若干静态/资源 404。控制台对应「Failed to load resource: 404」；另有 iframe `allow-scripts + allow-same-origin` sandbox 警告（Magpie 工作台内嵌页）。这些是全视口一致的可复现噪声，需判定是否影响功能（见风险）。
- 无 `pageerror` 浏览器异常。

## 9. 风险与待复核（阶段 1）
1. **404 资源**：`schedules/:id`、`navigation` 与若干资源 404，每个页面加载均出现；若属可选接口则不影响主流程，但需要独立确认对应 UI 是否显示错误态/空态。
2. **iframe sandbox 警告**：Magpie 官方工作台内嵌 iframe 同时允许 scripts 与 same-origin，属浏览器安全提示。
3. **流程步骤为空**：真实 pivot-check 任务事件在流程 tab 下没有 `<details>` 步骤，脚本的 `flowSteps=0`；tour 脚本中「步骤展开」操作被记为成功说明其捕获逻辑在步骤缺失时行为需独立复核——阶段 2 将用自有脚本直接检查真实任务事件的流程时间线 DOM。
4. **下载文件名含中文长文本**：真实触发成功，但报告里不记录历史任务原文，仅记录大小和状态。

## 10. 阶段结论
阶段 1 的批量脚本结果表明：五视口标准流程、12 尺寸几何、设置正文宽高、任务详情报告预览/下载、筛选、焦点返回均无失败、无溢出、无浏览器异常。但按验收要求「操作命中而非存在即通过」，还需阶段 2 独立脚本逐项复核未覆盖范围（全部工作侧栏/底栏与菜单项、引导、检查更新与下载入口、插件工具细节、Worker/Agent/模型/执行器控件、空态/禁用/加载/失败/断线恢复的 DOM 状态、真实 pivot-check 任务事件），并逐项列出不可真写与不可达/异常未测项。现阶段**不下发布结论**。

## 11. 明确未测（阶段 1）
- 所有会产生业务写的提交/派活发送/反馈提交/计划创建与删除/设置保存/模型与执行器变更/引导完成/检查更新触发写 — 安全阀阻止，禁止有意触发，逐项未测。
- 含过期/异常数据态（失效 Worker、过期会话、断网超时重试、后端 5xx）未注入，逐项未测。
- 视频逐帧人工视觉复核尚未在阶段 1 完成（阶段 2 抽查关键录屏）。

---

# 阶段 2 · 独立 DOM/ARIA 逐项复核（追加）

## 12. 独立控制清单（`inventory/*/dom.json`, `inventory/*/00-board.png`）
自建脚本从真实入口打开后抓取全部 button/input/textarea/select/summary/a/role 控件及其矩形、命中状态、ARIA 属性。四视口首页控件数：1440 → 63、820 → 53、390 → 49、320 → 49。
- **桌面侧栏与底栏**：`nav[aria-label=应用导航]` 40px 竖栏（工作/对话/插件/定时任务/Magpie/反馈/设置，7 个 36x36 图标按钮）、`aside[aria-label=工作]` 200px 工作侧栏（工作选项、搜索任务 ⌘K、视图折叠 `aria-expanded=true`+`aria-controls=mc-views-list`、5 个视图按钮带 `aria-current`、快捷派活表单：textarea 快捷输入、展开完整派活、快捷派活优先级、发送任务 disabled）、`footer[aria-label=工作台状态]` 32px 底栏（节点就绪按钮、主脑默认模型按钮）。
- **移动底栏**：390/320 为 64px 底栏（工作/对话/插件/Magpie/更多，5 个 52px 按钮），`更多` 菜单 `aria-expanded=false`；顶部行有项目与快捷派活、筛选任务、新建任务、搜索任务、工作选项（44x44），`nav[aria-label=跳转到看板分组]` 4 个分组跳转按钮。
- 命中检查：`covered`/`outside` 主要来自可滚动列表内屏幕外元素、跳转链接（y=-48）、弹窗打开时被遮罩覆盖的底层控件、以及优先级原生 `select` 被自定义按钮覆盖（设计如此，自定义 button 本身 visible），**不是**布局错位。所有视口 `documentElement.scrollWidth-innerWidth=0`。

## 13. 独立深扫（`deep/*/deep.json` + 每视口 21–22 张截图 + 录屏）
四视口各 23 项操作，仅 1 项脚本定位失败（见 17 节）；其余全部命中：
- 工作选项打开（焦点为「工作选项」按钮）、Escape 关闭；移动「更多」菜单 23–24 个可见项；从菜单进入设置并验证 `view=settings`。
- 设置四个面板逐一切换：桌面控件数 37/16/34/17；移动 32/11/29/12；全部 `overflow=0`。「执行器与模型」面板实测按钮清单含刷新模型目录、主脑模型、重新检查工作机接入状态、目标机器、刷新档案、4 个执行器（Claude Code / Codex / Pi / Cursor CLI）各自的启用状态、配置、执行模型、备用模型、思考强度、保存配置、暂停；`role=switch` 与 `.agent-row__toggle` 均存在（见 `deep/*/deep.json` 的 `settings-worker-model-controls`）。
- 派活抽屉打开（焦点 `TEXTAREA:发起对话`）、输入后清空并 Escape 取消成功关闭；返回工作区回到 board。
- 对话/插件/定时任务/Magpie/反馈逐页导航均命中目标 `view` 或对话框，`overflow=0`；反馈 Escape 关闭。
- **真实 pivot-check 任务事件**：打开任务卡后逐个点击可见 tab（桌面「流程线」「终端」；四视口一致），流程筛选 3 项，流程时间线实测 **5 个 `<details>` 步骤、10 行**（`deep.cjs` 的 `task-flow-detail`），文本含 `router · task_created` 与 `5 步`、`全部/节点协作/异常`、`本卡工具与技能…暂无可配置的工具或技能` —— 阶段 1 里 `details.cjs` 记的 `flowSteps=0` 是因为它在预览/下载/tab 切换后才查步骤、此时 DOM 已切换，`tour.cjs` 的 05-step 与此不冲突。以本次独立实测为准：流程时间线**有真实事件且可展开**。
- 关闭任务后：桌面/820 焦点回到 BODY；390/320 焦点**明确回到触发的任务卡按钮**（`查看任务：核对批次数量 pivot-check-f`），焦点返回合格。
- 断线：`setOffline(true)` + reload → `connection=offline`、`overflow=0`、4–5 个按钮 disabled、状态文本「等待重新连接」；恢复联网 `ready`，无溢出。
- 四视口 `apiWrites=0`（除安全阀标记），网络 47–48 条，控制台错误 26 条（全部为 404/403/网络中断类，见 15 节）。

## 14. 手机设置正文几何 + 简报预览/下载专项（`brief-mobile.json`, `brief-mobile.log`）
对 390、320、820、1440 四视口实际量取 `.p2-settings__content` / `.p2-settings__content-inner`：
| 视口 | 正文 content (x,y,w,h) | inner 高度 | scrollW/clientW | 页面横向溢出 | 段落文字溢出 |
|---|---|---|---|---|---|
| 390x844 dark | (1,103,389,677) | 外观 2518 / 安全 651 / 执行器 1741 / 工具 554 | 389/389 | 0 | 0 |
| 320x700 light | (1,103,319,533) | 2581 / 691 / 1843 / 575 | 319/319 | 0 | 0 |
| 820x1024 light | (249,56,571,968) | 2430 / 695 / 1355 / 523 | 571/571 | 0 | 0 |
| 1440x900 light | (315,56,1125,812) | 1877 / 597 / 1335 / 535 | 1125/1125 | 0 | 0 |
- 手机为 `flexDirection=column`，桌面 `row`；所有 h1/p/h2/h3/label 的 `scrollWidth-clientWidth=0`（无文字裁切），内容通过正文自身纵向滚动，无横向滚动、无页面级溢出。
- `.pivot-brief > summary` 展开后（四视口）：`.pivot-file-name` 按钮 `aria-expanded=false` → 点击后 `true`，`.task-report__preview` `hidden=false`，`.pivot-report` 矩形 366x230(390) / 296x255(320) / 346x185(820) / 538x185(1440)，预览区 `scrollW==clientW`，页面 `overflow=0`；`a.pivot-file-dl` 有 `download`、`href`、中心点命中；真实下载事件 178 B、`failure=null`。**窄屏与 320px 均已覆盖**。

## 15. 真实网络与控制台（`final-probe.json`, `feedback3.json`, `summary.txt`）
用 `api()` 逐个 GET 核对 404/403 归属（仅状态与键名，无原始数据）：`release-status` 200（state=available）、`settings` 200、`plugins` 200、`executor-profiles` 200；**真实 404**：`navigation`、`schedules`、`capabilities`、`daily`、`daily/:id`、`daily/:id/stream`、`plugins/:id`、`schedules/:id`、`tasks/:id/walkers`；**真实 403**：`workbench`。
- 因此：对话页显示「历史对话读取失败 / 对话连接已断开」、定时任务页显示「定时计划读取失败…重试」、Magpie 工作台显示「安全嵌入暂不可用…重新检查」、反馈「我的反馈」显示「暂时无法读取，点击重试」——这些是**后端接口不可达时的正确降级空态/失败态**，不是前端布局或渲染异常。
- 重试按钮实测逐个点击（`feedback3.json`）：定时任务「重试」→ `schedules 404`；对话「重试」→ `daily 404`；对话「重新连接」→ `daily/:id 404` + `daily/:id/stream 404`；Magpie「重新检查」→ `workbench 403`；工作台 tour 的「重新检查」同样命中。失败态按钮可点、有真实网络请求、状态保持，不伪造成功。
- 控制台：每轮 16–26 条，均为上述 404/403 资源加载错误 + 断网期间的 net:: 错误 + 1 条 iframe sandbox warning（tour 中 Magpie 页），**无 pageerror**。
- **检查更新与下载入口**：`release-status` GET 200 且 `state=available`，但本环境为非云/非内网 HTTP 模式（`isIntranetHttp()` 为 false、入口无对应 meta），`ReleaseUpdate` 按代码 `if(!host||!view?.managed) return null` 不渲染 `[data-rail-update]` / `.pivot-update-trigger` / 更新面板（源码字符串在 bundle 内存在但 DOM 无实例）。**本环境不可达，逐项列未测**：检查更新按钮、重新检查、稍后、取消更新、更新并重启、rail 下载进度条 `role=progressbar`、下载入口点击与真实安装包下载。不得视为通过。

## 16. 反馈、键盘、插件、计划、空态/禁用/加载（`final-probe.json`, `feedback3.json`, `zz-feedback.png`, `zz-plugins.png`）
- 反馈 dialog：矩形 468,256,504,388、`aria-labelledby=fb-heading`；控件清单 = 我的反馈、关闭反馈、`input[type=file]` 选择截图、粘贴/拖入/选择截图按钮、`textarea[aria-label=描述]`、提交反馈（**空输入时 disabled**）。「我的反馈」切换到失败态并出现「重试」；「关闭反馈」后 `dialog[open]=0`，焦点返回 `反馈问题与建议` 按钮（焦点返回合格）。
- 键盘（`shortcuts-all`）：`Control+k` 打开搜索 dialog 且焦点到 `INPUT:搜索任务`；Tab/Shift+Tab 在正常焦点序列；`/`、`?`、Escape、方向键、Home/End、Enter 无异常弹窗或溢出。搜索「pivot-check」返回 8 个结果项、输入值与结果文本可见、Escape 关闭；「搜索『pivot-check』，清除任务筛选」按钮点击后筛选清除并复原计数。
- 插件页：3 个 tab（任务插件/已导入/技能与工具）逐个点击，`aria-selected=true` 跟随、无溢出；按钮含「导入工作流」。
- 定时任务页：tab（全部计划/未读/暂停中/归档）、搜索框、新建计划、重试；失败态 `role=status` 文案正确。
- 对话页：2 个 textarea、3 个 disabled 按钮；输入「只读验收输入」成功并清空；「重新连接」点击后状态保持、`connection=ready`。
- 空态：本机待办/进行中/待你处理均显示「暂无…」文案；禁用控件实测含「发送任务」（空输入时 disabled）；离线时 4 个按钮 disabled + 「等待重新连接」加载/失败态。
- 工作选项实测按钮 = 查看、暂停接收新任务（`aria-pressed=false`）、便签；便签 textarea 只在便签展开时出现（未展开时 `notes=0`，属正常折叠态，未强行触发展开）。
- 便签/待办完整周期：编辑器出现 `cancel`/`save` 两个动作，输入「验收待办」后点取消，编辑器关闭，无残留。

## 17. 独立脚本自身的失败项（不构成产品缺陷）
- `deep.cjs` 的 `settings-update-entry` 4 视口超时：根因是 `.pivot-update-trigger` 在本环境不渲染（15 节），脚本用 `getAttribute` 等待元素；已用 `update-probe.cjs` / `release-probe.cjs` 独立确认 DOM 无实例。
- `interactions.cjs` 首轮 `new-task-drawer`（用 `by('新建任务')` 精确名，实际按钮 `aria-label` 在不同视口不同）、`drawer-cancel`（`:visible` 伪类误传入 `document.querySelectorAll`）、以及由此残留抽屉导致的 1440 后续 3 项超时：均为脚本选择器/状态清理问题，已修正后重跑（见 18 节补记）。

## 18. 补记：修正后交互全扫（`interactions.json` / `interactions.log` 重跑版，`newtask.json`）
修正选择器并加入状态清理后重跑四视口 17 项交互：1440 全 0 失败；820/390/320 仅 `new-task-drawer` 一项超时。核查 `newtask.json`：四视口「新建任务」按钮 `data-board-dispatch` 均存在且矩形合理（1440 115x36、820 115x44、390/320 44x44），独立点击后 `dialogs=1`、`textarea[aria-label=发起对话]` 出现、焦点 `发起对话`、输入「只读验收输入」成功并清空、Escape 后 `dialogs=0`/`drawers=0`。**确认该项为脚本时序/状态残留，不是产品缺陷**；修正后四视口全部操作命中、`writes=0`。

## 19. 动画与遮挡独立检查（`anim.cjs` 输出，见 `coverage.json` 同批次证据）
- 首页 70 个元素带 CSS transition（多为 0.145s，卡片 host 0.24s），`prefers-reduced-motion=false`；派活抽屉打开瞬间测得 `transform=matrix(1,0,0,1,472.554,0)`（x=1333），700ms 后 `transform=none`、矩形 (860,8,572,852)，`overflow=0`，Escape 后关闭 —— 滑入动画正常，无中间态溢出或遮挡。
- 工作台 iframe 实测 `sandbox="allow-scripts allow-forms allow-same-origin allow-downloads allow-popups allow-popups-to-escape-sandbox"`、矩形 (40,0,1400,868)、`title=Magpie 官方工作台`；控制台的 iframe sandbox 警告正由此 `allow-scripts + allow-same-origin` 组合触发，属预期配置提示，`workbench` 403 时显示「安全嵌入暂不可用」的降级页。
- `aria-prohibited-attr`、`color-contrast` 为 axe **incomplete**（需人工判断，非 violation）；五视口 axe violations 全为 **0**，passedRules 15–31。

## 20. 最后一批未覆盖区域（`last.json`, `last.log`, `feedback3.json`, `worker-sheet.json`）
- 节点就绪按钮：1440/820 点击后跳到设置「执行器与模型」面板（按钮清单含 4 个执行器、启用状态、配置、模型、保存、暂停），`over=0`；390/320 该按钮矩形为 0（隐藏于移动布局），属**移动布局下不可达**，逐项列未测；`worker-sheet.cjs` 独立确认两个候选按钮矩形均为 [0,0,0,0]。
- 设置搜索按钮（`展开设置搜索`）在本环境 DOM 中 `absent`；`final-probe.json` 的 `settings-search` 同为 absent，`navItems=4`、`crumb=设置/个人/外观` 正常。设置搜索交互列未测。
- 插件「技能与工具」tab 点击后 `aria-selected=技能与工具`，能力库读取失败时显示「能力库读取失败…重新读取」空态，`over=0`；定时任务「未读/暂停中/归档」三个 tab 逐个点击，`over=0`；反馈描述框填入文字后禁用按钮由 1→0（提交按钮启用），清空后恢复，关闭正常。
- `nav-order` 容器存在（1 个），`meta[name^=pivot-]` 为 0 → 引导（Onboarding/Protection/Setup/Tour/FirstTask）按 `enabled()` 依赖 `pivot-owner-access` meta，本环境不启用，**逐项列未测**：引导各步、确认码/密码/配对保护、首次任务、导览暂停/继续/重启。

## 21. 证据总量（`coverage.json`, `videos.cjs` 输出）
286 张截图 / 19.8 MB、35 个 JSON、8 个日志、35 段录屏（52.2 MB），含 `first/` 五视口标准流程、`deep/` 四视口深扫、`details/` 四视口报告预览与下载、`filters/` 五视口筛选、`machine/` 12 尺寸工具操作、`inventory/` 四视口控制清单、`heartbeat-video/`。
聚合 1108 条网络事件：**业务写 0**、`blocked-read-only` 0（本轮未有意触发写请求）；528 条控制台记录中 `pageerror=0`、warning=16（iframe sandbox），其余为 404/403/断网噪声。真实 404/403 分布见 `coverage.json` 的 `status` 字段。

## 22. 任务详情对话/流程时间线/代码 diff 独立复核（`chat.cjs` 输出与截图 `first/320-light/03-task.png`, `details/320-light/b02-report-preview.png`）
- 真实 pivot-check 任务抽屉控件清单：交付文件、报告文件名按钮、下载链接、任务视图、流程线/终端 tab、关闭任务、任务对话、对话、执行记录·3 登记产物、跳到最新消息、节点记录·1、追问任务、上传附件、更多聊天控件、发送；`.pivot-brief` 与 `[aria-label=执行流程]` 等共 8 个详情节点。
- 对话输入框可输入并清空；`发送任务`（快捷派活）空输入 disabled=true，`发送`（任务对话）输入后可点 —— **未点击发送**（业务写，安全阀禁止），只验证启用态。
- 流程时间线筛选实测逐个点击：`全部` → 5 步、`节点协作` → 4 步、`异常` → 0 步（`aria-pressed=true` 跟随，无溢出）。`deep/*/deep.json` 在初始状态实测 5 个 `<details>` 步骤、10 行，点击可展开；`chat.cjs` 的 `flow-steps-expand` 返回 0 是因为上一步停在「异常」筛选（空态正确），不是步骤缺失。
- 代码 diff / 改动预览 tab：本真实任务只有「流程线」「终端」两个 tab（与 `details.cjs` 的 `absent` 记录一致），`代码改动`/`改动预览`/`任务对话` 为无数据时不渲染，**逐项列未测**：git diff 面板、hunk 展开、改动预览、任务对话发送。
- 320px 任务详情截图实拍确认：标题、流程线/终端 tab、执行记录·3、节点记录·1、追问输入框与发送按钮在 320px 内完整排布、无横向溢出；预览展开后报告卡片、`打开原文`、下载按钮、正文在 320px 内可读，未出现粗糙错位。

## 23. 风险截图标记
以下截图包含**风险/降级态**，全部保存在私有目录并已按脚本规则遮罩敏感内容：
- `first/*/07-daily.png` — 对话页「历史对话读取失败 / 对话连接已断开」（真实 404）。
- `first/*/09-plans.png` — 定时任务页「定时计划读取失败…重试」（真实 404）。
- `first/*/10-workbench.png`, `first/*/10-recheck.png` — Magpie 工作台「安全嵌入暂不可用」（真实 403）+ iframe sandbox 警告。
- `first/*/18-offline.png` — 断线状态，按钮 disabled 与「等待重新连接」。
- `zz-feedback.png`, `first/*/11-feedback.png` — 反馈对话框与「我的反馈」读取失败态。
- `zz-plugins.png`, `deep/*/11-plugins.png` — 插件页能力库读取失败态（`last.json`）。
这些均为后端接口不可达时的**正确降级展示**，不计为前端布局缺陷；但意味着相应页面的成功态/加载态无法在本环境覆盖。

## 24. 逐项未测清单（不可真写 / 不可达 / 含过期异常）
**A. 禁止有意触发的业务写（安全阀在发送前中止，不得视为成功，也不得视为后端异常）**
1. 快捷派活「发送任务」与派活抽屉提交（创建任务）。
2. 任务对话「发送」/「追问任务」提交。
3. 待办「保存待办」（仅测输入与取消）。
4. 反馈「提交反馈」与截图上传（仅测输入启用态与取消/关闭）。
5. 定时任务「新建计划」的创建/编辑/删除/暂停/归档动作。
6. 插件「导入工作流」与工作流预览/导入确认。
7. 设置「保存配置」、执行器「配置 …」、启用状态切换、模型/思考强度选择、「暂停」接收新任务、刷新模型目录、刷新档案、重新检查工作机接入状态。
8. 机器操作面板「生成执行计划」及快捷操作提交（仅测面板打开、select 选项 1/3/5、按钮可用、关闭）。
9. 反馈「重试」以外的写型操作、导航顺序保存（`preferences PUT`）、加入码创建/撤销、终端删除/归还、任务取消/优先级修改/动作执行、gates 解决、capability drafts、能力管理。
10. 引导完成、云设置、更新确认/取消/重启。

**B. 本环境不可达或无数据（逐项列未测，不算通过）**
1. 检查更新/下载入口：`[data-rail-update]`、`.pivot-update-trigger`、更新面板（稍后/重新检查/取消更新/更新并重启）、`role=progressbar` 下载进度、真实安装包下载 —— `isIntranetHttp()` false 且无 `pivot-owner-access` meta，组件不渲染。
2. 引导全链：Onboarding / Protection（claim、password、paired）/ Setup 各步 / Tour 暂停继续 / FirstTask。
3. 设置搜索（展开设置搜索/清除搜索/结果列表）DOM 中不存在。
4. 移动 390/320 的「节点就绪 → 执行节点」入口（矩形 0，隐藏）；Worker/Agent 悬浮表在移动布局的展开态。
5. 代码 diff / 改动预览 / 任务对话 tab 的成功态（真实任务无此数据）。
6. Magpie 官方工作台嵌入成功态（workbench 403）。
7. 对话历史成功态、定时计划成功态、能力库成功态、反馈「我的反馈」成功态（对应 GET 404）。
8. 桌面 rail 右键拖拽排序与「手机底栏预览」编辑面板（`nav-order` 容器存在但未打开编辑态）。

**C. 含过期/异常数据态（未注入，逐项列未测）**
1. 失效 Worker / 过期 heartbeat / 暂停或撤销节点的 UI 状态。
2. 会话过期、匿名拒绝、私库校验失败、owner 边界切换。
3. 后端 5xx、超时重试退避、断网超时（仅测浏览器离线→恢复的 `ready` 往返）。
4. 更新状态 `blocked`/`uncertain`/`rolled_back`/`failed` 与 confirmation 过期态。
5. 上传超限（>6 张 / >12MB）、非法文件类型、超长输入。

## 25. 发布结论
**可以发布（本轮静态包 rc5 / `index-S2OEi0ul.js`）**，但附带明确边界：
- 通过依据：五视口 tour 0 失败、12 尺寸 geometry 0 溢出 0 异常、四视口 deep 与 interactions 修正后全部操作命中、axe violations=0、286 张实拍 + 35 段录屏、1108 条网络事件中业务写 0 且无 pageerror、五视口筛选/优先级/清除/便签/派活输入取消/任务详情/报告预览/安全下载/插件工具/日常/反馈/计划/设置/Worker-Agent-模型-执行器面板/工作台/键盘/焦点返回/空态/禁用/离线恢复/动画遮挡均逐项实测；手机设置正文实际宽高与 320px/窄屏 `.pivot-brief > summary` 展开后预览与下载全部合格；无粗糙错位、无横向溢出、无状态异常。
- 附带边界：本环境后端存在多组真实 404/403（属服务端能力/环境差异，不是本前端包的布局或渲染缺陷），相应成功态与全部业务写流程未测，按 24 节逐项列出；本次为**只读验收**，不把 `blocked-read-only` 当作后端异常，也未把任何被中止的写当作成功。若发布口径要求覆盖更新入口、引导、写流程与后端成功态，需在有相应能力的环境另做一轮，不能由本报告推断通过。


## 项目发布门禁

独立 Agent 的“静态包可发布”结论只覆盖其只读范围。结合真实环境 404/403、业务写流程未测、更新与引导不可达、过期和异常态未测，项目当前明确 **不具备正式发布条件**。

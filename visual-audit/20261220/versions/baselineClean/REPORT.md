> 独立验收原报告的脱敏副本。下文相对路径指向当轮私有目录，随附清单为 `files.tsv`。分轮原判定仅适用于报告自己的范围，产品发布结论见总报告。

# Pivot2 独立只读验收报告（baselineClean）

## 1. 结论：**不可发布（本版本）**

本次是从零开始的独立只读验收，未采用任何施工结论或其他验收结论。用真实浏览器、真实入口验权、真实 GET 接口、仅把前端静态包换成本次基线 `[private]/base`（构建 `index-CgeaBM3-.js`），未 mock、未拦截 API、未发起写请求。

否决理由（逐条见第 6 节）：

1. **本次被验的静态包与当前工作区源码不一致**：包构建于 02:40，工作区源码在验收进行中仍被改动（例如 02:58 的 `MulticaChrome.tsx`）；包内缺少源码已有的 `trace-toolbar` / `trace-filters` / `trace-step` / `task-report__preview` 等类名与 `aria-label="流程筛选"`。也就是说，本次实拍到的行为不能代表当前源码，报告预览和流程样式验证结论不具发布代表性。
2. **真机环境出现多处状态异常**：对话页「对话连接已断开 / 读取失败，重试」；工作台「安全嵌入暂不可用」（`workbench` 返回 403）；插件、计划、能力、导航、反馈、日志等只读接口大量 404；控制台累计 502 次 404 错误、15 次 403 错误。这些不是浏览器安全阀造成的（安全阀全程 **0 次** `blocked-read-only`），是本环境真实接口状态。
3. **多视口存在明显粗糙/错位/遮挡**：820px 看板卡片被右抽屉覆盖到不可点击；工作选项与便签浮层遮住侧栏控件；任务抽屉头部报告条被绝对定位的标签栏覆盖；设置外观/执行器面板多项控件落在滚动区域之外；流程线在 390/320px 上出现大块错位的浅色覆盖与文字溢出。按「粗糙错位状态异常一律不通过」的口径，不能给发布通过。
4. 少量辅助探查动作因选择器与基线包 DOM 不一致而失败（`details.trace-step`、`aria-label="执行事件"`、`.task-report__preview`）；已经用修正选择器的 `probe2/` 复核，确认是**选择器/基线包差异**而非后端崩溃，但这也再次说明静态包与源码不同步。

## 2. 验收范围与方法

- 私有证据目录：`[private]/baselineClean/`（权限 700）；检查脚本 `deep.cjs`、`sweep.cjs`、`final.cjs`、`gaps.cjs`、`probe.cjs`、`probe2.cjs` 均只写该目录。
- 通用脚本先跑：`P2_DIST=[private]/base node [private]/tour.cjs baselineClean/first`，输出在 `first/`；之后独立补跑 4 轮脚本。
- 5 组视口并行、各自独立 Chromium 上下文：`1440-light`、`1440-dark`、`820-light`、`390-dark`、`320-light`（390×844、320×700 为触屏移动模式，1440×900、820×1024 桌面/窄屏）。
- 每轮先 `api('workers')` / `api('snapshot')` 核对真实 heartbeat（验收结束复核：1 个真实节点，未暂停、未撤销、heartbeat 年龄 0 秒），再 `o.go()` 走真实入口验权；`o.api('snapshot')` 仅 GET；`o.events`、`o.errors` 为脱敏网络/控制台记录；`o.close()` 生成视频。
- 证据总量：5 组目录 × 5 轮 + 2 个专项探针 = **637 张实拍截图、27 段录屏、631 次 DOM/ARIA 快照、14,820 条控件记录、720 项动作结果（126 种）、1,114 条脱敏网络事件**。完整 JSON 在 `first/*/tour.json`、`deep/*/deep.json`、`sweep/*/sweep.json`、`final/*/final.json`、`gaps/*/gaps.json`、`probe/probe.json`、`probe2/probe2.json`。
- 所有截图对敏感文本做了遮罩（灰蓝色块），因此截图中出现大片灰蓝色遮挡是**脱敏遮罩**，不是 UI 缺陷；风险截图单独在第 7 节标记。

## 3. 逐视口 / 逐页 / 逐区域操作结论

### 3.1 导航壳、侧栏、底栏、菜单、过滤、布局

| 区域 / 控件 | 结论 | 证据 |
|---|---|---|
| 桌面左栏 7 项（工作/对话/插件/定时任务/Magpie 官方工作台/反馈问题与建议/设置） | 全部 `visible`，逐个导航命中预期 `data-main-view`（`board` / `daily` / `screen:plugins` / `screen:schedules` / `magpie` / `settings`；反馈为 dialog） | `final/1440-light/final.json` `rail-all-entries`、`f32-settings`；`first/1440-light/tour.json` `07-daily`…`12-settings` |
| 移动底栏 5 项（工作/对话/插件/Magpie/更多） | 全部 `visible`；「更多」展开含 4 项 menuitem（定时任务/反馈/设置/调整顺序）+ Magpie | `final/390-dark/final.json` `mobile-bottom-dock`、`mobile-more-menu`；`sweep/390-dark/sweep.json` `s02-more` |
| 工作侧栏（桌面） | 视图折叠/展开、5 个视图过滤（全部任务/待你处理/进行中/已完成/已归档）、列顺序拖拽把手、新建待办、搜索、快捷派活、状态栏 3 项均有 DOM/ARIA 清单并逐项操作 | `deep/1440-light/deep.json` `d01-board`…`d06-dispatch-filled`；`sweep/1440-light/sweep.json` `desktop-view-collapse` |
| 工作面板（820/390/320） | 「项目与快捷派活」打开为对话式 `dialog`，含关闭工作面板、视图、5 个过滤、快捷输入、展开完整派活、优先级 select、发送任务（空输入 disabled）；输入后取消清空，展开完整派活后按关闭返回 | `gaps/820-light/gaps.json` `g02-panel`、`g03-compose`；`sweep/390-dark/sweep.json` `s07-mobile-panel`、`s08-compose`、`s09-expand` |
| 移动头部筛选弹出层 | 5 个选项全部逐个点击（全部任务/待你处理/进行中/已完成/已归档，带计数） | `final/390-dark/final.json` `mobile-filter-popover`；`sweep/390-dark/sweep.json` `s05-filter-picker` |
| 菜单与便签 | 「工作选项」打开含暂停接收新任务、便签；便签 textarea 与「送入输入框」（空内容 disabled），Escape 关闭，焦点可读 | `gaps/1440-light/gaps.json` `g04-note`、`g04b-note-empty`；`sweep/390-dark/sweep.json` `s03-options`、`s04-note` |
| 布局 / 溢出 | 631 次快照 `overflow`（横向文档溢出）全为 0；但 `covered`/`outside` 控件占 3,650/14,820（24.6%），主要为模态遮罩、抽屉遮挡、设置面板内滚动区域外内容，详见风险 | 各 `*.json` 的 `scans[].overflow` / `controls` |

### 3.2 搜索、快捷键、键盘、焦点返回

- `Control+k`：桌面与移动均打开搜索 dialog，输入 `pivot-check` 得 2 条 option，ArrowDown、Escape 均有效；`sweep/1440-light` `search-shortcut`，`final/390-dark` `search-shortcut-and-escape`。
- 移动「搜索任务」按钮：独立打开 dialog（`sweep/390-dark/s11-mobile-search`）；设置搜索 combobox 在桌面输入「字体」得 1 条 option（`sweep/1440-light/s35-settings-search`）。
- 跳到主要内容：`Tab` + `Enter` 命中 `#pivot-main-content`（`deep/*` `skip-link`）。
- 任务抽屉标签键盘：`#tab-flow` 聚焦后 `ArrowRight` 焦点落到「终端」（`final/1440-light` `task-drawer-tabs-keyboard`）。
- 焦点返回：搜索 Escape 后焦点回到触发按钮（桌面 `BUTTON:工作选项`、移动 `BUTTON:项目与快捷派活`）；设置「返回工作区」后 `view=board`；对话框关闭后未遗留 dialog（`deep`、`sweep`、`final`、`gaps` 各 `*-close`、`settings-back-focus`）。

### 3.3 任务卡详情 / 对话抽屉 / 流程 / 时间线 / 代码 diff / 报告预览与下载

| 项目 | 结论 | 证据 |
|---|---|---|
| pivot-check 真实任务卡 | 5 视口均命中真实 `pivot-check-*` 卡片并打开抽屉（`dialogs 1`），抽屉含 brief summary、交付文件按钮与下载链接、流程线/终端标签、关闭任务、执行记录、节点记录、追问任务、上传附件、机器操作、发送（disabled） | `final/1440-light/f12-report`、`final/390-dark/f10-task`、`deep/1440-light/d10-task` |
| 真实 pivot-check 任务事件 | 流程线显示 5 步（创建任务 / 执行进度 / 登记产物 / 执行完成等），含真实时间戳、节点协作、异常筛选、本卡工具与技能、高亮按钮（aria-pressed） | `final/1440-light/f13-flow`、`gaps/1440-light/g06-flow`、`probe2/q02-flow`（`ol` 5 `li`、5 `details`、5 `summary`） |
| 流程步骤展开 | 首次用 `details.trace-step` 选择器失败 10 次（基线包无此类名）；改用 `.trace details > summary` 后 `open true`，真实展开明细 | `probe2/probe2.json` `expand-first-details`、`q03-step.png` |
| 报告预览 | 用 `.task-report__preview` 选择器读不到（基线包无此类名）；改用 `.report[data-report-state]` 得到 `state=ready` 与完整 300 B 中文报告正文（含乘积/余数/标记），GET `artifacts/:id` 200 | `probe2/probe2.json` `open-report`、`q01-report.png`、`probe2/events`；`first/1440-light/03-task.png` 显示真实核算结果 |
| 安全下载 | 5 视口均触发真实下载并保存 `final/*/report.bin`，204 B；`probe2/report.bin` 300 B；href 为真实 artifacts 路径，GET 200；「打开原文」链接存在但未打开（会触发导航） | `final/*/final.json` `report-download`、`final/*/report.bin`、`probe2/probe2.json` `download` |
| 终端标签 | 打开后出现重试/返回/刷新工作机（disabled），重试与返回均已操作；`tasks/:id/walkers` 404 导致「节点状态读取失败」提示 | `final/1440-light/f16-terminal`、`gaps/1440-light` `task-chat-composer-safe` |
| 代码 diff / git 证据 | 本环境任务无 git 改动产物，代码改动预览未出现；作为**未测**列在第 8 节（不可达含过期异常） | `final/*` 控件清单无 `代码改动`/`关闭改动预览` |

### 3.4 插件与工具、日常、反馈、计划、工作台、设置

- **插件**：3 个 tab（任务插件/已导入/技能与工具）逐个点击并实拍；目录页含搜索插件、刷新插件目录、4 个 summary（code-change / external-publish / ide-review-sync / research）；已导入页显示「重新读取」空态；技能与工具页含私有草稿、导入技能或 MCP、重新读取。`sweep/1440-light/s20-plugins`…`s23-plugin-detail`、`gaps/1440-light/g10-plugins`…`g13-plugin-detail`。
- **工具箱**：设置「工具与技能 → 私有草稿」与插件「技能与工具 → 私有草稿」均打开 dialog，含关闭工具箱、重新读取；`capabilities` 404 时显示错误态而非崩溃。`gaps/1440-light/g17-toolbox`、`g18-cap-toolbox`。
- **日常（对话）**：新建对话、切换历史对话（dialog 含关闭历史对话）、读取失败重试、重新连接、输入问题 textarea、上传附件（disabled）、发送（disabled）均已操作；页面显示「对话连接已断开 / 读取失败，重试」。`first/1440-light/07-daily.png`（风险截图）、`sweep/1440-light/s27-daily`。
- **反馈**：打开 dialog，我的反馈 → 历史（含返回填写/关闭反馈/暂时无法读取点击重试）、描述 textarea、提交反馈（disabled）、关闭；截图选择与预览未触发写请求。`sweep/1440-light/s31-feedback`、`s32-fb-history`、`gaps/1440-light/g19-feedback`。
- **计划（定时任务）**：4 个过滤、搜索计划、刷新计划、新建计划 dialog（关闭计划、站内提醒、状态巡检、名称、说明、频率 select、时区、预览计划）逐个操作；`schedules` 404 时显示读取失败/空态。`final/1440-light/f24-plans`…`f26-new-plan`、`gaps/1440-light/g14-plan-dialog`、`g15-plan-preview`。
- **Magpie 官方工作台**：导航命中 `magpie`，显示「安全嵌入暂不可用 / 工作台配置读取失败；总控台和模型目录不受影响」，`workbench` 403。`first/1440-light/10-workbench.png`（风险截图）。
- **设置**：4 个 pane（外观/安全与记忆/执行器与模型/工具与技能）在 5 视口全部实拍；外观含 12 个 radio（主题/材质/密度）、字体 5 项、switch 3 项；安全与记忆含立即暂停；执行器与模型含刷新模型目录、主脑模型、重新检查工作机接入状态、目标机器、其他工具与支持情况、刷新档案、Claude Code/Codex/Pi/Cursor CLI 启用 switch 与配置按钮、节点详情（共 1 台）、暂停；刷新模型目录/重新检查/刷新档案/节点详情均已点击。`final/1440-light/f34-pane-0`…`f37-exec`、`sweep/1440-light/s40-executors`。
- **Worker / Agent / 模型 / 执行器**：`api('workers')` 真实 1 节点（未暂停、未撤销、heartbeat 新鲜）；`settings`/`executor-profiles`/`release-status` GET 200；执行器面板显示检测失败/待适配等真实状态。状态栏「0 个 Worker 在线」「主脑默认模型」按钮可点并跳执行器与模型设置。

### 3.5 检查更新与下载入口

- 设置顶部 `[aria-label="Pivot 版本"]` 面板存在（`release-status` GET 200），但本基线**未挂载**「检查更新」触发按钮（`pivot-update-trigger` / `data-rail-update` 计数 0），也未出现「查看详情」（当前状态不满足 `available|blocked`），因此「检查更新与下载入口」会话流程**未测**；「更新下载进度」与侧栏「下载中」状态也未触发。
- 已验的下载入口是任务报告 `a.pivot-file-dl` 的真实安全下载（见 3.3），另有「打开原文」链接。
- 依据：`final/*/final.json` `release-update-entry`、`settings-download-entry`；`sweep/1440-light` `settings-release-check`、`release-details`。

### 3.6 引导、加载、空态、禁用、失败、断线恢复、动画与遮挡

- **引导（Onboarding/Tour）**：本次所有会话都直接进入工作台，`认识工作台` 气泡、上一步/跳过/下一步/暂停引导未出现；属于条件可达但本次不可达，**未测**。
- **空态**：看板「暂无待办」「暂无进行中的任务」「暂无待处理事项」；插件已导入空态；计划读取失败/空态；对话读取失败；工作台安全嵌入暂不可用；`first/1440-light/01-board.png`、`sweep/1440-light/s21-tab-1`、`first/1440-light/07-daily.png`、`10-workbench.png`。
- **禁用**：共 10 类控件记录为 `disabled`（发送任务、快捷派活优先级 select、发送、上传附件、提交反馈、新建待办、本机待办、送入输入框、刷新工作机），离线态额外禁用 5 项（桌面）/2 项（移动），并有重新连接按钮。
- **加载/失败/重试**：终端「重试」、对话「读取失败，重试」「重新连接」、插件/计划/能力「重新读取」「刷新」、反馈历史「暂时无法读取，点击重试」均已操作。
- **断线恢复**：5 视口统一用浏览器离线后重载，得到 `data-connection-state=offline`、重新连接按钮与禁用写控件；联网后 `o.go()` 回到 `ready`，真实任务卡恢复（3 张）。`first/*/18-offline.png`、`19-online.png`；`final/*/f40-offline.png`、`f41-online.png`。
- **动画**：录屏覆盖抽屉展开、搜索、菜单、tab、对话框、离线恢复；未做逐帧量化，仅目视未见卡死/跳白；`reduceMotion` 开关未切换（写操作）。
- **遮挡/溢出**：见风险节。

## 4. 证据对照

| 证据文件（相对本报告） | 内容 |
|---|---|
| `first/1440-light/01-board.png`、`03-task.png`、`04-flow.png`、`06-options.png` | 通用标准流程桌面实拍 |
| `first/390-dark/01-board.png` | 390×844 暗色看板与底栏 |
| `deep/1440-light/d11-flow.png`、`d07-dispatch-expanded.png` | 流程线、完整派活 |
| `sweep/390-dark/s07-mobile-panel.png`、`sweep/820-light/s05-search.png` | 移动工作面板、窄屏搜索 |
| `final/1440-light/f10-task.png`、`f12-report.png`、`f13-flow.png`、`f37-exec.png`、`f40-offline.png` | 任务/报告/流程/执行器/离线 |
| `final/390-dark/f13-flow.png` | 390 流程线错位与遮罩 |
| `gaps/820-light/g02-panel.png`、`g03-compose.png` | 820 工作面板与派活输入 |
| `gaps/1440-light/g04-note.png`、`g17-toolbox.png`、`g19-feedback.png` | 便签、工具箱、反馈 |
| `probe2/q01-report.png`、`q02-flow.png`、`q03-step.png`、`probe2/report.bin` | 报告正文实拍、流程 DOM 复核、真实报告字节 |
| `first/*/page@*.webm` 等 27 段 `.webm` | 5 视口 × 5 轮关键流程录屏 |
| 各目录 `*.json` | `build`、`actions`、`scans`（DOM/ARIA 清单）、脱敏 `events`、`errors` |

## 5. 网络与控制台记录

- 网络事件 1,114 条、34 种；全部为 GET（含 3 次 `entry 200`）；**`blocked-read-only` 0 次**，浏览器安全阀未被触发，也没有把任何写请求当成成功。
- 成功 GET：`snapshot 200`、`workers 200`、`settings 200`、`messages 200`、`stream 200`、`plugins 200`、`executor-profiles 200`、`release-status 200`、`tasks/:id 200`、`artifacts/:id 200`。
- 真实 404/403（属本环境状态，不是安全阀）：`navigation`、`capabilities`、`tasks/:id/walkers`、`schedules`、`schedules/:id`、`daily`、`daily/:id`、`daily/:id/stream`、`plugins/:id`、`feedback`、`tasks/:id/:id`、`v1/user/:id` 为 404；`workbench` 为 403。
- 控制台：502 次 404 资源错误、15 次 403 错误、105 次离线重载期间的 `net::[redacted]`（预期的断线失败）、15 次 iframe sandbox warning（allow-scripts + allow-same-origin 同源沙箱提示，来自工作台嵌入），无 `pageerror`。
- 未打印内部地址、secret、Cookie、账号、原始接口数据；接口路径已按 `live.cjs` 的 `norm` 归一化为 `:id`，文本按 `clean`/`scrub` 脱敏。

## 6. 风险与不通过项（按严重度）

1. **包/源码不一致（阻断）**：`base/index.html` 与 `base/assets/*` 构建于 02:40；源码在 02:58 仍在改动。基线 JS 缺 `trace-toolbar`、`trace-filters`、`trace-step`、`流程筛选`、`task-report__preview`，CSS 缺 `trace-toolbar`、`trace-filters`、`task-report__preview`；源码 `TaskFlow.tsx:70,73,115`、`TaskBrief.tsx:43`、`taskFlow.css:98,107`、`taskBrief.css:377` 已有。因此报告预览采用无类名的 `<div id=… hidden>` 与 `.pivot-report`，和源码预期结构不同；无法据此判定当前源码版本可发布。
2. **接口状态异常（阻断）**：对话断线/读取失败、工作台 403、计划/插件能力/导航/反馈等 404，控制台 404 错误 502 次。前端降级文案与重试控件工作正常，但产品态不干净，属于「状态异常」。
3. **任务抽屉头部遮挡（1440）**：报告文件名按钮 `rect 898,67,451,44`、下载链接 `1357,67,60,44`、打开原文 `1354,124,48,20` 被 `position:absolute` 的标签栏覆盖（`covered`），虽截图可见文本，但中心命中测试落在其他元素；`final/1440-light/f10-task`、`f12-report`、`f13-flow`、`f16-terminal`。源码 `taskPanel.css:77` 的绝对定位标签栏与 brief body 滚动区叠加是根因方向。
4. **820px 看板与抽屉叠加**：`gaps/820-light/g05-task` 中 3 张任务卡、搜索、工作选项均为 `covered`；`g01-board` 已完成列把手/卡片落在视口外 `outside`。抽屉占比与侧栏切换在小宽屏未协调。
5. **390/320px 流程线错位**：`final/390-dark/f13-flow.png` 出现多块大面积浅色覆盖、文字与色块交错；`first/320-light`、`first/390-dark` 的 `d11-flow` 同类。遮罩与错位混合，视觉粗糙，按口径不通过。
6. **设置面板滚动区域外控件**：`final/1440-light/f34-pane-0` 12 项 `CLIPPED`（字体/密度/switch 的 rect y 963–1591 > 900）、`f34-pane-2` 9 项 `CLIPPED`；`f32-settings` 13 项 `outside`。属面板内滚动可到达，但 DOM/ARIA 清单口径下需明确记录，未验证滚动后全部可达。
7. **工作选项/便签浮层遮挡侧栏**：`deep/1440-light/d02-options`、`gaps/1440-light/g04-note` 中「搜索任务」「视图」「全部任务」为 `covered`；浮层为预期弹层遮挡，但需与设计稿核对层级。
8. **桌面/窄屏过滤脚本差异**：`aria-label^="全部任务"` 在部分轮次报 absent，而控件清单里 `button:全部任务3` 存在（因为 aria-label 为 `全部任务，3 项`）。已用 `[title="筛选任务"]` 弹出层与 `button[aria-label^="…"]:visible` 补测（`sweep/1440-light` `board-filter-picker`、`final/390-dark` `mobile-filter-popover`）；属脚本选择器精度问题，不是功能缺陷。
9. **iframe sandbox 警告**：15 次「allow-scripts 与 allow-same-origin 同时存在」提示，来自工作台嵌入配置，属安全提示，需产品确认是否需要收紧。
10. **风险截图（含敏感遮罩/异常态，需谨慎传阅）**：`first/1440-light/07-daily.png`（对话断线+读取失败）、`first/1440-light/10-workbench.png`（工作台不可用）、`first/1440-light/01-board.png`（含灰蓝脱敏块）、`final/390-dark/f13-flow.png`（错位+遮罩）、`deep/1440-light/d11-flow.png`（遮罩）、`gaps/820-light/g05-task.png`（抽屉遮挡）、`final/1440-light/f10-task.png`（头部遮挡+遮罩）、`probe/p01-report.png`（报告正文+遮罩）、`probe2/q01-report.png`（报告正文+遮罩）。所有截图已遮罩敏感文本，仍建议只在私有目录内查看。

## 7. 明确未测（不可真写 / 不可达 / 含过期异常），逐项列出

**业务写（禁止有意触发）**：发送任务/派活提交、完整派活发送、追问任务发送、对话发送、附件上传、便签送入输入框、提交反馈、新建计划提交/确认/重试原请求、暂停/恢复接收新任务、任务卡操作（确认/取消/重试）、执行器启用 switch 与配置、模型切换、外观 radio/switch/字体、导航顺序保存、导入工作流、导入技能或 MCP、工具箱保存/发布/加入工作区、更新并重启/取消更新/重新检查更新、`打开原文`（会导航）、`下载 SKILL.md`、登录/退出/改密码。

**不可达或过期/异常态**：
- 引导 Onboarding / 认识工作台 Tour 全部控件（本次已是有配置工作台，未进入引导）。
- 检查更新按钮、更新面板（稍后/重新检查/取消更新/更新并重启）、版本兼容预检「查看详情」、更新下载进度、侧栏「下载中」。
- 工作台嵌入 iframe 成功态、模型设置抽屉（`ModelSettingsDrawer`）成功内容（`workbench` 403）。
- 对话历史消息、回答中、待核对发送、放弃本地跟踪（`daily` 404）。
- 计划行内操作（暂停/恢复/删除/立即运行）、运行历史、重试原请求、确认计划操作（`schedules` 404）。
- 插件目录详情展开（本轮 `summary` 点击在某些轮次被 tab 切换影响，已在 `gaps` 复核为 `none`）、已导入工作流清单、工作流导入审查（`plugins/:id` 404）。
- 能力目录/私有草稿/工作区明细与工具箱完整阶段（`capabilities` 404）。
- 反馈历史行、查看原图/重新加载原图、上一页/下一页（`feedback` 404）。
- 节点终端实连/工作机会话（`tasks/:id/walkers` 404）、代码改动预览/关闭改动预览/已核文件列表/`diff` 统计（无 git 产物）。
- 流程「展开另外 N 条并行分支」「跳到最新」「打开终端」、探针拦截操作、门禁确认（本基线只有 5 步、1 节点、无开放门禁）。
- 报告超 256 KB 截断态、报告读取失败态、iframe 成功嵌入态、SSE 实时推送与 `resyncing` 中间态（只测了 offline→ready）。
- 过期/冲突/409/401/500 等异常码、标签与候选构建、GitHub POST 相关流程（不在本次只读验收范围）。
- 拖拽调整列顺序的真实拖放、视觉动画逐帧量化、减少动态效果模式、高对比度模式（均为写/偏好或需要额外帧分析）。

## 8. 发布判定

**不可发布**。理由为第 6 节的包源码不一致、真实接口状态异常、以及多视口遮挡/错位/粗糙状态；按本次验收口径「粗糙错位状态异常一律不通过」，不能给出通过结论。建议在源码与静态包重新对齐、接口异常态清理、抽屉/流程/设置布局复核后，重新执行同一组五视口只读验收。

## 9. 本次实际改动

仅在 `[private]/baselineClean/` 生成检查脚本（`deep.cjs`、`sweep.cjs`、`final.cjs`、`gaps.cjs`、`probe.cjs`、`probe2.cjs`）、本报告 `REPORT.md` 与证据（637 张截图、27 段录屏、各目录 JSON、`report.bin` 下载样本）；目录权限 700。未改源码、未提交、未推送、未触发发消息/派单、未改持久配置、未做外部通信、未派子代理。未测项见第 7 节。

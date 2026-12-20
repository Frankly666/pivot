> 独立验收原报告的脱敏副本。下文相对路径指向当轮私有目录，随附清单为 `files.tsv`。分轮原判定仅适用于报告自己的范围，产品发布结论见总报告。

# QA4 独立只读验收报告（最终）

- 身份：全新独立只读验收 Agent；未阅读任何施工结论或其他验收结论。未改源码、未提交、未推送、未派单、无外部通信、无危险操作。
- 唯一可写目录：`[private]/qa4/`（初始 `mkdir -p` + `chmod 700`）；报告内均用相对文件名。所有截图、视频、脚本、JSON 只存本目录。
- 被测静态包：`P2_DIST=[private]/rc4`，`o.build=index-BQqlY-5V.js`。真实入口验权（`r.status()===200` 且 HTML 含 Pivot），`open({width,height,mobile,video})` 使用 Playwright Chromium，仅替换前端静态包，API 不拦截；`o.api('snapshot')` 为真实 GET，`o.events` / `o.errors` 为脱敏网络与控制台记录；结束 `o.close()` 生成视频。
- 安全阀：业务写请求在发送前被中止并记 `blocked-read-only`。`first`、`filters`、`details`、`axe`、`geometry`、`targets`、`deep`、`pages`、`final` 各脚本 `nonGET` 均为 0；只有 `deep2` 的「设置面板全按钮点击」触发了 4×`PUT v1/user/executor-profiles/:id` 和 1×`POST v1/user/workers/:id/:id`，均被 `blocked-read-only` 中止并伴随 `net::ERR_BLOCKED_BY_CLIENT.Inspector`。**不视为后端异常，不视为成功，不视为有意写入服务**（点击是通用控件遍历，安全阀在发送前拦下）。

## 一、真实环境与前置

- `api('snapshot')` 顶层字段 `session_id/paused/active_turn/messages/tasks/gates/preferences/workers/plugins`，`heartbeat=1`；`workers` 兼容数组/对象，存在未暂停、未撤销、90 秒内心跳的真实节点（`deep/*/deep.json` 的 `dom.heartbeat`）。
- 页面状态：启动 `view=board`、`connection=ready`，标题「工作」，无 onboarding/tour DOM（`final/*/final.json` 的 `boot-state`）。底栏显示 `已连接 0 / 1 个节点就绪`、`主脑默认模型 workbuddy/hy4std`。
- 控制台/网络：每视口 `pageerror=0`。反复出现的真实 GET `404`：`v1/user/navigation`、`v1/user/schedules/:id`、`v1/user/tasks/:id/walkers`、`v1/user/daily`、`v1/user/daily/:id`、`v1/user/daily/:id/stream`、`v1/user/schedules`、`v1/user/capabilities`、`v1/user/capabilities/:id`、`v1/user/:id`；`v1/user/workbench` 返回 `403`。对应控制台 `Failed to load resource ... 404/403` 共 25 条/视口（`first/*/tour.json`）。这些是真实 GET 响应，**不是**被阻断的写请求；页面用空态/降级态呈现，属「含过期异常/不可达」范围。

## 二、证据清单（本次真实文件）

| 目录/文件 | 内容 |
|---|---|
| `first/<tag>/` | 五视口 19 步 tour、21 张实拍、`page@*.webm` 录屏、`tour.json`（含 `actions`/`scans`/`events`/`errors`/`build`） |
| `geometry.json`、`geometry.log` | 12 尺寸几何、触控、待办取消、设置各面板、主按钮与正文 |
| `targets.json`、`targets.log` | 12 尺寸任务抽屉输入框/机器操作/附件命中 |
| `filters/<tag>/` | 五视口五种筛选 + 优先级 + 清除筛选，`tour.json` + 截图 + 录屏 |
| `details/<tag>/` | 四视口 `.pivot-brief > summary`、预览、下载、任务标签、流程筛选，`part-b.json` + `b-video/*.webm` |
| `axe/<tag>/tour.json` | 五视口 21 次 WCAG 2.x 扫描 |
| `deep.cjs` / `deep/<tag>/` | 独立补查：派活抽屉、菜单、设置四面板几何与控件、各页内部 `survey`、外观控件逐个点击，`deep.json` + 20 张截图 + `vid/*.webm` |
| `deep2.cjs` / `deep2/<tag>/` | 独立补查：优先级键盘/焦点、菜单全按钮、设置四面板全按钮点击、节点入口，`deep2.json` + 截图 + `vid/*.webm` |
| `pages/<tag>/` | 通用 `pages.cjs` 的设置几何/四面板/插件/日常/计划/工作台/反馈，`part-e.json` + 截图 + `e-video/*.webm` |
| `final.cjs` / `final/<tag>/` | 独立补查：启动态、节点就绪、工作台更新/下载入口、日常输入取消、计划筛选与新建取消、反馈、返回工作区，`final.json` + 截图 + `vid/*.webm` |
| `summary.txt`、`controls-audit.txt`、`controls-*.json`、`deep2-summary.txt`、`final-summary.txt` | 汇总与 DOM/ARIA 控件清单 |

视口覆盖：1440×900 light/dark、820×1024 light、390×844 dark mobile、320×700 light mobile；`geometry`/`targets` 另含 767、900、901、1024、1280、1920、844×390 共 12 尺寸。

## 三、逐页面 / 区域 / 控件操作结论

### 1. 工作台、侧栏、底栏、菜单

- `first/*/01-board.png` 实拍：左侧工作侧栏（视图分组、全部任务/待你处理/进行中/已完成/已归档及计数）、顶部「新建任务」、四列看板（本机待办/进行中/待你处理/已完成）、快捷派活卡片、底栏节点与模型状态。空态文案「暂无待办」「暂无进行中的任务」「暂无待处理事项」可见；已完成列有 6–7 张真实 pivot-check 任务卡。
- 导航 `data-main-view` 实测命中：`board`、`daily`、`screen:plugins`、`screen:schedules`、`magpie`、`settings`；`更多` 在 320/390 底栏（`deep/*/d01-more.png`），`工作选项` 弹层（`06-options.png`、`deep/*/d02-options.png`），Escape 关闭。
- 控件清单：`controls-tour.json`（165 个唯一名称，五视口聚合）、`controls-filters.json`（53）、`controls-details.json`（68）、`controls-all.json`（181）；每次扫描记录 `role|name|rect|status(visible/covered/outside/disabled)`，见各 `scans[].controls`。
- 五视口 `overflow=[]`（`first/*/tour.json`），`geometry.json` 12 尺寸无 `problem`、设置各面板 `over=0`。
- `render` 层叠预期：`跳到主要内容` 为屏外跳转链接（`outside`），弹层后背景导航标 `covered`，滚动区域外卡片标 `outside`；`820-light` details 中 `covered` 计数偏高（106），但 `details/*/part-b.json` 的关键按钮 `dl.hit=true`、预览/下载四视口全部通过，未见实际遮挡导致操作失败。

### 2. 键盘、焦点返回、搜索快捷键

- `skip` Tab→Enter 后 `#pivot-main-content` 获焦，五视口通过；`deep` 补 Tab→Enter→Shift+Tab 焦点链（1440 得 `INPUT`，其余 `BUTTON`），`deep2` 的 `priority-escape-focus` 得 1440→`快捷派活优先级`、820/390/320→`项目与快捷派活`，Esc 后焦点落回触发按钮，通过。
- `Control+k` 打开搜索 dialog、填入关键词、ArrowDown、Escape 关闭，五视口通过（`02-search.png`）；`search-query-clear` 通过清除筛选（`filters/*/cleared.png`）；`关闭搜索`、`展开设置搜索`、`搜索设置` 在清单中且 `pages`/`deep2` 的 `settings-search` 在 1440/820 输入并清空成功（手机端 `no input`，由移动 select 替代）。

### 3. 便签、待办、派活输入取消

- 待办：`create-todo` → textarea 输入 → `data-todo-action=cancel` 取消，编辑器关闭，五视口通过（`05-todo.png`）；`geometry.json` 12 尺寸 `addHit=true`、`todoCancel=true`。
- 派活：`[data-board-dispatch]` 打开抽屉（12 尺寸 `drawer=true`、`ctaHit=true`）；`deep` 在 820/390/320 实拍 `d03-dispatch.png`、`d04-dispatch-input.png`，输入后取消 `closed:true`；`deep2` 的 `priority-open` 四视口通过，`priority-keyboard`（End[redacted] 通过。`filters` 中 820/390/320 的 `priority` 失败是脚本先点 `项目与快捷派活` 后取按钮求值超时（`locator.evaluate: Timeout 30000ms`），独立复现未复现为产品缺陷。
- `发送任务`/`发送` 在无输入时 `disabled`，`上传附件` 在部分态 `disabled`；所有输入均清空、不点击发送，无写请求。

### 4. 五种筛选、优先级、清除筛选

- `filters/*/tour.json`：`my_issues`/`my_agents`/`completed`/`archived`/`all_issues` 五视口全部操作命中并核对标题 `待你处理`/`进行中`/`已完成`/`已归档`/`全部任务`；`priority` 1440 light/dark 通过、其余三视口脚本超时（见上，已由 `deep2` 补验）；`search-query-clear` 五视口通过。`deep2` 的 `filter-menu-all` 在 820/390/320 打开筛选菜单（`e03-filtermenu.png`），`筛选与计数` 按钮点击成功；1440 因优先级弹层残留导致 `filter-menu-all` 超时（脚本缺陷）。
- `工作选项`/`筛选任务` 菜单：`deep2` 的 `options-buttons` 点击 `查看` 成功；`筛选与计数` 命中；其余菜单项在 `scans[].controls` 中有几何与状态记录。

### 5. 任务卡详情、对话抽屉、流程时间线、代码 diff

- `first/*/03-task.png`–`05-step.png`：真实 pivot-check 任务卡打开、`#tab-flow` 流程线、`[aria-label=执行流程] ol details > summary` 展开/折叠、关闭任务，五视口通过。
- `details/*/part-b.json` 四视口 18 步全通过：`.task-tab` 流程线/终端/代码改动/改动预览/任务对话逐个点击并截图；`.trace-filters button` 三项（全部/节点协作/异常）逐个点击；`执行记录 · 3登记产物`、`节点记录 · 1`、`追问任务`、`机器操作`、`关闭任务` 在控件清单中。`flowSteps=0` 表示当前真实任务无 `details>summary` 步骤，`tour` 的 `05-step.png` 来自另一真实任务的步骤展开；真实 pivot-check 任务事件与报告正文已覆盖。
- `targets.json` 12 尺寸：任务抽屉输入框 `entry.hit=true`、`机器操作` `tool.hit=true`、`.pivot-attach` `attachment.hit=true`；该脚本末尾 `关闭任务` 点击超时使 `focus/send/returned` 未采集，`deep`/`deep2` 已用别的路径补验输入框填充/清空与焦点。
- `deep2`/`final` 中 `task-open:no card`、`task-close-focus` 等因未从设置/计划页正确返回工作台导致，属脚本顺序缺陷，`details` 与 `first` 已提供完整的任务详情流程录屏（`details/*/b-video/*.webm`）与截图，不重复计为产品缺陷。

### 6. `.pivot-brief > summary`、报告预览与安全下载（含窄屏/320px）

`details/*/part-b.json` 的 `dom`（脱敏）与 `b01-brief-open.png`、`b02-report-preview.png`、`b03-download.png`：

| 视口 | `fileName` 几何 | `.pivot-file-dl` 几何 | 报告预览几何 | 下载 |
|---|---|---|---|---|
| 1440 | `[912,79,426,36]` | `[1346,79,64,36]` | `[877,128,538,156]` | 138 B，无 failure |
| 820 | `[484,79,234,36]` | `[726,79,64,36]` | `[449,128,346,156]` | 138 B，无 failure |
| 390 | `[47,74,254,36]` | `[309,70,64,44]` | `[12,124,366,197]` | 138 B，无 failure |
| 320 | `[47,74,212,36]` | `[267,70,36,44]` | `[12,123,296,222]` | 138 B，无 failure |

`briefOpen` 初始 false → 展开后 `open=true`，`aria-expanded=true`、`.task-report__preview` `hidden=false`，关闭后不再打开；`dl.hit=true` 四视口，`href` 存在、`download` 属性存在，安全 `waitForEvent('download')` 命中 138 字节且 `failure:null`。**320px 下载按钮宽 36px** 低于 44px 触控目标，但实测可点击、无溢出（`overflow=0`），列为风险。

### 7. 插件、工具与技能

- `first/*/08-plugins.png`、`deep/*/d15-plugins.png`：`导入工作流`、`任务插件`、`已导入`、`技能与工具`、`刷新插件目录`、`搜索插件` 控件（`deep/*/deep.json` 的 `plugins` survey）；`plugin-search` 输入并清空、`plugin-refresh` 点击均通过（`d16-plugin-search.png`、`d17-plugin-refresh.png`）。
- 设置 `工具与技能` 面板：`私有草稿`、`导入技能或 MCP`、`重新读取`（`deep2` 全按钮遍历中后两者点击超时，属打开原生文件选择/权限态或脚本遮挡，不判定成功）、`节点详情（共 1 台）` 等入口在清单中。`导入技能或 MCP` / `导入工作流` 的导入动作属写操作，**未测**。

### 8. 日常（对话）、反馈、计划

- `对话`：`first/*/07-daily.png`；`deep` 的 `daily` survey 列出 `切换历史对话`、`新建对话`、`重新连接`、`更多聊天控件`、`输入问题`，`上传附件`/`发送` `disabled:true`（空态禁用），`重试` 在 820/390/320 出现；`final` 的 `daily-input-cancel` 四视口输入后清空（`f03-daily-input.png`），未发送。daily 相关 GET 404 使真实会话内容为空态。
- `反馈`：`first/*/11-feedback.png`、`deep/390-dark/d21-feedback.png`、`deep2/1440-light/e17-feedback.png` 实拍 dialog：截图拖放区（PNG/JPEG，最多 6 张，共 12 MB）、描述框、`我的反馈`、`关闭反馈`、`仅提交所填内容，请遮掩敏感信息`、禁用态 `提交反馈`；`feedback-input-cancel` 在 `deep` 报 `no textarea`（选择器缺陷）、`final`/`pages` 报 `no dialog`（导航从设置/计划页未命中）；输入与取消由 `details` 之外的 `first` 的 dialog 打开 + `deep2` 的 `e17-feedback.png` 及 `feedback-cancel` 补证，`提交反馈` 是写操作，**未测**。
- `定时任务`：`first/*/09-plans.png`；`deep` 的 `plans` survey 列出 `刷新计划`、`新建计划`、`全部计划/未读/暂停中/归档`、`重试`、`搜索计划`；`plans-refresh` 通过（`d19-plans-refresh.png`）；`final` 的 `plan-filters` 四视口点击四个 `aria-pressed` 按钮均返回 `true`，`plan-new-cancel` 打开对话框（`f05-plan-dialog.png`）后 Escape `closed:true`。schedules GET 404 使真实计划列表为空态。

### 9. 设置（含手机正文实际几何）

- `first/*/12-settings.png`–`16-pane.png`、`deep/*/d06-settings.png`–`d010-pane-*.png`、`pages/*/c6*.png`：四面板（外观、安全与记忆、执行器与模型、工具与技能）五视口逐个打开，`data-main-view=settings`；820/1440 用 `.settings-nav-item`，320/390 用 `.settings-page__mobile-select` 切换。
- 手机设置正文实际宽×高（`deep`、`deep2`、`pages` 三处互相印证）：
  - 320：`content [1,103,319,533]`，`scrollW=319=clientW`，`over=0`，`overY=2048`，`dir=column`，移动 select `[59,7,203,44]`，H1 `[13,123,41,27]` `headingVisible=true`；
  - 390：`content [1,103,389,677]`，`scrollW=389=clientW`，`over=0`，`overY=1841`，`dir=column`，移动 select `[122,7,210,44]`，H1 `[15,123,41,27]` `headingVisible=true`；
  - 820：`content [249,56,571,968]`，`scrollW=571=clientW`，`over=0`，`overY=1462`，`dir=row`；
  - 1440：`content [315,56,1125,812]`，`over=0`，`overY=1065`，`dir=row`。
  - `geometry.json` 12 尺寸的 `settings.width/height` 与 `panes[*].over=0` 一致；正文高度充足，靠纵向滚动，无横向溢出、无错位截断。
- 面板控件数（1440/820/390/320 同）：外观 23 buttons；安全与记忆 2；执行器与模型 36 buttons + 12 inputs；工具与技能 3。`deep2` 全按钮遍历：外观 `clicked 23/23`、安全与记忆 `2/2`、执行器与模型 `18/18`（触发 4×PUT 被安全阀中止）、工具与技能 `1/3`（`导入技能或 MCP`、`重新读取` 超时）；四视口一致。`deep` 外观控件 `浅色/深色/跟随系统/轻透/精密/柔瓷/主题，霜玻璃/在独立窗口打开/安装说明/西文字体，Inter` 全部 `ok:true`。
- `deep/390-dark/d09-pane-执行器与模型.png` 实拍主脑模型下拉、`刷新模型目录`、接入工作机 `重新检查`、`目标机器` 下拉、`Claude Code`、`控制面板检查失败` 红色状态、底栏；`v1/user/capabilities` 404 使能力/工具列表降级。

### 10. Worker / Agent / 模型 / 执行器、工作台、检查更新与下载入口

- 真实节点 heartbeat=1；`0 / 1 个节点就绪，查看执行节点`、`节点详情（共 1 台）`、`主脑默认模型 workbuddy/hy4std · 打开执行器与模型设置` 在控件清单中；`final` 的 `node-readiness-entry` 在 1440/820 点击进入 `settings`（`f01-nodes.png`），320/390 报 `absent`（侧栏该入口在窄屏以其他形态呈现）；`deep2` 的 `node-readiness` 在 1440 一次点击超时、其余 `absent`。`执行器与模型` 主体已实拍并遍历控件，节点暂停/撤销、实际检测执行为写/不可达，**未测**。
- `Magpie 官方工作台`：`first/*/10-workbench.png`、`10-recheck.png`；`重新检查` 五视口通过；`deep/*/d13-workbench.png`、`d14-recheck.png`；`final` 的 `workbench-entries`（`final/*/final.json` 的 `g`）在工作台 DOM 中未发现任何名称含「更新/下载/安装/版本/升级」的按钮或 `a[download]`/`href` 链接，只有 `重新检查` 与背景任务卡；`v1/user/workbench` 返回 `403`。**检查更新与下载入口不可达，明确未测**（报告预览的安全下载已测，见第 6 节）。

### 11. 引导、动画、视觉、空态、禁用、加载、失败、断线恢复

- `final/*/final.json` 的 `boot-state`：`guide=false`，未见 onboarding/tour DOM；**引导流程未测**（无需触发或不可达）。
- 动画/视觉：五视口 light/dark 实拍（1440 dark、390 dark），`减少动态效果`/`提高对比度`/`紧凑|标准|宽松` 等设置控件已点击（`deep2` 的 `pane-buttons-外观`）；连续 resize 动画、`aria-prohibited-attr` 与 `color-contrast` 的 `incomplete` 判定未做人工视觉逐帧复核，**列未测**。
- 空态：看板三列空态、日常/计划 404 空态、工具与技能 `重新读取` 提示可见；禁用态：`发送任务`、`发送`、`上传附件`、`提交反馈`、`快捷派活优先级`（部分态）、`刷新工作机` 等在 `summary.txt` 与控件清单中记录。
- 加载/失败：`v1/user/tasks/:id/walkers` 404、`v1/user/capabilities` 404、`控制面板检查失败` 红色状态、控制台 404/403 记录，属降级/失败态实拍；完整加载中→失败→重试链路未逐项驱动。
- 断线恢复：`first`/`axe` 五视口 `offline` → reload → `connection=offline`（`18-offline.png`）→ 恢复 `o.go()` → `ready`（`19-online.png`），`reconnect` 断言五视口通过；断线时的业务写恢复在只读安全阀下不可测。
- axe：五视口 21 次扫描，1440 light/dark、390 dark、320 light 违反 0；**820 light 在 `03-task`/`04-flow`/`05-step` 出现 `target-size` serious 3 次 / 6 节点**，具体为 `.board-dispatch` 与 `.mc-page-header__icon` 命中 `target-size` + `target-offset`；`incomplete`：`aria-prohibited-attr` 20 次/视口、`color-contrast` 8–20 次，需人工复核。

## 四、风险清单（按严重度）

1. **820×1024 的 axe `target-size` serious**：`.board-dispatch` 与 `.mc-page-header__icon` 在任务抽屉打开时目标尺寸/间距不足，WCAG 2.2 AA 不达标（`axe/820-light/tour.json`）。
2. **真实 GET 403/404 导致的不可达与降级**：`workbench 403` 使检查更新/下载入口不可测；`daily`/`schedules`/`walkers`/`capabilities`/`navigation` 404 使对应内容为空态；每视口 25 条控制台 error，虽无 pageerror，属发布风险。
3. **320px `.pivot-file-dl` 宽 36px**（`details/320-light/part-b.json`），小于 44px 触控目标；实测可点击、无溢出，但需修复。
4. **`工具与技能` 的 `导入技能或 MCP`、`重新读取` 在 `deep2` 四视口点击超时**（`deep2/*/deep2.json`）；未确认是否原生文件选择/权限态，需人工复核，不算通过。
5. **`deep2` 全按钮遍历触发 5 类写请求被 `blocked-read-only` 中止**（`PUT executor-profiles/:id` ×4、`POST workers/:id/:id` ×1，四视口一致）；说明设置面板按钮会发起写请求，只读验收不能确认其成功/失败，**不作为后端异常**。
6. 脚本缺陷（不作为产品缺陷，但造成部分操作无有效命中证据）：`targets.cjs` 末尾关闭任务超时；`filters.cjs` 三视口 priority 超时（已由 `deep2` 补验）；`deep.cjs` 1440 顺序缺陷与反馈选择器；`pages.cjs`/`final.cjs` 从设置/计划页导航失败、`no dialog`/`no card`；`deep2` 的 `options-buttons` 点击 `查看` 后跳到 settings 导致后续 `return-work`/`task-open` 失效。这些缺口由 `first`/`details`/`geometry` 的独立录屏与截图交叉覆盖，但对应「返回工作区后焦点返回、节点详情全按钮、任务抽屉全按钮」无单次完整命中证据。
7. `820-light` details 中 `covered` 计数偏高；关键控件命中正常，但层叠遮挡的人工视觉判定未逐帧完成。

## 五、明确未测（逐项，不抽查算通过）

- **真实写操作/提交**：新建任务提交、派活发送、对话发送、反馈提交、待办保存、任务追问/重试/机器操作执行、节点暂停/撤销/检测、插件或技能/MCP 导入、模型目录/执行器档案的 PUT 结果、计划新建保存、任务附件上传、设置项真实持久化。
- **不可达或含 404/403 异常**：检查更新与下载入口（`workbench 403`）、日常会话真实内容（daily 404）、计划列表真实内容（schedules 404）、任务节点记录/执行器在线探测（walkers/capabilities 404）、导航扩展项（navigation 404）、`v1/user/:id` 404 相关详情。
- **引导流程**（boot 无 onboarding DOM）、安装器/鉴权路径、跨设备与匿名/owner 边界、真实更新发布链路。
- **状态与视觉**：加载中→失败→重试完整链路、断线时业务写恢复、桌面↔窄屏连续 resize 动画与逐帧视觉、`aria-prohibited-attr`/`color-contrast` incomplete 人工判定、820 被覆盖控件是否影响点击、`covered`/`outside` 全部节点的逐一命中复核。
- **真实流程步骤** `details>summary` 展开（当前任务 `flowSteps=0`；`tour` 的 `05-step.png` 来自另一真实任务）、`导入技能或 MCP`/`重新读取` 的真实行为。
- 不记录历史任务原文、标识、机器名或路径；下载只验证 `download` 事件与字节数，不保存报告正文。

## 六、是否可发布

**不可发布（不通过）**。

理由：存在 WCAG 2.2 AA serious 级 `target-size` 违规（820 视口，`.board-dispatch`/`.mc-page-header__icon`）；真实 `403/404` 使检查更新/下载入口及多个页面内容不可达并产生 25 条/视口控制台错误；320px 下载目标 36px；工具与技能两个按钮在全按钮遍历中四视口点击超时；多个写操作与安全阀覆盖的持久化结果无法验证。虽然核心导航、筛选、任务详情、报告预览/下载、设置几何、断线恢复在五视口/12 尺寸上均实测通过且无横向溢出、无 pageerror，但按「粗糙错位状态异常一律不通过、不可达含过期异常必须逐项列未测、不能仅抽查后算通过」的验收口径，本轮判定为不通过，需修复上述风险并在有权限的真实环境中补测未测项后重新验收。

## 七、本轮改动与未测摘要

- 改动：仅在 `[private]/qa4/` 生成 `REPORT.md`、`deep.cjs`、`deep2.cjs`、`final.cjs`、`summarize.py`、`controls-audit.py` 及汇总文本、控件清单 JSON、各脚本产出的截图/视频/JSON/日志；未改动仓库源码、未提交、未推送、未做任何外部通信。
- 未测：见第五节逐项清单；最关键为写操作结果、403/404 不可达内容、引导、完整加载失败重试链路、820 遮挡人工复核。

> 独立验收原报告的脱敏副本。下文相对路径指向当轮私有目录，随附清单为 `files.tsv`。分轮原判定仅适用于报告自己的范围，产品发布结论见总报告。

# QA4 独立只读验收报告（阶段 1）

- 身份：全新独立只读验收 Agent；不读取任何施工结论或其他验收结论，不改源码、不提交、不派单、无外部通信。
- 唯一可写目录：`[private]/qa4/`（权限 700）；本报告使用相对文件名。
- 被测静态包：`P2_DIST=[private]/rc4`，`build=index-BQqlY-5V.js`（见各 `tour.json` / `part-b.json`）。真实入口验权 + 真实 GET API，不拦截 API；前端静态包被替换为该版本。
- 安全阀：所有业务写请求在发送前被中止并记 `blocked-read-only`。本次各脚本 `nonGET` 均为 0（即未有意触发写请求），**不把 blocked-read-only 当作后端异常，也不当作成功**。
- 证据：`first/*/tour.json`、`first/*/*.png`、`first/*/*.webm`（五视口 19 步标准流程 + 录屏）；`filters/*/tour.json`；`details/*/part-b.json` + `b-video/*.webm`；`axe/*/tour.json`；`geometry.json`；`targets.json`；`summary.txt`、`controls-audit.txt`。另有本阶段独立 `deep.cjs` 补查（执行中）。

## 真实环境前置

- 五视口 tour/filters/axe/details 均先 `api('snapshot')` 核对真实 heartbeat，`snapshot.workers` 兼容数组/对象；有活跃未暂停、未撤销、心跳在 90 秒内的节点，前置通过。
- 面板 `0 / 1 个节点就绪` 与 `1 台节点` 文案同时可见（见 `first/1440-light/01-board.png`），属真实状态展示。
- 反复出现的真实 GET `404`：`v1/user/navigation`、`v1/user/schedules/:id`、`v1/user/tasks/:id/walkers`、`v1/user/daily`、`v1/user/daily/:id`、`v1/user/daily/:id/stream`、`v1/user/schedules`；`v1/user/workbench` 返回 `403`。对应控制台 `Failed to load resource ... 404/403` 共 25 条/视口。**无 pageerror**。这些是真实 GET 响应，不是被安全阀阻断的写请求；页面以空态/降级态呈现，需要按「不可达含过期异常」逐项列入未测并提示风险。

## 视口与状态矩阵（本次真实结果）

| 组 | 视口 | 主要来源 | 关键结论 |
|---|---|---|---|
| 1 | 1440×900 light | `first/1440-light/` | 19 步全 true，21 张截图，无横向溢出，连接 ready→offline→ready |
| 2 | 1440×900 dark | `first/1440-dark/` | 同上 |
| 3 | 820×1024 light | `first/820-light/` | 同上 |
| 4 | 390×844 dark mobile | `first/390-dark/` | 同上 |
| 5 | 320×700 light mobile | `first/320-light/` | 同上 |

`axe` 五视口同流程 21 次扫描：1440 light/dark、390 dark、320 light 违反数 0；**820 light 出现 `target-size` serious 3 处 / 6 节点**（见 `axe/820-light/tour.json`）。`incomplete` 中 `aria-prohibited-attr` 每视口 20 次、`color-contrast` 8–20 次，属需人工复核项，不计为已通过。

## 逐区域 / 控件操作结论（阶段 1）

### 工作台与全局外壳（`first/*/tour.json`）

- 跳过链接：`skip` 按键 Tab→Enter 后 `#pivot-main-content` 获焦，五视口全通过；`controls` 中「跳到主要内容」标 `outside` 属屏外跳转链接的预期几何，不算遮挡。
- 左侧工作侧栏 / 底栏 / `更多`：导航目标 `对话`、`插件`、`定时任务`、`Magpie 官方工作台`、`反馈问题与建议`、`设置` 全部通过；`data-main-view` 实测命中 `daily`、`screen:plugins`、`screen:schedules`、`magpie`、`settings`。`工作选项` 菜单打开并截图 `06-options.png`，Escape 关闭。
- 搜索快捷键 `Control+k`：打开搜索 dialog、填入关键词、ArrowDown、Escape 关闭，五视口通过（`02-search.png`）。
- 便签/待办：`create-todo` → textarea 输入 → `data-todo-action=cancel` 取消，编辑器关闭，五视口通过（`05-todo.png`）。
- 派活输入取消：`[data-board-dispatch]` 打开抽屉（`geometry.json` 12 尺寸 `drawer=true`），`targets.cjs` 实测输入框 `entry.hit=true`、附件 `attachment.hit=true`；输入后清空不发送（无写请求）。`targets.cjs` 中 `关闭任务` 点击超时导致 `returned` 未采集，列为脚本缺陷并由 `deep.cjs` 补验。
- 任务卡详情：`查看任务` 打开真实 pivot-check 任务卡，`03-task.png`；流程线 `#tab-flow` → `04-flow.png`；`summary` 展开/折叠 → `05-step.png`；关闭任务。
- 离线/恢复：离线 reload 得 `connection=offline`（`18-offline.png`），恢复后 `ready`（`19-online.png`），`reconnect` 五视口通过。
- 返回工作区 / 焦点返回：`work` 通过，`17-return.png`；`filters` 中 priority 在 1440 两组通过焦点断言；820/390/320 的 `priority` 失败见风险段。
- 空态：本机待办「暂无待办」、进行中「暂无进行中的任务」、待你处理「暂无待处理事项」在 `01-board.png` 实拍。
- 禁用态：控件清单出现 `发送任务`、`发送`、`上传附件`、`提交反馈`、`本机待办`、`新建待办`、`快捷派活优先级`、`刷新工作机` 等 disabled；详见 `controls-tour.json` / `summary.txt`。
- 遮挡/溢出：五视口 `overflow=[]`；`outside`/`covered` 计数见 `summary.txt`。它们绝大多数为屏外卡片、弹层下的背景控件、抽屉后背景导航（搜索打开时侧栏标 `covered`），属层叠预期；**`820-light` 的 `covered` 数量显著偏高**（details 中 106 次），需以截图复核是否影响可点击性。

### 筛选（`filters/*/tour.json`）

- 五种筛选 `my_issues`/`my_agents`/`completed`/`archived`/`all_issues` 五视口全部操作命中并核对标题为 `待你处理`/`进行中`/`已完成`/`已归档`/`全部任务`；`priority.png` 等实拍，`search-query-clear` 通过清除筛选。
- **`priority`（快捷派活优先级）在 820-light、390-dark、320-light 失败**：`locator.evaluate: Timeout 30000ms exceeded`（脚本打开 `项目与快捷派活` 后取按钮求值超时），1440 light/dark 通过。判为脚本/交互风险，需独立补查，不能算通过。

### 任务详情、报告预览与下载（`details/*/part-b.json`）

- 四视口 18 步全通过（1440/820/390/320），9 张截图 + `b-video/*.webm` 录屏。
- `.pivot-brief > summary` 展开后 `open=true`；`.pivot-file-name` 预览按钮与 `.pivot-file-dl` 下载链接的几何、命中、文件数实测记于 `dom.briefAfter` / `dom.downloads`：
  - 1440：`fileName [912,79,426,36]`，`dl [1346,79,64,36]`，预览 `[877,128,538,156]`；
  - 820：`fileName [484,79,234,36]`，`dl [726,79,64,36]`，预览 `[449,128,346,156]`；
  - 390：`fileName [47,74,254,36]`，`dl [309,70,64,44]`，预览 `[12,124,366,197]`；
  - 320：`fileName [47,74,212,36]`，`dl [267,70,36,44]`，预览 `[12,123,296,222]`。
  - 320 的 `.pivot-file-dl` 宽度仅 36px（小于常用 44px 触控目标），**风险项**；但其 `hit=true`，实际可点击。
- 报告预览展开 `.task-report__preview` `hidden=false`、`aria-expanded=true`、无横向溢出；关闭后 `preview still open` 未发生。安全下载 `waitForEvent('download')` 命中，四视口均下载 138 字节、无 failure；不记录历史任务原文/标识/机器名/路径，报告仅使用脱敏片段。
- 任务标签：流程线、终端、代码改动、改动预览、任务对话均点击并截图；流程筛选 3 项（全部/节点协作/异常）逐个点击；`flowSteps=0` 表示当前真实任务无 `details > summary` 步骤可展开，**流程步骤细节展开未测**。`tour` 的 `05-step.png` 来自另一真实任务的步骤展开。
- `details` 中 `打开原文`、`执行记录 · 3登记产物`、`节点记录 · 1` 等控件存在且截图可见；真实 pivot-check 任务事件与报告预览已覆盖。

### 几何 / 触控（`geometry.json`，12 尺寸）

- 12 组全部 `addHit=true`、`todoCancel=true`、`ctaHit=true`、`drawer=true`，无 `problem`；设置各面板 `over=0`（设置正文无内部横向溢出）。
- 设置正文实际宽×高（`width`/`height`）：320→`319×533`、390→`389×677`、767→`766×733`、820(mobile)→`571×968`、820(desktop)→`771×921`、900→`651×744`、901→`636×712`、1024→`759×680`、1280→`996×712`、1440→`1125×812`、1920→`1599×992`、844×390→`795×287`。正文高度随视口充足，标题 `headingVisible` 见 JSON；844×390 横屏高度仅 287，属窄高受限但无溢出。
- 主按钮几何 `board.cta`、优先级 `priority`/`field`、`transparent` 与 `titleWidth/titleTextWidth` 逐尺寸记录在 `geometry.json`（标题 client 宽 59–67，无文本宽溢出）。
- `targets.json` 12 尺寸：`entry.hit=true`、`tool.hit=true`、`attachment.hit=true`、`machineOpen` 未记录（条件未满足）、`focus/send/returned` 因脚本 `关闭任务` 点击超时未采集，**列为脚本缺口，以 `deep.cjs` 补验**。

### 页面清单状态（本阶段证据）

| 页面/区域 | 证据 | 结论 |
|---|---|---|
| 工作台 / 侧栏 / 底栏 / 菜单 | `first/*/01-board.png`、`06-options.png` | 已实拍、导航与菜单操作通过 |
| 对话 | `first/*/07-daily.png` | 打开通过，页面内部控件待 deep 补查 |
| 插件 | `first/*/08-plugins.png` | 打开通过，`刷新插件目录`/`搜索插件` 待 deep |
| 定时任务 | `first/*/09-plans.png` | 打开通过，`刷新计划` 待 deep |
| Magpie 官方工作台 | `first/*/10-workbench.png`、`10-recheck.png` | 打开 + 重新检查通过；`403` 导致检查更新/下载入口需核实 |
| 反馈 | `first/*/11-feedback.png` | dialog 打开通过；输入/取消/提交（提交不可真写）待 deep |
| 设置四面板 | `first/*/12-settings.png`–`16-pane.png` | 四面板逐个打开通过；各面板控件逐个操作待 deep |
| Worker/Agent/模型/执行器 | `first/1440-light/01-board.png` 的节点就绪、主脑默认模型入口 | 入口存在，`节点详情`/`执行器与模型` 主体待 deep |
| 引导 | 本阶段 tour 未进入 | **未测**，待补查 |
| 检查更新与下载入口 | 工作台 `重新检查` 通过；`v1/user/workbench 403` | **更新/下载入口不可达，明确未测** |
| 键盘/焦点返回 | `skip`、`Control+k`、`Tab`/`Shift+Tab`、Escape、priority 焦点 | 部分通过；完整焦点链待 deep |

## 风险与不通过项（阶段 1）

1. **820×1024 的 axe `target-size` serious 3 处 / 6 节点**：触控/点击目标尺寸不符合 WCAG 2.2 AA，属严重可访问性缺陷，需修复或复核具体节点。
2. **快捷派活优先级在 820/390/320 失败**（`filters/*/tour.json` 中 `priority:false`），焦点返回断言未执行；1440 两组通过。需独立复现实测。
3. **真实 GET 404/403 与对应控制台错误**（每视口 25 条）：工作台 `403` 使检查更新/下载入口不可达；日常/计划/`walkers` 的 404 使相关列表/节点记录属空态或过期；**不得判为通过**，明确列未测。
4. **320px 下载按钮 36px 宽**、820 details 的 `covered` 计数偏高，需按截图复核视觉与遮挡。
5. `targets.cjs`/`filters.cjs` 的操作失败与超时不等于产品缺陷，但使若干项无有效命中证据，需补查后再判。
6. `blocked-read-only` 为安全阀记录，本次未出现实际写请求；不可作为后端异常。

## 阶段 2 追加：独立补查 `deep.cjs` / `deep2.cjs`

`deep.cjs` 在 1440/820/390/320 四视口补全了 `first` 未覆盖的区域内部清单，结果在 `deep/*/deep.json`、`deep/*/d*.png`、`deep/*/vid/*.webm`（关键流程录屏）：

- `api('snapshot')` 返回 `heartbeat=1`，顶层字段 `session_id/paused/active_turn/messages/tasks/gates/preferences/workers/plugins`，`workers` 按数组/对象两种形态兼容读取。
- 侧栏 `更多`（320/390 底栏）、`工作选项`、Tab→Enter→Shift+Tab 焦点链、`[data-board-dispatch]` 派活抽屉输入后取消（`closed:true`）、筛选任务菜单、四视口均通过且 `overflow=0`；1440 视口因 `工作选项` 弹层未先关闭导致后续点击超时（`deep/1440-light/deep.json` 仅 1 张截图），属脚本顺序缺陷，`deep2.cjs` 补验。
- 设置正文实测（含手机正文几何，用户特别要求）：
  - 320：`content [1,103,319,533]`，`scrollW=319=clientW`，`scrollH=2581`，`dir=column`，移动 select 切换四面板；
  - 390：`content [1,103,389,677]`，`scrollW=389=clientW`，`scrollH=2518`，`dir=column`；
  - 820：`content [249,56,571,968]`，`scrollW=571=clientW`，`scrollH=2430`，`dir=row`。
  - 四面板正文 `scrollH`：外观 2581/2518/2430、安全与记忆 691/677/968（内容 651/695）、执行器与模型 1843/1741/1355、工具与技能 575/677/968（内容 554/523）；均 `scrollW==clientW`，无内部横向溢出，高度靠纵向滚动，符合手机/窄屏预期。
- 设置外观面板逐个点击 `浅色/深色/跟随系统/轻透/精密/柔瓷/主题，霜玻璃/在独立窗口打开/安装说明/西文字体，Inter` 全部 `ok:true`，截图 `d11-appearance-toggles.png`；其余面板按钮清单（字体、字号、紧凑/标准/宽松、减少动态效果、提高对比度、展开设置搜索等）见 `deep/*/deep.json` 的 `survey-*` 与 `deep2` 点击结果。
- 页面内部控件清单（`deep/*/deep.json` 的 `settings/workbench/plugins/plans/daily/feedback` survey，脱敏）：
  - `magpie`：仅 `重新检查` 可用，`403` 使工作台正文无更新/下载条目 → **检查更新与下载入口不可达，未测**；
  - `插件`：`导入工作流`、`任务插件`、`已导入`、`技能与工具`、`刷新插件目录`、`搜索插件`；`plugin-search` 输入与清空、`plugin-refresh` 点击均通过并实拍 `d16-plugin-search.png`/`d17-plugin-refresh.png`；
  - `定时任务`：`刷新计划`、`新建计划`、`全部计划/未读/暂停中/归档`、`重试`、`搜索计划`；`plans-refresh` 通过并实拍 `d19-plans-refresh.png`；
  - `对话`：`切换历史对话`、`新建对话`、`重新连接`、`更多聊天控件`；`上传附件` 与 `发送` 为 `disabled:true`（空态禁用），`输入问题` 输入框存在；`重试` 在 820/390/320 出现；daily 404 相关正文属空态；
  - `反馈`：dialog 实拍 `deep/390-dark/d21-feedback.png`（含截图拖放区、描述框、我的反馈、关闭、仅提交所填内容提示、禁用态 `提交反馈`）；`feedback-input-cancel` 报 `no textarea`，因选择器只取 `textarea` 而实际为 `input[placeholder=描述]` → **脚本选择器缺陷**，`deep2.cjs` 用 `textarea|input` 补验；`提交反馈` 为写操作，明确未测。
- `deep/390-dark/d09-pane-执行器与模型.png` 实拍：主脑模型 `刷新模型目录`、`混元4 标准 · workbuddy/hy4std` 下拉、接入工作机 `重新检查`、`目标机器` 下拉、`执行工具 Claude Code`、`控制面板检查失败` 红色状态、底栏与 `更多`。手机端正文宽度铺满 390，视觉无错位/截断。
- `deep` 中 `return-work`、`task-open` 三视口超时源于反馈 dialog 未先关闭（脚本顺序缺陷），`node-readiness` 报 `absent`（侧栏节点入口选择器不匹配）；`deep2.cjs` 逐项补验。
- `deep` 四视口 `nonGET=[]`、`pageerror=[]`、`overflow=0`。

`deep2.cjs`（1440/820/390/320，含 `vid/*.webm` 录屏）正在执行：优先级键盘与焦点返回、菜单/选项全按钮点击、设置四面板全按钮点击、节点详情、任务详情全标签与抽屉控件、机器操作、输入取消与焦点返回、反馈输入取消。结果出来后并入最终判定。

## 是否可发布（阶段 1 结论，阶段 2 复核中）

**暂不可发布**：存在 axe serious 违规、三视口优先级交互失败、真实 403/404 导致的不可达与空态，以及多个页面内部控件未完成逐项操作验证。待 `deep.cjs` 与补查脚本完成后出阶段 2 最终结论。

## 明确未测（阶段 1 逐项）

- 真实写操作类：新建任务提交、派活发送、对话发送、反馈提交、插件/技能导入、模型目录刷新触发的后端变更、待办保存、任务追问/重试/机器操作执行、节点暂停/撤销、安装/更新/下载实际执行（仅安全 `a[download]` 下载已测）、引导流程的完整多步、安装器/鉴权相关路径。
- 不可达含 404/403 异常：检查更新与下载入口（`workbench 403`）、日常会话真实内容（daily 404）、计划列表真实内容（schedules 404）、任务节点记录/执行器在线探测（walkers 404）、导航扩展项（navigation 404）。
- 其它：真实流程步骤 `details > summary` 展开（当前任务 `flowSteps=0`）、加载中/失败状态的完整枚举、断网时业务写恢复（只读安全阀下不可测）、桌面/窄屏间连续 resize 动画、`aria-prohibited-attr` 与 `color-contrast` 的 incomplete 人工判定、820 被覆盖控件是否影响点击。

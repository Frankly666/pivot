> 独立验收原报告的脱敏副本。下文相对路径指向当轮私有目录，随附清单为 `files.tsv`。分轮原判定仅适用于报告自己的范围，产品发布结论见总报告。

# Pivot2 独立只读验收报告（qa1）

- 验收对象：`P2_DIST=[private]/rc1`，前端构建 `index-DVanq6DX.js`（`o.build`，5 组视口一致）。
- 方式：仓库根执行独立 Node 脚本，用 `require('[private]/live.cjs')` 的 `open/go/api/page/events/errors/close`；真实入口验权，只替换前端静态包，API 不拦截；`o.api('workers')` 先核对真实 heartbeat（1 台节点、1 台 90s 内活跃），`o.api('snapshot')` 仅 GET 真实。
- 安全阀：所有业务写请求在发送前被中止并记为 `blocked-read-only`。本次 16 份日志、428 条网络事件里 `blocked-read-only` = 0；这不是后端异常，只说明本轮**没有意图触发任何写请求**。
- 证据：5 组视口 x 19 张截图 = `first/<视口>/`；深度补测 `deep/`、`deep2/` … `deep17/` 内的 `*.png`、`*.json`、`log.json`；`first.log`、`probe*.log`；27 段 `*.webm` 录屏（含 5 组标准流程与各深度会话）。所有截图/视频均在私有目录，敏感文字与口令框已遮罩。
- 操作统计：360 项独立交互/检查，352 项通过，8 项为脚本定位或证据文件缺失（见「未测/失败项」），并非产品崩溃。5 组标准流程 17/17 动作全部通过。

## 一、视口与环境

| 视口 | 主题 | 构建 | 标准流程 | 截图扫描 | 横向溢出 | covered/outside/disabled 控件 | 断线→恢复 |
|---|---|---|---|---|---|---|---|
| 1440x900 | light | index-DVanq6DX.js | 17/17 | 19 | 0 | 0/0/0 | offline → ready |
| 1440x900 | dark | 同上 | 17/17 | 19 | 0 | 0/0/0 | offline → ready |
| 820x1024 | light | 同上 | 17/17 | 19 | 0 | 0/0/0 | offline → ready |
| 390x844 | dark（移动） | 同上 | 17/17 | 19 | 0 | 0/0/0 | offline → ready |
| 320x700 | light（移动） | 同上 | 17/17 | 19 | 0 | 0/0/0 | offline → ready |

证据：`first/<视口>/tour.json`（含每次扫描的 `view`、`connection`、`overflow`、`controls` 清单）、`first/<视口>/*.png`、`first.log`、`deep6/log.json`（`offline-reconnect-flow` = offline -> ready）。

补充：`deep5/820-light/log.json`、`deep5/390-dark/log.json`、`deep5/320-light/log.json` 对移动/窄屏做了项目面板、搜索、工作选项、任务抽屉、流程侧栏、日常、插件、计划、工作台、反馈、设置四个 pane、返回工作区的二次操作，全部 `overflow=0`。

## 二、逐页/逐区域 DOM 与 ARIA 控件清单及操作结论

控件清单来自每次扫描内 `button,input,textarea,select,summary,a[href],[role=button],[role=menuitem],[role=tab],[role=switch],[role=option],[contenteditable]` 的 `[role|名称|矩形|状态]` 枚举；名称、日志、截图经脱敏。以下结论均为实际点击/输入/取消/返回/重试后的结果。

### 1. 应用侧栏、底栏与状态栏（`first/1440-light/01-board.png`, `deep6/00-board.json`）
- 左侧 rail `aria-label`：工作、对话、插件、定时任务、Magpie 官方工作台、反馈问题与建议、设置（`deep6/log.json` `board-rail-inventory`）；`aria-current` 随选中页切换。`跳到主要内容` skip link 经 Tab+Enter 后 `document.activeElement.id === pivot-main-content`（`deep/log.json`）。
- 桌面工作侧栏：搜索任务、视图折叠、全部任务/待你处理/进行中/已完成/已归档 五个过滤（各带计数）、快捷输入 textarea、展开完整派活、快捷派活优先级 select（自动/P0/P1/P2/P3）、发送任务、查看执行节点设置、打开对话并派发新任务、四个「拖动调整列顺序」、新建待办、任务卡。证据 `first-1440-controls.txt`、操作 `deep/log.json`（`sidebar-filters`、`view-collapse`、`quick-priority-select`）。
- 状态栏：`0 个 Worker 在线 · 打开执行器与模型设置` 与 `主脑默认模型 … · 打开执行器与模型设置` 两个按钮点击后均进入 `settings`（`deep6/log.json`）。
- 移动/窄屏底栏：工作、对话、插件、Magpie 官方工作台、更多；`更多` 菜单含定时任务、反馈、设置等；移动头部 `项目与快捷派活`、`筛选任务`、`搜索任务`、`工作选项` 与四个 `本机待办/进行中/待处理/已完成` 分段按钮（`controls-others.txt`、`deep5/*/log.json`）。`deep5` 中 `mobile-project-panel` = 1 个面板、Esc 取消；`mobile-search` 得到 2 条 option；`mobile-options` 记录 24–27 个按钮。

### 2. 键盘、搜索、焦点
- `Control+K` 开/关搜索对话框：`deep/log.json` open=1；`deep9/log.json` `keyboard-cmdk-toggle` open=1 close=0。
- 输入 `pivot-check` 得 2 条 `[role=option]`；`ArrowDown`+`Enter` 落到 board 并保留 1 个弹层，Esc 关闭（`first/1440-light/02-search.png`、`deep/log.json` `search-type`/`search-arrow-enter`/`search-escape`）。
- 反馈弹窗关闭后焦点回到 `反馈问题与建议` 触发按钮（`deep3/log.json` `feedback-close-focus`）；设置内更新面板关闭后焦点回 rail（`deep16/log.json`）。

### 3. 便签、派活输入与取消（`deep9/log.json`）
- `工作选项`（aria-haspopup=dialog）→「便签」展开，`textarea[aria-label="便签内容"]` 输入后清空，未触发任何提交；`暂停接收新任务` 按钮存在且未禁用但未点击（属于真写）；`notes-close` 正常。
- 快捷派活 textarea 输入后清空 `cleared=true`；优先级 select 选择 P0 后值改变，未发送。
- `展开完整派活` 打开 1 个抽屉/弹层，Esc 两次回到 `dialogs=0`（`deep/log.json`、`deep9/03-composer.png`）。完整派活的文本域、添加资料菜单、模型选择器在本次 rc1 抽屉的可见 DOM 清单里未出现（见「未测」）；未尝试发送。

### 4. 任务卡、详情抽屉、对话、流程、时间线、代码 diff（`first/1440-light/03-task.png` ~ `05-step.png`、`deep2/`、`deep8/`、`deep15/`、`deep17/`）
- 从卡片 `[aria-label^="查看任务"]` 打开真实 `pivot-check-a`/`-b` 任务抽屉（`role=dialog` 计数 1）；顶部 `summary` 折叠 brief、`流程线`、`终端`、`关闭任务`；右侧 `执行记录 · 3登记产物`、`节点记录 · 1`、`textarea[aria-label=追问任务]`、`上传附件`、`机器操作`、`发送`（空输入时 disabled）。
- 追问输入后清空：`deep2/log.json` `followup-input-cancel` 记录 `send-disabled=true`（清空后）。未点发送。
- `执行记录` 展开右侧产物/时间线；`节点记录` 展开节点信息；`#tab-flow` 与 `#tab-terminal` 切换，终端页出现 `节点状态读取失败 重试` 的失败态与重试按钮（`deep8/04-terminal-a.json`）。
- 流程侧栏 `[aria-label=执行流程]`：`全部/节点协作/异常` 三个筛选、`本卡工具与技能` details、5 个 `summary` 步骤（创建任务/执行进度/登记产物/执行完成/高亮项）、`任务主线` 与 `高亮 [private]` 按钮（`aria-pressed`）。`deep2/log.json` 的 step 展开/收起、筛选三项、highlight 均执行；`deep17/log.json` `highlight-operate` = false->true，`flow-filters-operate` 保留 4 个高亮按钮。
- `本卡工具与技能` 展开出现 `配置同步失败，请重新展开重试` + `重试`；`deep17/log.json` `equipment-retry` 点击后失败态仍保留，与 `capabilities` GET 404 对应（环境能力，见风险）。
- `机器操作` 首次定位超时，后以 force 点击成功打开 1 个面板（`deep17/01-machine-ops.json`）。
- 代码 diff：`TaskGitEvidence` 组件在源码中存在（`[aria-label=代码改动]`、`查看已核文件列表`、`关闭改动预览`、diff/文件内容切换），但本次真实 `pivot-check` 任务未生成 git 快照证据，`deep8/log.json` `a-git-evidence` 与 `deep7/log.json` `git-diff-evidence` 均为空；DOM 清单中未见代码改动预览控件，**代码 diff/已核文件列表/关闭改动预览 未测**（环境无真实代码改动任务，且禁止 mock）。
- ARIA：`#panel-chat aria-label=任务对话`、`#panel-flow`、`#panel-terminal`、`[role=group aria-label=任务视图]`、`[aria-label=执行流程] ol`、`[aria-label=执行步骤]`、`[role=group aria-label=交付文件]`、`[role=group aria-label=派工要求]` 均在对应扫描或源码定位中确认。

### 5. 报告预览与安全下载（`deep15/`）
- 展开 brief 的 `summary` 后 `button.pivot-file-name[aria-expanded=false]` 与 `a.pivot-file-dl` 可见；点击文件按钮得到 `.pivot-report` 与 `.report` 内联 Markdown 预览（`deep15/02-report-preview.png`、`preview-content`），标题/129 B/打开原文齐全。
- 真实下载：`download-safe` = `bytes=129 failure=null`，产物保存到私有 `deep15/artifact.bin`；网络日志 `artifact-get` = `GET:200`（真实网关 GET，非写请求，非 `blocked-read-only`）。证据 `deep15/02-report-preview.png` 与 `log.json`。
- 下载链接属性：`download=true`、`href` 为同源 artifacts 路径、无 `target`，`aria-label` 含「下载」（`deep8/log.json` `a-download-attrs`）。

### 6. 插件（`first/1440-light/08-plugins.png`、`deep3/00-plugins.png`）
- `任务插件/已导入/技能与工具` 三个 tab 逐一点击；`刷新插件目录`、`input[aria-label=搜索插件]`、4 条 `summary`（code-change、external-publish、ide-review-sync、research 及权限标签）；`导入工作流` 打开后 `dialogs=0`（表现为权限受限提示而非弹窗）。
- `deep3/log.json`：搜索 `code` 后 3 条 summary，展开 code-change 无 disabled 控件；刷新后 `插件目录已更新 4 项`；导入入口提示「此入口仅限同源本机的已认证主人。当前无权访问或服务未开放」，并带 `重新读取`。

### 7. 定时任务/计划（`first/1440-light/09-plans.png`）
- `刷新计划`、`新建计划`、`全部计划/未读/暂停中/归档` 四个过滤、`input[aria-label=搜索计划]`、`重试`。
- `deep3/log.json`：四个过滤与搜索、重试、`新建计划`（dialogs=1、Esc 关闭）均操作；页面持续显示 `定时计划读取失败 未找到对应接口或资源，请确认控制面已更新后重试` + `重试`，对应 `schedules` / `schedules/:id` GET 404。重试后仍为同一失败态。

### 8. 日常/对话（`first/1440-light/07-daily.png`）
- `新建对话`、`重试`、`切换历史对话`、`重新连接`、`textarea[aria-label=输入问题]`、`上传附件`、`发送`。
- `deep3/log.json`：重试、历史切换、新建对话、输入后清空均执行；页面显示 `历史对话读取失败 请检查连接后重试` 与 `对话连接已断开 … 重新连接`，对应 `daily`、`daily/:id`、`daily/:id/stream` GET 404。

### 9. 反馈（`deep3/16-feedback.png`）
- `我的反馈`、`关闭反馈`、截图粘贴/拖放区、`textarea[aria-label=描述]`、`提交反馈`。
- `deep3/log.json`：输入后清空，未提交；`我的反馈` 点击后显示 `暂时无法读取，点击重试 请检查连接后重试，已提交的反馈不会丢失。`（`feedback` GET 404）；关闭焦点返回正确。

### 10. 设置、Worker/Agent/模型/执行器（`first/1440-light/12-settings.png` ~ `16-pane.png`、`deep4/05-executors.png`）
- 左栏 `返回工作区`、`combobox 搜索设置`、四个 `settings-nav-item`（外观/安全与记忆/执行器与模型/工具与技能）；四个 pane 在 5 组视口全部打开（`tour.json` 中 `settings` view 不变）。
- 外观：浅色/深色/跟随系统、轻透/精密/柔瓷、主题选择、在独立窗口打开、安装说明、字体、字号、减少动态效果、提高对比度等 35 个可用控件（`deep4/log.json`）；深色/浅色切换、三个 switch 双向切换均执行；`安装说明` 显示内网入口说明。
- 安全与记忆：`立即暂停`、`删除偏好` 存在但属于真写，未点击。
- 执行器与模型：`刷新模型目录`、`主脑模型` select、`重新检查工作机接入状态`、`目标机器` select、`其他工具与支持情况`、`刷新档案`；4 个执行器（Claude Code / Codex / Pi / Cursor CLI）各自 `启用状态` switch、`配置` 按钮；`节点详情（共 1 台）` 与 `暂停`。`deep4/log.json`：模型选择器、配置 Claude Code 打开与 Esc 关闭、刷新档案、节点相关控件清单；`deep6/log.json`：Worker/模型状态栏入口、`tools-pane-via-selector`、`tools-reload-click`、`tools-private-draft-click`、`tools-import-click` 均执行。
- 工具与技能：`私有草稿`、`导入技能或 MCP`、`重新读取`；`deep6/log.json` 显示 `能力库读取失败 未找到对应接口或资源…重新读取`（`capabilities` GET 404）、私有草稿 `仅本机同源的主人会话可以访问私有草稿。当前无权限或服务未开放。重新读取`、导入技能或 MCP 打开 1 个弹层。
- 搜索设置组合框输入 `模型` 后清空，导航项保持 1 个（`deep4/log.json`）。

### 11. 工作台、引导、检查更新与下载入口
- `Magpie 官方工作台` 进入 `magpie` view，真实 iframe 存在：`deep3/log.json` `workbench-iframe` = `allow-scripts allow-forms allow-same-origin allow-downloads allow-popups`，`GET v1/user/workbench` 403；控制台出现 iframe sandbox 警告。5 组视口均截图（`first/*/10-workbench.png`）。
- 更新/下载入口：`GET v1/user/release-status` 200（13 次），设置头部显示 `更新于 …` 状态文本（`deep4/log.json` `update-settings-trigger`）；rail `[data-rail-update]` 在当前 `release-status` 状态下为 0 个图标（`deep17/log.json`），settings 内 `.pivot-update-trigger` 也不可见（`deep16/log.json` `header-actions` 为空）。因此**检查更新面板、重新检查、取消更新、确认更新、下载进度条未测**——当前真实发布状态不提供可用入口，且 `confirm/cancel/check` 属于真写，禁止有意触发。
- 引导：`deep7/log.json` `onboarding-storage-state` = 0 guide keys，`deep8/log.json` `onboarding-entry` 未出现引导节点；本环境已完成/未展示引导，**首次引导 7 步流程、暂停引导、上一步/跳过/试一试、首任务发送与完整报告未测**（真写/不可达）。
- 独立窗口打开按钮存在但未点击（外部窗口行为），记为未测。

### 12. 空态、禁用、加载、失败、断线恢复、动效与遮挡
- 空态：看板 `暂无待办`、`暂无进行中的任务`、`暂无待处理事项`、离线时 `控制面离线，可先打开对话查看记录`、能力库/计划/日常/反馈/私有草稿的失败与重试态均已实拍（`first/*/01-board.png`、`18-offline.png`、`deep3/*`、`deep6/*`）。
- 禁用：控件扫描 `disabled` 状态为 0（标准 5x19 扫描）；任务抽屉 `发送` 在空输入时 disabled（`deep8/00-task-a.json`）；反馈 `提交反馈` 在输入前未禁用（`deep3/log.json` `submit-disabled-before=false`）但未点击。流程面板 `配置同步失败重试` 按钮可用并执行。
- 加载：`正在载入终端…`、`正在读取报告…`、`读取配置中…` 等组件状态在源码或短时 DOM 中确认；报告预览最终 `ready`（`deep15/preview-content`）。
- 断线：浏览器离线后 `conn=offline`、任务计数归零、出现 `重新连接`，恢复联网后 `conn=ready` 且任务恢复（`first/*/18-offline.png`、`19-online.png`、`deep6/13-reconnect.json`）。
- 动效/遮挡/溢出：5 组标准流程每次扫描 `overflow=0`、`covered/outside/disabled=0`；深度扫描中出现的 `covered`/`outside` 均为预期：抽屉打开时下层背景控件被遮罩/covered，看板横向滚动导致列按钮负 x，设置长页面滚动后控件在视口之外（`outside`），跳转链接在未聚焦时位于 `y=-52`。已在 `deep*/` 各 `*.json` 记录，未见布局粗糙、错位或文字溢出。

## 三、控制台与网络记录（脱敏）
汇总 16 份日志、428 条网络事件：
- 控制台：155 条 404 资源错误、36 条 `net::[redacted]`（离线/重载中断）、9 条 iframe sandbox 警告、9 条 403 资源错误。**无 pageerror、无 React 崩溃/未捕获异常**。
- 主要 GET 状态：`messages`/`snapshot`/`settings`/`stream`/`entry`/`release-status`/`plugins`/`executor-profiles`/`workers`/`artifacts` = 200；`navigation`、`schedules`、`schedules/:id`、`daily`、`daily/:id`、`daily/:id/stream`、`capabilities`、`tasks/:id/walkers`、`feedback`、`executor-profiles` 子项 = 404；`workbench` = 403；离线阶段 `net::[redacted]` 与 `ERR_ABORTED` 属预期。
- 写请求：0 条 `blocked-read-only`；**不得把安全阀的中止记录当作后端异常**（本次无此类记录）。

## 四、证据对照与风险
- 对照：`first/<视口>/tour.json` 的 19 个 `scans` 与同名 `.png` 一一对应；`deep*/log.json` 的每条动作与 `deep*/*.png` / `*.json` 一一对应；`deep15/02-report-preview.png` + `artifact.bin` + `GET:200` 对应报告预览/下载；`first/1440-light/tour.json` 的 `events`/`errors` 对应控制台与网络章节。
- 有风险截图（私有保存，不外发）：
  - `deep3/16-feedback.png`、`deep3/18-feedback-my.png`：反馈弹窗及「暂时无法读取」失败提示。
  - `deep3/06-schedules.png`、`deep3/09-sched-retry.png`、`deep3/10-sched-new.png`：计划页 404 失败态与重试。
  - `deep3/11-daily.png`、`deep3/12-daily-retry.png`：日常/对话连接断开提示。
  - `deep6/06-private-draft.png`、`deep6/05-tools-reload.png`：能力库/私有草稿权限受限提示。
  - `deep2/10-terminal.png`、`deep8/04-terminal-a.png`：终端 `节点状态读取失败 重试`。
  - `deep17/02-equipment.png`、`deep17/03-equipment-retry.png`：`配置同步失败，请重新展开重试`。
  - `first/*/18-offline.png`：离线态（预期，已恢复）。
  - `first/*/10-workbench.png`、`first/*/11-feedback.png`：工作台 iframe 403 与反馈弹窗叠加。
- 环境风险（真实后端/网关能力，不是 `blocked-read-only`）：多个 404 GET 导致计划、日常、反馈、能力库、执行器检测、walkers 等页面长期显示失败/重试态；`GET v1/user/workbench` 403 + iframe `allow-scripts allow-same-origin` 警告；「暂无在线节点」状态栏与执行器档案「检测失败/待接入节点」。这些是**当前真实环境不可达/未开放**，前端以中文失败态 + 重试按钮呈现，无原始错误、地址或凭据泄露，未发现崩溃。

## 五、未测 / 失败项（逐项明确，不按抽查折算通过）
真写或不可达，明确未测：
1. 所有业务写请求：派活发送、追问发送、便签送到 composer、提交反馈、新建/暂停/删除计划、暂停/恢复接收新任务、Worker 启停与暂停、节点启停、模型与偏好保存、删除偏好、执行器配置保存、导入工作流/技能/MCP 实际导入、任务卡动作（优先级、取消、门禁决定、结果动作）、首任务「发送给主脑」/「取消任务」、独立窗口打开。安全阀保证不会误写。
2. 检查更新面板：`重新检查`、`取消更新`、`确认更新`、下载进度条与铁路更新图标——当前 `release-status` 200 但无可用入口（0 个 `[data-rail-update]`），且 action 为 POST。
3. 引导 7 步 Tour/Onboarding 全流程（暂停/上一步/跳过/试一试）与首任务完整报告：本环境 0 个引导存储键、无引导节点；且包含真写。
4. 代码 diff 预览、已核文件列表、关闭改动预览、diff/文件内容切换、文件显示方式：真实 `pivot-check` 任务无 git 快照证据，DOM 无相关控件；禁止 mock。
5. 有真实代码改动的任务、真实 Worker 在线执行中的实时 SSE/时间线推进、门禁待处理/受阻/过期异常按钮：本次真实快照只有已完成只读任务，状态不可达。
6. 完整派活抽屉内的 `下发任务或提问` 文本域、`添加资料或引用任务` 菜单、模型 picker、附件预览：打开的抽屉 DOM 清单未出现这些控件（`deep9/log.json` 记为 absent），未强行触发提交。
7. `在独立窗口打开`（外部窗口）：存在但未点击。
8. 过期/异常态的专门触发（409、租约过期、按钮过期提示）：需要写请求或过期数据，不可达。

操作/脚本失败（已补测或说明）：
- `deep2/machine-operations` 首次点击超时 → `deep17/machine-ops-click` force 点击成功打开 1 个面板。
- `deep4/tools-pane` 首次定位超时 → `deep6/tools-pane-via-selector`、`tools-reload-click`、`tools-private-draft-click`、`tools-import-click` 完成。
- `deep7/report-preview-open` 超时 → `deep15/report-preview-open` 在展开 brief 后成功，含真实 129 B 下载与 GET 200。
- `deep2/update-dialog-actions`、`deep6/update-dialog-buttons`、3 个 `deep5/mobile-filter-choose`：读尚未生成的证据文件报 ENOENT，属脚本顺序问题；更新面板本身在当前状态无入口，移动端筛选由标准流程 `tour.json` 与 `deep5` 其他动作覆盖。
- 后台管理：`o.api('snapshot')` 仅 GET 真实；未提交/推送、未改源码、未发消息/派单、未改持久配置、未做外部通信。

## 六、发布结论

**可发布（针对本版本前端静态包 `index-DVanq6DX.js` 的只读验收范围）：是，但有明确边界。**

理由：5 组视口（含 1440x900、820、390x844、320px、明暗主题）标准流程 17/17 通过，19 张/组实拍，360 项独立交互 352 项成功；全部工作侧栏/底栏、菜单、过滤、布局、搜索快捷键、便签、派活输入取消、任务卡详情/流程/时间线/报告预览/安全下载、插件工具、日常、反馈、计划、设置全页、Worker/Agent/模型/执行器、工作台、断线恢复、键盘焦点返回、空态/禁用/加载/失败态均实际操作；无横向溢出、无 covered/outside 布局异常、无粗糙错位、无 pageerror/React 崩溃；真实 heartbeat 与真实 GET 均核对，脱敏合规。

边界：当前真实环境的多个 404/403 后端能力不可用，页面以清晰的失败态和重试入口呈现，属于环境限制而非前端缺陷；所有真写流程、更新面板、引导、代码 diff 及过期异常态按上节逐项列为未测，不能以抽查通过折算。若发布要求覆盖这些真写/后台能力，需在允许写操作且相应后端接口可用的独立验收中补齐，本报告不把它们计为通过。

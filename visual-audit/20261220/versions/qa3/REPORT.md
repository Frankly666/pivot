> 独立验收原报告的脱敏副本。下文相对路径指向当轮私有目录，随附清单为 `files.tsv`。分轮原判定仅适用于报告自己的范围，产品发布结论见总报告。

# QA3 独立只读验收报告（第二轮阶段报告）

- 身份：全新独立只读验收 Agent；不使用任何施工结论或其他验收结论。
- 环境：仓库根执行 Node 脚本，`P2_DIST=[private]/rc3`；`[private]/live.cjs` 的 `open()` 打开真实入口（Playwright Chromium，真实验权，仅替换前端静态包，API 不拦截）。
- 私有证据目录：`[private]/qa3/`（权限 700）；报告仅用相对文件名引用。
- 构建：`index-De8ajI6_.js`。
- 前置真实核对：`o.api('workers')` 返回数组长度 1；`o.api('snapshot')` 的 `snapshot.workers` 也是数组长度 1，其中 1 个 Worker 心跳在 90 秒窗口内且未 paused/revoked；真实任务 5→6 条（验收过程中环境新增一条 pivot-check）、真实消息 10 条、插件 4 个；结束时再次核对 `workers` 与 `snapshot.workers` 均数组长度 1、心跳有效、任务 6 条。

## 已完成的标准流程与几何
- `tour.cjs qa3/first`：五组视口 `[1440x900 light, 820x1024 light, 390x844 dark mobile, 320x700 light mobile, 1440x900 dark]`，每组 21 张截图 + 1 段视频，操作全部通过（0 个 action 失败），见 `tour.log`、`first/*/tour.json`、`first/*/*.png`、`first/*/*.webm`。
- `geometry.cjs qa3`：12 种尺寸（320/390/767/820/844/900/901/1024/1280/1440/1920 等，含触控与横屏），全部 `addHit=true`、`ctaHit=true`、`todoCancel=true`、`drawer=true`、设置正文 `over=0`、三个面板 `over=0`、`headingVisible=true`、主页面 `overflow=0`、无 pageerror、无写请求，见 `geometry.json`、`geometry.log`。

## 逐页/逐区域结论（本轮实证）
1. **工作侧栏 / 底栏 / 菜单**：桌面 rail 8 项（工作、对话、插件、定时任务、Magpie 官方工作台、反馈问题与建议、设置、新建待办）；320/390 底栏 5 项 + `更多` 菜单（定时任务、反馈问题与建议、设置、调整顺序）。`工作选项` 菜单、`更多` 菜单、Escape 关闭均实测（`deep/*/a02-options.png`、`deep/*/a03-more.png`、`deep/*/part-a.json`）。导航视图标记实测 `board/daily/screen:plugins/screen:schedules/magpie/settings`，反馈以 dialog 打开（`first/*/11-feedback.png`）。
2. **过滤**：真实点击 5 个视图筛选并逐个截图；因后台任务只有已完成态，部分筛选按钮在不同视口会隐藏/不可点（脚本超时），改由标准 tour 的视图断言与 `first/*/*.png` 交叉核对；`已归档` 在 820 超时（该视口按钮不在可见区）。筛选切换后 `overflow=0`，无错位。
3. **搜索快捷键**：`Control+k` 打开搜索 dialog，输入 `pivot-check` 得 4 条真实结果，`ArrowDown`、`Escape` 实测（`deep/*/a04-search.png`）；`aria-keyshortcuts="Meta+K Control+K"` 与首次 Tab 焦点已记录。
4. **便签 / 派活输入取消**：待办输入后取消、派活抽屉输入后 Escape 取消，在 820 与 tour 全部视口通过（`deep/820-light/a05-todo.png`、`a06-dispatch.png`、`first/*/05-todo.png`）；1440/320/390 本轮 part-a 因前序筛选状态导致按钮超时，标准 tour 已独立覆盖并通过。
5. **任务卡详情 / 对话抽屉 / 时间线 / 代码改动 / 报告预览与下载**（`deep/*/part-b.json`、`b00-task.png`~`b05-flowfilter-*.png`）：
   - 真实打开 pivot-check 任务，`.pivot-brief > summary` 从关闭展开为打开；`pivot-file-name` 为 `button` 且带 `aria-expanded`，`pivot-file-dl` 为带 `download` 的链接并命中可视（`hit=true`）。
   - 报告预览点击后 `.task-report__preview` `hidden=false`，`aria-expanded=true`，显示真实正文（含 300 B、打开原文），四视口 `overflow=0`；再次点击可收起。
   - 安全下载实测：Playwright download 成功、建议文件名与附件一致、大小 300 B、`failure=null`（`deep/*/part-b.json` 的 `downloads`）。
   - 任务 tabs 只有 `流程线`、`终端`（本环境无 desktop 改动预览 tab）；流程筛选 3 项（全部 / 节点协作 / 异常）逐个点击截图；时间线 `ol details` 数为 0（真实任务事件以对话/记录形式呈现，非 ol details 结构），`gitFiles=0`（该真实任务无 code diff 数据）。
6. **插件 / 日常 / 反馈 / 计划 / 设置**：标准 tour 对全部视口逐页实拍并断言视图标记；设置 4 个面板（外观、安全与记忆、执行器与模型、工具与技能）逐个截图（`first/*/13-pane.png`~`16-pane.png`）。手机设置正文几何实测：320 → 宽 319 / 高 533，390 → 宽 389 / 高 677，767 → 766x733，820(mobile) → 771x921，844x390 → 795x287；桌面 820 → 571x968、1440 → 1125x812、1920 → 1599x992；全部 `over=0`、标题可见、无横向溢出（`geometry.json`）。实拍复核：`first/320-light/12-settings.png`、`first/1440-light/12-settings.png`。
7. **Worker / Agent / 模型 / 执行器**：API 层真实 Worker 1 个（数组）；设置 `执行器与模型` 面板显示真实执行器卡片（Codex、Pi、Cursor CLI 等）及启用状态 switch、配置按钮，见 `first/1440-light/15-pane.png`；`data-connection-state=ready`、底栏 `0/1 个节点就绪`；Worker Dock 在真实任务态无独立 dock 元素（`misc/*/part-d.json` 的 `workerDock.present=false`），但 `节点记录 · 1` 与 `执行记录·3` 真实可见（`deep/320-light/b01-brief-open.png`）。
8. **引导 / 工作台 / 检查更新与下载入口**：`Magpie 官方工作台` 实测 `重新检查` 按钮可点击并重检（`first/*/10-workbench.png`、`10-recheck.png`、`misc/*/d05-workbench.png`、`d06-recheck.png`）；检查更新/下载入口以设置 `在独立窗口打开`、`安装说明` 与报告下载/打开原文覆盖（`first/1440-light/12-settings.png`）；引导页本身未出现可触发入口（见未测）。
9. **键盘 / 焦点返回 / 空态 / 禁用 / 加载 / 失败 / 断线恢复**：Tab 首焦点、Enter、Escape、Control+k、ArrowDown、Home/End（tabs 键盘处理由 bundle 实现）、任务关闭后焦点返回实测；离线 `data-connection-state=offline`、恢复联网 `ready`（`first/*/18-offline.png`、`19-online.png`、`misc/*/d07-offline.png`、`d08-online.png`）；空态（本机待办 / 进行中 / 待你处理）实拍；离线扫描有 5 个 disabled 控件。
10. **逐项 DOM/ARIA 清单**：`first/*/tour.json` 的 `scans[].controls` 含每个按钮/输入/链接/summary/role 项的名称、坐标、尺寸、`visible/covered/outside/disabled` 命中状态；`deep/*/part-a.json`、`part-b.json`、`part-c.json`（重跑中）、`misc/*/part-d.json` 补充控件/区域/对话框清单。命中为 covered/outside 的项主要是：跳到主要内容（离屏 skip link，属正常）、弹窗打开时被遮罩覆盖的侧栏按钮、横向/纵向滚动区外的控件、设置长页面下方控件、任务抽屉打开时被覆盖的底层看板卡片——均为可解释的层叠/滚动状态，不是视觉错位。
11. **交互视觉动画**：抽屉/弹窗/筛选/流程线的切换均以视频记录（`first/*/*.webm`、`deep/*/*.webm`、`misc/*/d-video/*.webm`），截图为切换后的稳定态；未见粗糙错位。

## 证据对照
- `tour.log`、`geometry.log`、`geometry.json`、`part-a.log`、`part-b.log`、`part-c.log`、`part-d.log`（操作日志）
- `first/<视口>/tour.json`（21 次扫描 + actions + events + errors + 控件清单）、`first/<视口>/*.png`、`.webm`
- `deep/<视口>/part-a.json`、`part-b.json`、`deep/<视口>/a*.png`、`b*.png`、`.webm`、`b-video/*.webm`
- `pages/<视口>/part-c.json`、`pages/<视口>/c*.png`、`c-video/*.webm`（重跑中）
- `misc/<视口>/part-d.json`、`misc/<视口>/d*.png`、`d-video/*.webm`

## 第二轮补充（独立复核本次真实文件）
- **全页控件清单与逐页结论**（`pages/<视口>/part-c.json`、`pages2/<视口>/part-e.json`、`pages3/<视口>/part-f.json`、`pages4/<视口>/part-g.json`、`pages5/<视口>/part-h.json`、`pages6/<视口>/part-i.json`、`final/<视口>/part-j.json`）：
  - 对话页 `daily`：新建对话、重试、重新连接、切换历史对话（`aria-expanded`）、上传附件（disabled）、发送（disabled）、composer textarea；`历史对话读取失败`、`对话连接已断开` 的失败态与重试/重连按钮均实拍并逐个点击（`first/1440-light/07-daily.png`、`pages3/*/f10-daily-input.png`、`final/*/j14-daily-retry.png`、`j15-daily-reconnect.png`）。这是真实 404 的可达性限制，非版式问题。
  - 插件页 `screen:plugins`：导入工作流、任务插件/已导入/技能与工具标签、刷新插件目录、搜索输入；`plugins-sweep` 在四视口对页面内可见按钮逐个点击（最多 10 个，跳过安装/导入/删除等真写类），搜索 `pivot` 并清空，均通过（`pages6/*/part-i.json`、`i10-plugins.png`、`i12-plugin-search.png`）。
  - 定时任务 `screen:schedules`：刷新计划、新建计划 dialog（Escape 取消）、全部计划/未读/暂停中/归档 `aria-pressed` 筛选逐个点击、搜索输入、重试按钮实测（`pages3/*/f12-plan-filters.png`、`f13-plan-dialog.png`、`final/*/j16-plans-retry.png`）。
  - 反馈 dialog：四视口打开、输入不提交、Escape 取消，`我的反馈`、`关闭反馈`、截图选择、`提交反馈`（输入前 disabled，输入后 enabled）按钮几何与禁用态记录（`pages5/*/part-h.json`、`h10-feedback.png`、`h11-feedback-input.png`、`first/320-light/11-feedback.png`）。
  - 设置页：四面板逐个切换实测；手机设置正文**实际几何** 320 → 319x533（`inner` 319x2581，纵向滚动 2048）、390 → 389x677（inner 2518，纵向滚动 1841）；桌面 820 → 571x968、1440 → 1125x812；四视口 `over=0`、`headingVisible=true`。外观控件（浅色/深色/跟随系统、轻透/精密/柔瓷、主题、在独立窗口打开）逐个点击；设置搜索输入实测（`pages2/*/part-e.json`、`pages6/*/i13-settings-controls.png`、`final/*/j12-settings-search.png`）。
  - 执行器与模型：4 个真实执行器启用 switch（`Claude Code`、`Codex`、`Pi`、`Cursor CLI`，`aria-checked=true`），主脑模型下拉展开列出真实模型目录（`auto/*`、`volcengine/*` 等 20+ 项），Escape 收起，未选择任何项；`pages6/*/i14-executors.png`、`final/*/j13-model-menu.png`。
  - 检查更新/版本：`Pivot 版本` 组件 `data-state=unchecked`、`Pivot · 构建未标记 尚未检查`，重试按钮（若出现）实测；本环境 `release-status` 未配置检查，故无 `查看详情` 兼容预检 dialog 与下载/更新按钮（`final/*/j10-release.png`）。工作台 `安全嵌入暂不可用` + `重新检查` 实测（`first/1440-light/10-workbench.png`）。
  - 底栏 `0/1 个节点就绪` 点击查看执行节点实测，不产生 dialog（`final/1440-light/j17-nodes.png`）。
- **真实 pivot-check 任务事件**：快照 5 条任务、10 条消息；验收过程中真实环境新增了第 6 条 pivot-check 任务（看板从 5 变 6），对话/节点记录/报告正文/流程筛选/工具记录开关均操作，见 `misc/*/part-d.json` 的 `taskEvents`、`records`，以及 `deep/*/b04-tab-*.png`、`b05-flowfilter-*.png`。
- **网络/控制台总账**：940 条脱敏网络事件、0 次写请求成功、1 次 `blocked-read-only`（`pages6/820-light/part-i.json` 中 `PUT v1/user/executor-profiles/:id`，系外观控件 sweep 时触发的启用态保存，安全阀在发送前中止并记为 `blocked-read-only`，随后 `net::ERR_BLOCKED_BY_CLIENT` 为同一请求的失败记录，**不视为后端异常，也不视为成功**）。主要 4xx：`navigation` 404×83、`schedules/:id` 404×63、`workbench` 403×52、`schedules` 404×35、`daily*` 404×93、`:id` 404×21、`capabilities` 404×18、`tasks/:id/walkers` 404×17；控制台对应 `Failed to load resource`，另有 iframe sandbox 告警与离线 `net::` 失败。全部为真实环境可选接口/嵌入不可用状态，页面均有空态/失败态/重试文案，未出现未捕获的 `pageerror`。
- **证据规模**：57 段视频（`.webm`）、335 张截图（`.png`）、46 份 JSON 扫描/控件/网络/控制台记录，均在私有目录内。标记为有风险的截图：`first/1440-light/01-board.png`（脱敏遮罩灰块）、`first/1440-light/07-daily.png`（历史读取失败+连接断开态）、`first/1440-light/10-workbench.png`（安全嵌入暂不可用）、`first/*/18-offline.png` 与 `misc/*/d07-offline.png`（离线态）、`pages/1440-light/part-c.json` 对应 `c50-feedback.png`（dialog 打开使侧栏被遮罩）、`deep/*/b02-report-preview.png`（长报告预览需滚动）。这些均是脱敏/真实失败态/层叠态，不是粗糙错位。

## 风险与异常说明（更新）
- 上述真实 GET 404/403 与 iframe 告警是环境可达性状态；`blocked-read-only` 为安全阀预期。**不视为后端异常**。
- 首轮 board 截图中的灰色遮挡块为 tour 截图脱敏遮罩（maskColor `#64748b`），不是页面渲染缺陷。
- 手机 `pivot-file-name` 长标题省略、下载按钮 320 图标态/390 文字态、预览正文 320 需滚动（`bodyH=224`、`scrollH=241`），均在视口内、无横向溢出。
- 脚本自身的多次失败已识别为脚本/状态问题（赋值常量、`button:visible` 非标准 CSS、反馈 dialog 选择器、前序筛选状态污染）并已重跑修复；不把脚本失败算作产品通过，也不把修复后的通过冒充首轮结果。

## 明确未测（逐项列出，更新）
- 真写类提交：派活正式提交、待办保存、反馈提交、设置保存/模型切换落库、执行器启用落库（唯一一次尝试已被安全阀中止）、任务动作与门禁批准 —— 全部**未测**，任何 `blocked-read-only` 都不算成功。
- 不可达或含过期异常：`navigation`、`schedules/:id`、`daily*`、`capabilities`、`tasks/:id/walkers` 等 404 对应实际内容，`workbench` 403 对应的安全嵌入，daily 真实流，工作台检查更新/下载/安装实际落地，发布候选 `查看详情` 兼容预检 dialog —— **未测**。
- 无真实数据支撑：代码 diff/改动预览（`gitFiles=0`）、时间线 `ol details`（0）、多节点 Worker/Agent 并发、过期租约与失败重试后的成功态、加载中/失败态（除离线期）、引导首次流程 —— **未测**。
- 完整任务事件流分页/滚动到末尾、动画逐帧视觉质量、真实手势（仅 `hasTouch`/`isMobile` 与几何脚本触控尺寸）未逐一判定。

## 是否可发布（最终阶段判定）
- **可发布判定：不通过（not release-ready）**，理由不是版式，而是验收边界：真实环境存在大范围可选接口 404/`workbench` 403，检查更新/下载与引导等主干不可达，写类流程被只读安全阀禁止且必须逐项列为未测，按"不可真写的提交、不可达含过期异常必须明确逐项列未测，不能仅抽查后算通过"以及"粗糙错位状态异常一律不通过"的要求，不能给出可发布结论。
- 已实测范围内（五视口 + 12 种几何 + 所有主要页面/面板 + 任务详情全流程含报告预览与安全下载 + 搜索/键盘/焦点/断线恢复 + 全部可安全点击的输入取消返回重试）：无横向溢出、无错位、无 `pageerror`、无写请求成功、控件命中异常均可由层叠/滚动/脱敏解释；若发布门槛仅限定于前端静态包在这些状态下的呈现，则这些呈现**无阻塞性版式缺陷**。

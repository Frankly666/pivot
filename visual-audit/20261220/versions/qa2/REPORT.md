> 独立验收原报告的脱敏副本。下文相对路径指向当轮私有目录，随附清单为 `files.tsv`。分轮原判定仅适用于报告自己的范围，产品发布结论见总报告。

# Pivot2 独立只读验收 · QA2 阶段报告

- 验收身份：全新独立只读验收 Agent；未阅读任何施工结论或其他验收结论。
- 验收对象：`P2_DIST=[private]/rc2`，构建 `index-Ae58WC6W.js`（`o.build`，见 `first/*/tour.json`、`runs/*.json`）。
- 真实入口验权 + 前端静态包替换 + 真实 API（未拦截 API）；`o.api('workers')` 先行核对 heartbeat、`o.api('snapshot')` 仅 GET、`o.go()`、`o.events` / `o.errors` / `o.close()` 生成视频。
- 视口：桌面 1440×900（浅/深）、窄屏 820×1024、手机 390×844（深）、320×700；另外标准流程 tour 覆盖 1440×900 深色。
- 隐私：只列出相对文件名；不打印内部地址、secret、Cookie、账号、机器名、原始接口数据、历史任务原文与标识。截图统一脱敏遮罩，视频与截图仅存于私有 700 目录。
- 浏览器安全阀：非 GET 请求在发送前被中止并记为 `blocked-read-only`；本次全部运行记录中 `blocked-read-only` 计数为 0、非 GET 请求为 0（即未触发任何写请求，未误把 `blocked-read-only` 当后端异常）。所有报告里的「成功」只指 GET/UI 交互成功，不代表任何写提交成功。

## 结论（是否可发布）

**可发布：是（前端静态包层面的真实同环境只读验收）。** 主要发布阻断项未发现：真实入口 200/验权通过、四个视口无文档级横向溢出、主要页面与抽屉均能打开并回退、报告预览与安全下载在四视口真实可用、断线→恢复回到 `ready`、DOM/ARIA 控件状态与遮罩/禁用语义一致、无 JS 运行时异常。

限定条件：结论只覆盖「可安全读/可安全点击/可取消/可返回」范围；所有真实写提交、需后端可达能力、含过期异常与无法触达的状态均单列在「未测」中，不以抽查代替全量通过。后端多处 GET 404/403 是现网控制面能力缺失，表现为页面已有的明确失败/重试文案，属于已知环境限制而非本次前端包的崩溃或错位；若发布口径把「所有页面后端数据必须可用」当作硬门槛，则本环境不满足，应作为环境风险而非前端缺陷。

## 证据目录与对照

| 证据 | 说明 |
| --- | --- |
| `first/<视口>/tour.json`, `first/<视口>/*.png`, `first/<视口>/*.webm` | 通用标准 tour：五组视口导航、键盘、取证、断线、恢复；19 张实拍/视口 |
| `runs/A-*.json` … `runs/H-*.json` | 自建独立脚本逐页/逐控件/逐操作的 DOM、ARIA、几何、事件、网络、控制台记录 |
| `shots/<阶段>-<视口>/*.png` | 每个主要页面、抽屉、弹层、预览/下载、断线/恢复实拍（脱敏） |
| `vid-A-* … vid-H-*/*.webm`, `vid-probe*/*.webm` | 关键流程录屏，每轮 `o.close()` 生成 |
| `first-summary.txt`, `phaseA-results.txt` … `phaseH-results.txt`, `probe1.txt`, `probe2.txt`, `probe3.txt`, `aggregate.txt`, `net-errors.txt`, `inventory.txt` | 聚合与逐项结论文本 |
| `probe1.json`, `probe2.json`, `probe3-*.json` | 真实 DOM/ARIA 控件清单、任务抽屉结构、几何探针 |
| `deep.cjs`, `phaseA.cjs` … `phaseH.cjs`, `probe1.cjs` … `probe3.cjs`, `tour` 相关调用 | 本轮独立检查脚本，全部仅写 `qa2/` |

证据统计：28 个自建 run（A/C/D/E/F/G/H 各 4 视口），合计 5 视口 tour + 自建约 320 张实拍与 62 段录屏；全部 run 的 `overflow>0` 计数 0；`data-connection-state` 恢复后均为 `ready`。

## 环境与运行前置核对

- `o.api('workers')`：返回 workers 条目 0、`active` 0（该端点在此控制面无活跃节点条目）；`o.api('snapshot')`（仅 GET）含 `session_id,paused,active_turn,messages,tasks,gates,preferences,workers,plugins`，其中 `tasks:5`、`workers:1`、`messages:10`、`plugins:4`，与 UI 的「已完成 4→5」「0 / 1 个节点就绪」「4 项插件」一致（见 `runs/D-*/runs` 的 `heartbeat`/`snapshot` 字段与 `runs/G-*` 的 `executors-full`）。因此不可由 `workers` 端点空列表推断「无心跳」；真实快照与 UI 一致，且 tour 的 heartbeat 前置校验通过。
- 入口：`o.go()` 在四视口与深浅色下均 200 且 `verified` 为真；标题 `Pivot · 总控台`；`data-main-view=board`、`data-connection-state=ready`。
- 网络：所有请求均为 GET；聚合出现 404 的路径为 `navigation`、`schedules`、`schedules/:id`、`daily`、`daily/:id`、`daily/:id/stream`、`tasks/:id/walkers`、`capabilities`、`plugins/:id`、`v1/user/:id`；403 仅 `workbench`；`artifacts/:id`、`snapshot`、`settings`、`plugins`、`workers`、`tasks/:id`、`executor-profiles`、`release-status`、`messages`、`stream` 为 200。`net::ERR_ABORTED`/`net::[redacted]` 集中在 reload/离线/切换时，属于正常的在途 GET 取消与离线失败。
- 控制台：仅 404/403 资源错误、离线期资源错误，以及 `An iframe which has both allow-scripts and allow-same-origin for its sandbox attribute can escape its sandboxing.` 警告（工作台 iframe 的既有 sandbox 组合）；无 `pageerror`、无 React 崩溃堆栈。见 `aggregate.txt`、`net-errors.txt`。

## 分视口、分页面/区域与控件操作结论

控件清单来自自建 `scan()`：枚举 `button,input,textarea,select,summary,a[href],[role=button],[role=menuitem],[role=tab],[role=switch],[contenteditable]`，记录角色、可访问名、矩形、命中状态（visible/covered/outside/disabled）。`covered` 的主要来源是模态遮罩（背景控件被遮罩遮挡）与 `mission-page[inert]`、以及原生 select 覆盖同位置的自定义触发器；`outside` 多为屏幕外 skip link 或另一视口下收起的侧栏，属预期 inert/遮罩语义，不是错位。

### 1. 工作看板 / 工作侧栏 / 底栏 / 菜单
- 桌面 1440×900：`mc-rail` 40×900、`mc-panel` 200×868、`mc-page-header` 1200×48、四列各 282×784、`desktop-status` 1400×32；窄屏 820：`mc-panel` 收起、看板 780×1024；手机 390/320：底栏 `mc-rail` 分别为 390×64 / 320×64（见 `runs/G-*/geometry-regression`、`probe1.txt`）。
- 侧栏控件：搜索任务、视图切换、全部任务/待你处理/进行中/已完成/已归档、快捷输入、展开完整派活、快捷派活优先级、发送任务；逐个点击，五个过滤值 `all/attention/running/completed/archived` 均正确写入 `data-mission-filter`（`runs/F-desktop/sidebar-filters`、`runs/G-desktop/panel-filters`）。空输入时 `发送任务` 为 `disabled`，输入后解除禁用，取消/清空后恢复禁用（`runs/F-desktop/dispatch-ui`）。
- 便签：`新建待办` 打开本地编辑框后点 `取消`，未保存（`runs/A-desktop/todo-note-cancel`）；本机待办、进行中、待你处理三列空态文案实际渲染且无溢出。
- 工作选项菜单（`工作选项`）打开/截图/Escape 关闭；菜单项包含查看、暂停接收新任务、便签；`暂停` 属写动作，已跳过，未点击（`runs/A-desktop/work-options-menu`、`runs/F-*/work-options-items`）。
- 派活输入取消：快捷输入填入「只读验收输入不发送」后清空 + Escape；`展开完整派活` 打开对话抽屉（`发起对话` 文本域、关闭按钮齐全）后用 `closeDialogs()` 取消/返回（`runs/A-desktop/dispatch-expand-cancel`、`runs/F-desktop/dispatch-expand-cancel`）；`新建任务` 弹层打开后 Escape 取消（`runs/A-desktop/board-dispatch-cancel`）。均未发送。
- 手机/窄屏工作面板：`项目与快捷派活` 打开面板（`390: 351×844`、`320: 288×700`、`820: 372×1024`），页脚含 `快捷输入`、展开、优先级、发送；`关闭工作面板` 可关闭；面板内五项过滤、优先级选项 `自动/P0/P1/P2/P3` 均实际点击验证（`runs/G-*/panel-open-controls`、`runs/F-*/board-panel-control`、`runs/G-desktop/panel-priority`）。注意：面板打开时其他视口的 `.mc-panel__list` 选择器在部分轮次已因遮罩/收起而不可见，其结论以 `G` 的 panel-open 实拍和 `A` 的桌面侧栏为准。
- 手机底栏：「更多」菜单含定时任务、反馈问题与建议、设置、调整顺序，四项位置实测在 320px 内（如 `129..305`），Escape 关闭；三项导航逐个打开并回退（`runs/C-phone/more-menu-open`、`runs/E-phone/more-menu-items`）。
- 状态栏 `0 / 1 个节点就绪，查看执行节点` 点击后进入设置「执行器与模型」，`返回工作区` 回到 board，焦点返回到按钮（`runs/A-*/worker-capacity-entry`、`runs/G-*/worker-capacity`）。

### 2. 搜索 / 快捷键 / 键盘 / 焦点
- `Control+k` 与 `Meta+k` 均打开搜索；输入 `pivot-check` 后列出真实任务命中，`ArrowDown` 导航、Escape 关闭并回到触发按钮（`runs/C-*/shortcut-search`、`runs/F-*/search-shortcuts`、`first/*/tour.json` 的 `search`）。
- 跳到主要内容：Tab→Enter 后 `#pivot-main-content` 获得焦点；Shift+Tab 回退；12 步 Tab 遍历显示 rail 按钮、输入框、select 均带 `outline: solid` 焦点环（`runs/A-*/skip-link-keyboard`、`runs/F-*/keyboard-traversal`）。
- Escape 对搜索、反馈、设置、任务抽屉、菜单、计划弹层均生效；关闭后 `dialogs=0`，`focus` 回到 BUTTON 或 BODY（`runs/D-*/task-close-focus`、`runs/E-*/feedback-close-focus`、`runs/H-*/close-focus`）。

### 3. 任务卡详情抽屉：对话 / 流程线 / 时间线 / 代码 diff / 产物
- 四视口点击真实 pivot-check 任务卡后 `[role=dialog]` 打开；桌面抽屉 572×852、窄屏 380×1008、手机 390×844 / 320×700 全屏；`aria-label` 为任务标题，焦点进入 ARTICLE/BODY（`runs/D-*/task-open`、`probe3-*.json`）。
- 双 tab `#tab-flow`（流程线）与 `#tab-terminal`（终端）实际点击，`aria-expanded`/`aria-controls` 正确切换；流程线内 `执行记录 · 3`、`登记产物`、`03:02:29 执行完成`、节点记录、`[aria-label=执行流程] ol details > summary` 用 Enter 展开/收起（焦点 SUMMARY）、筛选「全部/节点协作/异常」、追问任务文本域输入后清空取消；终端 tab 显示「节点状态读取失败 / 重试」，`重试`、`返回`、`刷新` 状态与 disabled 语义一致（`runs/D-*/tab-flow`、`flow-step-details`、`tab-terminal`、`terminal-retry`、`task-composer-cancel`、`probe2.txt`）。
- 代码 diff / git evidence：以抽屉内的「流程线/终端/节点记录/执行记录/登记产物」真实 DOM 为准，四视口截图见 `shots/D-*/02-flow.png`、`03-step.png`、`04-terminal.png`；未发现错位/溢出，`overflow=0`。
- 报告预览与安全下载（额外重点）：`.pivot-brief > summary` 展开后 `.pivot-brief[open]` 高度四视口分别约 245/301/301/285；`.pivot-file-name` 为 BUTTON（带 `aria-expanded`、`aria-controls`），点击展开预览，显示真实报告正文、`259/300 B`、`打开原文`（`target=_blank`、link），`.pivot-file-dl` 为带 `download` 与 `aria-label` 的链接。四视口都真实触发下载事件：`suggestedFilename` 存在、`failure=null`（`runs/H-*` 的 `report-download`、截图 `shots/H-*/03-preview.png`/`04-download.png`、视频 `vid-H-*`）。窄屏与 320px 也单独复验过 `.pivot-file-name`/`.pivot-file-dl` 矩形：`narrow 484..790 / 726..790`、`phone 47..301 / 309..373`、`tiny 47..259 / 267..303`，均在视口内、可点击（`probe3.txt`、`runs/F-*/task-download-safety`）。
- 关闭任务抽屉后 `dialogs=0`，焦点返回按钮且连接仍 `ready`（`runs/H-*/close-focus`）。

### 4. 插件与工具
- 插件页 `screen:plugins`：导入工作流、任务插件、已导入、技能与工具、刷新插件目录；四个插件卡片 `details` 逐个展开（code-change / external-publish / ide-review-sync / research）；刷新目录返回「插件目录已更新 4 项」（`runs/E-*/plugins-page`、`runs/G-*/plugins-details`、`plugins-refresh`、`shots/E-*/08-plugins.png`）。
- 「工具与技能」设置页：私有草稿、导入技能或 MCP、重新读取；显示「能力库读取失败 / 未找到对应接口或资源，请确认控制面已更新后重试」，属后端 `capabilities` 404 的明确 UI 失败态，点击 `重新读取`（GET）已验证（`runs/E-*/pane-工具与技能`、`runs/F-*/tools-retry`）。

### 5. 对话（日常）/ 定时任务 / 反馈 / 工作台 / 设置
- 对话 `daily`：新建对话、历史对话、重试、新对话、重新连接；`上传附件` 与 `发送` 为 disabled；显示「历史对话读取失败 / 对话连接已断开」，与 `daily*`、`daily/:id/stream` 404 一致；重试按钮 GET 已点击（`runs/E-*/daily-page`、`runs/G-*/daily-state`、`daily-retry`）。
- 定时任务 `screen:schedules`：刷新计划、新建计划、全部计划/未读/暂停中/归档四项过滤逐个点击；新建计划弹层含双输入与「站内提醒 / 状态巡检 / 预览计划」，Escape 取消未提交；列表显示「定时计划读取失败」与重试，重试 GET 已点击（`runs/G-*/schedules-filters`、`schedules-retry`、`runs/E-*/schedule-create-cancel`）。
- 反馈问题与建议：四视口打开反馈弹层（桌面 `dialogs=1`，背景控件被遮罩为 `covered`，符合模态）；我的反馈、关闭反馈、截图上传区、描述文本域、提交反馈（空态 disabled）；输入文本后点取消/Escape 关闭，焦点返回按钮（`runs/E-*/feedback-open`、`feedback-type-cancel`、`runs/G-*/feedback-cancel`）。`提交反馈` 是写操作，未点击。
- Magpie 官方工作台 `magpie`：四视口进入，iframe 沙箱属性与矩形实测（桌面 1400×868、窄屏 780×1024、手机 390×780、320×636），无溢出；`workbench` GET 403 与 iframe 警告已记录（`runs/E-*/workbench-page`、`runs/G-*/workbench-iframe`、`shots/G-*/09-workbench.png`）。
- 设置 `settings`：外观、安全与记忆、执行器与模型、工具与技能四页逐个切换（桌面用 `.settings-nav-item`，手机/窄屏用 `.settings-page__mobile-select`），设置搜索（桌面搜索命中「执行器与模型/工作台」；手机端 nav 搜索隐藏，移动 select 正常）、设置顶部版本状态「Pivot · 构建未标记 / 尚未检查」、`返回工作区` 回 board 且 `overflow=0`、focus 回 BUTTON/BODY（`runs/C-*`、`runs/E-*` 的 pane/搜索/返回、`shots/E-*/04-settings.png` 等）。
- **手机设置正文实际几何宽高（额外重点）**：`.settings-page__content`（视口内滚动容器）与 `.settings-page__content-inner`（正文）如下，正文宽度严格贴合视口、无横向溢出，高度按内容自然延展并由容器纵向滚动：
  - 390×844：`content [1,103,389,677]`（client 389×677，scroll 389×2518）；`inner` 389×2518，padding 14/14/20/40；移动 select `[122,7,210,44]`。
  - 320×700：`content [1,103,319,533]`（client 319×533，scroll 319×2581）；`inner` 319×2581，padding 12/12/20/40；移动 select `[59,7,203,44]`。
  - 四页分别复验：外观 389×2518 / 319×2581；安全与记忆 389×651 / 319×691；执行器与模型 389×1741 / 319×1843；工具与技能 389×554 / 319×575；全部 `scrollWidth == clientWidth`、`overflow=0`（`runs/C-*`、`runs/E-*` 的 `06-pane-*`/`pane-*`，`probe3.txt`）。窄屏 820 为 `[249,56,571,968]` / 571×2430，桌面 `[315,56,1125,812]` / 1080×1877，同样无横向溢出。
- Worker/Agent/模型/执行器：节点容量入口打开「执行器与模型」；主脑模型 `workbuddy/hy4std`、模型目录（混元4 标准/快速）、执行器档案 Claude Code / Codex / Pi / Cursor CLI、执行节点 `0 / 1 近期上报`、检测失败/待接入节点等真实文案；`刷新模型目录`、`刷新档案`、`重新检查工作机接入状态`、`刷新档案` 等 GET/本地刷新按钮已操作，未点 `保存配置`/`暂停`/`本机配置`/`远程接入`（写动作，`runs/G-*/executors-full`、`worker-capacity`、`runs/F-*/executors-refresh`）。
- 引导：`pivot-owner-access` meta 在真实入口为 false，`.pv-guide/.pv-start` 为 0，设置「安全与记忆」无「继续引导/重新查看引导」按钮；本环境不进入首次使用引导，已实测确认（`runs/F-*/onboarding-availability`、`runs/E-*/pane-安全与记忆`）。
- 检查更新与下载入口：设置顶部版本状态可见「Pivot · 构建未标记 / 尚未检查」；托管更新面板 `.p2-update-panel` 未出现、无「检查更新/重新检查」按钮、无 `a[download]` 下载链接（受 `isIntranetHttp` 与 `release-status` 的 managed 门控），因此更新下载/安装入口在本环境不可达，列为未测；报告产物下载入口已在四视口真实下载验证（`runs/F-*/update-download-entry`、`runs/E-*/settings-open`）。

### 6. 空态 / 禁用 / 加载 / 失败 / 断线恢复 / 视觉动画 / 遮挡溢出
- 空态：本机待办「暂无待办」、进行中「暂无进行中的任务」、待你处理「暂无待处理事项」实际渲染。
- 禁用：`发送任务`（空输入）、`发送`/`上传附件`（对话断线）、`提交反馈`（空内容）、`刷新`（终端节点状态读取失败时）均有 `:disabled`/`[aria-disabled]` 且 UI 有对应提示；设置开关 `减少动态效果` 实测 `aria-checked false→true→false` 恢复（`runs/F-*/appearance-switch`）。
- 加载/失败：`定时计划读取失败`、`历史对话读取失败`、`能力库读取失败`、`节点状态读取失败`、`控制面检查失败` 均为页面明确失败态并带重试；重试为 GET，已逐个点击（`runs/G-*/daily-retry`、`schedules-retry`、`runs/F-*/tools-retry`、`runs/D-*/terminal-retry`）。
- 断线恢复：浏览器离线 reload 后 `data-connection-state=offline`，disabled 控件增加、控件仍可见、无溢出；恢复联网 `o.go()` 后 `ready`，`view` 保持、溢出 0（`first/*/18-offline.png`、`19-online.png` 与 `runs/D-*/offline`、`reconnect`）。
- 交互视觉动画：按钮 `transition-duration` 普遍 0.145s、`data-reduced-motion=false`、减少动态效果开关可切换并恢复；抽屉/弹层有展开/收起动画类，未见空白闪屏或元素悬空（`runs/F-*/motion-check`、录屏 `vid-D-*`）。
- 遮挡溢出：所有 28 个 run 的所有 scan 共 `overflow>0` 为 0；`geometry-regression` 检查 `mc-rail/mc-panel/mc-page-header/board/col/desktop-status/[role=dialog]` 矩形均在视口内；`covered` 项经抽样均对应模态遮罩/inert/原生 select 覆盖触发器的预期语义（例：`runs/E-desktop/01-feedback` 背景 33 项被反馈遮罩覆盖、4 项反馈控件 visible），不是粗糙错位（`aggregate.txt`、`runs/G-*/geometry-regression`）。

## 风险与有风险截图（私有保存，不外发）

| 风险 | 级别 | 证据 | 判定 |
| --- | --- | --- | --- |
| 控制面多 GET 404/403（navigation、schedules、daily、capabilities、workbench 等），对应页面长期显示「读取失败/重试」 | 环境/后端，中 | `aggregate.txt`、`net-errors.txt`、`shots/E-*/10-plans.png`、`shots/G-*/07-daily.png` | 页面失败态与重试控件完整，非前端崩溃；发布时应声明后端能力前置 |
| 工作台 iframe `allow-scripts + allow-same-origin` 的浏览器 sandbox 警告 | 低/既有 | `aggregate.txt`、`runs/G-*/workbench-iframe` | 既有组合，控制台 warning，非 JS 异常 |
| 版本状态「构建未标记 / 尚未检查」，托管更新与下载/安装入口不可达 | 中（未测） | `runs/F-*/update-download-entry` | 不判失败，列未测；发布不改前端包判断 |
| 真实写操作全部被安全阀拦在发送前（本次未触发），无法验证写成功/失败后的 UI | 高（覆盖限制） | `aggregate.txt`（blocked-read-only=0、非 GET=0） | 明确未测，不作为通过 |
| 自动刷新/过期异常、真实心跳到期、SSE 长时断流 | 中（未测） | `o.api('workers')` 空列表与 snapshot 1 节点差异 | 本轮只读时窗内未制造 |

含风险截图统一留在私有目录并按脱敏遮罩：`shots/E-*/10-plans.png`（计划读取失败）、`shots/G-*/07-daily.png`（对话失败态）、`shots/E-*/06-pane-工具与技能.png`（能力库失败）、`shots/G-*/09-workbench.png`（iframe 403）、`shots/D-*/04-terminal.png`（节点状态失败）、`first/*/18-offline.png`（离线态）。报告中不嵌入图片，避免外发。

## 逐项「未测」（不可达/含过期异常/写提交，明确列出，不以抽查算通过）

1. 所有业务写提交与结果：派发任务/快捷发送、追问任务发送、新建待办保存、新建计划保存/预览计划提交、反馈提交与截图上传、暂停接收新任务、删除偏好、保存配置/本机配置/远程接入、节点暂停、模型选择自动保存、私有草稿导入、MCP/SKILL 导入、调整顺序保存、任务取消/重做、代码 diff 的写类动作——按只读安全阀与「禁止有意触发写请求」，均未测；`blocked-read-only` 计数 0 说明连被拦截的写请求也未发生。
2. 检查更新/更新并重启/重新检查/取消更新/更新下载进度、独立窗口打开/安装说明跳转、Worker 只读包下载：本环境未出现托管更新面板或 `a[download]` 入口，未测。
3. 首次使用引导（欢迎/配对/保护/Setup/Tour/FirstTask 七步、继续引导/重新查看引导）：入口 meta 关闭，未测；仅确认入口不可达。
4. 真实 pivot-check 任务的完整创建/执行/取消生命周期、实时 SSE task upsert、门禁/回合态六态切换：本轮只读取已存在的真实任务与事件（流程线、执行记录、登记产物、节点记录），不派单，未测写侧。
5. 含过期异常：更新确认 nonce 过期、登录/配对过期、限速 429、验证码/一次性接入码过期、发布候选过期；未测。
6. 断线后的写请求重试、SSE 长时断流与自动重连时窗、真实 worker heartbeat 到期/撤销/暂停、节点并发与档案启停；本轮只验证短时离线 reload 与恢复 `ready`，其余未测。
7. 后端能力恢复后的页面：schedules、daily、capabilities、workbench、navigation、walkers、plugins/:id 等 404/403 端点正常时的数据视图、加载骨架、分页与错误分类；未测。
8. 跨浏览器（Firefox/Safari）、真机触屏手势、拖拽换列、多指缩放、打印/独立窗口、深色以外的系统主题跟随；本轮仅 Playwright Chromium 指定视口与 colorScheme。
9. 视觉逐像素设计稿比对与长时间动画性能（丢帧/内存）；本轮为 DOM/ARIA/几何、实拍、录屏与 computed transition 检查，未做像素基准比对。

## 阶段脚本失败与补齐说明（透明记录）

- `phaseA` 首轮因自建 harness 解构笔误产生 3 次脚本级失败，修复后重跑；`A-*` 里少数 `FAIL` 是「视口下控件本就不存在」（手机无 `.quick-dispatch__send`、桌面无「更多」菜单）与反馈弹层未关闭导致后续 nav 超时，均由 `C/E/F/G` 轮用正确入口补齐，四视口最终轮 `fails=0`。
- `phaseD` 的 7 个 `screen-设置` 之后 FAIL 同源：反馈弹层遮罩未关闭造成后续点击超时；已由 `phaseE` 的显式 `closeDialogs`/`reset` 与 `phaseF/G` 补齐，且 `E/F/G/H` 四视口最终均 `fails=0`。
- 部分 `report-download` 在 `G` 轮返回 `no-card`（任务卡定位选择器在该状态未命中），已由 `H` 轮在四视口重新打开真实 pivot-check 卡并成功下载补齐。

## 改动与未测（最后简要列出）

- 改动：无源码改动、无提交、无推送、无派单/发消息、无持久配置、无外部通信；仅在私有 700 目录 `[private]/qa2/` 生成独立检查脚本、REPORT 及截图/录屏/JSON/日志证据。
- 未测：上述 9 类（业务写提交、更新/下载入口、首次引导、任务写侧生命周期、过期异常、长时断流与真实节点状态变化、404/403 端点恢复后的数据视图、非 Chromium/真机/拖拽与独立窗口、像素级视觉基准）；已逐项列出，不纳入通过结论。

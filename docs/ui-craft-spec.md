# Pivot UI Craft 规范（枯白啃设计沉淀与工程红线）

本文档把项目已落地的核心动效基线（第 002 / 013 / 014 / 017 期）、首批 11 期交互/排版规范（第 022 / 023 / 025–033 期），以及新增沉淀的 **8 期系统规范（第 005 / 006 / 008 / 009 / 015 / 017 完整版 / 018 / 036 期）** 统一收敛为可执行、可测试、可审计的工程标准。

> 说明：第 029 期在早先提交素材中出现两次，已合并去重。全部参数均与 [gemini-motion-acceptance.md](gemini-motion-acceptance.md) 中的工程硬红线核对一致；新规范按 Pivot 工程与克制审美合理适配（如禁用 `backdrop-filter` / `Sparkles` 图标）。

---

## 一、不可逾越的工程红线

1. **零 `backdrop-filter`**：全仓禁止 CSS 背景毛玻璃滤镜。
2. **零禁用符号**：全仓禁止 `Sparkles` 图标与 `✦`（`U+2726`）。
3. **无过冲缓动曲线**：所有 CSS `cubic-bezier(x1, y1, x2, y2)` 必须满足 `y1, y2 ∈ [0, 1]`（见第三节第 027 期调和）。
4. **零字面色值**：`.tsx` 与 `frontend/src/styles/*.css` 除 `tokens.css` 外一律引用 `--p2-*` 等语义变量；浅/深双模同等清晰。
5. **完整减弱动效**：同时响应 `@media (prefers-reduced-motion: reduce)` 与 `:root[data-reduced-motion='true']`。
6. **体积与行数红线**：新建/修改的非冻结 `.ts/.tsx` 保持 `≤ 300` 非空行；`check_shape.py` 必须 `0 new regressions`。
7. **既有高阶动效零降级**：第 013 期 6 层冲击波 WebGL 着色器、方案 1+A 同轴 `528px` 对话框、卡片→抽屉原位连续生长、第 014 期碎块物理引擎、列拖拽波纹避让、5 处滑块、全局搜索 `500ms`、优先级菜单 `480ms`、主题切换圆形擦除均严禁删减、缩短或降频。

---

## 二、既有基线（第 002 / 013 / 014 / 017 期）

| 期数 | 规范摘要 | 现有实现 |
| --- | --- | --- |
| Ep 002 | 级联/悬停子菜单亚马逊安全三角区（`220ms` 开 / `360ms` 关 / `1200ms` 上限） | `frontend/src/ui/waitingMotion.ts` |
| Ep 013 | 6 层光学冲击波（快照、径向透镜折射、±8% 色散、4 段极光色环、19px 斜边折射、边线反光） | `frontend/src/features/mission/ShockwaveShader.ts` / `ShockwaveLayer.tsx` |
| Ep 014 | 卡片/待办离场物理（70ms 闪压、真实纹理 36/18/9px 碎片、2300px/s² 重力、0.42 单次反弹、FLIP 补位、5s 撤销） | `frontend/src/features/mission/CardExitPhysics.tsx` / `CardExitParticles.tsx` |
| Ep 017 | 抗闪烁加载阈值（`300ms` 延迟出现、`500ms` 最短停留）、满圈刷新旋转（`640ms` 整数圈）、乐观失败 `6px` 轻晃 | `frontend/src/ui/waitingMotion.ts` |

---

## 三、新增 11 期规范与参数标准

### Ep 022 · 空状态画法与语义
- **四种形态**：
  - `wireframe`（线框版）：缩小模拟内容填满后的页面结构，用于首次使用、无权限等需交代布局的场景。
  - `icon`（图标版）：简洁语义图标，用于文件/评论/成员等对象明确场景以及加载失败、离线状态。
  - `mini`（迷你版）：小图标 + 标题 + 动作排成单行，用于侧栏、仪表盘卡片等受限空间。
  - `text`（文字版）：单行灰字且保持原有行高，用于表格分组为空、搜索无匹配。
- **结构顺序**：图示 → 标题 → 说明 → 操作按钮。
  - 整页空态：1 个主按钮 + 1 个次要按钮。
  - 迷你空态（页面已有主操作）：改用链接或 Ghost 按钮，避免抢夺注意力。
- **文案准则**：
  - 标题语义统一（要么全部陈述问题，要么全部给出解决方法，禁止混用）。
  - 后端报错翻译成用户能懂的语言，明确说明「哪里出错、内容有没有丢失」。
  - 空间充足时附带说明（原因、安抚或解决步骤）。

### Ep 023 · 移动端网页适配
- 关闭 iOS 点击高亮：`-webkit-tap-highlight-color: transparent`。
- 悬停态仅留给鼠标：所有纯 `:hover` 视觉变化包裹在 `@media (hover: hover)` 内。
- 底部 Tab 随滚动收放：向下滚动（`> 48px`）收成居中紧凑小胶囊（仅展示当前项或箭头）；向上滚动（`> 16px`）、回到顶部或点击胶囊后展开。
- Safari 顶/底栏取色：`<meta name="theme-color">` 与浅色 `--p2-tray`（`#f3f3f5`）/ 深色（`#0a0a0a`）保持一致；弹窗遮罩和底栏不产生固定灰带。
- PWA 支持：完善 `manifest`（`theme_color` / `background_color` 匹配托盘底色）与 `apple-mobile-web-app-capable` / `mobile-web-app-capable` / `apple-mobile-web-app-status-bar-style` meta 标签。

### Ep 025 · 悬停意图延时
- **组内热启动**（工具栏、头像组、卡片操作/悬停预览组）：首次悬停 `450ms`（范围 `300–500ms`）；触发后 `400ms` 内移至同组相邻项 `0ms` 即时切换。
- **移入容错**（下拉菜单、资料卡）：触发器与浮层间保留透明桥接区；移出浮层保留 `220ms`（范围 `150–300ms`）关闭缓冲。
- **按体量定快慢**：单行轻提示 `450ms`；大面积/信息重预览卡 `520ms`（`500ms+`）。
- **级联防误触**：多级菜单途经其他选项延时 `180ms`（范围 `150–250ms`），配合 Ep 002 安全三角区。

### Ep 026 · 浮层避让
- **可用范围**：视窗四边内缩 `16px`，距触发器 `8px`；非模态浮层避开吸顶导航与吸底固定栏；挂载至 `document.body` 避免父容器裁切。
- **避让顺序**：`Flip（翻转）→ Shift（平移）→ Constrain + internal scroll（限高并内部滚动）`。
- **长内容弹窗**：固定标题栏与底部操作栏，仅滚动中间区域，上下各留 `16px`；内容滚动后标题下显示 `1px` 分隔线。常规高频长表单/详情优先侧滑抽屉（桌面）或通栏底部抽屉（移动）。
- **光标气泡回差**：跟随光标的气泡靠边翻到左侧，往回多退 `24px` 才切回右侧。
- **固定栏与失焦滚动**：Toast 距固定底栏 `16px`；菜单打开后若光标在菜单外滚动页面，菜单立即淡出；触发器滚至吸顶栏下时跟随隐藏。

### Ep 027 · 入场动画 5 招（红线调和）
- **下拉菜单**：从按钮下方展开，压高度 `scale(0.96, 0.86)` + `6px` 偏移，`360ms`，透明度 `170ms` 先完成。
- **子菜单**：从父菜单侧边伸出，压宽度 `scale(0.88, 0.98)` + `8px` 偏移；向左展开时翻转 `transform-origin` 与偏移方向。
- **无触发点搜索/命令面板**：均匀缩放 `scale(0.94)` 起步；本仓已有 `SearchCommand`（`500ms` + `24ms` 错峰）完整保留，不缩短降级。
- **链接预览**：从点击位置 `scale(0.78)` 弹开，背景轻缩（禁止背景模糊）。
- **划词/悬浮工具条**：先展开底板，内部按钮晚 `30ms` 从左侧 `10px` 滑入，不做回弹。
- **红线调和**：原规范中 `cubic-bezier(0.2, 1.45, 0.35, 1)` 含 `y1 = 1.45` 过冲，**违反本项目硬红线（`y1, y2 ∈ [0, 1]`）**。全仓统一使用无过冲近似曲线 `cubic-bezier(0.16, 1, 0.3, 1)` 与 `cubic-bezier(0.32, 0.72, 0, 1)`。

### Ep 028 · 消除布局偏移（CLS）
- **先占位，再出现**：图片/媒体先留骨架或 `aspect-ratio` 占位，加载后原地淡入。
- **同一位置，同样大小**：按钮进入加载态时锁定宽度，只切换加载图标；文案改变后宽度平滑过渡。
- **预留提示槽**：表单提示与报错共用一行，始终保留该行高度。
- **等宽数字**：计数、百分比、耗时使用 `font-variant-numeric: tabular-nums` 并预留最长字符宽度。
- **导航/标签稳定**：选中态不通过临时加大 `font-weight` 撑开宽度，避免挤动相邻项。

### Ep 029 · 内容空间不足 4 招
- **智能中间省略**：长文件名/编号/路径隐藏中间重复段，保留前缀、版本号、扩展名与尾号。
- **滚动渐变遮罩**：横向标签栏/行内溢出文本使用 `40px` `mask-image` 渐隐遮罩，滚到尽头时收敛为 `0px`，可配滚动箭头按钮。
- **按需 Tooltip**：仅在 `scrollWidth > clientWidth` 实际截断时弹出，遵守 Ep 025（首次 `450ms`、相邻 `0ms`）。
- **渐进简化顺序**：工作区收为头像 → 缩短搜索占位 → 次要按钮只留图标 → 标题折行 → 金额先缩至 `82%–85%` 再简写 → 隐藏头像/状态改圆点 → 最后才截断名称。

### Ep 030 · AI 流式文字
- **自适应节奏**：使用 `requestAnimationFrame` 平滑突发 chunk，慢时细粒度（字符/短词）、快时粗粒度（整词/多字）。
- **默认视觉**：克制单色的 **Blur in + 微幅 Rise**（模糊先于透明度收束，轻微上移落位），零霓虹渐变文字、零布局跳变；`reduced-motion` 下瞬时显示全文。

### Ep 031 · AI Agent 5 种数学曲线加载动画
- **结构**：底部仅保留一个连续形变的数学曲线加载器；已完成步骤以纯文字打印在上方并标注用时。
- **画布与曲线参数**：`64×64` 逻辑画布，按弧长均匀重采样 `240` 个点；轨道线宽 `2.8`（`16%` 透明度），运动头部圆点直径 `5.2`（`r = 2.6`）；状态切换 `520ms` ease-out 逐点形变。
- **五种状态**：
  - `thinking`：3 瓣玫瑰线，速度 `60 u/s`。
  - `working`：5 瓣玫瑰线，速度 `96 u/s`。
  - `waiting`：4 瓣超椭圆/圆，速度 `26 u/s`。
  - `done`：`240ms` 轨道淡出，`420ms` 描边写出对勾。
  - `error`：`240ms` 轨道淡出，`420ms` 描边写出叉并轻晃一下。
- **性能**：通过 SVG ref 直接在 rAF 更新路径属性，零 React 每帧重渲染；页面隐藏时暂停；`reduced-motion` 下输出静态对应图形。

### Ep 032 · 滚动条 6 细节
- **叠加细轨**：保留原生滚动并隐藏系统滚动条，自绘不占宽度的叠加滑块：静止 `4px`，悬停/拖动 `8px`，距边缘 `3px`，感应区 `16px`（内容右侧留出对应避让空间），停止滚动 `0.8s` 后自动淡出。
- **滑块长度钳位**：最短 `32px`，最长不超过轨道 `40%`；下拉菜单内留 `10px` 通道、滑块两侧各 `6px`。
- **宽表格横向滚动条吸底**：横向滚动条吸底时改为不透底实心浅灰（暗色匹配对应语义色）并带 `2px` 画布色描边，避免下方文字穿透。
- **搜索标记**：在轨道上渲染命中位置刻度，悬停显示上下文、点击跳转。
- **对话轮次刻度**：每轮用户提问对应一个轨道刻度，平时隐藏、鼠标移到滚动边缘显现，悬停显示问题与回答开头，点击跳转该轮。
- **分组位置气泡**：拖动按日期分组的长列表时，滑块旁显示当前所在日期分组气泡。

### Ep 033 · 复杂内容 4 布局技巧
- **分隔层级**：组间距 ≈ 组内间距的 `2×`；`1px` 极淡分割线只画在同组条目之间；外框仅留给输入框等交互控件（重点分组最多加浅底色）。
- **四角看板卡**：左上标题、右上优先级、右下负责人头像、左下日期与编号，收敛为紧凑两行。
- **信息块**：详情元数据拆为 `2–3` 列「标签在上、值在下」，备注单独占一行。
- **动作收敛与同心圆角**：成员用头像组、进度用进度条、状态用下拉；操作区只留 `1` 主按钮 + `2–3` 图标按钮 + 其余收进更多菜单；嵌套圆角遵守 `内圆角 = 外圆角 - 间距`。

---

## 四、Pivot 落点与对照表

| 期数 | 共享基座 (`frontend/src/ui/`) | 业务落点 |
| --- | --- | --- |
| Ep 022 | `PluginState`（`presentation?: 'wireframe' \| 'icon' \| 'mini' \| 'text'`） | `Daily.tsx` 历史空态/搜索无匹配、插件页空/错/离线态 |
| Ep 023 | `useMobileTabCollapse.ts` | `index.html`、`pivot-v1.webmanifest`、`appearance.ts`、`mobile-shell.css`、`materials.css`、`MulticaChrome.tsx` |
| Ep 025 | `hoverIntent.ts`（`HOVER_TIMING`, `useHoverGroup`） | `CardSummary.tsx`、`boardSurface.css`、`overflowCraft.tsx` |
| Ep 026 | `floatingCollision.ts`（`computeFloatingPosition`, `listenOutsideScrollDismiss`） | `DailyModePicker.tsx`、`PriorityPicker.tsx`、`overflowCraft.tsx` |
| Ep 027 | 方向各向异性入场 keyframes（严格 `y ∈ [0, 1]`） | `daily.css`、`WorkerModel.css`、`OrcaInteraction.css`、`multica-shell.css` |
| Ep 028 | 等宽数字 / 锁定按钮宽 / 固定提示槽 / 零加粗抖动 | `plugin-page.css`、`daily.css`、`settings-workspace.css`、`multica-shell.css` |
| Ep 029 | `overflowCraft.tsx` / `overflowCraft.css`（`middleTruncate`, `OverflowText`, `useScrollFade`） | `Daily.tsx`、`DailyToolCards.tsx`、`.daily .orca-files`、`.board-shortcuts` |
| Ep 030 | `useSmoothStream.ts` | `DailyTurnView.tsx`、`OrcaMessageRow.tsx` |
| Ep 031 | `AgentCurveLoader.tsx` / `agentCurveLoader.css` | `DailyConfigCards.tsx`、`TurnActivityLine.tsx` |
| Ep 032 | `OverlayScrollbar.tsx` / `overlayScrollbar.css`、`StickyTableScroll.tsx` | `Daily.tsx`（含对话刻度、日期气泡、宽表吸底）、`OrcaChatTranscript.tsx` |
| Ep 033 | `--p2-inner-radius`、`2:1` 组间距与无框条目 | `TaskBrief.tsx` / `taskBrief.css`、`settings-workspace.css`、`materials.css` |

---

## 五、新增沉淀 8 期规范（Ep 005 / 006 / 008 / 009 / 015 / 017 完整版 / 018 / 036）

### Ep 005 · 灵动拖拽排序（动态避让）
- **光标反馈**：可拖拽手柄悬停 `cursor: grab`，按下拖拽中 `cursor: grabbing`。
- **落点插入线**：出现在目标槽位间隙，入场从中心向两侧展开（横向 `scaleX(0.15) → 1`，纵向 `scaleY(0.15) → 1`，`transform-origin: center`），拖动时随目标平滑移动。
- **动态避让波纹**：插入线两侧元素向外避让，距离越近移动越多、动得越早：
  - `nudge(n) = 10px × 0.7^n`
  - `delay(n) = 24ms × n`（`n` 为与插入线相隔的层数，紧挨着为 `0`）
  - 横向看板列与纵向导航栏均适用；`reduced-motion` 下关闭位移延迟与动画。

### Ep 006 · 像书一样翻开的卡片（克制适配）
- **适用范围**：不铺满全站列表，仅使用 **Minimal（极简文档册）** 风格克制落地于 `Skill` 与 `doc` 类 16:9 封面卡片（`data-book-fold="true"`），避免遮挡或破坏卡片信息可读性。
- **层级与参数**：封面左侧边缘叠合 `2–3` 层薄文档内页（`.mp-cover__pages`），悬停时沿左边线柔和微翻展开，外层翻得多、内层翻得少且更晚（`delay(n) = 28ms × n`，角度按 16:9 封面比例收敛），移开时倒序合上；光从上方投射，展开时底部投影轻微拉长。
- **触控与减弱动效**：粗指针/移动端与 `reduced-motion` 下保持静态平整。

### Ep 008 · 长导航与知识文档布局
- **独立滚动与边缘渐隐**：左侧长列表导航（`DailyHistorySidebar`、`WorkPanel`、`SettingsModal`）与正文独立滚动；超出一屏时在被截断的上/下边缘动态渲染 `24px` `mask-image` 渐变遮罩，滚至尽头收敛为 `0px`，并在溢出一侧显示克制的居中微箭头线索。
- **移动端可读性**：抽屉/列表行高 `≥ 44px`，点击切换清晰；顶部 `<meta name="theme-color">` 与浅/深顶栏及托盘底色保持一致，避免地址栏断层。
- **文末延伸引导**：报告/详情/能力说明文末就近提供贴近正文样式的延伸操作（如「以此能力发起任务」），不额外制造厚重横幅。

### Ep 009 · 浮层选型规范（Tooltip / Popover / Popconfirm / Drawer / Dialog）
- **Tooltip vs Popover**：Tooltip 仅用于纯文字补充说明；只要需要放置操作按钮，一律改为点击打开的 Popover。
- **最小打扰确认**：
  - **可撤销操作**（如归档对话、移除卡片）：直接执行，并弹出 `5s` 环形倒计时撤销 Toast（`pushUndoToast`）。
  - **轻量不可逆操作**（删除单条对话、卸载插件/MCP/Skill、移除商城源）：统一使用就地确认浮层 `CraftPopconfirm`（挂载 `document.body`、遵守 Ep 026 避让），禁止原生 `window.confirm`。
  - **高影响或批量操作**：使用居中模态 Dialog。
- **表单载体选型**：短表单且无需参照主界面 → Dialog；长表单或需边看列表/正文边操作 → 侧滑 Drawer（桌面）/ 通栏底部抽屉（移动）。

### Ep 015 · 界面连续性
- **统一曲线与桌面节奏**：使用无过冲连续性曲线 `cubic-bezier(0.32, 0.72, 0, 1)`（快起长收）；桌面端时长约为移动端 `2/3`（整屏切换 `300–460ms`，菜单/弹层 `230–330ms`）。
- **锚点展开与半程淡入**：菜单/Popover/Popconfirm 一律自触发按钮原位展开（`transform-origin` 对齐锚点）；仅结束态出现的内容在位移过半后再淡入，避免初帧拥挤。
- **指示条先伸展再落位**：Tab 下划线/胶囊切换时沿移动方向短暂伸展，再收敛落位至目标项宽；卡片展开/关闭保留原位连续过渡。

### Ep 017 · 4 种等待状态全站参数补完
- **Spinner（几秒内完成的轻操作）**：按钮按下即转，至少转满一圈 `640ms` 并停在整圈（`useFullTurnSpin`），完成后配合轻量 Status Toast 回执，不打断操作。
- **Skeleton（已知结构的大面积列表/卡片）**：`useDelayedLoading(loading, 300, 500)`（`300ms` 内不出现、出现后至少停留 `500ms`），扫光 `1.2s` 一次；真实内容到达后原地替换并按 `40ms` 间隔逐项微幅淡入，零布局跳动。
- **Progress（上传/安装/发布/诊断等耗时任务）**：开始约 `0.5s` 后显现进度条，`1s` 后补充当前阶段或剩余/已用时间提示，完成后原地蜕变为结果 + 可选操作按钮。
- **Optimistic（高频开关/置顶/归档）**：结果即时生效并后台提交；失败时整行/整卡 `6px` 水平轻晃（`triggerOptimisticShake`）、自动回滚原态并附带原因与重试入口。

### Ep 018 · 3D 光感凭证卡（克制适配）
- **使用边界**：严禁滥用于普通列表/表格卡片；仅落地于「商城能力详情」顶部的 **能力凭证卡** `CraftFoilCard`，用作签名校验与身份凭证的高质感锚点。
- **材质预设（去违禁项）**：精简保留 3 套克制预设——`Etched`（蚀刻暗纹）、`Chrome`（拉丝铬银）、`Prism`（微棱镜虹彩）；**严格禁用 `Sparkles` 图标、`✦` 符号与 `backdrop-filter`**。
- **物理细节**：随指针方向 3D 倾斜（最大 `12°`），离开平滑回弹；镭射层与高光随光点移动，边框亮边仅在靠近光点处若隐若现；封面与角标具不同深度视差；点击卡片翻转至背面展示完整 `SHA-256`、发布者、来源 URL、版本与权限层级，翻转抬起时露出 **`10px` 物理厚度侧边**。`reduced-motion` 下关闭倾斜与连续晃动，保留即时正/背面切换。

### Ep 036 · 侧边栏层级与折叠细节
- **三种层级与移动端**：
  - **Divided（分割）**：控制台/工作区信息密集界面，与页面同层用 `1px` 细线隔开；展开宽 `240px`、菜单行高 `36px`、图标 `18px`，折叠态保留同位置图标列或统一展开手柄。
  - **Inset（内嵌）**：列表与详情并存场景，外围与卡片间距保持 `8px`，嵌套圆角严格满足 `内圆角 = 外圆角 - 间距`。
  - **Mobile（移动端）**：侧栏默认隐藏，抽屉占屏宽 `84%`（`min(84vw, 340px)`），触控菜单行高 `44px`。
- **折叠一致性与动画**：折叠动画 `560–600ms`（统一取 `580ms cubic-bezier(0.32, 0.72, 0, 1)`，快起慢收）；折叠/展开按钮始终是同一水平基准线上的稳定锚点，零纵向跳动。
- **第二栏自动让位**：视口宽度不足以同时容纳左栏 + 主内容 + 右侧详情/双栏时，打开右侧详情或第二栏自动先折叠左侧工作侧边栏，关闭后若用户未手动改动则平滑恢复。

### 新增 8 期落点对照表

| 期数 | 共享基座 (`frontend/src/ui/`) | 业务落点 |
| --- | --- | --- |
| Ep 005 | `useRailDrag.ts`（动态避让与居中插入线） | `navigation.css`、`mission.css`（看板列拖拽手柄） |
| Ep 006 | `.mp-cover__pages`（Minimal 极简翻页叠层） | `MarketplaceCover.tsx`、`marketplace.css` |
| Ep 008 | `useVerticalScrollFade`（`overflowCraft.tsx`） | `DailyHistorySidebar.tsx`、`MulticaChromeWorkPanel.tsx`、`SettingsModalTabs.tsx` |
| Ep 009 | `CraftPopconfirm.tsx` / `craft-popconfirm.css`、`pushUndoToast` | `PluginsTabPanel.tsx`、`McpTabPanel.tsx`、`SkillsTabPanel.tsx`、`SourcesTabPanel.tsx`、`DailyHistorySidebar.tsx` |
| Ep 015 | `continuity.ts`、`transform-origin` 锚点曲线 | `DailyThreadMenu.tsx`、`DailyModePicker.tsx`、`OnlineAgentsPopover.tsx`、`PluginLibrary.tsx`（`.pl-tabs__ink` 伸展落位） |
| Ep 017（完整版） | `CraftSkeleton.tsx`、`useFullTurnSpin`、`CraftToast.tsx` 延迟/阶段提示、`triggerOptimisticShake` | `PluginLibrary.tsx`、`Schedules.tsx`、`HostExtensionsPanel.tsx`、`IntranetAgentHub.tsx`、`ExecutorsPane.tsx`、`CloudSetup.tsx`、`WorkerGuide.tsx`、`McpTabPanel.tsx`、`SkillsTabPanel.tsx` |
| Ep 018 | `CraftFoilCard.tsx` / `craft-foil-card.css` | `MarketplaceModals.tsx`（能力详情凭证卡） |
| Ep 036 | `580ms` 折叠曲线、同心圆角、窄视口自动让位 | `MulticaChromeWorkPanel.tsx`、`MulticaChromePageHeader.tsx`、`multica-chrome.css`、`MissionControlStage.tsx`、`Daily.tsx`、`DailyHistorySidebar.tsx`、`daily.css` |

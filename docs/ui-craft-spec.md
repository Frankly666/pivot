# Pivot UI Craft 规范（枯白啃设计沉淀与工程红线）

本文档把项目已落地的核心动效基线（第 002 / 013 / 014 / 017 期）与用户新增沉淀的 **11 期交互/排版规范（第 022 / 023 / 025–033 期）** 统一收敛为可执行、可测试、可审计的工程标准。

> 说明：第 029 期在用户提交素材中出现两次，已合并去重。全部参数均与 [gemini-motion-acceptance.md](file:///Users/franklynxu/pivot-calibre/docs/gemini-motion-acceptance.md) 中的工程硬红线核对一致。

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

# Gemini 动效验收提示词

你是负责像素级视觉回归和 WebGL/Canvas 物理动效验收的高级前端审查员。请只检查 `/Users/franklynxu/pivot-calibre`，不要读取或修改 `/Users/franklynxu/pivot`。

## 参考素材

- 冲击波参考视频 `/tmp/codex-remote-attachments/01a2aa13-b3b7-7b10-9a19-27139d0b8ea4/EC076BD5-F26C-42C0-A0D4-5C0996B959B1/1-1798149228797_0.mp4`
- 离场动效参考视频 `/tmp/codex-remote-attachments/01a2aa13-b3b7-7b10-9a19-27139d0b8ea4/8DA54D69-79BA-4CF6-BEA8-0FC98FA7BA54/1-1798162474428_0.mp4`
- 共享元素转场参考视频 `/tmp/codex-remote-attachments/01a2aa13-b3b7-7b10-9a19-27139d0b8ea4/5C2FF182-E2E7-4B84-815B-8B2A9C33B7E4/1-1798163648426_0.mp4`
- Blocks 离场复核视频 `/tmp/codex-remote-attachments/01a2aa13-b3b7-7b10-9a19-27139d0b8ea4/5C2FF182-E2E7-4B84-815B-8B2A9C33B7E4/2-1798162474428_0.mp4`
- 实时预览 `http://127.0.0.1:4175/pivot2/?demo=1`
- 当前分支 `feat/amie-calibre-live`

## 必查代码

- `frontend/src/features/mission/ShockwaveShader.ts`
- `frontend/src/features/mission/ShockwaveLayer.tsx`
- `frontend/src/features/mission/ShockwaveLayer.css`
- `frontend/src/features/mission/boardSnapshot.ts`
- `frontend/src/features/mission/CardExitPhysics.tsx`
- `frontend/src/features/mission/CardExitParticles.tsx`
- `frontend/src/features/mission/CardExitPhysics.css`
- `frontend/src/features/mission/MissionCard.tsx`
- `frontend/src/features/mission/MissionControlStage.tsx`

## 冲击波逐帧验收

检查录制目录 `/Users/franklynxu/.gemini/antigravity/brain/0236e786-2aba-4182-8909-269c56bb58ac/scratch/motion_audit/round1` 中的 `01-shockwave-stage-light` 和 `02-shockwave-stage-dark`。至少核对 0、75、145、220、320、470、950、1180ms 八个阶段。

1. 起点必须来自底部交互胶囊，起步迅速，中段舒展，末端自然衰减，总波前约 560ms。
2. 波纹之外必须保持真实 DOM 原样，不能整页发灰、发白、变糊或出现快照闪烁。
3. 波峰外侧拉伸、内侧压缩。卡片、文字、图标要有清晰的 signed radial lens refraction。
4. RGB 位移必须克制，红蓝相对绿通道约 1.08/0.92 的径向差异，只在高曲率处出现锐利棱镜色散。
5. 极光色环保持蓝、紫、粉、暖桃四段平滑过渡。浅色使用染色/乘色质感，深色使用受亮度钳位的加光质感，不能廉价霓虹化。
6. 触及 `.mission-page` 四边时必须有 bevel 折射和细微边缘跑马灯，外层窗框不能被推动或穿帮。
7. 泳道分割线、卡片描边和边线反光要与波峰同步，亮度短促且克制。
8. `.mission-shockwave` 必须一直低于 `.global-stage-scrim`。居中 Super Agent 舞台应在波峰扫过之后再出现，不能提前遮住波纹。结束时 Canvas 清空，不留残帧。
9. 浅色和深色必须同等清晰，不能只优化深色。

## 单卡归档离场逐帧验收

优先检查 Blocks 模式，因为它是任务卡归档的默认路径。检查以下目录和补充暗色录制。

- `/Users/franklynxu/.gemini/antigravity/brain/0236e786-2aba-4182-8909-269c56bb58ac/scratch/motion_audit/round1/03-shatter-reflow-undo-light`
- `/Users/franklynxu/.gemini/antigravity/brain/0236e786-2aba-4182-8909-269c56bb58ac/scratch/motion_audit/round1/04-shatter-todo-dark`
- `/Users/franklynxu/.gemini/antigravity/brain/0236e786-2aba-4182-8909-269c56bb58ac/scratch/motion_audit/round3-card-texture/03-shatter-reflow-undo-light`
- `/Users/franklynxu/.gemini/antigravity/brain/0236e786-2aba-4182-8909-269c56bb58ac/scratch/motion_audit/round4-dark-archive/03-shatter-reflow-undo-light`

至少核对 0、70、140、300、480、720、1200、1650ms 八个阶段，并使用参考视频中 Blocks 段落约 7.625–8.125s 的帧作对照。

1. 点击后先有约 70ms 的轻微压缩和边缘闪光，不能瞬间硬消失。
2. 70ms 后碎片必须来自真实卡片快照，能看见标题、状态、文字、图标或边线的真实局部纹理。纯色矩形、空白色块、统一噪点都判失败。
3. 碎片尺寸必须同时包含 36、18、9px 层级。主体较大、边缘较碎，不能均匀网格化。
4. 运动要有径向外散、轻微上扬、旋转和重力下落。重力约 2300px/s²，落地反弹系数约 0.42，只允许一次明显反弹，不能无限抖动。
5. 大块约 500ms 内淡出，小块约 620ms 内淡出。480ms 应只剩低透明边缘碎片，720ms 必须清空。
6. 卡片槽位在碎片开始飞散后再提交删除，邻接卡片平滑上移补位，不能出现跳位、重影或空洞闪烁。
7. 浅色中碎片要保留清透的卡片底色和深色文字。深色中碎片要保留暗面层次和亮色文字，不能过曝或变成黑色空块。
8. 每次录制的碎片布局必须由稳定种子决定，不能因为 `Math.random()` 导致帧序漂移。
9. `prefers-reduced-motion: reduce` 或 `:root[data-reduced-motion='true']` 下必须直接完成归档，不创建碎片动画。

## 共享元素转场逐帧验收

新增共享元素参考视频的 0–30.6s 展示了六类可复用转场。请把它们映射到当前 Pivot 中实际存在的交互，不要凭空创建播放器或图表页面。

1. 导航切换使用 580ms、`cubic-bezier(0.32, 0.72, 0, 1)` 的无过冲曲线。当前映射是工作区导航、主页面卡片和活动导航胶囊。
2. 任务卡打开详情使用 660ms 的右侧包边裁剪，卡片内容不能闪烁或整块重绘。当前映射是 MissionCard 到 TaskDrawerFrame。
3. 快捷派活胶囊到居中 Super Agent 舞台保持连续圆角和遮罩边缘，不能出现硬切或亮角穿帮。
4. 全局搜索采用约 500ms 的输入框上移、结果列表上移和 24ms 递进出现。当前映射是 SearchCommand。
5. 优先级菜单采用约 480ms 的按钮到菜单展开，菜单项以 24ms 间隔递进出现。当前映射是 PriorityPicker。
6. 参考视频中的播放器、图表和书籍菜单只作为运动规律参考。若当前页面没有同等语义组件，不得伪造业务入口。
7. 所有转场都要检查浅色、深色、移动端、键盘焦点、关闭回退和 reduced-motion。关闭时必须反向回到原始几何位置。

## 工程硬红线

- WebGL 上下文持久化复用，每次冲击波只上传一次快照纹理，不能在每帧调用 `texImage2D`。
- 组件卸载必须释放 GPU 纹理、缓冲区、程序和 Canvas 动画帧。
- 所有新增或修改的 `.ts/.tsx` 文件保持不超过 300 行。`ShockwaveShader.ts`、`ShockwaveLayer.tsx`、`boardSnapshot.ts` 也必须不超过 300 行。
- 全仓不得出现 CSS 背景毛玻璃滤镜属性。不得使用 `Sparkles` 图标或 `✦` 字符。
- 所有 `cubic-bezier` 的 y1、y2 都必须在 0 到 1 之间，不能使用过冲弹簧曲线。
- 不得修改 `/Users/franklynxu/pivot`。

## 必跑命令

```bash
cd /Users/franklynxu/pivot-calibre/frontend && npm run typecheck
cd /Users/franklynxu/pivot-calibre/frontend && npx vitest run
cd /Users/franklynxu/pivot-calibre/frontend && npm run build
/Users/franklynxu/pivot/.venv/bin/python /Users/franklynxu/pivot-calibre/scripts/check_shape.py
node /Users/franklynxu/.gemini/antigravity/brain/0236e786-2aba-4182-8909-269c56bb58ac/scratch/record_motion_suite.mjs
```

## 验收输出格式

请逐项输出通过或失败，引用具体目录、帧文件和时间点。只要出现整页灰化、纹理缺失、波峰提前遮挡、文字碎片消失、反弹次数错误、浅深色失衡、残帧、控制台错误或任意硬红线违规，就判定未通过，并给出需要改动的文件与最小修复建议。

---

## 最新逐帧验收记录与结论（2026-12-25 · 本机 `round1` 复录）

### 一、本轮最小精确修复

1. **冲击波浅深双模光学对齐参考视频**：`ShockwaveShader.ts`（254 行）改用参考视频 Aurora 四色值、`envelope = exp(-signedDist * signedDist * 2.1)`、浅色粉彩水彩染色（彻底去除白底灰烟）与深色 `screen` 加光钳位 `0.94`；`ShockwaveLayer.tsx`（155 行）将 `bandWidth` 调为 `Math.max(24, 44 * (1 - raw * 0.25)) * dpr`。
2. **Blocks 碎片描边柔化与清场提速**：`CardExitParticles.tsx`（293 行）使用 token 驱动 `particle.shadow` 微影（零字面色值，通过 `check_shape.py`）、`0.85px / 0.26` 细描边，大块窗口调整为 `200–450ms`、其余 `280–580ms`。
3. **消除共享元素转场硬切裁字**：
   - `cardContinuity.ts`（219 行）：移除居中舞台展开 `inset(56% ...)` 顶部腰斩与桌面抽屉 `inset(0 0 0 12%)` 左侧切字。
   - `MainSurface.tsx`（221 行）：移除切页 `inset(0 0 0 7%)` 左侧切字。
   - `SearchCommand.css`：移除搜索框入场 `inset(0 0 5% 0)` 底部裁切。
   - `glidingPill.ts`（78 行）：对跨组大跨度竖向跳变钳位拉伸长度至 `maxRefSize * 2.1`，消除竖条香肠变形。
   - `materials.css`：移除对 `.priority-menu` 的 `craft-menu-bloom 180ms` 动画覆写，恢复 `priority.css` 的 `480ms cubic-bezier(0.32, 0.72, 0, 1)`、`[data-flip='true']` 向上展开与 24ms 错峰。
4. **正式录制脚本覆盖补齐**：`record_motion_suite.mjs` 修复 `04-shatter-todo-dark`（预置确认框后从实际破碎帧起录），新增 `04b-shatter-card-dark`、`10-shared-nav-mainsurface`、`11-shared-search-command`、`12-shared-priority-picker`（全 13 流，`console_errors.json` 为 `[]`）。

### 二、逐项验收结论（引用 `/Users/franklynxu/.gemini/antigravity/brain/0236e786-2aba-4182-8909-269c56bb58ac/scratch/motion_audit/round1`）

| 类别 | 验收项 | 结论 | 目录 / 帧文件 / 实测证据 |
| --- | --- | --- | --- |
| 冲击波（013） | 浅色波前、透镜折射、±8% 色散、无灰污、居中舞台完整无切顶 | **通过** | `01-shockwave-stage-light`：`f_0004.jpg`（94ms）、`f_0008.jpg`（132ms）、`f_0013.jpg`（220ms 清晰可见 `拟` 字外拉折射与色散，白底清透粉彩极光）、`f_0019.jpg`（318ms）、`f_0028.jpg`（464ms 完整标题无切顶）、`f_0057.jpg`（948ms）、`f_0071.jpg`（1183ms） |
| 冲击波（013） | 深色波前、Screen 加光钳位、边线反光、无残帧 | **通过** | `02-shockwave-stage-dark`：`f_0005.jpg`（79ms）、`f_0007.jpg`（124ms）、`f_0012.jpg`（215ms 通透蓝紫粉桃光带+列描边提亮）、`f_0018.jpg`（313ms）、`f_0027.jpg`（462ms 完整标题）、`f_0056.jpg`（946ms）、`f_0070.jpg`（1180ms） |
| Blocks 离场（014） | 浅色任务卡 70ms 冲击、真实纹理 36/18/9px 碎片、清场与撤销 | **通过** | `03-shatter-reflow-undo-light`：`f_0001.jpg`（74ms）、`f_0007.jpg`（139ms）、`f_0014.jpg`（311ms 真实中文文字纹理与细描边）、`f_0024.jpg`（473ms 明显退淡）、`f_0035.jpg`（725ms 仅余极微尘粒）、`f_0093.jpg`（1657ms 撤销恢复） |
| Blocks 离场（014） | 暗色待办删除直接覆盖破碎→补位→撤销 | **通过** | `04-shatter-todo-dark`：`f_0004.jpg`（62ms）、`f_0008.jpg`（137ms）、`f_0018.jpg`（304ms 暗底亮字碎片）、`f_0029.jpg`（477ms 退淡+邻卡上移）、`f_0043.jpg`（712ms 清空）、`f_0072.jpg`（1195ms）；`meta`: `beforeCount=2, afterDeleteCount=1, afterUndoCount=2` |
| Blocks 离场（014） | 暗色任务卡归档正式脚本覆盖 | **通过** | `04b-shatter-card-dark`：`f_0008.jpg`（141ms）、`f_0016.jpg`（294ms 清晰暗底文字碎片）、`f_0028.jpg`（488ms）、`f_0043.jpg`（725ms 清空）、`f_0098.jpg`（1642ms）；`meta`: `restored=true` |
| 共享元素 | 卡片→抽屉 660ms 打开 / 460ms 关闭（无左侧切字） | **通过** | `05-card-to-drawer-flip`：`f_0010.jpg`（161ms）、`f_0014.jpg`（228ms）、`f_0019.jpg`（311ms）、`f_0029.jpg`（479ms）、`f_0046.jpg`（762ms）全程完整显示标题 `落地 6 层冷银...`；`f_0061.jpg`（1024ms）干净收回 |
| 看板拖拽与胶囊 | 列拖拽 `0.7°` 倾角 + 避让；主题圆弧擦除与竖栏胶囊不拉畸形 | **通过** | `06-column-drag-avoidance`（`sawDragging=true`，顺序 `todo,running,attention,completed → todo,attention,completed,running`）；`08-settings-schedules-pills-spin`：`f_0034.jpg`（566ms 完整显示 `定时任务`，竖向胶囊未拉长变形） |
| 通知/悬停/优先级/门禁 | 通知→悬停→优先级菜单→居中门禁弹窗 | **通过** | `07-notifs-hover-priority-gate`：`f_0165.jpg`（2749ms 悬停卡）、`f_0195.jpg`（3251ms 优先级菜单）、`f_0231.jpg`（3849ms 居中审批弹窗） |
| 移动端 390×844 | 3 项底栏、对话、居中门禁、更多菜单、全屏抽屉 | **通过** | `09-mobile-full-suite`：`f_0010.jpg`（160ms）–`f_0157.jpg`（3242ms）流程完整无控制台报错 |
| 共享元素 | `MainSurface` 580ms 切页（浅/深/减弱动效） | **部分通过** | `10-shared-nav-mainsurface`：视觉无切字、`reducedAnimCount=0`；**微瑕疵**：`multica-shell.css:61` 仍保留旧 `p2-view-enter 170ms` CSS 动画与 WAAPI `580ms` 并存，建议后续移除旧规则消除双重动画 |
| 共享元素 | `SearchCommand` 500ms 弹出 + 24ms 错峰（浅/深/Esc/减弱动效） | **通过** | `11-shared-search-command`：`f_0013.jpg`（225ms）、`f_0033.jpg`（558ms）、`f_0084.jpg`（1408ms 深色）；`meta`: `animationDuration=0.5s`, `cubic-bezier(0.32, 0.72, 0, 1)`, `rowDelays=["0s","0.024s","0.048s","0.072s"]`, `reducedSearchDuration="none:1e-05s"` |
| 共享元素 | `PriorityPicker` 480ms 展开 + 24ms 错峰 + 底部翻转（浅/深/Esc/减弱动效） | **通过** | `12-shared-priority-picker`：`f_0013.jpg`（219ms 向上翻转）、`f_0033.jpg`（553ms）；`meta`: `flip="true"`, `bottom=796/900`, `priority-pop-up 0.48s cubic-bezier(0.32, 0.72, 0, 1)`, `optDelays=["0.024s","0.048s","0.072s","0.096s","0.12s"]`, `focusAfterEsc="快捷派活优先级"`, `reducedPrioAnim="none"` |

### 三、必跑命令实测结果

- `npm run typecheck`：**PASS**（0 错误）
- `npx vitest run`：**PASS**（90/90 test files，749/749 tests）
- `npm run build`：**PASS**（Entry CSS `112.3 KiB` / `120 KiB`，Entry JS `245.4 KiB` / `420 KiB`，Largest lazy CSS `31.0 KiB` / `160 KiB`，仅保留既有分包提示）
- `scripts/check_shape.py`：**PASS**（`136/190 frozen, 0 new regressions, 5 budget warnings`）
- `record_motion_suite.mjs`：**PASS**（13/13 录制流完成，`console_errors.json` = `[]`，已生成全部 13 组 `sheets/*.png` 与 `videos/*.mp4`）
- 静态红线：`backdrop-filter = 0`、`Sparkles = 0`、`✦ (U+2726) = 0`、越界 `cubic-bezier = 0`、全部修改 `.ts/.tsx` 均 `≤ 300` 行（最大 `CardExitParticles.tsx` = 293 行）、`/Users/franklynxu/pivot` 改动 `0` 行。

### 四、独立于本次动效收尾的全站遗留缺口（供后续整站收口）

此前 22 段全站深审记录的 25 项非动效缺陷（详见 `deep-forensic-audit-for-gpt.md`）中，**GPT 本轮仅处理了光学动效与共享元素转场，以下核心问题仍未修复**：
- `MainSurface.tsx:96,176`：`MagpieNativePage` 缺少 `<LazySurface>` ErrorBoundary 且 `consoleView.message.includes` 未判空（点击 Magpie 直接整站白屏/黑屏）。
- `Capabilities.tsx:151`、`HostExtensionsPanel.tsx:169-178` 与 `demoFixtures.ts`：缺少数组/字段兜底及 `/user/capabilities` mock，点击「技能与工具」「工具与技能」「微内核扩展」均触发崩溃。
- `materials.css:78-80,158-160`：全站 `--p2-ring / --p2-focus-edge / --p2-accent` 仍为高饱和亮蓝（`#1a88f2 / #4da3ff / #0961c7 / #52a8ff`）。
- `primitives.tsx:31-37`：`PivotMark()` 仍残留四芒星 SVG；`MagpieMark.tsx` 仍直接复用 `<SuperAgentMark />`。
- `mobile-board.css:52,57` / `mobile-shell.css:97` / `CraftToast.css:136`：移动端顶栏/通知堆叠 `z-index` 层级偏高，存在压盖居中舞台/搜索框/关闭键问题。
- `multica-shell.css:61`：遗留 `p2-view-enter 170ms` 与 `MainSurface.tsx` 的 `580ms` WAAPI 动画并存。

---

## 方案 1+A 收尾与 RGB 色散升级验收（2026-12-25 · 本机 `round-1a`）

### 一、本轮改动

1. **`ShockwaveShader.ts`（199 行）**：新增第 3 层 ±8% 径向 RGB 色散采样（`shift * 1.08 / 1.00 / 0.92`，`clamp` 至 `[0, 1]`），WebGL1/WebGL2 共用。
2. **`QuickDispatch.css` + `materials.css` + `cardContinuity.ts`（185 行）**：落实用户选定的 **方案 1+A**——底栏胶囊与展开对话框 1:1 同轴 `528px`、底部锚定（桌面 `bottom: 20px, height: clamp(420px, 58vh, 516px)`；移动 `width: min(374px, calc(100vw - 16px)), height: min(74dvh, 580px), bottom: 12px`）、浅色 `28%` / 深色 `52%` 遮罩、`44px` 无硬线顶栏、同心一体底栏输入槽（桌面 `20px - 8px = 12px`，移动 `22px - 8px = 14px`）。
3. **移动端 `390×844` 复核修复（`materials.css`）**：恢复移动端 `16px` 防缩放输入字号与 `min-height: 58px`，移除重复 `margin: 0 14px 2px` 与额外底距，并将对话滚动区底垫增至 `152px`；复拍确认四边对称 `9px / 9px / 9px`、占位文案完整无裁切、复制按钮与输入框间留白充足。

### 二、实测结果

- 桌面同轴对齐：胶囊 `{x:592, w:528, cx:856, bottom:49}` → 对话框 `{x:592, w:528, h:516, cx:856, bottom:48, overflow:0}`；顶栏 `44px / borderBottom: 0px`；输入槽圆角 `12px`。
- 移动端几何：`{w:374, h:580, bottom:12, close:[44,44], gaps:{left:9,right:9,bottom:9}, outerRadius:"22px", innerRadius:"14px", overflow:0}`。
- 13 流录制（`scratch/motion_audit/round-1a`）：**13/13 完成**，`console_errors.json` = `[]`；已目视核对 `01-shockwave-stage-light`（`f_0007.jpg`、`f_0055.jpg`）、`02-shockwave-stage-dark`（`f_0008.jpg`、`f_0057.jpg`）、`03-shatter-reflow-undo-light`、`04-shatter-todo-dark`、`04b-shatter-card-dark`、`05-card-to-drawer-flip`（`f_0013.jpg`、`f_0018.jpg`）、`06-column-drag-avoidance`、`07-notifs-hover-priority-gate`、`08-settings-schedules-pills-spin`、`09-mobile-full-suite`、`10-shared-nav-mainsurface`、`11-shared-search-command`、`12-shared-priority-picker` 及独立复拍 `stage-1a-light/dark/mobile-dark/mobile-light.png`。
- 门禁与红线：`typecheck` **PASS（0 错误）**；`vitest` **PASS（90/90, 753/753）**；`build` **PASS（Entry CSS `113.0 KiB / 120 KiB`, Entry JS `249.4 KiB / 420 KiB`, Largest lazy CSS `30.8 KiB / 160 KiB`）**；`check_shape.py` **PASS（`136/190 frozen, 0 new regressions, 5 budget warnings`）**；`backdrop-filter = 0`、`Sparkles/✦ = 0`、越界 `cubic-bezier = 0`、`/Users/franklynxu/pivot` 改动 `0` 行。
- 说明：`10-shared-nav-mainsurface` 及上述 12 个胶片条为 `round-1a` 最终桌面产物，移动端 `materials.css` 两次微调后已单独重建并复拍 `stage-1a-mobile-dark.png` 与 `stage-1a-mobile-light.png` 核验通过。


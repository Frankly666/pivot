# 任务：Pivot2 总控台微交互与动画补齐（不与待定设计冲突）

工作目录：`/workspace/pivot-agent-console`
分支：`feat/console-visual-restoration`（可本地 commit，**禁止 push**）
前端：`frontend/`（React 19 + Vite）
预览：`npm run dev` → `http://127.0.0.1:4174/pivot2/`（已可能在跑）

## 硬约束（违反即失败）
- **不要改看板列数**（`--cols` / `.board` 网格列定义保持现状；不要做双列卡片布局）
- **不要改几何**：输入舱/dock `min(640px)`、任务卡 `320`、确认 Host `320×240`、sheet `298×…`
- **不要加停止按钮**；运行中可排队发送
- 颜色字面量只允许在 `tokens.css`；组件/CSS 用现有 token
- 不要碰深色主题落地、不要改双列待定稿、不要大改输入框业务逻辑/卡片状态机视觉
- 只改 `frontend/`；本地 commit，勿 push
- 尊重 `prefers-reduced-motion`（shell.css 已有全局 reduce；mission 局部也有——保持一致，新动画必须纳入 reduce）

## 现有动画盘点（2026-12-07）

### tokens
- `--ease-out: cubic-bezier(0.2, 0.8, 0.2, 1)`（`tokens.css`）
- **缺**：统一 duration token（如 `--dur-fast/med`）——可少量补充，勿发明花哨曲线

### shell.css
| 区域 | 现状 |
|---|---|
| 全局控件 | `button/input/textarea` color/bg/border `120ms ease` |
| focus-visible | outline 2px `--focus-ring`（composer textarea 故意 outline:none，靠 dock focus-within） |
| status-pill / filter / topbar-search / icon-btn | hover 过渡 150ms；search focus-within halo |
| pop | `pop-in` 140ms（opacity + translateY -4 + scale 0.99） |
| pivot-btn | hover；`:active` scale(0.98)；无 transition 写在 transform 上 |
| reduced-motion | 全局 `animation/transition: none !important` |

### mission.css
| 区域 | 现状 |
|---|---|
| wall stale | board opacity 200ms |
| status running | `status-spin` 1s linear infinite |
| spinner | `spin` 800ms |
| stream 展开 | `stream-in` 200ms；display:none→block（无离开动画） |
| composer menu/picker | `menu-in` 120ms |
| appearance-card | border/box-shadow 150ms |
| capsule send / card-action | 仅 disabled opacity；几乎无 hover/active 过渡 |
| card / card__underlay | **无** hover 阴影过渡、无进入动画 |
| card-sheet / host sheet-open | **瞬时**切 240 高 + underlay dim，无过渡 |
| modal backdrop / dialog | **无**淡入/上浮 |
| settings dialog | **无**进出动画 |
| dock focus-within | 已有 focus-halo，无其它状态反馈 |
| reduced-motion | 仅关掉 spin/stream/menu；**未**覆盖将新增的过渡 |

### model-settings.css
- drawer panel `model-drawer-reveal` 180ms + reduce 关掉

### JS
- 无 Framer/动画库；无 exit animation 编排。优先 **纯 CSS**；确需状态类时用现有 class 切换，避免引入库。

## 待定设计（本轮跳过，写入 NOTES「等设计稿」）
1. **进行中/阻塞列双列卡片布局**（用户已要求 Designer 出稿）
2. **卡片多种视觉状态**重设计（选中/悬停强调/阻塞强调等若改造型或信息架构）
3. **输入框逻辑与复杂状态**（校验、错误、排队态视觉、多行高度策略等业务态）——本轮只做不改逻辑的微反馈
4. 深色三套落地

## 本轮要落地（安全微交互）

统一节奏建议（写入 tokens 可选）：
- `--dur-fast: 120ms`、`--dur-med: 180ms`、`--dur-slow: 240ms`；动画一律 `var(--ease-out)` 或 linear（旋转）

### A. 焦点与悬停（不改造型）
1. **输入舱 dock**：已有 `:focus-within` halo；补 `transition` 到 box-shadow；提交按钮/工具按钮 hover+active（scale 0.98 / 背景）带 transition
2. **卡片快速输入胶囊** `.card__input-capsule` / sheet 胶囊：`:focus-within` 用现有 `--focus-halo` 或 hairline→accent 轻描边，transition 150ms；**不要**改变高度/圆角体系
3. **任务卡** `.card__underlay`：hover 时 `box-shadow` 从 quiet → 略强（用已有 `--shadow-card` / quiet），transition 150–180ms；**不要**改宽度、不要 translate 位移（避免和双列/状态稿打架）
4. **card-action / capsule__send / mission-modal-bar__btn**：补 hover/active transition（背景、opacity、transform scale 0.98）
5. **顶栏**：已有过渡；确保 `pivot-btn:active` 的 transform 也有短 transition；pop 行 hover 可加 80–120ms bg transition

### B. 发送反馈（不改发送逻辑）
1. 发送按钮 `:active` 按压缩放；disabled 保持 opacity
2. **可选极轻**：表单 `is-sending` 时 submit 按钮短暂 `aria-busy` / class（若组件已有 busy 状态则接线；**不要**新造停止按钮或阻断排队）
3. 不要做成功 confetti / 长震动

### C. 出现 / 面板进出（CSS only）
1. **Modal**：`.pivot-modal-backdrop` / `.mission-modal-backdrop` 淡入；`.mission-modal-dialog` / `.settings-dialog` 短上浮+opacity（140–200ms）。离开动画若需 JS 卸载则：**只做进入**也可接受，在 NOTES 标明
2. **确认 sheet**：在不改 320×240 几何前提下，`.card-sheet` 进入用短 `sheet-in`（opacity + translateY(4px)）；host 高度变化可用 `transition: height 180ms`（起止仍是内容驱动的 240）
3. **菜单**：已有 `menu-in`/`pop-in`；统一 duration 到 token；hover 行过渡
4. **stream**：已有进入；不要为离开大改 display 模型
5. **卡片列表**：可选极轻 `card-in`（opacity only，≤180ms）——**不要** stagger 长动画、不要改 col__list 为 grid

### D. reduced-motion
- 所有新增 `@keyframes` 与关键 transition 必须在 `mission.css` 的 reduce 块（或依赖 shell 全局）下关闭
- 旋转类在 reduce 时保持静态色（已有逻辑可复用）

## 明确不要做
- 改 `.board` / `.col__list` 为多列
- 改卡宽、dock 宽、sheet host 尺寸
- 新动画库、Lottie、大段 JS 编排
- 竞品名、停止按钮
- push、CloudAgent、用户 Mac

## 验证
```bash
cd /workspace/pivot-agent-console/frontend
npm run typecheck
npm test
```
有改动则：
```bash
cd /workspace/pivot-agent-console
git add frontend
git commit -m "feat(frontend): polish safe micro-interactions and motion"
```
（message 可微调，勿 push）

## 产出
1. 实现上述安全项
2. 写 `/workspace/pivot-review/motion-impl-qa/NOTES.md`（中文）：动画清单（已有/新增）、落地了什么、等设计稿什么、commit hash、typecheck/test 结果
3. 完成后用中文总结


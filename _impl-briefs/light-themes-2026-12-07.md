# 任务：浅色三套主题统一还原（pivot-agent-console frontend）

工作目录：`/workspace/pivot-agent-console`
分支：`feat/console-visual-restoration`（可本地 commit，禁止 push）
前端：`frontend/`（React 19 + Vite）

## 目标
按 Designer 设计稿，把前端浅色系统一还原为 **三套可切换主题**：
1. `浅色·霜玻璃`（默认）
2. `浅色·白纸`
3. `浅色·纯白`

深色视觉 **不要改落地**。六套色板若在设置里展示，三套深色可展示但 **禁用或标「尚未完成」**，不要偷偷落地深色 token 切换。
禁止「跟随系统」。产品 UI 禁止出现 T3 / Orca / Stop 等竞品名。

## Token 权威（必须一致）
来源：`/workspace/pivot-review/spec-lib-22-themes/index.json`

| 主题 | canvas | surface | ink | muted | border | accent | message |
|---|---|---|---|---|---|---|---|
| 浅色·霜玻璃 | #FAFCFF | #FFFFFF | #334155 | #7B8794 | #D5E0EE | #4A90FE | #E3EDF8 |
| 浅色·白纸 | #FCFCFC | #FFFFFF | #27272A | #71717B | #E4E4E7 | #1B4ED8 | #EBEBED |
| 浅色·纯白 | #FFFFFF | #FFFFFF | #0A0A0A | #696969 | #E5E5E5 | #171717 | #F5F5F5 |

霜玻璃 muted 对比约 3.56:1 是设计遗留，不要自作聪明改。

建议 `data-theme` 取值（或等价）：
- `light-frost` / `light`（兼容旧 `light` → 霜玻璃）
- `light-paper`
- `light-pure`
- 深色相关 id 可保留但不要做可用切换；旧 `dark` 可映射到禁用态「深色·蓝黑」展示

语义 CSS 变量映射到现有名字（`tokens.css` 是唯一允许色值字面量的文件）：
- `--canvas` ← canvas
- `--surface` ← surface
- `--text-primary` / `--ink` ← ink
- `--text-muted` / `--text-placeholder` ← muted
- `--text-secondary` ← 介于 ink/muted 的次级（可从 ink 略淡，或 muted 略深，但不要另发明第三色板）
- `--hairline*` ← border
- `--accent*` / `--focus-ring` / `--link` ← accent（纯白主题 accent=#171717，CTA/主按钮用 ink，确认/发送也走 ink 非亮蓝）
- `--surface-inset` / 消息气泡底 ← message（用户气泡等）
- `--surface-hover` / `--nav-active` / `--surface-selected` ← 用 message 或略洗的 border 派生，保持轻量
- `--nav` ← 可用 canvas 或略洗 surface

## 硬几何（不要改次要造型）
- 输入舱宽度 **640**（当前 dock 是 `min(820px)`，请改为 **640**；turnbar 同步）
- 任务卡 **320**
- 确认弹窗 Host **320×240**（确认只能在卡上弹窗完成，绝不要 DecisionBar）
- 密度字号约 13 / 12 / 11 / 10
- 圆角 8–10（卡/菜单/外观卡）；现有大圆角（舱 ~20、卡 ~16）若与稿冲突，优先贴近设计稿 8–10 用于对话零件/外观卡；**不要大改整体布局骨架**
- 字体：加载 Noto Sans SC 400/500、Inter、JetBrains Mono（Google fonts 或本地均可）；`--font-sans` 以 Noto Sans SC 为主、Inter 作拉丁；代码/id/hex 用 JetBrains Mono
- 图标只用 Lucide
- 无停止按钮；运行中可排队发送

## 设置·外观页
对照：
- `/workspace/pivot-review/spec-lib-21/page-设置-light@2x.png`
- `/workspace/pivot-review/spec-lib-21/settings-appearance@2x.png`
- `/workspace/pivot-review/spec-lib-22-themes/settings/settings-paper-baizhi.png`
- `/workspace/pivot-review/spec-lib-22-themes/settings/settings-purewhite.png`
- `/workspace/pivot-review/spec-lib-22-themes/contrast/theme-contrast-six.png`

改 `SchemaSettingsPane.tsx`（外观）：
- 2×3 主题卡网格（六套官方名称，中文）
- 三套浅色可切换；选中卡：accent 边框 + 「当前」
- 三套深色：展示但 `disabled` / 「尚未完成」或「即将推出」，点击无效
- 文案助手：「从六套官方外观里选一套。」（不要「跟随系统」、不要竞品名）
- 色板 swatch：用各自 canvas 实色做卡面背景（深色卡可用设计 token 展示预览色，但不要启用切换）

## 顶栏主题按钮
`ConsoleTopbar` 现在是 light/dark 两态切换。改为：
- 打开设置外观，或循环三套浅色，或弹出浅色三选一 — **优先：点主题按钮打开设置到外观**；若保留快捷切换，只循环三套浅色，不要切到深色。

## 对话对照
- 霜玻璃：`/workspace/pivot-review/spec-lib-21/page-对话组件-light@2x.png` 及同目录 composer/menus/timeline/overlay
- 白纸：`.../conversation/conv-paper-baizhi.png`
- 纯白：`.../conversation/conv-purewhite.png`

还原范围：总控台布局色令牌、顶栏、时间线/输入舱、任务卡、确认浮层、设置外观页、已有动效贴近设计。**不要扩散做深色落地或新页面。**

## 代码入口（先读再改）
- `frontend/src/styles/tokens.css`
- `frontend/src/lib/prefs.ts`（ThemeMode 扩展 + load/apply + 旧值迁移）
- `frontend/src/features/settings/SchemaSettingsPane.tsx`
- `frontend/src/features/shell/AppShell.tsx`
- `frontend/src/ui/ConsoleTopbar.tsx`
- `frontend/src/registry/types.ts`
- `frontend/src/styles/mission.css`（dock 640、外观网格样式可加在此或 shell）
- `frontend/index.html`（字体）
- 相关测试：`frontend/tests/*.ts` 更新 ThemeMode

## 实现步骤
1. `cd frontend && npm install`（若无 node_modules）
2. 扩展 ThemeMode + tokens 三套浅色 + 默认霜玻璃；旧 `light`→霜玻璃，旧 `dark` 存档但不作为可用产品切换（或映射到展示禁用）
3. 外观页 2×3 卡；深色禁用
4. dock/输入舱宽 640；字体；message token 接到气泡等
5. `npm run typecheck` 与 `npm test` 尽量过
6. 本地 commit（不要 push）
7. 写简短实现说明到 `/workspace/pivot-review/light-impl-qa/NOTES.md`（改了什么、如何预览、偏离点）

## 验收自检
- 三套浅色可切换，计算样式色值与表一致
- 设置外观有六卡，深色不可用
- 无「跟随系统」、无竞品名、无 Stop
- typecheck / test 通过或说明失败原因

完成后在 stdout 用中文总结：改动文件列表、预览命令、已知偏离。

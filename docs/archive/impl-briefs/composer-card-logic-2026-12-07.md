# 任务：输入舱 + 任务卡 逻辑/状态修正（不做视觉改版）

工作目录：`/workspace/pivot-agent-console`
分支：`feat/console-visual-restoration`（可本地 commit，禁止 push）
前端：`frontend/`（React 19 + Vite + Vitest）

## 硬约束
- **不要**改看板为双列布局
- **不要**改舱宽 640 / 卡宽 320 / 确认层 40 几何（CSS 几何不动）
- **不要**加停止按钮
- **不要**视觉改版、不要动 tokens/主题
- **不要** push；只在本机 commit
- 若某项依赖新的视觉状态稿，写进 NOTES 并跳过

## 已审计出的逻辑缺陷（必须修）

### A. MissionComposer 状态文案短路（高优）
文件：`frontend/src/features/mission/MissionComposer.tsx` 约 L194

当前：
```
activeTurnId ? '运行中：下一条指令将排队' : failed ? ... : dispatchedTurnId ... : ... '主脑处理中' ...
```
`activeTurnId` 为真时，后面的「主脑处理中 / 服务端已收件·排队中 / 已派单 / 已停止 / 处理失败 / 已直答」全部变成死代码。

另外：
`receipt?.status === 'pending' || activeTurnStatus === 'pending' && activeTurnId === receipt?.turn_id`
缺括号，优先级错误。

**修正策略（保持现有文案词，只修优先级）：**
1. sending → `发送中…`
2. error → error
3. hint → hint
4. !connected → `控制面未连接，暂不可发送`
5. failed（附件失败）→ `有附件上传失败，可点重试`（见 B；注意：附件失败应压过泛化「运行中排队」）
6. 针对 **当前 receipt** 的具体态（仅当 receipt 存在）：
   - `activeTurnStatus === 'processing' && activeTurnId === receipt.turn_id` → `主脑处理中`
   - `(receipt.status === 'pending' || (activeTurnStatus === 'pending' && activeTurnId === receipt.turn_id))` → `服务端已收件 · 排队中`（务必加括号）
   - `dispatchedTurnId && receipt.turn_id === dispatchedTurnId` → `已派单`
   - `receipt.status === 'aborted'` → `已停止`
   - `receipt.status === 'failed'` → `处理失败`
   - `receipt.status === 'done'` → `已直答`
7. 仍有 `activeTurnId`（无更具体文案）→ `运行中：下一条指令将排队`
8. 否则 `''`

建议抽纯函数 `composerStatusLine(args): string` 放到同文件或 `composerStatus.ts`，并在 `frontend/tests/m2-ui-design.test.ts`（或新测）加表驱动断言，覆盖：
- activeTurn + processing + matching receipt → 主脑处理中（不是泛化排队）
- activeTurn + failed attachment → 附件失败文案
- pending 括号语义
- disconnected 优先于 activeTurn

可发送条件 `ready` / `submit` 守卫保持：connected && (draft.trim() || ready attachments) && !sending && !uploading && !failed。**运行中仍可发送排队**（不要因为 activeTurnId 禁用发送）。不要加停止按钮。

### B. 附件失败文案与交互不一致
`ComposerContext`：失败态有独立「重试」按钮；文件名按钮 `disabled={item.state !== 'ready'}`，点不了。
但状态文案写「点文件名可重试」。

修法：
- 状态文案改为 **`有附件上传失败，可点重试`**
- 可选增强（逻辑、无视觉改版）：失败态点文件名也触发 `onRetry`（与重试按钮等价）。二选一或都做；至少文案要对齐真实交互。

### C. 触控设备 Enter 永远发不出去（高优）
`MissionComposer` `onKeyDown`：
```
Enter && !shift && !ctrl && !meta && (!touch || ctrl || meta)
```
touch=true 时后半要求 ctrl/meta，前半又禁止 ctrl/meta → 恒 false。

正确意图：桌面 Enter 发送；触控需 Ctrl/Cmd+Enter；Shift+Enter 换行。

```
if (event.key !== 'Enter' || event.shiftKey) return path...
if (touch) {
  if (event.ctrlKey || event.metaKey) { prevent; if (!repeat) submit() }
} else if (!event.ctrlKey && !event.metaKey) {
  prevent; if (!repeat) submit()
}
```
IME：继续保留 `isComposing` / `composing.current` / keyCode 229。

### D. CardSheet IME / 断线一致性
文件：`CardSheet.tsx`
- 输入框只有 `!event.nativeEvent.isComposing`，缺 `composing` ref + compositionStart/End + keyCode 229（对齐 MissionCard / CardActionBar / MissionComposer）
- `!connected` 时 CTA disabled，但 input 仍可回车；`fire` 会 early-return。请：
  - 加完整 IME 防护
  - Enter 在 `!connected` 或 `event.repeat` 时不提交
  - 断线时禁用补充输入框（或至少不响应 Enter）；与卡片快速输入策略对齐（见 E）
- 切换 alternate action 时清空 `text`（避免必填残留）
- placeholder 优先用 `action.input?.placeholder ?? '补充说明…'`（逻辑对齐 action 契约，不改样式）

### E. 断线时输入禁用一致性
现状：
- Composer textarea：**不** disabled（可离线打草稿），发送按钮 disabled + placeholder/status 提示
- MissionCard quick input：`disabled={!connected}`
- CardSheet input：未 disabled

统一为：**允许离线打草稿，只禁用发送/CTA**（与官方 composer 测例「silently disables send and changes the placeholder」一致）。
- MissionCard：去掉 input 的 `disabled={!connected}`；发送按钮继续 `disabled={!connected || ...}`；placeholder 在断线时可改为简短提示或保持原文（不要大改视觉）。若测例依赖 card input disabled，优先保证发送禁用 + 测例更新。
- CardSheet：CTA 已禁；input 可保持可编辑但 Enter/`fire` 在 `!connected` 直接 return（已有）；建议 input 也 `disabled={!connected}` **或** 与 composer 一致可编辑——选「可编辑 + 禁 CTA」并在测里覆盖。

### F. 卡片确认层过期动作
`MissionCard`：若 `sheetAction` 打开后任务态/门禁变化（例如 working→done，cancel 不再合法；gate 已关闭），sheet 应自动关闭。
加 `useEffect`：当 `sheetAction` 不在当前 `commands` 里时 `setSheetAction(null)`（对齐 CardActionBar 对 context.taskId/gateId 的重置）。

### G. ComposerContext 小逻辑
- 失败态重试按钮保留
- 若做「点文件名重试」：`onClick` 在 failed 时调 `onRetry`，ready 时 `onPreview`

## 明确不做 / 等设计稿
- 看板双列
- 新的卡片视觉态、动画、动效改版
- 停止按钮、舱/卡几何、主题 tokens
- 新的空态插画/徽标等视觉

## 测试要求
1. `cd frontend && npm run typecheck` 必须过
2. `npm test` 必须过
3. 为 composerStatus / Enter-touch / 附件失败文案 / sheet IME 或过期关闭 补测（优先扩 `m2-ui-design.test.ts`；纯函数可直接单测）
4. 现有断言不要无故破坏（尤其「无停止按钮」「offline disables send」「card structure」）

## 交付
1. 落地代码修正
2. typecheck + test 全绿
3. 本地 commit（message 建议：`fix(frontend): harden composer and card interaction states`）
4. 写 `/workspace/pivot-agent-console/_impl-briefs/composer-card-logic-NOTES.md`：改了什么、测结果、commit hash、哪些等设计稿

完成后 stdout 用中文总结。

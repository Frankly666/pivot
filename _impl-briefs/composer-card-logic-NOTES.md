# 输入舱 + 任务卡 逻辑/状态修正 · NOTES

- 执行日期：2026-12-07
- 分支：`feat/console-visual-restoration`（仅本地 commit，未 push）
- 依据：`_impl-briefs/composer-card-logic-2026-12-07.md`
- 本地提交：`ec3ff1bb61ea99b8b319397b1bc608d714f392ce`（`fix(frontend): harden composer and card interaction states`）

## 改了什么

### A. 状态文案短路
- 抽出纯函数 `composerStatusLine(args)`（`frontend/src/features/mission/composerStatus.ts`），按 brief 的严格优先级：sending → error → hint → !connected → 附件失败 → 当前 receipt 的 6 个具体态 → activeTurnId 泛化排队 → `''`。
- `pending` 判断补齐括号：`receipt.status === 'pending' || (activeTurnStatus === 'pending' && activeTurnId === receipt.turn_id)`。
- 「已派单 / 已停止 / 处理失败 / 已直答」只在 `receipt` 存在时判定；具体态压过泛化「运行中：下一条指令将排队」。
- `ready` / `submit` 守卫未改：运行中仍可发送排队；发送按钮仍按 connected && 草稿/就绪附件 && !sending && !uploading && !failed 禁用。没有停止按钮。
- 附带接通发送中的 `is-sending` / `aria-busy` 表单标记（前一个 motion brief 的可选项，纯逻辑、不涉及 CSS 几何或视觉稿）。

### B / G. 附件失败文案与交互
- 文案改为 `有附件上传失败，可点重试`。
- `ComposerContext` 保留独立「重试」按钮；失败态文件名按钮取消 disabled，点击等价于 `onRetry`；ready 态仍走 `onPreview`；uploading 态保持 disabled。

### C. 触控 Enter
- 抽出 `composerEnterIntent(event, touch)`（`keyboardIntent.ts`）：桌面纯 Enter 发送；触控 Ctrl/Cmd+Enter 发送；Shift+Enter 换行；`repeat` 不重复发送。
- `MissionComposer.onKeyDown` 保留 `isComposing` / `composing.current` / keyCode 229 防护，`matchMedia` 调用加了 typeof 容错。

### D. CardSheet IME / 断线一致性
- 加 `composing` ref + compositionStart/End + `sheetKeyIntent` 纯函数（IME 三重防护、Escape 关闭、`repeat` 与 `!connected` 时 Enter 不提交）。
- 切换 alternate action 时清空 `text`，避免必填残留。
- placeholder 优先用 `action.input?.placeholder ?? '补充说明…'`。

### E. 断线时输入禁用一致性
- 统一为「允许离线打草稿，只禁用发送/CTA」：composer textarea 保持可编辑；`MissionCard` 去掉 `card__quick-input` 的 `disabled={!connected}`（发送按钮仍禁用）；`CardSheet` 输入框可编辑、CTA 禁用、Enter/`fire` 断线直接 return。

### F. 确认层过期动作
- `MissionCard` 加 `useEffect`：`sheetAction` 不在当前 `commands` 里时 `setSheetAction(null)`，与 `CardActionBar` 的 context 重置对齐。

### 测试
- 扩充 `frontend/tests/m2-ui-design.test.ts`：状态文案表驱动断言（含 processing 匹配、附件失败、pending 括号语义、断线优先级、receipt 具体态）、`composerEnterIntent` / `sheetKeyIntent` 纯函数表、`ComposerContext` 与占位符/禁用语义、原有「无停止按钮」「offline disables send」「card structure」断言保留并细化。
- 新增 `frontend/tests/composer-card-interactions.test.ts`（11 例真实 React 客户端交互）：桌面/触控 Enter、IME/repeat/离线、运行中排队发送、附件失败重试、卡片离线草稿、确认层 IME/断线/切换动作/过期关闭。
- 新增 `frontend/tests/fakeDom.ts` + `frontend/tests/interactionHarness.ts`：Vitest 无 jsdom 环境下的最小 React 19 客户端 DOM 替身（含受控输入 value tracker、composition、coarse pointer、`rerender`）。
- 清除了在制品中的 `scratch.test.ts` 调试脚手架。

## 测结果
- `cd frontend && npm run typecheck`：通过（`tsc -b --pretty false`，无输出）。
- `cd frontend && npm test`：通过，6 个测试文件 / 70 例全绿。

## 硬约束核对
- 未改看板双列、舱宽 640 / 卡宽 320 / 确认层 40 几何，`frontend/src/styles/**` 零改动。
- 未加停止按钮，未做视觉改版、未动 tokens/主题。
- 未 push。

## 等设计稿 / 明确不做
- 看板双列、新的卡片视觉态/动画/动效改版、停止按钮、舱/卡几何、主题 tokens、新的空态插画或徽标：全部按 brief「明确不做 / 等设计稿」跳过，未实施。
- 本次所有缺陷项均不依赖新的视觉状态稿，无跳过项。

## 交叉验证
- Codex（Magpie Hy4）：`_impl-briefs/codex-review-composer-card-logic.md` — A–G 全 PASS，回归项 PASS。
- Pi（Magpie Hy4）：`_impl-briefs/pi-review-composer-card-logic.md` — A–G 全 PASS，与 Codex 一致。
- 本机复跑：`npm run typecheck` 通过；`npm test` 6 文件 / 70 例全绿。

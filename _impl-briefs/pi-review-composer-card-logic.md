# Pi 复核：输入舱 + 任务卡逻辑/状态修正

- 对象：`ec3ff1b`（`fix(frontend): harden composer and card interaction states`），分支 `feat/console-visual-restoration`
- 依据：`composer-card-logic-2026-12-07.md` / `-NOTES.md` / `codex-review-composer-card-logic.md`
- 范围：逐行核对 7 个源文件；本地复跑 `npm run typecheck`（无输出）、`npm test`（6 文件 / 70 例全绿）
- 未改任何产品源码，未 push（本地 ahead 5）；工作区仅 NOTES 与评审稿变动

## A–G 逐项结论

| 项 | 结论 | 核对依据 |
| --- | --- | --- |
| A 状态文案短路 / pending 括号 | **PASS** | `composerStatus.ts:29-43` 严格按 sending→error→hint→断线→附件失败→receipt 六态→泛化排队→`''`；`L36` 括号正确，receipt 具体态不再被 `activeTurnId` 吞掉；`MissionComposer.tsx` 已接入，`submit`/`ready` 守卫未含 `activeTurnId`，运行中仍可排队发送 |
| B 附件失败文案与交互 | **PASS** | 文案为 `有附件上传失败，可点重试`；`ComposerContext.tsx` 独立「重试」按钮保留，failed 文件名按钮可点且等价 `onRetry` |
| C 触控 Enter | **PASS** | `keyboardIntent.ts` `composerEnterIntent`：桌面纯 Enter、触控 Ctrl/Cmd+Enter、Shift+Enter 换行、`repeat` 不提交；`onKeyDown` 三重 IME 防护与 `matchMedia` typeof 容错保留 |
| D CardSheet IME / 断线 | **PASS** | `CardSheet.tsx` 有 `composing` ref + compositionStart/End + `sheetKeyIntent`(isComposing/composing/229)；`repeat`/`!connected` 时 Enter 不提交、Escape 仍关闭；`fire` 断线早退；切换 alternate 清空 `text`；placeholder 用 `action.input?.placeholder ?? '补充说明…'` |
| E 断线输入一致性 | **PASS** | 三处输入均可离线打草稿：composer textarea、`card__quick-input`（已去 disabled）、sheet input；发送/CTA 仍禁用，`sendQuick`/`fire` 有 `!connected` 守卫 |
| F 过期确认层自动关闭 | **PASS** | `MissionCard.tsx` `useEffect` 按 `commands` 中的 id 判存，失效即 `setSheetAction(null)`；`commands` 每渲染新数组但仅失效时置空，无循环 |
| G ComposerContext 文件名重试 | **PASS** | failed→`onRetry`、ready→`onPreview`、uploading 仍 `disabled`；重试按钮保留 |

## 回归项

- 停止按钮、看板双列、几何 CSS：**PASS（未改动）**，`git show HEAD --name-only` 无 `frontend/src/styles/**`，仅测试中存在 `not.toContain('mission-composer__stop')` 断言。
- 原有断言「offline disables send」「无停止按钮」「card structure」保留；新增 `composer-card-interactions.test.ts` 11 例真实 React 交互覆盖触控/IME/离线/过期关闭。

## 遗留 / 风险（均非阻断，无需改产品代码）

1. NOTES 的 hash 已在**未提交的工作区改动**里修正为 `ec3ff1bb…`；`codex-review-composer-card-logic.md` 仍为未跟踪文件，建议一并本地提交以便追溯。
2. A 的 receipt 顺序（processing→pending→dispatched）按 brief 第 6 条实现；若 `dispatchedTurnId === receipt.turn_id` 且同时 processing，显示「主脑处理中」而非「已派单」，属需求口径边界，不宜私改。
3. `is-sending` class / `aria-busy` 来自 motion brief 可选项，无 CSS 配套，轻微越界但不构成视觉改版。
4. `fakeDom.ts` / `interactionHarness.ts` 为自建最小 DOM 替身，`m2-ui-design.test.ts` 存在字符串级脆弱断言；建议后续引入 jsdom/testing-library 或浏览器 smoke。
5. F 仅校验 `sheetAction`（initial）的 id；`CardSheet` 内部切到 alternate 后若该 alternate 被任务态移除而 initial 仍合法，CTA 可能仍可点。brief 未要求，记录备查。

## 总结

A–G 全部 **PASS**，回归项全部 PASS，测试覆盖充分；与 codex 交叉评审结论一致，未发现需立即修产品代码的正确性 bug。

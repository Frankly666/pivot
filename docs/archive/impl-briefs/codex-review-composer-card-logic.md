# 交叉评审：输入舱 + 任务卡逻辑/状态修正

- 评审对象：`ec3ff1b`（`fix(frontend): harden composer and card interaction states`），分支 `feat/console-visual-restoration`
- 依据：`_impl-briefs/composer-card-logic-2026-12-07.md` / `-NOTES.md`
- 复核：`cd frontend && npm run typecheck`、`npm test`（6 文件 / 70 例全绿）、`npm run build` 均通过；工作区干净、未 push

## 逐项结论

| 项 | 结论 | 说明 |
| --- | --- | --- |
| A 状态优先级 / pending 括号 | **PASS** | `composerStatus.ts` 按 brief 严格优先级实现；pending 括号正确；receipt 具体态压过泛化排队；`MissionComposer` 已接入，`ready`/`submit` 守卫未变，运行中仍可排队发送 |
| B 附件失败文案 + 重试点击 | **PASS** | 文案为 `有附件上传失败，可点重试`；独立「重试」按钮保留，失败态点文件名等价触发 `onRetry` |
| C 触控 Enter | **PASS** | `composerEnterIntent` 桌面纯 Enter、触控 Ctrl/Cmd+Enter、Shift+Enter 换行、`repeat` 不重复发送；IME 三重防护与 `matchMedia` 容错保留 |
| D CardSheet IME / 断线 | **PASS** | 补 `composing` ref + compositionStart/End + keyCode 229；`sheetKeyIntent` 在 `repeat`/断线时 Enter 不提交、Escape 仍关闭；切换 alternate 清空 `text`；placeholder 优先 `action.input?.placeholder` |
| E 离线草稿一致性 | **PASS** | composer textarea、`card__quick-input`、sheet input 均可编辑；发送/CTA 与 `fire` 在断线禁用或直接 return，离线草稿重连后可发送 |
| F 过期确认层自动关闭 | **PASS** | `MissionCard` 的 `useEffect` 按 `commands` 中的 id 判存，任务态/门禁变化会关闭失效 sheet；仍合法时保持打开 |
| G ComposerContext 文件名重试 | **PASS** | failed → `onRetry`，ready → `onPreview`，uploading 仍 disabled；重试按钮保留 |

## 回归项

- 停止按钮：**PASS（无新增）**，`rg` 未见 `mission-composer__stop`/`onStop`/「停止当前回合」；既有 `not.toContain('停止')` 断言保留。
- 双列看板：**PASS（未改动）**，`missionProjection` 仍固定 `待拍板`/`进行中` 两列，`--cols` 与 `.board` 网格规则未变；两列断言 `data-mission-section` 保留。
- 几何 CSS：**PASS（HEAD 零改动）**，`git show HEAD --name-only` 无 `frontend/src/styles/**`；640 / 320 / 40 / 298×156 数值仍与之前提交一致。
- push：**PASS（未 push）**，本地 `[ahead 5]`，`origin/feat/console-visual-restoration` 仍为 `f09c908`。

## 遗留 / 风险

1. **NOTES 的 commit hash 过期**：记为 `44b33068…`，实际 HEAD 是 amend 后的 `ec3ff1bb…`；`44b3306` 已不是 HEAD 祖先（reflog 可见多次 amend）。建议修正 NOTES，便于追溯。
2. **A 的细微优先级（疑似残留、非阻断）**：`composerStatusLine` 把 `主脑处理中` 与 `服务端已收件 · 排队中` 放在 `已派单` 之前；brief 第 6 条顺序也是 processing → pending → dispatched，故属按稿实现。但语义上 receipt 已是 `processing`/`pending` 时若同时 `dispatchedTurnId === receipt.turn_id`，会显示 `主脑处理中` 而非 `已派单`（例：receipt(`processing`,'t1') + activeTurnId/Status=`t1`/processing + dispatchedTurnId='t1'）。这属于 brief 自身顺序造成的边界，若要「已派单优先」需先改需求口径，不建议在本 PR 私自调整。
3. **附带改动超出本 brief**：`is-sending` class 与 `aria-busy` 来自 motion brief 可选项，纯逻辑且无 CSS 配套（当前无 `.is-sending` 样式），不算视觉改版；但严格来说属轻微越界，记录备查。
4. **`card__quick-input` 断线 placeholder 未改**：brief 允许「简短提示或保持原文」，实现选择保持原文，符合约束。

## 测试充分性

- **充分**：`m2-ui-design.test.ts` 对 A（表驱动优先级、pending 括号语义、断线优先、dispatched 作用域）、C/D 的纯函数、B 的文案与 DOM 语义都有断言；`composer-card-interactions.test.ts` 用 11 例真实 React 客户端交互覆盖桌面/触控 Enter、IME/repeat/离线、运行中排队发送、附件失败重试、卡片离线草稿、sheet IME/断线/切换动作/过期关闭（含正反例）。原有「无停止按钮」「offline disables send」「card structure」「两列看板」断言均保留并细化。
- **可改进（非 FAIL）**：`fakeDom.ts` / `interactionHarness.ts` 是自建最小 DOM 替身（无 jsdom），事件冒泡、受控 input value tracker 与 `matchMedia` 均为简化实现，交互结果不等价于浏览器；`m2-ui-design.test.ts` 的 `expect(html).not.toContain('<input disabled=""')` 与 `card__quick-input" disabled=""` 属字符串级脆弱断言，React 属性顺序变化易误报。建议后续引入 jsdom/testing-library 或至少补一条真实浏览器 smoke。
- 未见对 `lastTurnStatus` 更新 receipt 状态驱动状态文案的交互断言，但纯函数已覆盖各 status，属可接受缺口。

## 总结

A–G 全部 PASS，回归项全部 PASS，测试覆盖充分；无发现需要立刻修产品代码的明确正确性 bug，故未改任何产品代码、未 push。仅需修正 NOTES 中的 commit hash，并确认第 2 条优先级边界是否符合预期。

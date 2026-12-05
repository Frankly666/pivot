/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-registry__workbench.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:639 (data-act="atts")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
import { lazy } from 'react'

/** Single top-level workbench dialog host (ONE modal, ONE close).
 *  AppShell imports only this registry (F2); the dialog embeds the Pivot2
 *  model picker as a collapsible parent region. */
export const WorkbenchModalHost = lazy(() => import('../features/workbench/WorkbenchModal'))

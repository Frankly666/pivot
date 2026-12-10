/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-registry__settings.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:303 (data-act="settings-pref")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
/** Settings registry: data-driven panels (schema + custom). SettingsModal reads this list (F2). */

import { lazy, type ComponentType, type LazyExoticComponent } from 'react'
import type { ScreenProps } from './types'

export interface SettingsEntry {
  readonly id: string
  readonly group: string
  readonly title: string
  readonly order: number
  readonly pane: LazyExoticComponent<ComponentType<ScreenProps>>
}

const SchemaSettingsPane = lazy(() => import('../features/settings/SchemaSettingsPane'))
const OrcaAgentsPane = lazy(() => import('../features/settings/OrcaAgentsPane'))
const SafetySettingsPane = lazy(() => import('../features/settings/SafetySettingsPane'))

export const SettingsModalHost = lazy(() => import('../features/settings/SettingsModal'))

/** SA-46 · in-shell worker CollectionPage host. Exposed from the registry so AppShell
 *  stays registry-driven (F2) instead of reaching into features/settings directly. */
export const WorkerSurfaceHost = lazy(() => import('../features/settings/OrcaAgentsPane'))

export const SETTINGS_PANES: readonly SettingsEntry[] = [
  { id: 'appearance', group: '外观', title: '外观', order: 20, pane: SchemaSettingsPane },
  { id: 'executors', group: 'worker', title: 'worker', order: 25, pane: OrcaAgentsPane },
  { id: 'safety', group: '安全与记忆', title: '安全与记忆', order: 30, pane: SafetySettingsPane },
]

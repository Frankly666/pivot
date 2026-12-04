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
const SafetySettingsPane = lazy(() => import('../features/settings/SafetySettingsPane'))

export const SettingsModalHost = lazy(() => import('../features/settings/SettingsModal'))

export const SETTINGS_PANES: readonly SettingsEntry[] = [
  { id: 'appearance', group: '外观', title: '外观', order: 20, pane: SchemaSettingsPane },
  { id: 'safety', group: '安全与记忆', title: '安全与记忆', order: 30, pane: SafetySettingsPane },
]

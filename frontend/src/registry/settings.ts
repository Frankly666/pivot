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
const WorkersSettingsPane = lazy(() => import('../features/settings/WorkersSettingsPane'))
const ChannelsSettingsPane = lazy(() => import('../features/settings/ChannelsSettingsPane'))
const SafetySettingsPane = lazy(() => import('../features/settings/SafetySettingsPane'))

export const SettingsModalHost = lazy(() => import('../features/settings/SettingsModal'))

export const SETTINGS_PANES: readonly SettingsEntry[] = [
  { id: 'model', group: '模型与外观', title: '模型与外观', order: 10, pane: SchemaSettingsPane },
  { id: 'workers', group: '执行机', title: '执行机与能力', order: 20, pane: WorkersSettingsPane },
  { id: 'channels', group: '渠道', title: '渠道接入', order: 30, pane: ChannelsSettingsPane },
  { id: 'safety', group: '安全与记忆', title: '安全与记忆', order: 40, pane: SafetySettingsPane },
]

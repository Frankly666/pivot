import { lazy } from 'react'
import { loadSettingsModal, loadWorkerSurface, useViews, views } from './plugins'
export type { SettingsEntry } from './plugins'
export const SettingsPageHost = lazy(loadSettingsModal)
export const WorkerSurfaceHost = lazy(loadWorkerSurface)
export const SETTINGS_PANES = views.settings
export function useSettingsPanes() {
  return useViews().settings
}

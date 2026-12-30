import { lazyPreloaded, loadSettingsModal, loadWorkerSurface, useViews, views } from './plugins'
export type { SettingsEntry } from './plugins'
export const SettingsPageHost = lazyPreloaded('host:settings', loadSettingsModal)
export const WorkerSurfaceHost = lazyPreloaded('settings:executors', loadWorkerSurface)
export const SETTINGS_PANES = views.settings
export function useSettingsPanes() {
  return useViews().settings
}

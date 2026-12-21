import { lazy } from 'react'
import { loadSettingsModal, loadWorkerSurface, views } from './plugins'
export type { SettingsEntry } from './plugins'
export const SettingsPageHost = lazy(loadSettingsModal)
export const WorkerSurfaceHost = lazy(loadWorkerSurface)
export const SETTINGS_PANES = views.settings

import { lazy } from 'react'
import { views } from './plugins'
export type { SettingsEntry } from './plugins'
export const SettingsPageHost = lazy(() => import('../features/settings/SettingsModal'))
export const WorkerSurfaceHost = lazy(() => import('../features/settings/ExecutorsPane'))
export const SETTINGS_PANES = views.settings

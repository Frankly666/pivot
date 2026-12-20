import { lazy } from 'react'
import { loadSettingsBase, views } from './plugins'
export type { SettingsEntry } from './plugins'
export const SettingsPageHost = lazy(() => loadSettingsBase().then(() => import('../features/settings/SettingsModal')))
export const WorkerSurfaceHost = lazy(() => loadSettingsBase().then(() => import('../features/settings/ExecutorsPane')))
export const SETTINGS_PANES = views.settings

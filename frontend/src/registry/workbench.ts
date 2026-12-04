import { lazy } from 'react'

/** Single top-level workbench dialog host (ONE modal, ONE close).
 *  AppShell imports only this registry (F2); the dialog embeds the Pivot2
 *  model picker as a collapsible parent region. */
export const WorkbenchModalHost = lazy(() => import('../features/workbench/WorkbenchModal'))

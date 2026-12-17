import type { ComposerModelView } from './composerModels'

// Explicit overrides must satisfy both the POST contract and the live,
// verified catalog. A saved name is not evidence of current availability.
const allowed = ['workbuddy/hy4std', 'workbuddy/hy4flash'] as const

export function workerModels(catalog: ComposerModelView) {
  return catalog.state === 'verified'
    ? allowed.filter(id => catalog.models.some(model => model.id === id))
    : []
}

/** Omission inherits the saved preference. An empty string would explicitly
 * bypass it and use the executor/plugin default, a different backend action. */
export function workerOverride(taskId: string | undefined, selected: string, catalog: ComposerModelView) {
  return taskId ? undefined : workerModels(catalog).find(id => id === selected)
}

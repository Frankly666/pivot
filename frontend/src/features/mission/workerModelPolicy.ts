import type { ComposerModelView } from './composerModels'

// Explicit overrides must satisfy both the POST contract (`provider/model`) and
// the live, verified catalog. Exclude routing aliases and echo probes.
function isAllowedWorkerModel(id: string): boolean {
  return id.includes('/') && !/(^|\/)(auto|echo($|[-_]))/i.test(id)
}

export function workerModels(catalog: ComposerModelView) {
  if (catalog.state !== 'verified') return []
  const seen = new Set<string>()
  const out: string[] = []
  for (const model of catalog.models) {
    if (!isAllowedWorkerModel(model.id) || seen.has(model.id)) continue
    seen.add(model.id)
    out.push(model.id)
  }
  return out
}

/** Omission inherits the saved preference. An empty string would explicitly
 * bypass it and use the executor/plugin default, a different backend action. */
export function workerOverride(taskId: string | undefined, selected: string, catalog: ComposerModelView) {
  return taskId ? undefined : workerModels(catalog).find(id => id === selected)
}

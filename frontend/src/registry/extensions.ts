/** Zero-config auto-discovery for drop-in UI extensions under `extensions/<slug>/frontend.{ts,tsx}`.
 *
 * Each extension module exports a `UIPluginBundle` as `default`. Faults in one
 * extension are isolated and recorded so a broken extension never crashes the shell.
 */

import { registerPluginBundle, type UIPluginBundle } from './plugins'

export interface ExtensionLoadError {
  readonly path: string
  readonly error: string
}

const extensionErrors: ExtensionLoadError[] = []
const mountedDisposers: Array<() => void> = []
let bootstrapped = false

function isBundle(value: unknown): value is UIPluginBundle {
  if (!value || typeof value !== 'object') return false
  const rec = value as Record<string, unknown>
  return typeof rec.id === 'string' && typeof rec.name === 'string'
}

export function loadExtensionModules(
  modules: Readonly<Record<string, { readonly default?: unknown }>>,
): () => void {
  const localDisposers: Array<() => void> = []
  for (const [path, mod] of Object.entries(modules)) {
    const candidate = mod?.default
    if (!isBundle(candidate)) {
      extensionErrors.push({ path, error: 'extension module default export must be a UIPluginBundle' })
      continue
    }
    try {
      localDisposers.push(registerPluginBundle(candidate))
    } catch (cause) {
      extensionErrors.push({
        path,
        error: cause instanceof Error ? cause.message : String(cause),
      })
    }
  }
  return () => {
    for (let i = localDisposers.length - 1; i >= 0; i -= 1) {
      try { localDisposers[i]() } catch { /* best-effort teardown */ }
    }
  }
}

export function mountDiscoveredExtensions(): void {
  if (bootstrapped) return
  bootstrapped = true
  const discovered = import.meta.glob<{ readonly default?: unknown }>(
    '../../../extensions/*/frontend.{ts,tsx}',
    { eager: true },
  )
  mountedDisposers.push(loadExtensionModules(discovered))
}

export function getExtensionErrors(): readonly ExtensionLoadError[] {
  return extensionErrors
}

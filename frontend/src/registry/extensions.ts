/** Zero-config auto-discovery and live hot-toggle for drop-in UI extensions
 * under `extensions/<slug>/frontend.{ts,tsx}`.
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
const knownBundles = new Map<string, UIPluginBundle>()
const activeDisposers = new Map<string, () => void>()
let bootstrapped = false

function isBundle(value: unknown): value is UIPluginBundle {
  if (!value || typeof value !== 'object') return false
  const rec = value as Record<string, unknown>
  return typeof rec.id === 'string' && typeof rec.name === 'string'
}

function extSlug(path: string, bundle: UIPluginBundle): string {
  const match = path.match(/extensions\/([^/]+)\//)
  if (match?.[1]) return match[1]
  return bundle.id.startsWith('ext.') ? bundle.id.slice(4) : bundle.id
}

export function setExtensionEnabled(extId: string, enabled: boolean): boolean {
  const bundle = knownBundles.get(extId)
  if (!bundle) return false
  const existing = activeDisposers.get(extId)
  if (!enabled) {
    if (existing) {
      activeDisposers.delete(extId)
      try { existing() } catch { /* best-effort teardown */ }
    }
    return true
  }
  if (existing) return true
  try {
    activeDisposers.set(extId, registerPluginBundle(bundle))
    return true
  } catch (cause) {
    extensionErrors.push({
      path: `ext:${extId}`,
      error: cause instanceof Error ? cause.message : String(cause),
    })
    return false
  }
}

export function syncExtensionStates(extensions: readonly { readonly id: string; readonly enabled: boolean }[]): void {
  for (const ext of extensions) {
    setExtensionEnabled(ext.id, ext.enabled)
  }
}

export function loadExtensionModules(
  modules: Readonly<Record<string, { readonly default?: unknown }>>,
): () => void {
  const slugs: string[] = []
  for (const [path, mod] of Object.entries(modules)) {
    const candidate = mod?.default
    if (!isBundle(candidate)) {
      extensionErrors.push({ path, error: 'extension module default export must be a UIPluginBundle' })
      continue
    }
    const slug = extSlug(path, candidate)
    knownBundles.set(slug, candidate)
    slugs.push(slug)
    setExtensionEnabled(slug, true)
  }
  return () => {
    for (let i = slugs.length - 1; i >= 0; i -= 1) {
      const slug = slugs[i]
      setExtensionEnabled(slug, false)
      knownBundles.delete(slug)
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
  loadExtensionModules(discovered)
}

export function getExtensionErrors(): readonly ExtensionLoadError[] {
  return extensionErrors
}

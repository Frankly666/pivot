/**
 * Appearance mode: light / dark / follow the system.
 *
 * This is deliberately separate from the light colour scheme stored in
 * `pivot2.theme` (frost / paper / pure). The mode only decides whether the
 * page is painted with the light tokens or with the Multica dark tokens that
 * already live under `.dark` / `:root[data-theme^='dark']`; it never replaces
 * the chosen colour scheme.
 *
 * `frontend/index.html` runs the same rule before the first paint so a dark
 * page never flashes light. Keep the key, the default and the resolution in
 * step with that script.
 */

export type AppearanceMode = 'light' | 'dark' | 'system'
export type ResolvedAppearance = 'light' | 'dark'

export const APPEARANCE_MODE_KEY = 'pivot2.appearanceMode'
/**
 * No saved mode → follow the system, as Multica's theme provider does
 * (`defaultTheme="system"`, `enableSystem`).
 */
export const DEFAULT_APPEARANCE_MODE: AppearanceMode = 'system'

const MODES: readonly string[] = ['light', 'dark', 'system']

export function isAppearanceMode(value: unknown): value is AppearanceMode {
  return typeof value === 'string' && MODES.includes(value)
}

export function readAppearanceMode(): AppearanceMode {
  try {
    const raw = window.localStorage.getItem(APPEARANCE_MODE_KEY)
    return isAppearanceMode(raw) ? raw : DEFAULT_APPEARANCE_MODE
  } catch {
    return DEFAULT_APPEARANCE_MODE
  }
}

export function writeAppearanceMode(mode: AppearanceMode): void {
  try {
    window.localStorage.setItem(APPEARANCE_MODE_KEY, mode)
  } catch {
    // Storage can be unavailable (private mode, blocked cookies). The mode then
    // lasts for this page view only.
  }
}

export function systemAppearance(): ResolvedAppearance {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return 'light'
  return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
}

export function resolveAppearance(mode: AppearanceMode): ResolvedAppearance {
  return mode === 'system' ? systemAppearance() : mode
}

/** Paints the page with the tokens for `mode` by toggling `.dark` on <html>. */
export function applyAppearance(mode: AppearanceMode): ResolvedAppearance {
  const resolved = resolveAppearance(mode)
  document.documentElement.classList.toggle('dark', resolved === 'dark')
  return resolved
}

/* ── Store: one value per page, so React can subscribe without owning it ── */

let current: AppearanceMode = readAppearanceMode()
const listeners = new Set<() => void>()

function emit(): void {
  listeners.forEach((listener) => listener())
}

/** Current saved mode. Stable between changes, as useSyncExternalStore requires. */
export function getAppearanceMode(): AppearanceMode {
  return current
}

export function subscribeAppearance(listener: () => void): () => void {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}

/** Saves the mode and repaints the page. */
export function setAppearanceMode(mode: AppearanceMode): void {
  current = mode
  writeAppearanceMode(mode)
  applyAppearance(mode)
  emit()
}

let watching = false

/**
 * Keeps the page in step with the outside world, once per page load:
 * the OS flipping its colour scheme while the user chose "follow the system",
 * and the mode being changed in another tab. Safe to call repeatedly.
 */
export function watchAppearance(): void {
  if (watching || typeof window === 'undefined') return
  watching = true

  if (typeof window.matchMedia === 'function') {
    const query = window.matchMedia('(prefers-color-scheme: dark)')
    query.addEventListener('change', () => {
      if (current === 'system') {
        applyAppearance('system')
        emit()
      }
    })
  }

  window.addEventListener('storage', (event) => {
    if (event.key !== APPEARANCE_MODE_KEY || !isAppearanceMode(event.newValue)) return
    current = event.newValue
    applyAppearance(current)
    emit()
  })
}

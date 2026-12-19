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
  document.documentElement.style.colorScheme = resolved
  document.querySelector('meta[name=theme-color]')?.setAttribute('content', resolved === 'dark' ? '#111111' : '#fafafa')
  return resolved
}

/* ── Store: one value per page, so React can subscribe without owning it ── */

export type Material = 'A' | 'B' | 'C'
export type Density = 'compact' | 'default' | 'comfortable'
type DisplayOptions = Readonly<{
  material: Material
  density: Density
  reduceMotion: boolean
  highContrast: boolean
}>

// Keep each dimension independent: changing material must not reset another tab's choices.
const keys = {
  material: 'pivot2.material',
  density: 'pivot2.density',
  reduceMotion: 'pivot2.reduceMotion',
  highContrast: 'pivot2.highContrast',
}

function readDisplayOptions(): DisplayOptions {
  const read = (key: string) => {
    try { return window.localStorage.getItem(key) } catch { return null }
  }
  const material = read(keys.material)
  const density = read(keys.density)
  return {
    material: material === 'B' || material === 'C' ? material : 'A',
    density: density === 'compact' || density === 'comfortable' ? density : 'default',
    reduceMotion: read(keys.reduceMotion) === 'true',
    highContrast: read(keys.highContrast) === 'true',
  }
}

let display = readDisplayOptions()
export const getDisplayOptions = () => display
export const getMotionPreference = () => display.reduceMotion

function applyDisplayOptions(): void {
  const data = document.documentElement.dataset
  data.material = display.material
  data.density = display.density
  data.reducedMotion = String(display.reduceMotion)
  data.contrast = display.highContrast ? 'high' : 'normal'
}

export function setDisplayOption<K extends keyof DisplayOptions>(key: K, value: DisplayOptions[K]): void {
  if (display[key] === value) return
  display = { ...display, [key]: value }
  try { window.localStorage.setItem(keys[key], String(value)) } catch { /* Page-local if blocked. */ }
  applyDisplayOptions()
  emit()
}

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
  applyDisplayOptions()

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
    if (event.storageArea !== window.localStorage) return
    const modeChanged = event.key === null || event.key === APPEARANCE_MODE_KEY
    const displayChanged = event.key === null || Object.values(keys).includes(event.key)
    if (modeChanged) {
      current = readAppearanceMode()
      applyAppearance(current)
    }
    if (displayChanged) {
      display = readDisplayOptions()
      applyDisplayOptions()
    }
    if (modeChanged || displayChanged) emit()
  })
}

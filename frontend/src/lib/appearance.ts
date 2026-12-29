/**
 * Appearance mode: light / dark / follow the system.
 *
 * Pivot uses a single Orca-aligned monochrome palette in both light and dark
 * modes. This store controls the active light/dark/system mode plus density,
 * reduced motion and contrast preferences.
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
  const root = document.documentElement
  const isDark = resolved === 'dark'
  if (root.classList.contains?.('dark') !== isDark) root.classList.toggle('dark', isDark)
  if (root.dataset && root.dataset.mantineColorScheme !== resolved) root.dataset.mantineColorScheme = resolved
  if (root.style.colorScheme !== resolved) root.style.colorScheme = resolved
  const nextThemeColor = isDark ? '#0a0a0a' : '#f3f3f5'
  const meta = document.querySelector('meta[name=theme-color]')
  if (meta && meta.getAttribute?.('content') !== nextThemeColor) meta.setAttribute('content', nextThemeColor)
  return resolved
}

/* ── Store: one value per page, so React can subscribe without owning it ── */

export type Material = 'A'
export type Density = 'compact' | 'default' | 'comfortable'
type DisplayOptions = Readonly<{
  material: Material
  density: Density
  reduceMotion: boolean
  highContrast: boolean
}>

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
  const density = read(keys.density)
  return {
    material: 'A',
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
let lastPointer: { x: number; y: number } | null = null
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

/** Saves the mode and repaints the page smoothly (radial circular View Transition wipe when available). */
export function setAppearanceMode(mode: AppearanceMode): void {
  const prevDark = typeof document !== 'undefined' && typeof document.documentElement?.classList?.contains === 'function'
    ? document.documentElement.classList.contains('dark')
    : resolveAppearance(current) === 'dark'
  current = mode
  writeAppearanceMode(mode)
  const nextDark = resolveAppearance(mode) === 'dark'
  type ViewTransitionLike = { ready?: Promise<void>; finished?: Promise<void> }
  const doc = typeof document !== 'undefined'
    ? (document as Document & { startViewTransition?: (cb: () => void) => ViewTransitionLike })
    : null
  const canAnimate = Boolean(
    doc
    && import.meta.env.MODE !== 'test'
    && prevDark !== nextDark
    && !display.reduceMotion
    && !window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    && typeof doc.startViewTransition === 'function',
  )
  if (canAnimate && doc?.startViewTransition) {
    const root = document.documentElement
    const originX = lastPointer?.x ?? Math.round(window.innerWidth * 0.5)
    const originY = lastPointer?.y ?? Math.round(window.innerHeight * 0.25)
    const maxRadius = Math.hypot(
      Math.max(originX, window.innerWidth - originX),
      Math.max(originY, window.innerHeight - originY),
    )
    root.dataset.themeSwitching = 'true'
    const clearSwitch = () => {
      window.clearTimeout(fallbackTimer)
      delete root.dataset.themeSwitching
    }
    const fallbackTimer = window.setTimeout(clearSwitch, 450)
    const transition = doc.startViewTransition(() => {
      applyAppearance(mode)
      emit()
    })
    transition?.finished?.then(clearSwitch, clearSwitch)
    transition?.ready?.then(() => {
      root.animate(
        {
          clipPath: [
            `circle(0px at ${originX}px ${originY}px)`,
            `circle(${Math.ceil(maxRadius)}px at ${originX}px ${originY}px)`,
          ],
        },
        {
          duration: 280,
          easing: 'cubic-bezier(0.22, 1, 0.36, 1)',
          pseudoElement: '::view-transition-new(root)',
        },
      )
    }).catch(() => {})
    return
  }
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
  window.addEventListener('pointerdown', (e) => {
    lastPointer = { x: Math.round(e.clientX), y: Math.round(e.clientY) }
  }, { passive: true, capture: true })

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

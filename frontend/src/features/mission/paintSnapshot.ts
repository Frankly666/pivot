import { captureBoardSnapshot, getSharedSnapshotCanvas, snapshotScale, type BoardSnapshot } from './boardSnapshot'

type PaintContext = CanvasRenderingContext2D & {
  drawElementImage?: (node: HTMLElement, x: number, y: number, width: number, height: number) => void
}

interface CachedBoardSnapshot {
  host: HTMLElement
  mode: 'native' | 'fallback'
  dark: boolean
  width: number
  height: number
  at: number
  frame: BoardSnapshot
}

let cachedSnapshot: CachedBoardSnapshot | null = null
let cacheDirty = true
let cancelWarm: (() => void) | null = null
let warmTimer = 0
let warmIdle = 0

function cancelWarmSchedule() {
  if (warmTimer) { clearTimeout(warmTimer); warmTimer = 0 }
  if (warmIdle && typeof cancelIdleCallback === 'function') { cancelIdleCallback(warmIdle); warmIdle = 0 }
  cancelWarm?.()
  cancelWarm = null
}

/** Mark the cached board shell snapshot dirty without cancelling or spamming idle warm timers. */
export function markBoardSnapshotDirty() {
  cacheDirty = true
}

/** Mark the cached board shell snapshot dirty and release its canvas reference. */
export function invalidateBoardSnapshot() {
  cacheDirty = true
  cachedSnapshot = null
  cancelWarmSchedule()
}

function nativePaintMode(): 'native' | 'fallback' {
  return typeof CanvasRenderingContext2D !== 'undefined'
    && typeof (CanvasRenderingContext2D.prototype as PaintContext).drawElementImage === 'function'
    ? 'native'
    : 'fallback'
}

function canReuseCache(host: HTMLElement, mode: 'native' | 'fallback', dark: boolean, width: number, height: number): CachedBoardSnapshot | null {
  if (cacheDirty || !cachedSnapshot) return null
  if (cachedSnapshot.host !== host || cachedSnapshot.mode !== mode || cachedSnapshot.dark !== dark) return null
  if (cachedSnapshot.width !== Math.round(width) || cachedSnapshot.height !== Math.round(height)) return null
  if (performance.now() - cachedSnapshot.at > 1_500) return null
  return cachedSnapshot
}

function overlayActive() {
  const ds = document.body?.dataset
  return !!(ds?.globalStageOpen || ds?.taskDrawerOpen || ds?.modalOpen || ds?.gateOpen)
}

/** Pre-warm the board shell snapshot during idle time so the first shockwave click skips cloneNode/layout. */
export function warmBoardSnapshot(host: HTMLElement, delayMs = 240) {
  cancelWarmSchedule()
  const schedule = () => {
    warmTimer = 0
    const run = () => {
      warmIdle = 0
      if (!host.isConnected || document.hidden || overlayActive()) return
      if (!cacheDirty && cachedSnapshot?.host === host) return
      cancelWarm = paintSnapshot(host, () => { cancelWarm = null }, true)
    }
    if (typeof requestIdleCallback === 'function') warmIdle = requestIdleCallback(run, { timeout: 500 })
    else run()
  }
  warmTimer = window.setTimeout(schedule, delayMs)
}

// Capture a single browser paint. No live DOM reads inside the animation loop.
export function paintSnapshot(host: HTMLElement, ready: (frame: BoardSnapshot | null) => void, reuseBoardCanvas = false) {
  const isCard = host.matches('.card, .board-todo')
  const { width, height } = host.getBoundingClientRect()
  const mode = nativePaintMode()
  const dark = document.documentElement.classList.contains('dark')
  if (!isCard && reuseBoardCanvas && width && height) {
    const hit = canReuseCache(host, mode, dark, width, height)
    if (hit) { ready(hit.frame); return () => {} }
  }
  const storeCache = (frame: BoardSnapshot | null) => {
    if (!isCard && reuseBoardCanvas && frame && host.isConnected && !overlayActive()) {
      cachedSnapshot = { host, mode, dark, width: Math.round(width), height: Math.round(height), at: performance.now(), frame }
      cacheDirty = false
    }
    ready(frame)
  }
  const fallback = () => storeCache(captureBoardSnapshot(host, reuseBoardCanvas ? getSharedSnapshotCanvas() : undefined))
  if (isCard || !width || !height || !host.parentElement || mode !== 'native') {
    fallback()
    return () => {}
  }
  const canvas = document.createElement('canvas')
  const ctx = canvas.getContext('2d') as PaintContext | null
  if (!ctx?.drawElementImage) { fallback(); return () => {} }
  const dpr = snapshotScale(width, height)
  canvas.width = Math.round(width * dpr)
  canvas.height = Math.round(height * dpr)
  canvas.setAttribute('content', 'drawable')
  canvas.inert = true
  canvas.setAttribute('aria-hidden', 'true')
  canvas.style.cssText = `position:fixed;top:0;left:0;pointer-events:none;opacity:0;contain:strict;width:${width}px;height:${height}px`
  const copy = host.cloneNode(true) as HTMLElement
  copy.setAttribute('drawable', '')
  copy.style.cssText += `;width:${width}px;height:${height}px;transform:none;animation:none;transition:none;position:relative;inset:auto;contain:strict`
  const scrollers = '.mc-rail,.mc-rail__spaces,.scroll,.col__scroll,.board,.mc-panel__body,.wall,.mc-panel__scroll,.board-shortcuts'
  const offsets = Array.from(host.querySelectorAll(scrollers), el => [el.scrollLeft, el.scrollTop])
  const targets = copy.querySelectorAll(scrollers)
  for (const el of copy.querySelectorAll('[id]')) el.removeAttribute('id')
  copy.querySelectorAll('canvas,iframe,.board-float-dispatch,.mobile-panel-backdrop,[data-board-drawer],.global-stage-scrim,.mc-search__overlay').forEach(el => el.remove())
  copy.querySelector('[data-mobile-open]')?.removeAttribute('data-mobile-open')
  if (host.matches('[data-pivot-shell]') && !host.querySelector('.mc-panel')?.getClientRects().length) {
    copy.querySelector('.mc-panel')?.remove()
  }
  const workspace = copy.querySelector('.pivot-workspace')
  workspace?.removeAttribute('data-peek-open')
  workspace?.removeAttribute('data-task-board-docked')
  workspace?.removeAttribute('data-drawer-mode')
  workspace?.removeAttribute('data-drawer-active')
  canvas.append(copy)
  ;(host.matches('[data-pivot-shell]') ? document.body : host.parentElement).append(canvas)
  offsets.forEach(([x, y], i) => {
    if (x || y) targets[i]?.scrollTo({ left: x, top: y, behavior: 'instant' })
  })
  let finished = false
  const clean = () => {
    finished = true
    clearTimeout(timer)
    canvas.removeEventListener('paint', draw)
    canvas.remove()
    copy.remove()
  }
  function draw() {
    if (finished) return
    try {
      ctx!.drawElementImage!(copy, 0, 0, canvas.width, canvas.height)
    } catch {
      clean()
      fallback()
      return
    }
    clean()
    storeCache({ canvas, width, height, dpr })
  }
  const timer = window.setTimeout(() => { clean(); fallback() }, 55)
  canvas.addEventListener('paint', draw)
  return clean
}

import { useEffect, type RefObject } from 'react'
import { captureCapsuleOrigin } from './cardContinuity'
import { snapshotScale } from './boardSnapshot'
import { invalidateBoardSnapshot, markBoardSnapshotDirty, paintSnapshot, warmBoardSnapshot } from './paintSnapshot'
import { createShockwaveRenderer, type ShockwaveFrame, type ShockwaveRenderer } from './ShockwaveShader'
import { useReduceMotion } from './boardMotion'
import './ShockwaveLayer.css'

export interface ShockwaveOrigin { readonly x: number; readonly y: number }
type ShockwaveListener = (origin?: HTMLElement | ShockwaveOrigin | null) => void
const listeners = new Set<ShockwaveListener>()
export function triggerBoardShockwave(origin?: HTMLElement | ShockwaveOrigin | null) {
  listeners.forEach(listener => listener(origin))
}

export function parseWaveStop(raw: string): [number, number, number] | null {
  const s = raw.trim()
  const hex6 = /^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(s)
  if (hex6) return [parseInt(hex6[1], 16) / 255, parseInt(hex6[2], 16) / 255, parseInt(hex6[3], 16) / 255]
  const hex3 = /^#([0-9a-f])([0-9a-f])([0-9a-f])$/i.exec(s)
  if (hex3) return [parseInt(hex3[1], 16) * 17 / 255, parseInt(hex3[2], 16) * 17 / 255, parseInt(hex3[3], 16) * 17 / 255]
  const nums = s.match(/\d+(?:\.\d+)?/g)
  if (!nums || nums.length < 3) return null
  return [Number(nums[0]) / 255, Number(nums[1]) / 255, Number(nums[2]) / 255]
}

export function parseWaveStops(stops: readonly string[]): Float32Array | null {
  if (stops.length !== 4) return null
  const values: number[] = []
  for (const stop of stops) {
    const parsed = parseWaveStop(stop)
    if (!parsed) return null
    values.push(parsed[0], parsed[1], parsed[2])
  }
  return Float32Array.from(values)
}

export function waveAt(t: number) {
  const u = Math.min(1, Math.max(0, t / 1000))
  return {
    travel: Math.expm1(-6.2 * u) / Math.expm1(-6.2),
    energy: (1 - u ** 2.2) * Math.min(1, u * 30),
  }
}

// Retain the reference arc near the trigger. On wide screens, limit its curvature
// and extend the tail so the crest crosses the opposite corner before it fades.
export function waveGeometry(width: number, height: number, x: number, fromTop: boolean) {
  const scale = height / 522
  const y = fromTop ? -445 * scale : height + 445 * scale
  const farX = Math.max(x, width - x)
  const aspect = Math.min(1, 431 * scale / farX)
  const corner = Math.hypot(farX * aspect, height + 445 * scale)
  const extra = corner - (height + 445 * scale)
  const radiusAt = (travel: number) => (452 + 528 * travel) * scale + extra * travel ** 6
  return { x, y, scale, aspect, radiusAt }
}

function smoothstep(edge0: number, edge1: number, x: number): number {
  const t = Math.min(1, Math.max(0, (x - edge0) / (edge1 - edge0)))
  return t * t * (3 - 2 * t)
}

// Sample the same curved front in small strips on browsers without WebGL.
function drawFallback(ctx: CanvasRenderingContext2D, source: HTMLCanvasElement, stops: string[],
  { x, y, radius, scale, aspect, energy, dark }: ShockwaveFrame) {
  const { width, height } = source
  const band = 250 * scale
  const stride = Math.max(2, Math.round(5 * scale))
  const step = Math.ceil(width / 24)
  const energyFade = smoothstep(0, 0.16, energy)
  ctx.clearRect(0, 0, width, height)
  for (let left = 0; left < width; left += step) {
    const dx = (left + step / 2 - x) * aspect
    const near = Math.sqrt(Math.max(0, (radius - band) ** 2 - dx * dx))
    const far = Math.sqrt(Math.max(0, (radius + band) ** 2 - dx * dx))
    const start = Math.max(0, Math.floor(y < 0 ? y + near : y - far))
    const end = Math.min(height, y < 0 ? y + far : y - near)
    for (let line = start; line < end; line += stride) {
      const dy = line + stride / 2 - y
      const d = (Math.sqrt(dx * dx + dy * dy) - radius) / scale
      const s = (d - 1) / 68
      const lens = 4.71 * s * Math.exp((1 - s * s) / 2) * energy
      const envelope = Math.exp(d * d * (-0.5 / ((dark ? 110 : 90) ** 2))) * energy
      const activity = Math.max(Math.min(1, Math.abs(lens) * 0.42), Math.min(1, envelope * 1.35))
      const cover = smoothstep(0.015, 0.28, activity) * (1 - smoothstep(140, 250, Math.abs(d))) * energyFade
      if (cover < 0.015) continue
      const k = (lens * scale) / Math.sqrt(dx * dx * aspect * aspect + dy * dy)
      const w = Math.min(step, width - left), h = Math.min(stride, height - line)
      const sx = Math.min(width - w, Math.max(0, left - dx * aspect * k))
      const sy = Math.min(height - h, Math.max(0, line - dy * k))
      ctx.globalAlpha = cover
      ctx.drawImage(source, sx, sy, w, h, left, line, w, h)
    }
  }
  ctx.save()
  ctx.translate(x, y)
  ctx.scale(1 / aspect, 1)
  const gradient = ctx.createRadialGradient(0, 0, Math.max(0, radius - band), 0, 0, radius + band)
  gradient.addColorStop(0, 'transparent')
  stops.forEach((stop, i) => gradient.addColorStop(0.24 + i * 0.17, stop))
  gradient.addColorStop(1, 'transparent')
  ctx.globalCompositeOperation = dark ? 'screen' : 'source-atop'
  ctx.globalAlpha = energy * (dark ? 0.38 : 0.15)
  ctx.fillStyle = gradient
  ctx.fillRect(-x * aspect, -y, width * aspect, height)
  ctx.restore()
}

export function ShockwaveLayer({ containerRef }: { readonly containerRef: RefObject<HTMLDivElement | null> }) {
  const reduce = useReduceMotion()
  useEffect(() => {
    const stage = containerRef.current
    if (!stage || reduce) return
    const host = stage.closest<HTMLElement>('[data-pivot-shell]') ?? stage
    const canvas = document.createElement('canvas')
    canvas.hidden = true
    canvas.className = 'mission-shockwave'
    canvas.setAttribute('aria-hidden','true')
    canvas.dataset.shockwaveLayer = ''
    host.append(canvas)
    // A transient Strict Mode mount must not allocate a second GPU context.
    let renderer: ShockwaveRenderer | undefined
    const wavePalette = new Map<string, { stops: string[]; colors: Float32Array }>()
    const readPalette = (dark: boolean) => {
      const key = `${dark ? 'd' : 'l'}:${document.documentElement.dataset.wave ?? ''}`
      let cached = wavePalette.get(key)
      if (!cached) {
        const style = getComputedStyle(host)
        const stops = [1, 2, 3, 4].map(i => style.getPropertyValue(`--wave-${i}`).trim())
        const colors = parseWaveStops(stops)
        if (!colors) return null
        cached = { stops, colors }
        wavePalette.set(key, cached)
      }
      return cached
    }
    const prepare = () => renderer ??= createShockwaveRenderer(canvas)
    const warmup = requestAnimationFrame(() => {
      const surface = prepare()
      const box = host.getBoundingClientRect()
      if (surface.available && box.width > 0 && box.height > 0) {
        const dpr = snapshotScale(box.width, box.height)
        const cw = Math.round(box.width * dpr)
        const ch = Math.round(box.height * dpr)
        if (canvas.width !== cw) canvas.width = cw
        if (canvas.height !== ch) canvas.height = ch
        surface.resize(canvas.width, canvas.height)
        surface.clear()
      }
      readPalette(document.documentElement.classList.contains('dark'))
      warmBoardSnapshot(host, 240)
    })
    const markDirty = (delay = 500) => {
      invalidateBoardSnapshot()
      warmBoardSnapshot(host, delay)
    }
    const onResize = () => { stop(); markDirty(400) }
    const onScroll = (event: Event) => {
      const target = event.target
      if (target instanceof Element && target.closest('[data-board-drawer],[data-orca-chat-panel]')) return
      markDirty(500)
    }
    const themeObserver = typeof MutationObserver !== 'undefined'
      ? new MutationObserver(() => markDirty(450))
      : null
    themeObserver?.observe(document.documentElement, { attributes: true, attributeFilter: ['class', 'data-material', 'data-density', 'data-wave'] })
    const isShockwaveMutation = (record: MutationRecord) => {
      const target = record.target instanceof Element ? record.target : record.target.parentElement
      if (!target || target.closest('.mission-shockwave')) return true
      if (record.type === 'childList') {
        const changed = [...record.addedNodes, ...record.removedNodes]
        if (changed.length > 0 && changed.every(n => n instanceof Element && n.classList.contains('mission-shockwave'))) return true
      }
      return false
    }
    const contentObserver = typeof MutationObserver !== 'undefined'
      ? new MutationObserver(records => { if (records.some(r => !isShockwaveMutation(r))) markBoardSnapshotDirty() })
      : null
    contentObserver?.observe(host, {
      childList: true,
      subtree: true,
      characterData: true,
      attributes: true,
      attributeFilter: ['class', 'style', 'data-status', 'data-state', 'aria-checked', 'aria-expanded', 'hidden'],
    })
    let raf = 0
    let cancelPaint: (() => void) | undefined
    const stop = () => {
      cancelAnimationFrame(raf)
      cancelPaint?.()
      cancelPaint = undefined
      if (!canvas.hidden) { canvas.hidden = true; renderer?.clear() }
    }
    const fire: ShockwaveListener = origin => {
      stop()
      const root = document.documentElement
      if (!stage.getClientRects().length) return
      const rect = host.getBoundingClientRect()
      if (!rect.width || !rect.height || document.hidden || root.dataset.reducedMotion === 'true' ||
          window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return
      const anchor = origin instanceof HTMLElement ? origin : host.querySelector<HTMLElement>('.board-float-dispatch .quick-dispatch')
      if (anchor) captureCapsuleOrigin(anchor)
      const box = anchor?.getBoundingClientRect()
      const point = origin && !('getBoundingClientRect' in origin) ? origin : box?.width
        ? { x: box.left + box.width/2, y: box.top + box.height/2 } : null
      const cx = point ? point.x - rect.left : rect.width / 2
      const fromTop = !!point && point.y < rect.top + rect.height / 2
      const dark = root.classList.contains('dark')
      const palette = readPalette(dark)
      if (!palette) return
      const { stops, colors } = palette
      const surface = prepare()
      const fallback = surface.available ? null : canvas.getContext('2d')
      cancelPaint = paintSnapshot(host, snapshot => {
        cancelPaint = undefined
        if (!snapshot || !host.isConnected) return
        const { canvas: source, dpr } = snapshot
        if (canvas.width !== source.width) canvas.width = source.width
        if (canvas.height !== source.height) canvas.height = source.height
        surface.resize(canvas.width, canvas.height)
        if (surface.available && !surface.uploadSnapshot(source)) return
        const { radiusAt, ...geometry } = waveGeometry(source.width, source.height, cx * dpr, fromTop)
        // Align frame zero with the first available paint, including a cold composer mount.
        const start = performance.now() - 1000 / 60
        const draw = (now: number) => {
          if (now - start >= 1000 || root.dataset.reducedMotion === 'true' || root.classList.contains('dark') !== dark) { stop(); return }
          const { travel, energy } = waveAt(Math.max(1000/60, now - start))
          const frame = { ...geometry, radius: radiusAt(travel), energy, colors, dark }
          if (fallback) drawFallback(fallback, source, stops, frame)
          else if (!surface.render(frame)) { stop(); return }
          canvas.hidden = false
          raf = requestAnimationFrame(draw)
        }
        draw(performance.now())
      }, true)
    }
    const dismiss = (event: Event) => {
      if (event.target instanceof Element && event.target.closest('.mc-rail, .global-stage-scrim, [data-guide=close-dispatch]')) stop()
    }
    const lost = (e: Event) => { e.preventDefault(); stop() }
    // Restoring a lost context invalidates all objects allocated before the loss.
    const restore = () => { renderer = createShockwaveRenderer(canvas) }
    listeners.add(fire)
    host.addEventListener('pointerdown', dismiss, true)
    host.addEventListener('scroll', onScroll, { passive: true, capture: true })
    canvas.addEventListener('webglcontextlost', lost)
    canvas.addEventListener('webglcontextrestored', restore)
    window.addEventListener('resize', onResize)
    document.addEventListener('visibilitychange', stop)
    return () => {
      listeners.delete(fire)
      host.removeEventListener('pointerdown', dismiss, true)
      host.removeEventListener('scroll', onScroll, true)
      themeObserver?.disconnect()
      contentObserver?.disconnect()
      canvas.removeEventListener('webglcontextlost', lost)
      canvas.removeEventListener('webglcontextrestored', restore)
      window.removeEventListener('resize', onResize)
      document.removeEventListener('visibilitychange', stop)
      stop()
      cancelAnimationFrame(warmup)
      invalidateBoardSnapshot()
      renderer?.destroy()
      canvas.remove()
    }
  }, [containerRef, reduce])
  return null
}

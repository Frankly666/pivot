import { useEffect, useRef } from 'react'
import { useReduceMotion } from './boardMotion'
import { paperExit, type ExitJob, type ExitPaint } from './paperExit'
import { snapshotScale } from './boardSnapshot'
import './CardExitPhysics.css'

type Listener = (job: ExitJob | null) => void
const listeners = new Set<Listener>()
export function emitShatter(job: ExitJob | null) { listeners.forEach(fn => fn(job)) }
export function clearActiveShatter() { emitShatter(null) }

function seededRandom(seed: number) {
  let state = seed >>> 0
  return () => {
    state += 0x6D2B79F5
    let value = state
    value = Math.imul(value ^ value >>> 15, value | 1)
    value ^= value + Math.imul(value ^ value >>> 7, value | 61)
    return ((value ^ value >>> 14) >>> 0) / 4294967296
  }
}
export function createTiles(width: number, height: number, random: () => number) {
  const grid = 9, columns = Math.ceil(width / grid), rows = Math.ceil(height / grid)
  const used = new Uint8Array(rows * columns)
  const tiles = []
  function fits(col: number, row: number, cells: number) {
    if (col + cells > columns || row + cells > rows) return false
    for (let j = row; j < row + cells; j++) for (let i = col; i < col + cells; i++) if (used[j * columns + i]) return false
    return true
  }
  for (let row = 0; row < rows; row++) for (let col = 0; col < columns; col++) {
    if (used[row * columns + col]) continue
    const cells = fits(col, row, 4) && random() > 0.67 ? 4 : fits(col, row, 2) && random() > 0.22 ? 2 : 1
    const tier = cells * grid, x = col * grid, y = row * grid
    tiles.push({ x, y, width: Math.min(tier, width - x), height: Math.min(tier, height - y), tier })
    for (let j = row; j < row + cells; j++) used.fill(1, j * columns + col, j * columns + col + cells)
  }
  return tiles
}

const gravity = 2300
const rebound = 0.42
export function flight(y: number, vy: number, floor: number) {
  const speed = Math.sqrt(vy * vy + 2 * gravity * Math.max(0, floor - y))
  const hit = (speed - vy) / gravity
  const bounce = speed * rebound
  const rest = hit + 2 * bounce / gravity
  return {
    hit,
    rest,
    at(t: number) {
      if (t <= hit) return y + vy * t + 0.5 * gravity * t * t
      const after = Math.min(rest, t) - hit
      return floor - bounce * after + 0.5 * gravity * after * after
    },
  }
}

interface BakedTile {
  readonly w: number
  readonly h: number
  readonly x: number
  readonly vx: number
  readonly path: ReturnType<typeof flight>
  readonly end: number
  readonly spin: number
  readonly tilt: number
  readonly ax: number
  readonly ay: number
  readonly aw: number
  readonly ah: number
}

// Pre-bake rounded clip, border stroke and top edge highlight once per shatter into a single atlas.
function blocks(job: ExitJob): ExitPaint {
  const { rect, source, ink } = job
  const random = seededRandom(job.seed)
  const raw = createTiles(rect.width, rect.height, random)
  const ratio = source.dpr
  const pad = Math.ceil(1.5 * ratio)
  const maxAtlasW = 1024
  let cursorX = 0, cursorY = 0, rowH = 0, usedW = 1
  const placements = raw.map(tile => {
    const aw = Math.max(1, Math.ceil(tile.width * ratio))
    const ah = Math.max(1, Math.ceil(tile.height * ratio))
    const cw = aw + pad * 2, ch = ah + pad * 2
    if (cursorX > 0 && cursorX + cw > maxAtlasW) { cursorX = 0; cursorY += rowH; rowH = 0 }
    const pos = { ax: cursorX + pad, ay: cursorY + pad, aw, ah }
    cursorX += cw
    usedW = Math.max(usedW, cursorX)
    rowH = Math.max(rowH, ch)
    return pos
  })
  const atlas = document.createElement('canvas')
  atlas.width = Math.max(1, usedW)
  atlas.height = Math.max(1, cursorY + rowH)
  const actx = atlas.getContext('2d')
  const tiles: BakedTile[] = raw.map((tile, idx) => {
    const { width: w, height: h, tier } = tile
    const p = placements[idx]!
    if (actx) {
      actx.save()
      actx.translate(p.ax, p.ay)
      actx.scale(ratio, ratio)
      const r = Math.min(w * 0.12, h * 0.12, 2)
      actx.beginPath(); actx.roundRect(0, 0, w, h, r)
      actx.save(); actx.clip()
      actx.drawImage(source.canvas, tile.x * ratio, tile.y * ratio, w * ratio, h * ratio, 0, 0, w, h)
      actx.restore()
      actx.globalAlpha = 0.66; actx.strokeStyle = ink.border; actx.lineWidth = 0.85; actx.stroke()
      actx.globalAlpha = 0.42; actx.strokeStyle = ink.edge
      actx.beginPath(); actx.moveTo(1, 0.5); actx.lineTo(w - 1, 0.5); actx.stroke()
      actx.restore()
    }
    const x = tile.x + w / 2, y = tile.y + h / 2
    const dx = x - rect.width / 2, dy = y - rect.height / 2
    const dist = Math.max(1, Math.hypot(dx, dy))
    const speed = (tier === 36 ? 112 : tier === 18 ? 158 : 218) * (1 + random())
    const vx = dx / dist * speed + (random() - 0.5) * 60
    const vy = dy / dist * speed * 0.52 - 112 - random() * 218 + (tier === 36 ? 42 : 0)
    const floor = job.floor - rect.y - Math.max(w, h) / 2
    const path = flight(y, vy, Math.max(y, floor))
    const end = Math.max(0.73, Math.min(1.13, path.rest + 0.05)) + random() * 0.055
    return { w, h, x, vx, path, end, spin: (random() - 0.5) * (tier === 9 ? 11 : 7), tilt: random() * 6, ...p }
  })
  const minX = job.area.left - rect.left
  const maxX = job.area.right - rect.left
  return (ctx, age, baseScale = 1, ox = rect.x, oy = rect.y) => {
    const t = age / 1000
    let live = false
    for (let i = 0; i < tiles.length; i++) {
      const tile = tiles[i]!
      if (t >= tile.end) continue
      const side = Math.min(t, tile.path.hit) + 0.66 * Math.max(0, t - tile.path.hit)
      const px = tile.x + tile.vx * side
      if (px < minX - tile.w || px > maxX + tile.w) continue
      const fade = Math.min(1, (tile.end - t) / 0.17)
      const scale = 0.74 + fade * 0.26
      const sx = scale
      const sy = scale * (0.35 + 0.65 * Math.abs(Math.cos(tile.tilt * t)))
      const angle = tile.spin * side
      const cos = Math.cos(angle), sin = Math.sin(angle)
      const py = tile.path.at(t)
      live = true
      ctx.setTransform(
        baseScale * cos * sx, baseScale * sin * sx,
        -baseScale * sin * sy, baseScale * cos * sy,
        baseScale * (ox + px), baseScale * (oy + py),
      )
      ctx.globalAlpha = fade
      ctx.drawImage(atlas, tile.ax, tile.ay, tile.aw, tile.ah, -tile.w / 2, -tile.h / 2, tile.w, tile.h)
    }
    return live
  }
}

export function CardShatterOverlay() {
  const ref = useRef<HTMLCanvasElement>(null)
  const reduce = useReduceMotion()
  useEffect(() => {
    const canvas = ref.current
    if (!canvas || reduce) return
    const batches = new Set<{ job: ExitJob; start: number; paint: ExitPaint; stop?: number }>()
    let raf = 0
    let sizedW = 0, sizedH = 0, sizedDpr = 0
    const ensureSize = () => {
      const dpr = snapshotScale(innerWidth, innerHeight)
      const cw = Math.round(innerWidth * dpr), ch = Math.round(innerHeight * dpr)
      if (sizedW !== cw || sizedH !== ch || sizedDpr !== dpr) {
        canvas.width = sizedW = cw
        canvas.height = sizedH = ch
        sizedDpr = dpr
      }
    }
    const clear = () => {
      cancelAnimationFrame(raf)
      batches.clear()
      raf = 0
      const ctx = canvas.getContext('2d')
      if (ctx && canvas.width > 1 && canvas.height > 1) {
        ctx.setTransform(1, 0, 0, 1, 0, 0)
        ctx.clearRect(0, 0, canvas.width, canvas.height)
      }
      canvas.hidden = true
    }
    const onResize = () => { sizedW = sizedH = 0; clear() }
    const draw = (now: number) => {
      const ctx = canvas.getContext('2d')
      if (!ctx || document.documentElement.dataset.reducedMotion === 'true') { clear(); return }
      const scale = canvas.width / innerWidth
      ctx.setTransform(scale, 0, 0, scale, 0, 0)
      ctx.clearRect(0, 0, innerWidth, innerHeight)
      let opacity = 0
      for (const batch of batches) {
        const { area, rect } = batch.job
        const alpha = batch.stop ? Math.min(1, 1 - (now - batch.stop) / 140) : 1
        ctx.save()
        opacity = Math.max(opacity, alpha)
        ctx.beginPath(); ctx.roundRect(area.x, area.y, area.width, area.height, 12); ctx.clip()
        if (batch.job.mode !== 'blocks') ctx.translate(rect.x, rect.y)
        if (alpha <= 0 || !batch.paint(ctx, Math.max(0, now - batch.start), scale, rect.x, rect.y)) batches.delete(batch)
        ctx.restore()
      }
      if (opacity < 1) canvas.style.opacity = String(opacity)
      if (batches.size) raf = requestAnimationFrame(draw)
      else clear()
    }
    const spawn: Listener = job => {
      if (!job) {
        for (const batch of batches) batch.stop ??= performance.now()
        return
      }
      canvas.style.removeProperty('opacity')
      batches.add({ job, start: performance.now(), paint: job.mode === 'blocks' ? blocks(job) : paperExit(job) })
      if (!raf) {
        ensureSize()
        canvas.hidden = false
        draw(performance.now())
      }
    }
    listeners.add(spawn)
    window.addEventListener('resize', onResize)
    document.addEventListener('visibilitychange', clear)
    return () => {
      listeners.delete(spawn)
      window.removeEventListener('resize', onResize)
      document.removeEventListener('visibilitychange', clear)
      clear()
    }
  }, [reduce])
  return <canvas hidden ref={ref} className="card-shatter-overlay" aria-hidden="true" data-card-shatter-layer="" />
}

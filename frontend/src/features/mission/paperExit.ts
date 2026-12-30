import type { BoardSnapshot } from './boardSnapshot'

export type ExitMaterial = 'blocks' | 'burn' | 'plume' | 'peel'
export type ExitPaint = (ctx: CanvasRenderingContext2D, age: number, baseScale?: number, ox?: number, oy?: number) => boolean
export interface ExitJob {
  readonly area: DOMRect
  readonly rect: DOMRect
  readonly source: BoardSnapshot
  readonly click: { x: number; y: number }
  readonly mode: ExitMaterial
  readonly floor: number
  readonly seed: number
  readonly ink: Record<string, string>
}
export const settleAt: Record<ExitMaterial, number> = { blocks: 310, burn: 890, plume: 735, peel: 630 }
const clamp = (n: number) => Math.max(0, Math.min(n, 1))
const tau = 2 * Math.PI
function hash(i: number) {
  const x = Math.sin(i * 127.1 + 311.7) * 43758.5453
  return x - Math.floor(x)
}
function noise(x: number) {
  const k = Math.floor(x), a = x - k, t = a * a * (3 - 2 * a)
  return hash(k) * (1 - t) + hash(k + 1) * t
}
function fbm(x: number) {
  return noise(x) * 0.51 + noise(x * 2) * 0.27 + noise(x * 4) * 0.14 + noise(x * 8) * 0.08
}

// A noisy distance contour advancing from the actual press, with layered glow strokes (no CPU shadowBlur).
function burn({ rect, source, click, ink }: ExitJob): ExitPaint {
  const { width: w, height: h } = rect
  const max = Math.hypot(Math.max(click.x, w - click.x), Math.max(click.y, h - click.y))
  const points = new Float32Array(514)
  const vectors = Array.from({ length: 257 }, (_, i) => [Math.cos(tau * i / 256), Math.sin(tau * i / 256)])
  return (ctx, age) => {
    const level = age / 890 * 1.44
    const hole = new Path2D()
    ctx.beginPath(); ctx.roundRect(0, 0, w, h, 12); ctx.clip()
    const emberOuter = new Path2D()
    vectors.forEach(([x, y], i) => {
      const k = 0.018 * max * level
      const grain = fbm(x * k + 12.8) * 0.56 + fbm(y * k) * 0.44
      const radius = Math.max(0, level - grain * 0.42) * max
      const px = click.x + x * radius, py = click.y + y * radius
      points[2 * i] = px; points[2 * i + 1] = py
      hole.lineTo(px, py)
      if (px < 0 || px > w || py < 0 || py > h) return
      const height = 4 + 36 * noise(i * 0.27 + age / 60)
      emberOuter.moveTo(px - 5, py); emberOuter.quadraticCurveTo(px + 6, py - 5, px, py - height); emberOuter.lineTo(px + 4, py + 2)
    })
    hole.closePath()
    ctx.fillStyle = ink.ember; ctx.globalAlpha = 0.44; ctx.fill(emberOuter)
    ctx.globalAlpha = 1
    ctx.save()
    const paper = new Path2D(hole); paper.rect(0, 0, w, h)
    ctx.clip(paper, 'evenodd'); ctx.drawImage(source.canvas, 0, 0, w, h)
    ctx.strokeStyle = ink.scorch
    ctx.globalAlpha = 0.24; ctx.lineWidth = max * 0.11; ctx.stroke(hole)
    ctx.globalAlpha = 0.92; ctx.lineWidth = max * 0.07; ctx.stroke(hole)
    ctx.restore()
    ctx.strokeStyle = ink.ember
    ctx.globalAlpha = 0.28; ctx.lineWidth = max * 0.055; ctx.stroke(hole)
    ctx.globalAlpha = 1; ctx.lineWidth = max * 0.027; ctx.stroke(hole)
    ctx.strokeStyle = ink.edge; ctx.lineWidth = max * 0.008; ctx.stroke(hole)
    const emberTongues = new Path2D(), edgeTongues = new Path2D()
    for (let i = 0; i < 256; i += 2) {
      const px = points[2 * i], py = points[2 * i + 1]
      if (px < 0 || px > w || py < 0 || py > h) continue
      const rise = 7 + hash(i) * 27 * noise(age / 80 + i)
      const target = i % 3 ? emberTongues : edgeTongues
      target.moveTo(px - 5, py)
      target.quadraticCurveTo(px + 8, py - rise * 0.62, px + Math.sin(i + age / 50) * 6, py - rise)
      target.lineTo(px + 4, py)
    }
    ctx.globalAlpha = 0.64
    ctx.fillStyle = ink.ember; ctx.fill(emberTongues)
    ctx.fillStyle = ink.edge; ctx.fill(edgeTongues)
    return age < 890
  }
}

// The plume is one fan of curved tongues. Precompute the grain along its silhouette.
function plume({ source, rect, area, ink }: ExitJob): ExitPaint {
  const { width: w, height: h } = rect
  const reach = Math.max(340, rect.bottom - area.top + h * 0.7)
  const ribs = Array.from({ length: 61 }, (_, i) => ({ fan: i / 30 - 1, up: (i / 60) ** 0.8, seed: hash(i) }))
  return (ctx, age) => {
    const t = age / 1000, rise = clamp(t / 0.74)
    const base = h * (1 - rise) - Math.max(0, t - 0.74) * reach * 2.4
    const lift = Math.min(reach, t * 1.4 * reach)
    ctx.save(); ctx.beginPath(); ctx.roundRect(0, 0, w, h, 12); ctx.clip()
    if (base > 0) {
      ctx.beginPath(); ctx.rect(0, 0, w, base); ctx.clip(); ctx.drawImage(source.canvas, 0, 0, w, h)
      const glow = ctx.createLinearGradient(0, base - 32, 0, base)
      glow.addColorStop(0, ink.mist); glow.addColorStop(1, ink.flame)
      ctx.globalAlpha = 0.42; ctx.fillStyle = glow; ctx.fillRect(0, base - 32, w, 32)
    }
    ctx.restore()
    const fade = clamp((1 - t) * 4)
    for (let i = 0; i < 8; i++) {
      const fan = i / 3.5 - 1, phase = t * 2.6 + i * 1.53
      const x = w * (0.51 + 0.18 * fan), y = base + 8
      const length = lift * (0.42 + hash(i + 1) * 0.64) * (1 - 0.15 * fan * fan)
      const tip = x + w * (0.31 * fan + 0.085 * Math.sin(phase))
      const bend = w * (fbm(fan * 2.4 + t * 2.6) - 0.5) * 0.34
      const size = w * (0.15 + hash(32 + i) * 0.09) * clamp(12 * t)
      const face = ctx.createLinearGradient(x, y, tip, y - length)
      face.addColorStop(0, ink.edge); face.addColorStop(0.16, ink.flame)
      face.addColorStop(0.58, i % 3 === 0 ? ink.flame : ink.plume); face.addColorStop(1, ink.mist)
      ctx.fillStyle = face; ctx.globalAlpha = 0.72 * fade
      ctx.beginPath(); ctx.moveTo(x, y)
      ctx.bezierCurveTo(x - size, y - length * 0.36, tip - size + bend, y - length * 0.64, tip, y - length)
      ctx.bezierCurveTo(tip + bend, y - length * 0.6, x + size, y - length * 0.34, x, y)
      ctx.fill()
      ctx.beginPath(); ctx.moveTo(x, y)
      ctx.bezierCurveTo(x + size * 0.4, y - length * 0.38, tip - size * 0.42 + bend, y - length * 0.63, tip, y - length * 0.94)
      ctx.lineWidth = 1.4; ctx.strokeStyle = ink.edge; ctx.globalAlpha = 0.45 * fade; ctx.stroke()
    }
    ctx.fillStyle = ink.edge; ctx.globalAlpha = 0.62 * fade
    for (const { fan, up, seed } of ribs) {
      const height = (up + t * 1.24) % 1
      const size = seed * 1.35 * (1 - height)
      ctx.fillRect(w * (0.5 + fan * (0.12 + height * 0.4)), base - height * lift, size, size)
    }
    return t < 1
  }
}

// Project a bent sheet in the pull direction with layered soft shadow fills (no CPU shadowBlur).
function peel({ source, rect, ink }: ExitJob): ExitPaint {
  const { width: w, height: h } = rect
  const a = Math.atan2(1, -0.52)
  const span = -w * Math.cos(a) + h * Math.sin(a)
  const reach = Math.hypot(w, h)
  return (ctx, age) => {
    const t = clamp(age / 985), progress = clamp(t / 0.59)
    const fold = span * progress ** 1.45
    const r = 14 + 406 * clamp((t - 0.31) / 0.69) ** 2
    const bend = Math.min(fold, Math.PI * r)
    const along = fold - r * Math.sin(bend / r), z = r * (1 - Math.cos(bend / r))
    const off = clamp((t - 0.36) / 0.64)
    ctx.save(); ctx.translate(w, 0); ctx.rotate(a)
    ctx.beginPath(); ctx.rect(fold, -reach, reach, reach * 2); ctx.clip()
    ctx.rotate(-a); ctx.translate(-w, 0); ctx.drawImage(source.canvas, 0, 0, w, h); ctx.restore()
    const length = Math.min(reach * 1.11, fold * 1.08)
    const curl = Math.min(17, Math.abs(fold - along) * 0.48 + z * 0.23)
    const height = Math.min(h * 0.73, fold * 0.18 + off * h * 0.48)
    const x = w - Math.min(w, fold * 1.28) - off * w * 0.6
    const y = Math.max(0, fold * 0.93 - w * 0.4) + off * h * 1.1
    ctx.translate(x, y); ctx.rotate(Math.PI / 2 + a - Math.PI + off * 0.58)
    const shape = new Path2D()
    shape.moveTo(0, 0)
    shape.quadraticCurveTo(length * 0.5, -curl, length, -height * 0.23)
    shape.lineTo(length - 6, height * 0.73); shape.quadraticCurveTo(length * 0.57, height * 0.28, 0, 0)
    shape.closePath()
    ctx.save(); ctx.fillStyle = ink.shadow
    ctx.translate(0, 4); ctx.globalAlpha = 0.16; ctx.fill(shape)
    ctx.translate(0, 4); ctx.globalAlpha = 0.09; ctx.fill(shape)
    ctx.restore()
    const back = ctx.createLinearGradient(0, -curl, 0, height)
    back.addColorStop(0, ink.edge); back.addColorStop(0.22, ink.paper); back.addColorStop(1, ink.paper)
    ctx.fillStyle = back; ctx.fill(shape)
    ctx.lineWidth = 1.3; ctx.strokeStyle = ink.edge; ctx.stroke(shape)
    return t < 1
  }
}
export function paperExit(job: ExitJob): ExitPaint {
  if (job.mode === 'burn') return burn(job)
  if (job.mode === 'plume') return plume(job)
  return peel(job)
}

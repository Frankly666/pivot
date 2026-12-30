import { useEffect, useRef } from 'react'
import { prefersStill } from './continuity'
import './agentCurveLoader.css'

export type AgentCurveState = 'thinking' | 'working' | 'waiting' | 'done' | 'error'

const SAMPLES = 240
const CENTER = 32
const MORPH_MS = 520

const SPEEDS: Record<'thinking' | 'working' | 'waiting', number> = {
  thinking: 60,
  working: 96,
  waiting: 26,
}

type Pt = [number, number]

function rawCurve(state: 'thinking' | 'working' | 'waiting', t: number): Pt {
  if (state === 'thinking') {
    const r = 13.5 + 8.5 * Math.cos(3 * t)
    return [CENTER + r * Math.cos(t), CENTER + r * Math.sin(t)]
  }
  if (state === 'working') {
    const r = 14 + 8.5 * Math.cos(5 * t)
    return [CENTER + r * Math.cos(t), CENTER + r * Math.sin(t)]
  }
  // waiting: calm 4-petal superellipse / rounded circle
  const c = Math.cos(t)
  const s = Math.sin(t)
  const r = 18 / Math.pow(Math.pow(Math.abs(c), 2.6) + Math.pow(Math.abs(s), 2.6), 1 / 2.6)
  return [CENTER + r * c, CENTER + r * s]
}

/** Resamples any closed curve to `SAMPLES` arc-length-uniform points (Ep 031). */
export function buildCurveSamples(state: 'thinking' | 'working' | 'waiting', count = SAMPLES): Float32Array {
  const dense = count * 4
  const xs = new Float32Array(dense + 1)
  const ys = new Float32Array(dense + 1)
  const dist = new Float32Array(dense + 1)
  for (let i = 0; i <= dense; i++) {
    const t = (i / dense) * Math.PI * 2
    const [x, y] = rawCurve(state, t)
    xs[i] = x
    ys[i] = y
    if (i > 0) dist[i] = dist[i - 1] + Math.hypot(x - xs[i - 1], y - ys[i - 1])
  }
  const total = dist[dense] || 1
  const out = new Float32Array(count * 2)
  let j = 0
  for (let i = 0; i < count; i++) {
    const target = (i / count) * total
    while (j < dense - 1 && dist[j + 1] < target) j++
    const span = dist[j + 1] - dist[j] || 1
    const f = Math.max(0, Math.min(1, (target - dist[j]) / span))
    out[i * 2] = xs[j] + (xs[j + 1] - xs[j]) * f
    out[i * 2 + 1] = ys[j] + (ys[j + 1] - ys[j]) * f
  }
  return out
}

const CURVES = {
  thinking: buildCurveSamples('thinking'),
  working: buildCurveSamples('working'),
  waiting: buildCurveSamples('waiting'),
} as const

function pathLength(pts: Float32Array): number {
  const n = pts.length / 2
  let total = 0
  for (let i = 0; i < n; i++) {
    const j = (i + 1) % n
    total += Math.hypot(pts[j * 2] - pts[i * 2], pts[j * 2 + 1] - pts[i * 2 + 1])
  }
  return total
}

function toPathD(pts: Float32Array): string {
  const n = pts.length / 2
  let d = `M${pts[0].toFixed(1)},${pts[1].toFixed(1)}`
  for (let i = 1; i < n; i++) d += `L${pts[i * 2].toFixed(1)},${pts[i * 2 + 1].toFixed(1)}`
  return d + 'Z'
}

function tailPathD(pts: Float32Array, headIdx: number, segs: number): string {
  const n = pts.length / 2
  let d = ''
  for (let k = segs; k >= 0; k--) {
    const i = ((headIdx - k) % n + n) % n
    d += `${k === segs ? 'M' : 'L'}${pts[i * 2].toFixed(1)},${pts[i * 2 + 1].toFixed(1)}`
  }
  return d
}

function easeOutCubic(t: number): number {
  return 1 - Math.pow(1 - t, 3)
}

/**
 * Episode 031 · Mathematical curve loader driven via direct SVG refs in rAF
 * (zero React re-renders per frame; auto-pauses when tab is hidden).
 */
export function AgentCurveLoader({
  state,
  size = 18,
  label,
  className,
}: {
  state: AgentCurveState
  size?: number
  label?: string
  className?: string
}) {
  const orbitRef = useRef<SVGPathElement | null>(null)
  const tailRef = useRef<SVGPathElement | null>(null)
  const headRef = useRef<SVGCircleElement | null>(null)
  const bufferRef = useRef<Float32Array | null>(null)
  const fromRef = useRef<Float32Array | null>(null)
  const targetStateRef = useRef<'thinking' | 'working' | 'waiting'>('thinking')
  const morphStartRef = useRef(0)
  const phaseRef = useRef(0)

  const initialKey = state === 'done' || state === 'error' ? 'waiting' : state
  const staticD = toPathD(CURVES[initialKey])

  useEffect(() => {
    const orbit = orbitRef.current
    const tail = tailRef.current
    const head = headRef.current
    if (!orbit || !tail || !head) return

    if (state === 'done' || state === 'error') return

    if (!bufferRef.current) {
      bufferRef.current = new Float32Array(CURVES[state])
      fromRef.current = new Float32Array(CURVES[state])
      targetStateRef.current = state
      morphStartRef.current = performance.now()
    } else if (targetStateRef.current !== state) {
      fromRef.current = new Float32Array(bufferRef.current)
      targetStateRef.current = state
      morphStartRef.current = performance.now()
    }

    const paint = (pts: Float32Array, phase: number) => {
      const idx = Math.floor(phase) % SAMPLES
      orbit.setAttribute('d', toPathD(pts))
      tail.setAttribute('d', tailPathD(pts, idx, 26))
      head.setAttribute('cx', pts[idx * 2].toFixed(1))
      head.setAttribute('cy', pts[idx * 2 + 1].toFixed(1))
    }

    if (prefersStill()) {
      paint(CURVES[state], 0)
      return
    }

    let raf = 0
    let last = performance.now()
    const tick = (now: number) => {
      if (document.hidden) {
        last = now
        raf = window.requestAnimationFrame(tick)
        return
      }
      const dt = Math.min(0.05, Math.max(0, (now - last) / 1000))
      last = now
      const targetKey = targetStateRef.current
      const targetPts = CURVES[targetKey]
      const buf = bufferRef.current!
      const from = fromRef.current!
      const p = Math.min(1, (now - morphStartRef.current) / MORPH_MS)
      const k = easeOutCubic(p)
      for (let i = 0; i < buf.length; i++) buf[i] = from[i] + (targetPts[i] - from[i]) * k

      const len = pathLength(buf) || 120
      const unitsPerSec = SPEEDS[targetKey]
      phaseRef.current = (phaseRef.current + (unitsPerSec / len) * SAMPLES * dt) % SAMPLES
      paint(buf, phaseRef.current)
      raf = window.requestAnimationFrame(tick)
    }
    raf = window.requestAnimationFrame(tick)
    return () => {
      if (raf) window.cancelAnimationFrame(raf)
    }
  }, [state])

  return (
    <span
      className={`p2-curve-loader${className ? ` ${className}` : ''}`}
      data-state={state}
      data-curve-loader=""
      role={label ? 'status' : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : true}
      style={{ width: size, height: size }}
    >
      <svg className="p2-curve-loader__svg" viewBox="0 0 64 64" width={size} height={size}>
        <path ref={orbitRef} className="p2-curve-loader__orbit" d={staticD} />
        <path ref={tailRef} className="p2-curve-loader__tail" d="" />
        <circle ref={headRef} className="p2-curve-loader__head" cx={CURVES[initialKey][0]} cy={CURVES[initialKey][1]} r="2.6" />
        {state === 'done' && (
          <path className="p2-curve-loader__glyph" d="M18 33 L28 43 L46 21" />
        )}
        {state === 'error' && (
          <path className="p2-curve-loader__glyph" d="M21 21 L43 43 M43 21 L21 43" />
        )}
      </svg>
    </span>
  )
}

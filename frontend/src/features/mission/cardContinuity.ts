import { aperture, continuityEase, travelLabel } from '../../ui/continuity'
/**
 * Episode 015 · Shared-Element FLIP Continuity store & WAAPI choreographers.
 * StrictMode-safe anchors remain readable across double-effect mounts and expire cleanly.
 */

interface ContinuityAnchor {
  readonly rect: DOMRect
  readonly at: number
  readonly element?: HTMLElement
  readonly id?: string
  readonly pageWidth?: number
}

let cardAnchor: ContinuityAnchor | null = null
let capsuleAnchor: ContinuityAnchor | null = null

function createCubicBezier(x1: number, y1: number, x2: number, y2: number) {
  const cx = 3 * x1
  const bx = 3 * (x2 - x1) - cx
  const ax = 1 - cx - bx
  const cy = 3 * y1
  const by = 3 * (y2 - y1) - cy
  const ay = 1 - cy - by
  const sampleX = (t: number) => ((ax * t + bx) * t + cx) * t
  const sampleY = (t: number) => ((ay * t + by) * t + cy) * t
  const sampleDX = (t: number) => (3 * ax * t + 2 * bx) * t + cx
  return (x: number) => {
    if (x <= 0) return 0
    if (x >= 1) return 1
    let t = x
    for (let i = 0; i < 6; i++) {
      const err = sampleX(t) - x
      if (Math.abs(err) < 1e-5) return sampleY(t)
      const d = sampleDX(t)
      if (Math.abs(d) < 1e-6) break
      t -= err / d
    }
    let lo = 0, hi = 1
    t = x
    for (let i = 0; i < 10; i++) {
      const err = sampleX(t) - x
      if (Math.abs(err) < 1e-5) break
      if (err > 0) hi = t
      else lo = t
      t = (lo + hi) * 0.5
    }
    return sampleY(t)
  }
}

// Strictly y1, y2 in [0, 1] — zero overshoot springs.
const easeOut = createCubicBezier(0.22, 1, 0.36, 1)
const riseCurve = createCubicBezier(0.38, 0.05, 0.14, 1)
const strongOut = createCubicBezier(0.32, 0.72, 0, 1)
const clamp01 = (v: number) => (v < 0 ? 0 : v > 1 ? 1 : v)

/** Retained as a no-op so ShockwaveLayer does not apply non-uniform scale to the dormant pill. */
export function beginCapsule(_el: HTMLElement) {}

export function captureCardOrigin(cardEl: HTMLElement | null, taskId?: string): void {
  if (!cardEl || typeof cardEl.getBoundingClientRect !== 'function') return
  const rect = cardEl.getBoundingClientRect()
  if (rect.width <= 0 || rect.height <= 0) return
  cardAnchor = { rect, at: performance.now(), id: taskId }
}

export function consumeCardOrigin(taskId?: string): DOMRect | null {
  if (!cardAnchor) return null
  const fresh = performance.now() - cardAnchor.at < 900
  const matches = !taskId || !cardAnchor.id || cardAnchor.id === taskId
  return fresh && matches ? cardAnchor.rect : null
}

export function clearCardOrigin(): void { cardAnchor = null }

export function peekCardOriginRect(taskId?: string, container?: HTMLElement | null): DOMRect | null {
  if (typeof document === 'undefined' || !taskId) return null
  const el = document.querySelector<HTMLElement>(`[data-mission-card-id="${CSS.escape(taskId)}"]`)
  if (!el) return null
  const r = el.getBoundingClientRect()
  if (r.width <= 0 || r.height <= 0) return null
  if (container) {
    const b = container.getBoundingClientRect()
    if (r.right < b.left + 20 || r.left > b.right - 20 || r.bottom < b.top + 20 || r.top > b.bottom - 20) return null
  }
  return r
}

export function captureCapsuleOrigin(el?: HTMLElement | null): void {
  const target = el ?? (typeof document !== 'undefined' ? document.querySelector<HTMLElement>('.board-float-dispatch .quick-dispatch') : null)
  if (!target || typeof target.getBoundingClientRect !== 'function') return
  const rect = target.getBoundingClientRect()
  if (rect.width <= 0 || rect.height <= 0) return
  const page = target.closest<HTMLElement>('.mission-page')
  const pageWidth = page ? page.clientWidth : undefined
  capsuleAnchor = { rect, element: target, at: performance.now(), pageWidth }
}

export function consumeCapsuleOrigin(): DOMRect | null {
  if (!capsuleAnchor) return null
  return performance.now() - capsuleAnchor.at < 900 ? capsuleAnchor.rect : null
}

export function clearCapsuleOrigin(): void { capsuleAnchor = null }

const interrupted = new WeakMap<HTMLElement, Keyframe>()
const lastOrigin = new WeakMap<HTMLElement, ContinuityAnchor>()

function animateShell(node: HTMLElement, panel: HTMLElement, frames: Keyframe[], duration: number,
  present: boolean, done: () => void, animations: Animation[], release?: () => void, elapsed = 0) {
  const prior = interrupted.get(panel)
  interrupted.delete(panel)
  if (prior) {
    frames = [prior, frames[frames.length - 1]]
    duration = Math.min(duration, 320)
  }
  panel.style.willChange = 'transform, clip-path, opacity'
  panel.style.contain = 'layout style paint'
  const motion = panel.animate(frames, { duration, fill: 'both', easing: frames.length > 2 ? 'linear' : continuityEase })
  if (elapsed > 0 && !prior) {
    motion.currentTime = elapsed
    for (const animation of animations) animation.currentTime = elapsed
  }
  const releaseLayer = () => {
    panel.style.removeProperty('will-change')
    panel.style.removeProperty('contain')
  }
  let finished = false
  const finish = () => {
    if (finished) return
    finished = true
    clearTimeout(fallback)
    if (present) {
      motion.cancel()
      animations.forEach(a => a.cancel())
      release?.()
      node.style.removeProperty('visibility')
      delete node.dataset.continuityClosing
    }
    else node.style.visibility = 'hidden'
    releaseLayer()
    done()
  }
  const fallback = window.setTimeout(finish, duration + 80)
  motion.onfinish = finish
  return () => {
    clearTimeout(fallback)
    if (!finished && node.isConnected && Number(motion.currentTime) > elapsed + 1) {
      const s = getComputedStyle(panel)
      interrupted.set(panel, { transform: s.transform, clipPath: s.clipPath })
    }
    motion.cancel()
    animations.forEach(a => a.cancel())
    releaseLayer()
    if (!finished || !present) release?.()
    node.style.removeProperty('visibility')
    delete node.dataset.continuityClosing
  }
}

export function runGlobalStageFlip(node: HTMLElement, page: HTMLElement, present: boolean, desktop: boolean,
  onCommitOpen: () => void, onFinishClose: () => void) {
  if (!present) node.dataset.continuityClosing = 'true'
  const target = node.getBoundingClientRect()
  const capsule = page.querySelector<HTMLElement>('.board-float-dispatch .quick-dispatch')
  const fresh = present && consumeCapsuleOrigin() ? capsuleAnchor : null
  if (fresh) lastOrigin.set(node, fresh)
  const saved = lastOrigin.get(node)
  const anchor = saved?.element ?? capsule
  const current = anchor?.isConnected ? anchor.getBoundingClientRect() : null
  const start = (present && saved?.rect) || (current?.width && current.top < innerHeight && current.right > 0
    ? current : new DOMRect(target.x + target.width / 2 - 134, page.getBoundingClientRect().bottom - 62, 268, 42))
  clearCapsuleOrigin()
  const base = 'translate3d(-50%,0,0)'
  const bottom = start.y > target.top + target.height / 2
  const align = bottom ? 1 : 0
  const dockH = Math.min(100, target.height * 0.28)
  const startR = Math.min(start.height / 2, 21)
  const endR = desktop ? 20 : 22
  const dockBg = getComputedStyle(capsule ?? node).backgroundColor
  const sheetBg = getComputedStyle(node).backgroundColor
  const startCx = start.x + start.width / 2
  const targetCx = target.x + target.width / 2
  const STEPS = 28
  const frames: Keyframe[] = []
  for (let i = 0; i <= STEPS; i++) {
    const u = i / STEPS
    let w: number
    let h: number
    let r: number
    let cx: number
    let yTop: number
    if (present) {
      const pWide = bottom ? easeOut(clamp01(u / 0.38)) : easeOut(clamp01(u / 0.56))
      const pBaseH = easeOut(clamp01(u / 0.34))
      const pRise = riseCurve(clamp01((u - 0.22) / 0.78))
      w = start.width + (target.width - start.width) * pWide
      h = start.height + (dockH - start.height) * pBaseH + (target.height - dockH) * pRise
      r = startR + (endR - startR) * pWide
      cx = startCx + (targetCx - startCx) * pWide
      const yBottom = start.bottom + (target.bottom - start.bottom) * pBaseH
      yTop = bottom ? yBottom - h : start.top + (target.top - start.top) * pRise
    } else {
      const pDrop = strongOut(clamp01(u / 0.66))
      const pNarrow = strongOut(clamp01((u - 0.38) / 0.62))
      w = target.width + (start.width - target.width) * pNarrow
      h = target.height + (dockH - target.height) * pDrop + (start.height - dockH) * pNarrow
      r = endR + (startR - endR) * pNarrow
      cx = targetCx + (startCx - targetCx) * pNarrow
      const yBottom = target.bottom + (start.bottom - target.bottom) * pNarrow
      yTop = bottom ? yBottom - h : target.top + (start.top - target.top) * pDrop
    }
    const frame: Keyframe = { ...aperture(new DOMRect(cx - w / 2, yTop, w, h), target, r, base, align), offset: u }
    if (!present) frame.opacity = u <= 0.72 ? 1 : +(1 - (u - 0.72) / 0.28).toFixed(3)
    if (i === 0) frame.backgroundColor = present ? dockBg : sheetBg
    else if (present && u >= 0.24 && frames[i - 1]?.backgroundColor === dockBg && u < 0.56) frame.backgroundColor = dockBg
    else if (present && u >= 0.56 && !frames.some((f, idx) => idx > 0 && f.backgroundColor === sheetBg)) frame.backgroundColor = sheetBg
    else if (!present && u >= 0.45 && frames[i - 1]?.backgroundColor === sheetBg && u < 0.78) frame.backgroundColor = sheetBg
    else if (!present && u >= 0.78 && !frames.some((f, idx) => idx > 0 && f.backgroundColor === dockBg)) frame.backgroundColor = dockBg
    frames.push(frame)
  }
  const duration = present ? (desktop ? 560 : 620) : (desktop ? 380 : 400)
  const subEase = 'cubic-bezier(0.22, 1, 0.36, 1)'
  const animations = Array.from(node.querySelectorAll<HTMLElement>('[data-chat-transcript],.orca-global-bar,[data-native-chat-dock]'), el => {
    const isDock = el.matches('[data-native-chat-dock]') && bottom
    if (isDock) {
      return el.animate(
        present ? [{ opacity: 0 }, { opacity: 1 }] : [{ opacity: 1 }, { opacity: 0 }],
        { duration: present ? 160 : 110, delay: present ? 15 : 150, easing: subEase, fill: 'both' },
      )
    }
    return el.animate(
      present
        ? [{ opacity: 0, transform: 'translate3d(0, 8px, 0)' }, { opacity: 1, transform: 'translate3d(0, 0, 0)' }]
        : [{ opacity: 1, transform: 'translate3d(0, 0, 0)' }, { opacity: 0, transform: 'translate3d(0, 6px, 0)' }],
      { duration: present ? 210 : 100, delay: present ? 210 : 0, easing: subEase, fill: 'both' },
    )
  })
  return animateShell(node, node, frames, duration, present, present ? onCommitOpen : onFinishClose, animations)
}

export function runTaskDrawerFlip(node: HTMLElement, page: HTMLElement, taskId: string | undefined,
  present: boolean, desktop: boolean, alreadyOpen: boolean, onCommitOpen: () => void, onFinishClose: () => void) {
  if (present && alreadyOpen) return false
  if (!present) node.dataset.continuityClosing = 'true'
  const frame = node.querySelector<HTMLElement>('.task-drawer-frame') ?? node
  const rect = frame.getBoundingClientRect()
  const origin = (present && consumeCardOrigin(taskId)) || peekCardOriginRect(taskId,page)
  const start = origin ?? new DOMRect(rect.right,rect.top,rect.width,rect.height)
  const duration = present ? 660 : desktop ? 460 : 400
  const full = aperture(rect,rect,desktop ? 12 : 0)
  const small = aperture(start,rect,14)
  const card = taskId ? page.querySelector<HTMLElement>(`[data-mission-card-id="${CSS.escape(taskId)}"]`) : null
  const source = card?.querySelector<HTMLElement>('.card__goal')
  const target = frame.querySelector<HTMLElement>('.task-heading strong')
  const release = origin && source && target ? travelLabel(source,target,duration,!present,origin) : undefined
  clearCardOrigin()
  const animations = Array.from(frame.querySelectorAll('.task-drawer-main > *, .task-drawer-side'), el => el.animate(present
    ? [{opacity:0,transform:'translateY(6px)'},{opacity:1,transform:'translateY(0)'}]
    : [{opacity:1},{opacity:0}],{duration:present ? 190 : 95,delay:present ? 107 : 0,fill:'both',easing:continuityEase}))
  if (origin && card) animations.push(card.animate(present ? [{opacity:0},{opacity:1}] : [{opacity:1},{opacity:0}],
    {duration:present ? 210 : 135,delay:present ? 190 : 0,fill:'both'}))
  return animateShell(node, frame, present ? [small,full] : [full,small],duration,present,
    present ? onCommitOpen : onFinishClose,animations,release)
}

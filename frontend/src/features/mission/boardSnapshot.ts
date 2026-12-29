/** Static board raster used as the optical source texture during a shockwave or card exit. */
import {
  alphabeticBaseline, hasRadius, insetRadii, intersects, isTransparent, num,
  paintBorders, paintBoxShadows, paintImage, paintLinearGradients, paintSvg,
  radiiOf, roundedRectPath, transformText, type FontMetric, type ReadCache,
} from './snapshotPainter'

export interface BoardSnapshot {
  readonly canvas: HTMLCanvasElement
  readonly width: number
  readonly height: number
  readonly dpr: number
}

const EXCLUDE_SUBTREE = '.board-float-dispatch, [data-board-drawer], .global-stage-scrim, .mc-search__overlay, .mission-shockwave, .sr-only, canvas'
const CLIP_OVERFLOW = new Set(['hidden', 'clip', 'auto', 'scroll'])
const TEXT_INPUT_TYPES = new Set(['text', 'search', 'email', 'url', 'tel', 'number', 'password', ''])
let sharedBoardCanvas: HTMLCanvasElement | null = null

export function getSharedSnapshotCanvas(): HTMLCanvasElement {
  return (sharedBoardCanvas ??= document.createElement('canvas'))
}

export function snapshotScale(width: number, height: number): number {
  const area = Math.max(1, width * height)
  const cap = 2
  const maxPixels = area <= 200_000 ? 900_000 : 6_000_000
  return Math.min(window.devicePixelRatio || 1, cap, Math.sqrt(maxPixels / area))
}

function makeCache(): ReadCache {
  const rects = new Map<Element, DOMRect>()
  const styles = new Map<Element, CSSStyleDeclaration>()
  return {
    rect(el) {
      let r = rects.get(el)
      if (!r) { r = el.getBoundingClientRect(); rects.set(el, r) }
      return r
    },
    style(el) {
      let s = styles.get(el)
      if (!s) { s = getComputedStyle(el); styles.set(el, s) }
      return s
    },
  }
}

function clipRect(a: DOMRect, b: DOMRect): DOMRect {
  const left = Math.max(a.left, b.left), top = Math.max(a.top, b.top)
  const right = Math.min(a.right, b.right), bottom = Math.min(a.bottom, b.bottom)
  return new DOMRect(left, top, Math.max(0, right - left), Math.max(0, bottom - top))
}

function drawLineText(
  ctx: CanvasRenderingContext2D, label: string, line: DOMRect, box: DOMRect, host: DOMRect,
  dpr: number, mayClip: boolean, font: string, size: number, metrics: Map<string, FontMetric>,
): void {
  const x = (line.left - host.left) * dpr
  const lineTop = (line.top - host.top) * dpr
  const lineH = line.height * dpr
  const limit = Math.min(line.width, box.right - line.left) * dpr
  if (limit <= 0) return
  let out = label
  if (mayClip) {
    let lo = 0, hi = out.length
    while (lo < hi) {
      const mid = (lo + hi + 1) >>> 1
      if (ctx.measureText(out.slice(0, mid) + '…').width <= limit) lo = mid
      else hi = mid - 1
    }
    out = out.slice(0, lo) + '…'
  }
  const y = alphabeticBaseline(ctx, font, size, lineTop, lineH, out, metrics)
  ctx.fillText(out, x, y, limit)
}

function paintTextNode(
  ctx: CanvasRenderingContext2D, node: Text, box: DOMRect, style: CSSStyleDeclaration,
  host: DOMRect, clip: DOMRect, dpr: number, alpha: number, metrics: Map<string, FontMetric>, range: Range,
): void {
  const raw = node.textContent
  if (!raw || !raw.trim() || !intersects(box, clip)) return
  const textTransform = style.textTransform || 'none'
  range.selectNodeContents(node)
  const size = num(style.fontSize, 13) * dpr
  const lineHeight = num(style.lineHeight, num(style.fontSize, 13) * 1.4)
  const font = `${style.fontStyle || 'normal'} ${style.fontWeight || '400'} ${size}px ${style.fontFamily || 'sans-serif'}`
  ctx.font = font
  ctx.fillStyle = style.color
  ctx.globalAlpha = alpha
  if ('letterSpacing' in ctx) ctx.letterSpacing = num(style.letterSpacing) * dpr + 'px'
  const fullRect = range.getBoundingClientRect()
  if (!fullRect.width) return
  if (fullRect.height <= lineHeight * 1.45) {
    drawLineText(ctx, transformText(raw.trim(), textTransform), fullRect, box, host, dpr, fullRect.right > box.right + 1, font, size, metrics)
    return
  }
  const lines = Array.from(range.getClientRects()).filter((line, i, all) =>
    line.width && (!i || line.top >= all[i - 1]!.bottom - 1))
  let start = 0
  for (const [index, line] of lines.entries()) {
    if (!line.width || line.top >= box.bottom || line.top >= clip.bottom) continue
    let end = raw.length
    if (index < lines.length - 1 && lines[index + 1]!.top > line.top) {
      let lo = start
      while (lo < end) {
        const mid = (lo + end) >>> 1
        range.setStart(node, mid); range.setEnd(node, mid + 1)
        if (range.getBoundingClientRect().top < line.bottom - 1) lo = mid + 1
        else end = mid
      }
    }
    const mayClip = line.right > box.right + 1 || (lines[index + 1]?.top ?? 0) >= box.bottom
    drawLineText(ctx, transformText(raw.slice(start, end).trim(), textTransform), line, box, host, dpr, mayClip, font, size, metrics)
    start = end
    if (start === raw.length) break
  }
}

function paintFormText(
  ctx: CanvasRenderingContext2D, el: HTMLInputElement | HTMLTextAreaElement, box: DOMRect,
  style: CSSStyleDeclaration, host: DOMRect, dpr: number, alpha: number, metrics: Map<string, FontMetric>,
): void {
  const tag = el.tagName.toUpperCase()
  if (tag === 'INPUT' && !TEXT_INPUT_TYPES.has((el as HTMLInputElement).type || '')) return
  const rawVal = el.value || ''
  const isPlaceholder = !rawVal
  const display = isPlaceholder ? (el.placeholder || '') : ((el as HTMLInputElement).type === 'password' ? '•'.repeat(rawVal.length) : rawVal)
  if (!display) return
  const text = transformText(display, style.textTransform || 'none')
  const pl = num(style.paddingLeft), pr = num(style.paddingRight)
  const pt = num(style.paddingTop), pb = num(style.paddingBottom)
  const bl = num(style.borderLeftWidth), br = num(style.borderRightWidth)
  const bt = num(style.borderTopWidth), bb = num(style.borderBottomWidth)
  const x = (box.left + bl + pl - host.left) * dpr
  const y = (box.top + bt + pt - host.top) * dpr
  const w = Math.max(0, box.width - bl - br - pl - pr) * dpr
  const h = Math.max(0, box.height - bt - bb - pt - pb) * dpr
  if (w <= 0 || h <= 0) return
  const size = num(style.fontSize, 13) * dpr
  const font = `${style.fontStyle || 'normal'} ${style.fontWeight || '400'} ${size}px ${style.fontFamily || 'sans-serif'}`
  ctx.save()
  ctx.beginPath(); ctx.rect(x, y, w, h); ctx.clip()
  ctx.font = font
  ctx.fillStyle = style.color
  ctx.globalAlpha = isPlaceholder ? alpha * 0.55 : alpha
  if ('letterSpacing' in ctx) ctx.letterSpacing = num(style.letterSpacing) * dpr + 'px'
  const lineY = tag === 'TEXTAREA' ? y : y
  const lineH = tag === 'TEXTAREA' ? Math.min(h, num(style.lineHeight, num(style.fontSize, 13) * 1.4) * dpr) : h
  ctx.fillText(text, x, alphabeticBaseline(ctx, font, size, lineY, lineH, text, metrics), w)
  ctx.restore()
}

function orderedChildren(el: Element, parentStyle: CSSStyleDeclaration, cache: ReadCache): ChildNode[] {
  const nodes = Array.from(el.childNodes)
  const flexOrGrid = /flex|grid/.test(parentStyle.display || '')
  let needsSort = false
  const entries = nodes.map((node, index) => {
    let z = 0
    if (node.nodeType === 1) {
      const s = cache.style(node as Element)
      if (s.zIndex && s.zIndex !== 'auto' && (s.position !== 'static' || flexOrGrid)) {
        const parsed = Number.parseInt(s.zIndex, 10)
        if (Number.isFinite(parsed) && parsed !== 0) { z = parsed; needsSort = true }
      }
    }
    return { node, index, z }
  })
  if (!needsSort) return nodes
  entries.sort((a, b) => a.z - b.z || a.index - b.index)
  return entries.map(e => e.node)
}

/** Capture the visible board or card surfaces and text without cloning the live DOM. */
export function captureBoardSnapshot(container: HTMLElement | null, reuseCanvas?: HTMLCanvasElement): BoardSnapshot | null {
  if (typeof document === 'undefined' || !container) return null
  const cache = makeCache()
  const host = cache.rect(container)
  if (host.width <= 0 || host.height <= 0) return null
  const dpr = snapshotScale(host.width, host.height)
  const canvas = reuseCanvas ?? document.createElement('canvas')
  const cw = Math.max(1, Math.ceil(host.width * dpr))
  const ch = Math.max(1, Math.ceil(host.height * dpr))
  if (canvas.width !== cw) canvas.width = cw
  if (canvas.height !== ch) canvas.height = ch
  canvas.setAttribute('aria-hidden', 'true')
  let ctx: CanvasRenderingContext2D | null = null
  try { ctx = canvas.getContext('2d') } catch { return null }
  if (!ctx) return null

  const context = ctx
  const isCardRoot = container.matches('.card, .board-todo')
  const rootStyle = cache.style(container)
  context.clearRect(0, 0, canvas.width, canvas.height)
  if (!isCardRoot) {
    const bg = rootStyle.backgroundColor || cache.style(document.documentElement).backgroundColor
    if (!isTransparent(bg)) {
      context.fillStyle = bg
      context.fillRect(0, 0, canvas.width, canvas.height)
    }
  }
  const metrics = new Map<string, FontMetric>()
  const range = document.createRange()

  const walk = (el: Element, alpha: number, activeClip: DOMRect): void => {
    if (el !== container && el.matches(EXCLUDE_SUBTREE)) return
    const parent = el.parentElement
    if (parent?.tagName.toUpperCase() === 'DETAILS' && !(parent as HTMLDetailsElement).open && el.tagName.toUpperCase() !== 'SUMMARY') return
    const style = cache.style(el)
    if (style.display === 'none' || style.visibility === 'hidden') return
    const nextAlpha = alpha * num(style.opacity, 1)
    if (nextAlpha <= 0) return
    if (style.display === 'contents') {
      for (const child of Array.from(el.childNodes)) {
        if (child.nodeType === 1) walk(child as Element, nextAlpha, activeClip)
        else if (child.nodeType === 3) paintTextNode(context, child as Text, cache.rect(el), style, host, activeClip, dpr, nextAlpha, metrics, range)
      }
      return
    }
    const rect = cache.rect(el)
    if (rect.width <= 0 || rect.height <= 0) return
    const tag = el.tagName.toLowerCase()
    if (tag === 'svg') {
      if (intersects(rect, activeClip)) paintSvg(context, el as SVGSVGElement, rect, host, dpr, nextAlpha, style)
      return
    }
    const clips = CLIP_OVERFLOW.has(style.overflowX) || CLIP_OVERFLOW.has(style.overflowY)
    if (clips && !intersects(rect, activeClip)) return
    const x = (rect.left - host.left) * dpr, y = (rect.top - host.top) * dpr
    const w = rect.width * dpr, h = rect.height * dpr
    const radii = radiiOf(style, w, h, dpr)
    const isVisible = intersects(rect, activeClip)
    const skipRootShadow = isCardRoot && el === container
    if (isVisible) {
      if (!skipRootShadow && style.boxShadow && style.boxShadow !== 'none') {
        paintBoxShadows(context, style.boxShadow, x, y, w, h, radii, dpr, nextAlpha)
      }
      if (!(el === container && !isCardRoot) && !isTransparent(style.backgroundColor)) {
        roundedRectPath(context, x, y, w, h, radii)
        context.globalAlpha = nextAlpha
        context.fillStyle = style.backgroundColor
        context.fill()
      }
      if (style.backgroundImage && style.backgroundImage !== 'none') {
        paintLinearGradients(context, style.backgroundImage, x, y, w, h, radii, nextAlpha)
      }
      if (tag === 'img') paintImage(context, el as HTMLImageElement, x, y, w, h, radii, style, nextAlpha)
      paintBorders(context, style, x, y, w, h, radii, dpr, nextAlpha)
      if (tag === 'input' || tag === 'textarea') {
        paintFormText(context, el as HTMLInputElement | HTMLTextAreaElement, rect, style, host, dpr, nextAlpha, metrics)
        return
      }
    }
    if (tag === 'img' || tag === 'input' || tag === 'textarea') return
    let nextClip = activeClip
    const pushClip = clips && !(el === container && !isCardRoot)
    if (pushClip) {
      const bt = num(style.borderTopWidth), br = num(style.borderRightWidth)
      const bb = num(style.borderBottomWidth), bl = num(style.borderLeftWidth)
      const padBox = new DOMRect(rect.left + bl, rect.top + bt, Math.max(0, rect.width - bl - br), Math.max(0, rect.height - bt - bb))
      nextClip = clipRect(activeClip, padBox)
      if (nextClip.width <= 0 || nextClip.height <= 0) return
      context.save()
      const px = x + bl * dpr, py = y + bt * dpr
      const pw = padBox.width * dpr, ph = padBox.height * dpr
      const inner = hasRadius(radii) ? insetRadii(radii, bt * dpr, br * dpr, bb * dpr, bl * dpr) : radii
      roundedRectPath(context, px, py, pw, ph, inner)
      context.clip()
    }
    for (const child of orderedChildren(el, style, cache)) {
      if (child.nodeType === 1) walk(child as Element, nextAlpha, nextClip)
      else if (child.nodeType === 3) paintTextNode(context, child as Text, rect, style, host, nextClip, dpr, nextAlpha, metrics, range)
    }
    if (pushClip) context.restore()
  }

  walk(container, 1, host)
  return { canvas, width: host.width, height: host.height, dpr }
}

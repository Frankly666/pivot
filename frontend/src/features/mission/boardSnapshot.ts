/** Static board raster used as the optical source texture during a shockwave or card exit. */
export interface BoardSnapshot {
  readonly canvas: HTMLCanvasElement
  readonly width: number
  readonly height: number
  readonly dpr: number
}

const CONTAINER_SELECTORS = [
  '.sa41-shell', '.mc-rail', '.mc-rail__pill', '.mc-rail__brand', '.desktop-status',
  '.mission-stage', '.mission-page', '.mc-panel', '.mc-row[data-active=true]', '.mc-panel__header',
  '.mc-page-header', '.board-dispatch', '.mc-rail__dock', '.mc-panel__search', '.desktop-status__dot',
  '.col', '.card .card__underlay', '.board-todo', '.col__head', '.board-shortcuts',
] as const

const TEXT_SELECTORS = [
  '.mc-rail', '.mc-panel', '.desktop-status', '.mc-page-header', '.col__head',
  '.card', '.board-todo', '.board-shortcuts', '.draft-body',
] as const
const TEXT_GROUP = TEXT_SELECTORS.join(',')
const CLIP_GROUP = '.scroll, .col__scroll, .board, .mission-page, .mc-panel'
const EXCLUDE_SUBTREE = 'svg, .sr-only, .board-float-dispatch, [data-board-drawer]'

const pathCache = new Map<string, Path2D>()
const MAX_PATH_CACHE = 256
let sharedBoardCanvas: HTMLCanvasElement | null = null

export function getSharedSnapshotCanvas(): HTMLCanvasElement {
  return (sharedBoardCanvas ??= document.createElement('canvas'))
}

function num(value: string | number, fallback = 0): number {
  const result = typeof value === 'number' ? value : Number.parseFloat(value)
  return Number.isFinite(result) ? result : fallback
}

function roundedRect(ctx: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, radius: number): void {
  const r = Math.max(0, Math.min(radius, Math.min(w, h) / 2))
  ctx.beginPath()
  if (typeof ctx.roundRect === 'function') { ctx.roundRect(x, y, w, h, r); return }
  ctx.moveTo(x + r, y)
  ctx.arcTo(x + w, y, x + w, y + h, r)
  ctx.arcTo(x + w, y + h, x, y + h, r)
  ctx.arcTo(x, y + h, x, y, r)
  ctx.arcTo(x, y, x + w, y, r)
  ctx.closePath()
}

function visible(style: CSSStyleDeclaration, rect: DOMRect): boolean {
  return rect.width > 0 && rect.height > 0 && style.display !== 'none'
    && style.visibility !== 'hidden' && num(style.opacity, 1) > 0
}

function orderedElements(container: HTMLElement, selectors: readonly string[]): HTMLElement[] {
  const group = selectors.join(',')
  const nodes = Array.from(container.querySelectorAll<HTMLElement>(group))
  if (container.matches(group)) nodes.unshift(container)
  return nodes
}

function intersects(a: DOMRect, b: DOMRect): boolean {
  return a.width > 0 && a.height > 0 && a.bottom >= b.top && a.top <= b.bottom && a.right >= b.left && a.left <= b.right
}

interface ReadCache {
  rect(el: Element): DOMRect
  style(el: Element): CSSStyleDeclaration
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

function drawSurface(ctx: CanvasRenderingContext2D, el: HTMLElement, rect: DOMRect, host: DOMRect, dpr: number, cache: ReadCache): void {
  const style = cache.style(el)
  if (!visible(style, rect)) return
  const x = (rect.left - host.left) * dpr
  const y = (rect.top - host.top) * dpr
  const w = rect.width * dpr
  const h = rect.height * dpr
  const radius = num(style.borderTopLeftRadius) * dpr
  const bg = style.backgroundColor
  if (bg && bg !== 'transparent' && bg !== 'rgba(0, 0, 0, 0)') {
    roundedRect(ctx, x, y, w, h, radius)
    ctx.fillStyle = bg
    ctx.fill()
  }
  const bc = style.borderTopColor || style.borderColor
  const bs = style.borderTopStyle || style.borderStyle
  if (num(style.borderTopWidth) > 0 && bc && bs !== 'none') {
    roundedRect(ctx, x + dpr / 2, y + dpr / 2, w - dpr, h - dpr, Math.max(0, radius - dpr / 2))
    ctx.lineWidth = dpr
    ctx.strokeStyle = bc
    ctx.stroke()
  }
}

function drawLineText(ctx: CanvasRenderingContext2D, label: string, line: DOMRect, box: DOMRect, host: DOMRect, dpr: number, mayClip: boolean): void {
  const x = (line.left - host.left) * dpr
  const y = (line.top + line.height / 2 - host.top) * dpr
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
  ctx.fillText(out, x, y, limit)
}

function drawText(ctx: CanvasRenderingContext2D, element: HTMLElement, host: DOMRect, dpr: number, cache: ReadCache, isCardRoot: boolean): void {
  const skipOutside = !isCardRoot
  const walker = document.createTreeWalker(element, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT, {
    acceptNode(node) {
      if (node.nodeType === Node.ELEMENT_NODE) {
        const el = node as Element
        if (el.matches(EXCLUDE_SUBTREE)) return NodeFilter.FILTER_REJECT
        if (skipOutside && el.parentElement?.tagName === 'DETAILS' && !(el.parentElement as HTMLDetailsElement).open && el.tagName !== 'SUMMARY') {
          return NodeFilter.FILTER_REJECT
        }
        return NodeFilter.FILTER_SKIP
      }
      return node.textContent?.trim() ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_SKIP
    },
  })
  const range = document.createRange()
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const el = node.parentElement
    const text = node.textContent
    if (!text || !el) continue
    const box = cache.rect(el)
    if (!intersects(box, host)) continue
    const style = cache.style(el)
    if (!visible(style, box)) continue
    range.selectNodeContents(node)
    const size = num(style.fontSize, 13) * dpr
    const lineHeight = num(style.lineHeight, num(style.fontSize, 13) * 1.4)
    ctx.font = `${style.fontStyle} ${style.fontWeight} ${size}px ${style.fontFamily}`
    ctx.fillStyle = style.color
    ctx.textBaseline = 'middle'
    ctx.letterSpacing = num(style.letterSpacing) * dpr + 'px'
    const fullRect = range.getBoundingClientRect()
    if (!fullRect.width) continue
    if (fullRect.height <= lineHeight * 1.45) {
      const mayClip = fullRect.right > box.right + 1
      drawLineText(ctx, text.trim(), fullRect, box, host, dpr, mayClip)
      continue
    }
    const lines = Array.from(range.getClientRects()).filter((line, i, all) =>
      line.width && (!i || line.top >= all[i - 1].bottom - 1))
    let start = 0
    for (const [index, line] of lines.entries()) {
      if (!line.width || line.top >= box.bottom || line.top >= host.bottom) continue
      let end = text.length
      if (index < lines.length - 1 && lines[index + 1].top > line.top) {
        let lo = start
        while (lo < end) {
          const mid = (lo + end) >>> 1
          range.setStart(node, mid); range.setEnd(node, mid + 1)
          if (range.getBoundingClientRect().top < line.bottom - 1) lo = mid + 1
          else end = mid
        }
      }
      const mayClip = line.right > box.right + 1 || (lines[index + 1]?.top ?? 0) >= box.bottom
      drawLineText(ctx, text.slice(start, end).trim(), line, box, host, dpr, mayClip)
      start = end
      if (start === text.length) break
    }
  }
}

export function snapshotScale(width: number, height: number): number {
  const area = Math.max(1, width * height)
  const cap = area <= 200_000 ? 1.5 : 1.25
  const maxPixels = area <= 200_000 ? 450_000 : 1_200_000
  return Math.min(window.devicePixelRatio || 1, cap, Math.sqrt(maxPixels / area))
}

function getCachedPath(shape: Element): Path2D {
  const tag = shape.tagName
  const key = tag === 'path'
    ? `p:${shape.getAttribute('d') || ''}`
    : `${tag}:${shape.getAttribute('cx')||''},${shape.getAttribute('cy')||''},${shape.getAttribute('r')||''},${shape.getAttribute('x')||''},${shape.getAttribute('y')||''},${shape.getAttribute('width')||''},${shape.getAttribute('height')||''},${shape.getAttribute('rx')||''},${shape.getAttribute('x1')||''},${shape.getAttribute('y1')||''},${shape.getAttribute('x2')||''},${shape.getAttribute('y2')||''}`
  let path = pathCache.get(key)
  if (!path) {
    path = new Path2D(tag === 'path' ? shape.getAttribute('d') || '' : undefined)
    const n = (attr: string) => Number(shape.getAttribute(attr)) || 0
    if (tag === 'circle') path.arc(n('cx'), n('cy'), n('r'), 0, Math.PI * 2)
    else if (tag === 'rect') path.roundRect(n('x'), n('y'), n('width'), n('height'), n('rx'))
    else if (tag === 'line') { path.moveTo(n('x1'), n('y1')); path.lineTo(n('x2'), n('y2')) }
    if (pathCache.size >= MAX_PATH_CACHE) pathCache.clear()
    pathCache.set(key, path)
  }
  return path
}

function paintIcons(ctx: CanvasRenderingContext2D, root: HTMLElement, host: DOMRect, scale: number, cache: ReadCache, isCardRoot: boolean): void {
  for (const svg of root.querySelectorAll('svg')) {
    const box = cache.rect(svg)
    if (!intersects(box, host) || box.width > 64) continue
    if (!isCardRoot && svg.closest('.board-float-dispatch,[data-board-drawer],details:not([open]) > :not(summary)')) continue
    if (!isCardRoot) {
      const clipEl = svg.closest('.col__scroll,.mc-panel__body,.mc-rail')
      if (clipEl) {
        const clip = cache.rect(clipEl)
        if (box.y < clip.y || box.bottom > clip.bottom) continue
      }
    }
    const view = svg.viewBox.baseVal
    if (!view.width || !view.height) continue
    const svgStyle = cache.style(svg)
    if (svgStyle.visibility === 'hidden' || !num(svgStyle.opacity, 1)) continue
    const button = svg.closest('button')
    if (button && !num(cache.style(button).opacity, 1)) continue
    const baseFill = svg.getAttribute('fill') || svgStyle.fill || 'none'
    const baseStroke = svg.getAttribute('stroke') || svgStyle.stroke || 'none'
    const baseStrokeWidth = num(svg.getAttribute('stroke-width') || svgStyle.strokeWidth, 1.5)
    ctx.save()
    ctx.translate((box.left - host.left) * scale, (box.top - host.top) * scale)
    ctx.scale(box.width * scale / view.width, box.height * scale / view.height)
    ctx.translate(-view.x, -view.y)
    ctx.lineCap = ctx.lineJoin = 'round'
    for (const shape of svg.children) {
      const path = getCachedPath(shape)
      const fillAttr = shape.getAttribute('fill') || baseFill
      const fill = fillAttr === 'currentColor' ? svgStyle.color : fillAttr
      const strokeAttr = shape.getAttribute('stroke') || baseStroke
      const stroke = strokeAttr === 'currentColor' ? svgStyle.color : strokeAttr
      if (fill && fill !== 'none') {
        ctx.fillStyle = fill
        ctx.globalAlpha = num(shape.getAttribute('opacity') || shape.getAttribute('fill-opacity') || 1, 1)
        ctx.fill(path)
      }
      if (stroke && stroke !== 'none') {
        ctx.strokeStyle = stroke
        ctx.lineWidth = num(shape.getAttribute('stroke-width') || baseStrokeWidth, 1.5)
        ctx.globalAlpha = num(shape.getAttribute('opacity') || shape.getAttribute('stroke-opacity') || 1, 1)
        ctx.stroke(path)
      }
    }
    ctx.restore()
  }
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

  const isCardRoot = container.matches('.card, .board-todo')
  const rootStyle = cache.style(container)
  ctx.clearRect(0, 0, canvas.width, canvas.height)
  ctx.fillStyle = isCardRoot ? 'transparent' : (rootStyle.backgroundColor || cache.style(document.documentElement).backgroundColor || 'transparent')
  if (!isCardRoot) ctx.fillRect(0, 0, canvas.width, canvas.height)

  const clipRects = new Map<HTMLElement, DOMRect>()
  const applyClips = (element: HTMLElement) => {
    if (isCardRoot) return
    for (let p = element.parentElement; p && p !== container && container.contains(p); p = p.parentElement) {
      if (!p.matches(CLIP_GROUP)) continue
      let r = clipRects.get(p)
      if (!r) { r = cache.rect(p); clipRects.set(p, r) }
      ctx!.beginPath()
      ctx!.rect((r.x - host.x) * dpr, (r.y - host.y) * dpr, r.width * dpr, r.height * dpr)
      ctx!.clip()
    }
  }
  const surfaces = isCardRoot
    ? (container.matches('.board-todo') ? [container] : Array.from(container.querySelectorAll<HTMLElement>('.card__underlay')))
    : orderedElements(container, CONTAINER_SELECTORS)
  for (const el of surfaces) {
    const rect = cache.rect(el)
    if (!intersects(rect, host) || (!isCardRoot && el.closest('.board-float-dispatch,[data-board-drawer]'))) continue
    ctx.save(); applyClips(el); drawSurface(ctx, el, rect, host, dpr, cache); ctx.restore()
  }
  const textRoots = isCardRoot ? [container] : orderedElements(container, TEXT_SELECTORS)
  for (const el of textRoots) {
    const rect = cache.rect(el)
    if (!intersects(rect, host) || (!isCardRoot && (el.closest('.board-float-dispatch,[data-board-drawer]') || (el !== container && el.parentElement?.closest(TEXT_GROUP))))) continue
    ctx.save(); applyClips(el); drawText(ctx, el, host, dpr, cache, isCardRoot); ctx.restore()
  }
  paintIcons(ctx, container, host, dpr, cache, isCardRoot)
  return { canvas, width: host.width, height: host.height, dpr }
}

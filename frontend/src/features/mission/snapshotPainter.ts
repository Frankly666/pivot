/** Surface, gradient, shadow, border, image, text and recursive SVG helpers for board snapshots. */
export type Radii = [number, number, number, number]
export interface ReadCache { rect(el: Element): DOMRect; style(el: Element): CSSStyleDeclaration }
export interface FontMetric { readonly ascent: number; readonly descent: number }

const SKIP_SVG_TAGS = new Set(['defs', 'clippath', 'mask', 'title', 'desc', 'metadata', 'style', 'lineargradient', 'radialgradient', 'symbol'])
const SVG_SHAPE_TAGS = new Set(['path', 'circle', 'rect', 'line', 'polyline', 'polygon', 'ellipse'])
const DIR_ANGLES: Record<string, number> = {
  'to top': 0, 'to top right': 45, 'to right top': 45, 'to right': 90, 'to bottom right': 135, 'to right bottom': 135,
  'to bottom': 180, 'to bottom left': 225, 'to left bottom': 225, 'to left': 270, 'to top left': 315, 'to left top': 315,
}
const NUM_RE = /-?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?/gi
const MAX_PATH_CACHE = 256
const pathCache = new Map<string, Path2D>()

export function num(value: string | number | null | undefined, fallback = 0): number {
  const result = value == null || value === '' ? NaN : typeof value === 'number' ? value : Number.parseFloat(value)
  return Number.isFinite(result) ? result : fallback
}
export function isTransparent(color: string | null | undefined): boolean {
  const s = color?.trim().toLowerCase() || ''
  return !s || s === 'transparent' || s === 'rgba(0, 0, 0, 0)' || s === 'rgba(0,0,0,0)'
}
export function intersects(a: DOMRect, b: DOMRect): boolean {
  return a.width > 0 && a.height > 0 && a.bottom > b.top && a.top < b.bottom && a.right > b.left && a.left < b.right
}
export const hasRadius = (r: Radii): boolean => r[0] > 0 || r[1] > 0 || r[2] > 0 || r[3] > 0
export const insetRadii = (r: Radii, t: number, ri: number, b: number, l: number): Radii => [
  Math.max(0, r[0] - Math.max(t, l)), Math.max(0, r[1] - Math.max(t, ri)),
  Math.max(0, r[2] - Math.max(b, ri)), Math.max(0, r[3] - Math.max(b, l)),
]
export function radiiOf(style: CSSStyleDeclaration, w: number, h: number, dpr: number): Radii {
  const parse = (raw?: string) => {
    const first = raw?.trim().split(/\s+/)[0] || '', v = Number.parseFloat(first)
    return !Number.isFinite(v) || v <= 0 ? 0 : first.endsWith('%') ? (Math.min(w, h) * v) / 100 : v * dpr
  }
  const tl = parse(style.borderTopLeftRadius), tr = parse(style.borderTopRightRadius)
  const br = parse(style.borderBottomRightRadius), bl = parse(style.borderBottomLeftRadius)
  const k = Math.min(1, tl + tr > w ? w / (tl + tr) : 1, bl + br > w ? w / (bl + br) : 1, tl + bl > h ? h / (tl + bl) : 1, tr + br > h ? h / (tr + br) : 1)
  return [tl * k, tr * k, br * k, bl * k]
}
export function roundedRectPath(ctx: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, r: Radii): void {
  if (w <= 0 || h <= 0) return
  ctx.beginPath()
  if (!hasRadius(r)) { ctx.rect(x, y, w, h); return }
  if (typeof ctx.roundRect === 'function') { ctx.roundRect(x, y, w, h, r); return }
  const [tl, tr, br, bl] = r
  ctx.moveTo(x + tl, y); ctx.arcTo(x + w, y, x + w, y + h, tr); ctx.arcTo(x + w, y + h, x, y + h, br)
  ctx.arcTo(x, y + h, x, y, bl); ctx.arcTo(x, y, x + w, y, tl); ctx.closePath()
}

function splitTop(input: string, bySpace = false): string[] {
  const out: string[] = []
  let depth = 0, start = -1
  for (let i = 0; i <= input.length; i++) {
    const ch = input[i]
    if (i === input.length || (depth === 0 && (bySpace ? /\s/.test(ch!) : ch === ','))) {
      if (start >= 0) { const s = input.slice(start, i).trim(); if (s) out.push(s); start = -1 }
      continue
    }
    if (start < 0) start = i
    if (ch === '(') depth++
    else if (ch === ')') depth = Math.max(0, depth - 1)
  }
  return out
}
function parseAngleDeg(token: string): number | null {
  const s = token.trim().toLowerCase()
  if (s in DIR_ANGLES) return DIR_ANGLES[s]!
  const m = /^(-?(?:\d+\.?\d*|\.\d+))(deg|rad|grad|turn)$/.exec(s)
  if (!m) return null
  const v = Number(m[1])
  return m[2] === 'rad' ? (v * 180) / Math.PI : m[2] === 'grad' ? v * 0.9 : m[2] === 'turn' ? v * 360 : v
}

export function paintLinearGradients(
  ctx: CanvasRenderingContext2D, bgImage: string, x: number, y: number, w: number, h: number, radii: Radii, alpha: number,
): void {
  if (!bgImage || bgImage === 'none' || !bgImage.includes('linear-gradient(') || typeof ctx.createLinearGradient !== 'function') return
  const layers = splitTop(bgImage)
  for (let li = layers.length - 1; li >= 0; li--) {
    const layer = layers[li]!, lower = layer.toLowerCase(), idx = lower.indexOf('linear-gradient(')
    if (idx < 0 || lower.startsWith('repeating-linear-gradient(')) continue
    let depth = 0, end = -1
    for (let i = idx + 15; i < layer.length; i++) {
      if (layer[i] === '(') depth++
      else if (layer[i] === ')' && --depth === 0) { end = i; break }
    }
    const args = end < 0 ? [] : splitTop(layer.slice(idx + 16, end))
    if (args.length < 2) continue
    const maybeAngle = parseAngleDeg(args[0]!), angle = maybeAngle ?? 180
    const rawStops = maybeAngle == null ? args : args.slice(1)
    const rad = (angle * Math.PI) / 180, dx = Math.sin(rad), dy = -Math.cos(rad)
    const half = (Math.abs(w * dx) + Math.abs(h * dy)) / 2, cx = x + w / 2, cy = y + h / 2
    const stops = rawStops.map(raw => {
      const toks = splitTop(raw, true)
      const pm = toks.length >= 2 ? /^(-?(?:\d+\.?\d*|\.\d+))(%|px)$/.exec(toks[toks.length - 1]!) : null
      const pos = pm ? (pm[2] === '%' ? Number(pm[1]) / 100 : half > 0 ? Number(pm[1]) / (half * 2) : 0) : null
      return { color: (pm ? toks.slice(0, -1) : toks).join(' '), pos }
    }).filter(s => !!s.color)
    if (stops.length < 2) continue
    stops[0]!.pos ??= 0; stops[stops.length - 1]!.pos ??= 1
    for (let anchor = 0, i = 1; i < stops.length; i++) {
      if (stops[i]!.pos == null) continue
      const a = stops[anchor]!.pos!, b = stops[i]!.pos!, gap = i - anchor
      for (let j = anchor + 1; j < i; j++) stops[j]!.pos = a + ((b - a) * (j - anchor)) / gap
      anchor = i
    }
    try {
      const grad = ctx.createLinearGradient(cx - dx * half, cy - dy * half, cx + dx * half, cy + dy * half)
      for (const s of stops) grad.addColorStop(Math.min(1, Math.max(0, s.pos ?? 0)), s.color)
      roundedRectPath(ctx, x, y, w, h, radii); ctx.globalAlpha = alpha; ctx.fillStyle = grad; ctx.fill()
    } catch { /* ignore malformed gradient stops */ }
  }
}

export function paintBoxShadows(
  ctx: CanvasRenderingContext2D, raw: string, x: number, y: number, w: number, h: number, radii: Radii, dpr: number, alpha: number,
): void {
  if (!raw || raw === 'none' || typeof ctx.save !== 'function') return
  const layers = splitTop(raw).slice(0, 2)
  for (let i = layers.length - 1; i >= 0; i--) {
    const tokens = splitTop(layers[i]!, true)
    if (!tokens.length || tokens.some(t => t.toLowerCase() === 'inset')) continue
    const lens: number[] = [], colors: string[] = []
    let bad = false
    for (const tok of tokens) {
      const lm = /^(-?(?:\d+\.?\d*|\.\d+))(px)?$/.exec(tok)
      if (lm) { const v = Number(lm[1]); lens.push(v); if (!lm[2] && v !== 0) bad = true } else colors.push(tok)
    }
    if (bad || lens.length < 2 || lens.length > 4 || colors.length !== 1 || isTransparent(colors[0])) continue
    const [ox, oy, blur = 0, spread = 0] = lens
    if (!ox && !oy && blur <= 0 && spread <= 0) continue
    const b = Math.min(64, Math.max(0, blur)) * dpr, s = spread * dpr, off = 16384
    const pad = b * 3 + Math.abs(s) + Math.max(Math.abs(ox), Math.abs(oy)) * dpr + 4
    const sr: Radii = [Math.max(0, radii[0] + s), Math.max(0, radii[1] + s), Math.max(0, radii[2] + s), Math.max(0, radii[3] + s)]
    ctx.save(); ctx.beginPath(); ctx.rect(x - pad, y - pad, w + pad * 2, h + pad * 2)
    roundedRectPath(ctx, x, y, w, h, radii); ctx.clip('evenodd')
    roundedRectPath(ctx, x - s - off, y - s, w + s * 2, h + s * 2, sr)
    ctx.shadowColor = colors[0]!; ctx.shadowBlur = b; ctx.shadowOffsetX = ox * dpr + off; ctx.shadowOffsetY = oy * dpr
    ctx.globalAlpha = alpha; ctx.fillStyle = colors[0]!; ctx.fill(); ctx.restore()
  }
}

const applyDash = (ctx: CanvasRenderingContext2D, bs: string, lw: number) =>
  typeof ctx.setLineDash === 'function' && ctx.setLineDash(bs === 'dashed' ? [lw * 3, lw * 2] : bs === 'dotted' ? [lw, lw * 1.6] : [])

export function paintBorders(
  ctx: CanvasRenderingContext2D, style: CSSStyleDeclaration, x: number, y: number, w: number, h: number, radii: Radii, dpr: number, alpha: number,
): void {
  const sides = [
    { key: 't' as const, w: num(style.borderTopWidth), s: style.borderTopStyle, c: style.borderTopColor },
    { key: 'r' as const, w: num(style.borderRightWidth), s: style.borderRightStyle, c: style.borderRightColor },
    { key: 'b' as const, w: num(style.borderBottomWidth), s: style.borderBottomStyle, c: style.borderBottomColor },
    { key: 'l' as const, w: num(style.borderLeftWidth), s: style.borderLeftStyle, c: style.borderLeftColor },
  ].filter(s => s.w > 0 && s.s !== 'none' && s.s !== 'hidden' && !isTransparent(s.c))
  if (!sides.length) return
  ctx.globalAlpha = alpha
  const first = sides[0]!
  if (sides.length === 4 && sides.every(s => s.w === first.w && s.c === first.c && s.s === first.s)) {
    const lw = first.w * dpr, half = lw / 2
    ctx.save(); applyDash(ctx, first.s, lw)
    roundedRectPath(ctx, x + half, y + half, w - lw, h - lw, insetRadii(radii, half, half, half, half))
    ctx.lineWidth = lw; ctx.strokeStyle = first.c; ctx.stroke(); ctx.restore(); return
  }
  const curved = hasRadius(radii)
  for (const side of sides) {
    const lw = side.w * dpr, half = lw / 2
    ctx.save(); if (curved) { roundedRectPath(ctx, x, y, w, h, radii); ctx.clip() }
    applyDash(ctx, side.s, lw); ctx.beginPath()
    if (side.key === 't') { ctx.moveTo(x, y + half); ctx.lineTo(x + w, y + half) }
    else if (side.key === 'r') { ctx.moveTo(x + w - half, y); ctx.lineTo(x + w - half, y + h) }
    else if (side.key === 'b') { ctx.moveTo(x, y + h - half); ctx.lineTo(x + w, y + h - half) }
    else { ctx.moveTo(x + half, y); ctx.lineTo(x + half, y + h) }
    ctx.lineWidth = lw; ctx.strokeStyle = side.c; ctx.stroke(); ctx.restore()
  }
}

export function paintImage(
  ctx: CanvasRenderingContext2D, img: HTMLImageElement, x: number, y: number, w: number, h: number,
  radii: Radii, style: CSSStyleDeclaration, alpha: number,
): void {
  if (!img.complete || img.naturalWidth <= 0 || img.naturalHeight <= 0) return
  const nw = img.naturalWidth, nh = img.naturalHeight, fit = style.objectFit || 'fill'
  let sx = 0, sy = 0, sw = nw, sh = nh, dx = x, dy = y, dw = w, dh = h
  if (fit === 'cover') { const r = Math.max(w / nw, h / nh); sw = w / r; sh = h / r; sx = (nw - sw) / 2; sy = (nh - sh) / 2 }
  else if (fit === 'contain' || (fit === 'scale-down' && (nw > w || nh > h))) {
    const r = Math.min(w / nw, h / nh); dw = nw * r; dh = nh * r; dx = x + (w - dw) / 2; dy = y + (h - dh) / 2
  } else if (fit === 'scale-down') { dw = nw; dh = nh; dx = x + (w - dw) / 2; dy = y + (h - dh) / 2 }
  ctx.save(); if (hasRadius(radii)) { roundedRectPath(ctx, x, y, w, h, radii); ctx.clip() }
  ctx.globalAlpha = alpha; try { ctx.drawImage(img, sx, sy, sw, sh, dx, dy, dw, dh) } catch { /* ignore tainted */ } ctx.restore()
}

export function transformText(text: string, mode: string): string {
  if (mode === 'uppercase') return text.toUpperCase()
  if (mode === 'lowercase') return text.toLowerCase()
  return mode === 'capitalize' ? text.replace(/(^|[\s\-/(])(\S)/g, (_, pre: string, ch: string) => pre + ch.toUpperCase()) : text
}

export function alphabeticBaseline(
  ctx: CanvasRenderingContext2D, font: string, size: number, lineTop: number, lineHeight: number,
  sample: string, metricCache: Map<string, FontMetric>,
): number {
  ctx.textBaseline = 'alphabetic'
  let metric = metricCache.get(font)
  if (!metric) {
    const p = ctx.measureText('Hg'), fa = p.fontBoundingBoxAscent, fd = p.fontBoundingBoxDescent
    if (Number.isFinite(fa) && Number.isFinite(fd) && fa + fd > 0) { metric = { ascent: fa, descent: fd }; metricCache.set(font, metric) }
  }
  if (!metric) {
    const a = ctx.measureText(sample || 'Hg'), aa = a.actualBoundingBoxAscent, ad = a.actualBoundingBoxDescent
    if (Number.isFinite(aa) && Number.isFinite(ad) && aa + ad > 0) metric = { ascent: aa, descent: ad }
  }
  return metric ? lineTop + lineHeight / 2 + (metric.ascent - metric.descent) / 2 : lineTop + lineHeight / 2 + size * 0.35
}

function getCachedPath(shape: Element): Path2D {
  const tag = shape.tagName.toLowerCase(), a = (name: string) => shape.getAttribute(name) || ''
  const key = tag === 'path' ? `p:${a('d')}` : tag === 'polyline' || tag === 'polygon' ? `${tag}:${a('points')}`
    : `${tag}:${a('cx')},${a('cy')},${a('r')},${a('rx')},${a('ry')},${a('x')},${a('y')},${a('width')},${a('height')},${a('x1')},${a('y1')},${a('x2')},${a('y2')}`
  let path = pathCache.get(key)
  if (path) return path
  path = new Path2D(tag === 'path' ? a('d') : undefined)
  const n = (name: string) => num(shape.getAttribute(name), 0)
  if (tag === 'circle') path.arc(n('cx'), n('cy'), n('r'), 0, Math.PI * 2)
  else if (tag === 'ellipse') path.ellipse(n('cx'), n('cy'), n('rx'), n('ry'), 0, 0, Math.PI * 2)
  else if (tag === 'rect') {
    const rx = n('rx') || n('ry')
    if (rx > 0 && typeof path.roundRect === 'function') path.roundRect(n('x'), n('y'), n('width'), n('height'), rx)
    else path.rect(n('x'), n('y'), n('width'), n('height'))
  } else if (tag === 'line') { path.moveTo(n('x1'), n('y1')); path.lineTo(n('x2'), n('y2')) }
  else if (tag === 'polyline' || tag === 'polygon') {
    const pts = (a('points').match(NUM_RE) || []).map(Number)
    if (pts.length >= 2) { path.moveTo(pts[0]!, pts[1]!); for (let i = 2; i + 1 < pts.length; i += 2) path.lineTo(pts[i]!, pts[i + 1]!); if (tag === 'polygon') path.closePath() }
  }
  if (pathCache.size >= MAX_PATH_CACHE) pathCache.clear()
  pathCache.set(key, path)
  return path
}

function applySvgTransform(ctx: CanvasRenderingContext2D, raw: string | null): void {
  if (!raw) return
  for (const m of raw.matchAll(/([a-zA-Z]+)\s*\(([^)]*)\)/g)) {
    const fn = m[1]!.toLowerCase(), args = (m[2]!.match(NUM_RE) || []).map(Number)
    if (fn === 'translate') ctx.translate(args[0] ?? 0, args[1] ?? 0)
    else if (fn === 'scale') ctx.scale(args[0] ?? 1, args[1] ?? args[0] ?? 1)
    else if (fn === 'rotate') {
      const rad = ((args[0] ?? 0) * Math.PI) / 180
      if (args.length >= 3) { ctx.translate(args[1]!, args[2]!); ctx.rotate(rad); ctx.translate(-args[1]!, -args[2]!) } else ctx.rotate(rad)
    } else if (fn === 'matrix' && args.length >= 6) ctx.transform(args[0]!, args[1]!, args[2]!, args[3]!, args[4]!, args[5]!)
  }
}

interface SvgState { color: string; fill: string; stroke: string; strokeWidth: number; fillOpacity: number; strokeOpacity: number; opacity: number }
export function paintSvg(
  ctx: CanvasRenderingContext2D, svg: SVGSVGElement, box: DOMRect, host: DOMRect, dpr: number, alpha: number, svgStyle: CSSStyleDeclaration,
): void {
  if (typeof Path2D === 'undefined') return
  const view = svg.viewBox?.baseVal, vw = view?.width || box.width, vh = view?.height || box.height
  if (!vw || !vh) return
  const root: SvgState = {
    color: svgStyle.color || 'black', fill: svg.getAttribute('fill') || svgStyle.fill || 'none',
    stroke: svg.getAttribute('stroke') || svgStyle.stroke || 'none', strokeWidth: num(svg.getAttribute('stroke-width') || svgStyle.strokeWidth, 1.5),
    fillOpacity: num(svg.getAttribute('fill-opacity'), 1), strokeOpacity: num(svg.getAttribute('stroke-opacity'), 1), opacity: 1,
  }
  const visit = (node: Element, parent: SvgState) => {
    const tag = node.tagName.toLowerCase()
    if (SKIP_SVG_TAGS.has(tag)) return
    const st = (node as SVGElement).style
    const next: SvgState = {
      color: node.getAttribute('color') || st?.color || parent.color,
      fill: node.getAttribute('fill') || st?.fill || parent.fill, stroke: node.getAttribute('stroke') || st?.stroke || parent.stroke,
      strokeWidth: num(node.getAttribute('stroke-width') || st?.strokeWidth, parent.strokeWidth),
      fillOpacity: parent.fillOpacity * num(node.getAttribute('fill-opacity') || st?.fillOpacity, 1),
      strokeOpacity: parent.strokeOpacity * num(node.getAttribute('stroke-opacity') || st?.strokeOpacity, 1),
      opacity: parent.opacity * num(node.getAttribute('opacity') || st?.opacity, 1),
    }
    if (next.opacity <= 0) return
    const tx = node.getAttribute('transform')
    if (tx) { ctx.save(); applySvgTransform(ctx, tx) }
    if (SVG_SHAPE_TAGS.has(tag)) {
      const path = getCachedPath(node), fill = next.fill === 'currentColor' ? next.color : next.fill, stroke = next.stroke === 'currentColor' ? next.color : next.stroke
      if (fill && fill !== 'none') { ctx.fillStyle = fill; ctx.globalAlpha = alpha * next.opacity * next.fillOpacity; ctx.fill(path) }
      if (stroke && stroke !== 'none') { ctx.strokeStyle = stroke; ctx.lineWidth = next.strokeWidth; ctx.globalAlpha = alpha * next.opacity * next.strokeOpacity; ctx.stroke(path) }
    } else if (tag === 'g' || tag === 'svg' || tag === 'a') { for (const child of Array.from(node.children)) visit(child, next) }
    if (tx) ctx.restore()
  }
  ctx.save(); ctx.translate((box.left - host.left) * dpr, (box.top - host.top) * dpr)
  ctx.scale((box.width * dpr) / vw, (box.height * dpr) / vh); ctx.translate(-(view?.x ?? 0), -(view?.y ?? 0))
  ctx.lineCap = ctx.lineJoin = 'round'
  for (const child of Array.from(svg.children)) visit(child, root)
  ctx.restore()
}

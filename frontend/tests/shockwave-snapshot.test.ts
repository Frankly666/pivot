import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { captureBoardSnapshot, snapshotScale } from '../src/features/mission/boardSnapshot'
import { invalidateBoardSnapshot, markBoardSnapshotDirty, paintSnapshot } from '../src/features/mission/paintSnapshot'
import { SHOCKWAVE_BAND_PX, SHOCKWAVE_FRAGMENT_SOURCE, createShockwaveRenderer } from '../src/features/mission/ShockwaveShader'

type StyleMap = Record<string, string>
type Op = { op: string; args: unknown[] }

function makeRect(left: number, top: number, width: number, height: number): DOMRect {
  return { left, top, width, height, x: left, y: top, right: left + width, bottom: top + height, toJSON() { return this } } as DOMRect
}

function baseStyle(overrides: StyleMap = {}): CSSStyleDeclaration {
  return {
    display: 'block', visibility: 'visible', opacity: '1', position: 'static', zIndex: 'auto',
    overflowX: 'visible', overflowY: 'visible', backgroundColor: 'rgba(0, 0, 0, 0)',
    backgroundImage: 'none', boxShadow: 'none', color: 'rgb(17, 17, 17)',
    borderTopWidth: '0px', borderRightWidth: '0px', borderBottomWidth: '0px', borderLeftWidth: '0px',
    borderTopStyle: 'none', borderRightStyle: 'none', borderBottomStyle: 'none', borderLeftStyle: 'none',
    borderTopColor: 'rgba(0, 0, 0, 0)', borderRightColor: 'rgba(0, 0, 0, 0)',
    borderBottomColor: 'rgba(0, 0, 0, 0)', borderLeftColor: 'rgba(0, 0, 0, 0)',
    borderTopLeftRadius: '0px', borderTopRightRadius: '0px', borderBottomRightRadius: '0px', borderBottomLeftRadius: '0px',
    paddingTop: '0px', paddingRight: '0px', paddingBottom: '0px', paddingLeft: '0px',
    fontStyle: 'normal', fontWeight: '400', fontSize: '14px', fontFamily: 'sans-serif',
    lineHeight: '20px', letterSpacing: '0px', textTransform: 'none', objectFit: 'fill',
    fill: 'none', stroke: 'none', strokeWidth: '1.5', ...overrides,
  } as unknown as CSSStyleDeclaration
}

function makeMockCtx() {
  const ops: Op[] = []
  const ctx: Record<string, unknown> & { ops: Op[]; fillStyle: unknown; strokeStyle: unknown; lineWidth: number; globalAlpha: number; textBaseline: string; letterSpacing: string } = {
    ops, font: '', fillStyle: '', strokeStyle: '', lineWidth: 1, globalAlpha: 1, textBaseline: 'alphabetic', letterSpacing: '0px',
    lineCap: 'butt', lineJoin: 'miter', shadowColor: 'transparent', shadowBlur: 0, shadowOffsetX: 0, shadowOffsetY: 0,
    save: () => ops.push({ op: 'save', args: [] }), restore: () => ops.push({ op: 'restore', args: [] }),
    beginPath: () => ops.push({ op: 'beginPath', args: [] }), closePath: () => ops.push({ op: 'closePath', args: [] }),
    rect: (...args: unknown[]) => ops.push({ op: 'rect', args }), roundRect: (...args: unknown[]) => ops.push({ op: 'roundRect', args }),
    moveTo: (...args: unknown[]) => ops.push({ op: 'moveTo', args }), lineTo: (...args: unknown[]) => ops.push({ op: 'lineTo', args }),
    arcTo: (...args: unknown[]) => ops.push({ op: 'arcTo', args }), clip: (...args: unknown[]) => ops.push({ op: 'clip', args }),
    clearRect: (...args: unknown[]) => ops.push({ op: 'clearRect', args }), fillRect: (...args: unknown[]) => ops.push({ op: 'fillRect', args }),
    fill: (...args: unknown[]) => ops.push({ op: 'fill', args: [...args, ctx.fillStyle, ctx.globalAlpha] }),
    stroke: (...args: unknown[]) => ops.push({ op: 'stroke', args: [...args, ctx.strokeStyle, ctx.lineWidth, ctx.globalAlpha] }),
    setLineDash: (...args: unknown[]) => ops.push({ op: 'setLineDash', args }),
    translate: (...args: unknown[]) => ops.push({ op: 'translate', args }), scale: (...args: unknown[]) => ops.push({ op: 'scale', args }),
    rotate: (...args: unknown[]) => ops.push({ op: 'rotate', args }), transform: (...args: unknown[]) => ops.push({ op: 'transform', args }),
    drawImage: (...args: unknown[]) => ops.push({ op: 'drawImage', args }),
    createLinearGradient: () => ({ addColorStop: (...a: unknown[]) => ops.push({ op: 'addColorStop', args: a }) }),
    measureText: (text: string) => ({ width: text.length * 8, fontBoundingBoxAscent: 16, fontBoundingBoxDescent: 4 }),
    fillText: (...args: unknown[]) => ops.push({ op: 'fillText', args: [...args, ctx.textBaseline, ctx.letterSpacing] }),
  }
  return ctx
}

class MockPath2D {
  readonly calls: Op[] = []
  constructor(readonly d?: string) { if (d !== undefined) this.calls.push({ op: 'd', args: [d] }) }
  arc(...args: unknown[]) { this.calls.push({ op: 'arc', args }) }
  ellipse(...args: unknown[]) { this.calls.push({ op: 'ellipse', args }) }
  rect(...args: unknown[]) { this.calls.push({ op: 'rect', args }) }
  roundRect(...args: unknown[]) { this.calls.push({ op: 'roundRect', args }) }
  moveTo(...args: unknown[]) { this.calls.push({ op: 'moveTo', args }) }
  lineTo(...args: unknown[]) { this.calls.push({ op: 'lineTo', args }) }
  closePath() { this.calls.push({ op: 'closePath', args: [] }) }
}

interface MockEl {
  nodeType: number; tagName: string; parentElement: MockEl | null; childNodes: Array<MockEl | MockText>; children: MockEl[]
  attrs: Record<string, string>; style: Record<string, string>; rect: DOMRect; computed: CSSStyleDeclaration
  classes: Set<string>; viewBox?: { baseVal: { x: number; y: number; width: number; height: number } }; open?: boolean
  getAttribute(name: string): string | null; setAttribute(name: string, val: string): void
  getBoundingClientRect(): DOMRect; matches(selector: string): boolean
}
interface MockText { nodeType: 3; textContent: string; parentElement: MockEl }

function makeEl(tag: string, rect: DOMRect, computed: StyleMap = {}, opts: {
  classes?: string[]; attrs?: Record<string, string>; children?: Array<MockEl | MockText>
  viewBox?: { x: number; y: number; width: number; height: number }; open?: boolean
} = {}): MockEl {
  const classes = new Set(opts.classes ?? []), attrs = { ...(opts.attrs ?? {}) }
  const el: MockEl = {
    nodeType: 1, tagName: tag.toUpperCase(), parentElement: null, childNodes: [], children: [],
    attrs, style: {}, rect, computed: baseStyle(computed), classes, open: opts.open,
    viewBox: opts.viewBox ? { baseVal: opts.viewBox } : undefined,
    getAttribute: name => attrs[name] ?? null, setAttribute: (name, val) => { attrs[name] = val },
    getBoundingClientRect: () => rect,
    matches: sel => sel.split(',').map(s => s.trim()).some(part =>
      part.startsWith('.') ? classes.has(part.slice(1)) : part.startsWith('[') ? part.slice(1, -1) in attrs : el.tagName.toLowerCase() === part.toLowerCase()),
  }
  for (const child of opts.children ?? []) {
    child.parentElement = el; el.childNodes.push(child)
    if (child.nodeType === 1) el.children.push(child as MockEl)
  }
  return el
}

const savedGlobals = new Map<string, PropertyDescriptor | undefined>()
function setGlobal(name: string, value: unknown) {
  if (!savedGlobals.has(name)) savedGlobals.set(name, Object.getOwnPropertyDescriptor(globalThis, name))
  Object.defineProperty(globalThis, name, { value, configurable: true, writable: true })
}
afterEach(() => {
  invalidateBoardSnapshot()
  for (const [name, desc] of savedGlobals) {
    if (desc) Object.defineProperty(globalThis, name, desc)
    else delete (globalThis as Record<string, unknown>)[name]
  }
  savedGlobals.clear(); vi.restoreAllMocks()
})

describe('shockwave snapshot optical layer', () => {
  let activeCtx = makeMockCtx(), canvasCount = 0, nowMs = 1_000
  const docElement = { classList: { contains: () => false }, computed: baseStyle({ backgroundColor: 'rgb(255, 255, 255)' }) }

  beforeEach(() => {
    activeCtx = makeMockCtx(); canvasCount = 0; nowMs = 1_000
    setGlobal('window', { devicePixelRatio: 2 })
    setGlobal('DOMRect', class {
      left: number; top: number; width: number; height: number; x: number; y: number; right: number; bottom: number
      constructor(x = 0, y = 0, w = 0, h = 0) { this.x = this.left = x; this.y = this.top = y; this.width = w; this.height = h; this.right = x + w; this.bottom = y + h }
    })
    setGlobal('Path2D', MockPath2D)
    setGlobal('CanvasRenderingContext2D', function CanvasRenderingContext2D() {})
    setGlobal('performance', { now: () => nowMs })
    setGlobal('getComputedStyle', (el: { computed?: CSSStyleDeclaration }) => el.computed ?? baseStyle())
    setGlobal('document', {
      documentElement: docElement, body: { dataset: {} },
      createElement: (tag: string) => {
        if (tag !== 'canvas') return makeEl(tag, makeRect(0, 0, 0, 0))
        canvasCount++
        return { width: 0, height: 0, attrs: {} as Record<string, string>, setAttribute(k: string, v: string) { this.attrs[k] = v }, getContext: (type: string) => (type === '2d' ? activeCtx : null) }
      },
      createRange: () => {
        let target: MockText | null = null
        return {
          selectNodeContents(node: MockText) { target = node }, setStart() {}, setEnd() {},
          getBoundingClientRect: () => (target ? makeRect(target.parentElement.rect.left, target.parentElement.rect.top, target.textContent.length * 8, 18) : makeRect(0, 0, 0, 0)),
          getClientRects: () => (target ? [makeRect(target.parentElement.rect.left, target.parentElement.rect.top, target.textContent.length * 8, 18)] : []),
        }
      },
    })
  })

  it('uses native 2x Retina DPR with 900k card cap and 6M viewport cap', () => {
    expect(snapshotScale(1440, 900)).toBe(2)
    expect(snapshotScale(400, 200)).toBe(2)
    setGlobal('window', { devicePixelRatio: 3 })
    expect(snapshotScale(1440, 900)).toBe(2)
    expect(snapshotScale(400, 200)).toBe(2)
    expect(snapshotScale(3440, 1440)).toBeCloseTo(Math.sqrt(6_000_000 / (3440 * 1440)), 6)
    expect(snapshotScale(1000, 200)).toBe(2)
  })

  it('draws only active per-side borders, recursive transformed SVG groups and primitives, and true alphabetic baseline', () => {
    const rail = makeEl('div', makeRect(0, 0, 200, 400), { borderRightWidth: '1px', borderRightStyle: 'solid', borderRightColor: 'rgb(200, 200, 200)' })
    const labelText: MockText = { nodeType: 3, textContent: 'hello', parentElement: null as unknown as MockEl }
    const label = makeEl('span', makeRect(20, 20, 80, 20), { textTransform: 'uppercase', letterSpacing: '1px' }, { children: [labelText] })
    const svg = makeEl('svg', makeRect(10, 60, 40, 40), { color: 'rgb(10, 20, 30)', fill: 'none', stroke: 'currentColor', strokeWidth: '2' }, {
      viewBox: { x: 0, y: 0, width: 20, height: 20 },
      children: [makeEl('g', makeRect(10, 60, 40, 40), {}, {
        attrs: { transform: 'translate(2, 3) scale(0.5)', opacity: '0.5' },
        children: [
          makeEl('polyline', makeRect(10, 60, 20, 20), {}, { attrs: { points: '0,0 5,5 10,0' } }),
          makeEl('polygon', makeRect(10, 60, 20, 20), {}, { attrs: { points: '1,1 4,1 2,4', fill: 'currentColor', stroke: 'none' } }),
          makeEl('ellipse', makeRect(10, 60, 20, 20), {}, { attrs: { cx: '10', cy: '10', rx: '4', ry: '2' } }),
        ],
      })],
    })
    const excluded = makeEl('div', makeRect(0, 0, 100, 100), { backgroundColor: 'rgb(255, 0, 0)' }, { classes: ['board-float-dispatch'] })
    const host = makeEl('div', makeRect(0, 0, 400, 400), { backgroundColor: 'rgb(245, 245, 245)' }, { children: [rail, label, svg, excluded] })
    const snap = captureBoardSnapshot(host as unknown as HTMLElement)
    expect(snap?.dpr).toBe(2)
    expect(snap?.canvas.width).toBe(800)
    expect(snap?.canvas.height).toBe(800)
    expect(activeCtx.ops.some(o => o.op === 'stroke' && o.args[0] === 'rgb(200, 200, 200)' && o.args[1] === 2)).toBe(true)
    expect(activeCtx.ops.some(o => o.op === 'moveTo' && o.args[0] === 399 && o.args[1] === 0)).toBe(true)
    expect(activeCtx.ops.some(o => o.op === 'lineTo' && o.args[0] === 399 && o.args[1] === 800)).toBe(true)
    expect(activeCtx.ops.filter(o => o.op === 'roundRect' || (o.op === 'rect' && o.args[2] === 400 && o.args[3] === 800))).toHaveLength(0)
    expect(activeCtx.ops.some(o => o.op === 'fill' && o.args[0] === 'rgb(255, 0, 0)')).toBe(false)
    const textOp = activeCtx.ops.find(o => o.op === 'fillText')
    expect(textOp?.args[0]).toBe('HELLO')
    expect(textOp?.args[2]).toBe(40 + 18 + (16 - 4) / 2)
    expect(textOp?.args[4]).toBe('alphabetic')
    expect(textOp?.args[5]).toBe('2px')
    expect(activeCtx.ops.some(o => o.op === 'translate' && o.args[0] === 2 && o.args[1] === 3)).toBe(true)
    expect(activeCtx.ops.some(o => o.op === 'scale' && o.args[0] === 0.5 && o.args[1] === 0.5)).toBe(true)
    const paths = activeCtx.ops.filter(o => (o.op === 'stroke' || o.op === 'fill') && o.args[0] instanceof MockPath2D).map(o => o.args[0] as MockPath2D)
    expect(paths.some(p => p.calls.some(c => c.op === 'ellipse'))).toBe(true)
    expect(paths.some(p => p.calls.some(c => c.op === 'closePath'))).toBe(true)
    expect(paths.some(p => p.calls.some(c => c.op === 'lineTo' && c.args[0] === 5 && c.args[1] === 5))).toBe(true)
    expect(activeCtx.ops.some(o => o.op === 'fill' && o.args[0] instanceof MockPath2D && o.args[1] === 'rgb(10, 20, 30)' && o.args[2] === 0.5)).toBe(true)
  })

  it('keeps card roots transparent for CardExitPhysics compatibility', () => {
    const card = makeEl('div', makeRect(0, 0, 200, 120), { backgroundColor: 'rgb(255, 255, 255)', borderTopLeftRadius: '12px', borderTopRightRadius: '12px', borderBottomRightRadius: '12px', borderBottomLeftRadius: '12px' }, { classes: ['card'] })
    expect(captureBoardSnapshot(card as unknown as HTMLElement)).not.toBeNull()
    expect(activeCtx.ops.some(o => o.op === 'fillRect')).toBe(false)
    expect(activeCtx.ops.some(o => o.op === 'roundRect')).toBe(true)
  })

  it('uses premultipliedAlpha, tight optical-activity cover, Fresnel crest and 250px scissor band', () => {
    const getContextCalls: Array<[string, unknown]> = [], uniformCalls: Array<[string, unknown[]]> = [], scissorCalls: number[][] = []
    const gl = {
      VERTEX_SHADER: 1, FRAGMENT_SHADER: 2, COMPILE_STATUS: 3, LINK_STATUS: 4, ARRAY_BUFFER: 5, STATIC_DRAW: 6,
      TEXTURE_2D: 7, TEXTURE_MIN_FILTER: 8, TEXTURE_MAG_FILTER: 9, TEXTURE_WRAP_S: 10, TEXTURE_WRAP_T: 11,
      LINEAR: 12, CLAMP_TO_EDGE: 13, FLOAT: 14, TEXTURE0: 15, UNPACK_FLIP_Y_WEBGL: 16, UNPACK_PREMULTIPLY_ALPHA_WEBGL: 17,
      RGBA: 18, UNSIGNED_BYTE: 19, COLOR_BUFFER_BIT: 20, SCISSOR_TEST: 21, TRIANGLE_STRIP: 22, BLEND: 23,
      createShader: () => ({}), shaderSource() {}, compileShader() {}, getShaderParameter: () => true, deleteShader() {},
      createProgram: () => ({}), attachShader() {}, linkProgram() {}, getProgramParameter: () => true, deleteProgram() {},
      getAttribLocation: () => 0, createBuffer: () => ({}), createTexture: () => ({}), bindBuffer() {}, bufferData() {},
      bindTexture() {}, texParameteri() {}, deleteBuffer() {}, deleteTexture() {}, getUniformLocation: (_p: unknown, name: string) => name,
      useProgram() {}, disable() {}, enable() {}, enableVertexAttribArray() {}, vertexAttribPointer() {}, uniform1i() {},
      uniform1f: (loc: string, ...a: unknown[]) => uniformCalls.push([loc, a]), uniform2f: (loc: string, ...a: unknown[]) => uniformCalls.push([loc, a]),
      uniform4f: (loc: string, ...a: unknown[]) => uniformCalls.push([loc, a]), uniform3fv: (loc: string, ...a: unknown[]) => uniformCalls.push([loc, a]),
      activeTexture() {}, pixelStorei() {}, texImage2D() {}, viewport() {}, clearColor() {}, clear() {},
      scissor: (x: number, y: number, w: number, h: number) => scissorCalls.push([x, y, w, h]), drawArrays() {}, getExtension: () => null,
    }
    const canvas = { width: 1000, height: 800, getContext: (type: string, attrs: unknown) => { getContextCalls.push([type, attrs]); return type === 'webgl2' ? gl : null } }
    const renderer = createShockwaveRenderer(canvas as unknown as HTMLCanvasElement)
    expect(renderer.available).toBe(true)
    expect(getContextCalls[0]).toEqual(['webgl2', { alpha: true, antialias: false, premultipliedAlpha: true }])
    expect(SHOCKWAVE_FRAGMENT_SOURCE).toContain('vec4(color * cover, cover)')
    expect(SHOCKWAVE_FRAGMENT_SOURCE).toContain('float bandFade = 1. - smoothstep(140., 250., abs(d));')
    expect(SHOCKWAVE_FRAGMENT_SOURCE).toContain('smoothstep(0.015, 0.28, activity) * bandFade * smoothstep(0., 0.16, uEnergy)')
    expect(SHOCKWAVE_FRAGMENT_SOURCE).toContain('float crest = exp(-d * d * 0.0018) * uEnergy;')
    expect(SHOCKWAVE_FRAGMENT_SOURCE).toContain('vec3(0.92, 0.96, 1.0) * (0.09 * crest)')
    expect(SHOCKWAVE_FRAGMENT_SOURCE).toContain('mix(color, vec3(1.0), 0.14 * crest)')
    expect(SHOCKWAVE_BAND_PX).toBe(250)
    expect(renderer.uploadSnapshot({} as HTMLCanvasElement)).toBe(true)
    renderer.resize(1000, 800)
    expect(renderer.render({ x: 500, y: 1000, radius: 600, scale: 2, aspect: 1, energy: 0.8, dark: true, colors: new Float32Array(12) })).toBe(true)
    expect(uniformCalls.find(([name]) => name === 'uBandSq')?.[1]).toEqual([(600 - 250 * 2) ** 2, (600 + 250 * 2) ** 2])
    expect(scissorCalls[0]).toBeDefined()
  })

  it('clips overflow-hidden ancestors, skips closed details body, paints linear-gradient, non-inset boxShadow and object-fit cover img', () => {
    const img = { ...makeEl('img', makeRect(10, 10, 40, 40), { objectFit: 'cover' }), complete: true, naturalWidth: 80, naturalHeight: 40 }
    const summaryText: MockText = { nodeType: 3, textContent: 'open me', parentElement: null as unknown as MockEl }
    const summary = makeEl('summary', makeRect(0, 60, 100, 20), {}, { children: [summaryText] })
    const hiddenText: MockText = { nodeType: 3, textContent: 'secret', parentElement: null as unknown as MockEl }
    const hiddenBody = makeEl('p', makeRect(0, 80, 100, 20), {}, { children: [hiddenText] })
    const details = makeEl('details', makeRect(0, 60, 100, 40), {}, { open: false, children: [summary, hiddenBody] })
    const scroller = makeEl('div', makeRect(10, 10, 120, 100), {
      overflowX: 'hidden', overflowY: 'hidden', borderTopWidth: '2px', borderRightWidth: '2px', borderBottomWidth: '2px', borderLeftWidth: '2px',
      borderTopLeftRadius: '8px', borderTopRightRadius: '8px', borderBottomRightRadius: '8px', borderBottomLeftRadius: '8px',
      backgroundImage: 'linear-gradient(90deg, rgb(10, 20, 30), rgb(40, 50, 60))',
      boxShadow: 'inset 0 2px 4px rgba(0,0,0,0.4), 0 4px 12px rgba(0,0,0,0.2)',
    }, { children: [img, details] })
    const host = makeEl('div', makeRect(0, 0, 200, 200), { backgroundColor: 'rgb(255, 255, 255)' }, { children: [scroller] })
    expect(captureBoardSnapshot(host as unknown as HTMLElement)).not.toBeNull()
    expect(activeCtx.ops.filter(o => o.op === 'addColorStop')).toHaveLength(2)
    expect(activeCtx.ops.some(o => o.op === 'clip' && o.args[0] === 'evenodd')).toBe(true)
    expect(activeCtx.ops.some(o => o.op === 'clip' && o.args.length === 0)).toBe(true)
    expect(activeCtx.ops.some(o => o.op === 'drawImage' && o.args[1] === 20 && o.args[2] === 0 && o.args[3] === 40 && o.args[4] === 40)).toBe(true)
    expect(activeCtx.ops.some(o => o.op === 'fillText' && o.args[0] === 'open me')).toBe(true)
    expect(activeCtx.ops.some(o => o.op === 'fillText' && o.args[0] === 'secret')).toBe(false)
  })

  it('invalidates cached snapshots via markBoardSnapshotDirty and expires after 1500ms TTL', () => {
    const parent = makeEl('div', makeRect(0, 0, 400, 300))
    const host = { ...makeEl('div', makeRect(0, 0, 400, 300), { backgroundColor: 'rgb(255, 255, 255)' }), isConnected: true, parentElement: parent } as unknown as HTMLElement
    const frames: unknown[] = []
    paintSnapshot(host, f => frames.push(f), true)
    expect(canvasCount).toBe(1)
    nowMs = 2_400; paintSnapshot(host, f => frames.push(f), true)
    expect(frames[1]).toBe(frames[0])
    expect(activeCtx.ops.filter(o => o.op === 'clearRect')).toHaveLength(1)
    nowMs = 2_501; paintSnapshot(host, f => frames.push(f), true)
    expect(activeCtx.ops.filter(o => o.op === 'clearRect')).toHaveLength(2)
    nowMs = 2_600; markBoardSnapshotDirty(); paintSnapshot(host, f => frames.push(f), true)
    expect(activeCtx.ops.filter(o => o.op === 'clearRect')).toHaveLength(3)
  })
})

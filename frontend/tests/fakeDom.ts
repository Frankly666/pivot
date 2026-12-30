/**
 * Minimal DOM double for the interaction tests. Vitest runs in Node without jsdom, so React's
 * client renderer needs just enough of the platform: a root element, a focused active element,
 * event listeners (capture + bubble), form/input value semantics and `matchMedia`.
 * Only the behaviours the composer / card sheets use are implemented.
 */
type Listener = (event: FakeEvent) => void

export class FakeEventImpl {
  type: string
  target: FakeNode | null = null
  currentTarget: FakeNode | null = null
  defaultPrevented = false
  cancelBubble = false
  repeat = false
  key = ''
  keyCode = 0
  isComposing = false
  shiftKey = false
  ctrlKey = false
  metaKey = false
  altKey = false
  dataTransfer?: { files: readonly unknown[] }
  clipboardData?: { files: readonly unknown[] }
  constructor(type: string, init: Partial<FakeEvent> = {}) { this.type = type; Object.assign(this, init) }
  preventDefault() { this.defaultPrevented = true }
  stopPropagation() { this.cancelBubble = true }
}

export interface FakeEvent {
  type: string
  target: FakeNode | null
  currentTarget: FakeNode | null
  defaultPrevented: boolean
  cancelBubble: boolean
  repeat: boolean
  key: string
  keyCode: number
  isComposing: boolean
  shiftKey: boolean
  ctrlKey: boolean
  metaKey: boolean
  altKey: boolean
  dataTransfer?: { files: readonly unknown[] }
  clipboardData?: { files: readonly unknown[] }
  preventDefault(): void
  stopPropagation(): void
}

export class FakeNode {
  readonly tagName: string
  readonly attributes = new Map<string, string>()
  readonly children: FakeNode[] = []
  readonly parentNode: FakeNode | null
  readonly listeners = new Map<string, Listener[]>()
  /** React's ChangeEventPlugin installs a value tracker over this accessor; typing must bypass it. */
  private fieldValue = ''
  get value(): string { return this.fieldValue }
  set value(text: string) { this.fieldValue = text; this.attributes.set('value', text) }
  get defaultValue(): string { return this.fieldValue }
  set defaultValue(text: string) { if (!this.fieldValue) this.fieldValue = text }
  get nodeValue(): string { return this.fieldValue }
  set nodeValue(text: string) { this.fieldValue = text }
  /** React 19 writes inline styles via CSSStyleDeclaration.setProperty for custom props. */
  style = Object.assign({} as Record<string, string>, {
    setProperty(this: Record<string, string>, name: string, value: string) { this[name] = value },
    removeProperty(this: Record<string, string>, name: string) { delete this[name] },
  })
  scrollHeight = 48
  /** Motion's projection measures layout; the double has no real boxes. */
  getBoundingClientRect() {
    return { x: 0, y: 0, top: 0, left: 0, right: 0, bottom: 0, width: 0, height: 0, toJSON: () => ({}) }
  }
  get options(): FakeNode[] { return this.querySelectorAll('option') }
  selected = false
  checked = false
  private focusHandler: (() => void) | null = null

  constructor(tagName: string, parentNode: FakeNode | null = null) {
    this.tagName = tagName.toUpperCase()
    this.parentNode = parentNode
  }
  get disabled(): boolean { return this.attributes.has('disabled') }
  get type(): string { return this.attributes.get('type') ?? 'text' }
  set type(value: string) { this.attributes.set('type', value) }
  get className(): string { return this.attributes.get('class') ?? '' }
  get textContent(): string { return [...this.collectText()].join('') }
  set textContent(text: string) { this.children.length = 0; if (text) this.appendChild(new FakeNode('#text')).value = text }
  private *collectText(): Generator<string> {
    if (this.tagName === '#TEXT') { yield this.value; return }
    if (this.tagName === 'INPUT' || this.tagName === 'TEXTAREA') { yield this.value; return }
    for (const child of this.children) yield* child.collectText()
  }
  setAttribute(name: string, value: string) {
    if (name === 'value') { this.value = value; return }
    this.attributes.set(name, value)
  }
  removeAttribute(name: string) { this.attributes.delete(name) }
  getAttribute(name: string): string | null { return this.attributes.get(name) ?? null }
  hasAttribute(name: string): boolean { return this.attributes.has(name) }
  getAttributeNames(): string[] { return [...this.attributes.keys()] }
  appendChild<T extends FakeNode>(child: T): T { child.parentNodeBridge(this); this.children.push(child); return child }
  private parentNodeBridge(parent: FakeNode | null) { Object.defineProperty(this, 'parentNode', { value: parent, configurable: true }) }
  insertBefore<T extends FakeNode>(child: T, before: FakeNode | null): T {
    child.parentNodeBridge(this)
    const index = before ? this.children.indexOf(before) : -1
    if (index < 0) this.children.push(child); else this.children.splice(index, 0, child)
    return child
  }
  removeChild(child: FakeNode) {
    const index = this.children.indexOf(child)
    if (index >= 0) this.children.splice(index, 1)
    child.parentNodeBridge(null)
  }
  addEventListener(type: string, listener: Listener, _options?: boolean | { capture?: boolean }) {
    this.listeners.set(type, [...(this.listeners.get(type) ?? []), listener])
  }
  removeEventListener(type: string, listener: Listener, _options?: boolean | { capture?: boolean }) {
    this.listeners.set(type, (this.listeners.get(type) ?? []).filter((l) => l !== listener))
  }
  /** Document-level keydown/pointerdown capture: doc listeners run before the bubble path. */
  dispatchDocument(type: string, init: Partial<FakeEvent> & { target: FakeNode }): FakeEvent {
    const event = new FakeEventImpl(type, init)
    event.currentTarget = this
    for (const listener of this.listeners.get(type) ?? []) listener(event)
    return event
  }
  focus() { document.activeElement = this; this.focusHandler?.(); this.dispatch('focusin') }
  set onfocus(handler: (() => void) | null) { this.focusHandler = handler }
  get firstChild(): FakeNode | null { return this.children[0] ?? null }
  get ownerDocument() { return document }
  get defaultView() { return window }
  get nodeType(): number { return 1 }
  get localName(): string { return this.tagName.toLowerCase() }
  get nodeName(): string { return this.tagName }
  get styleObject(): Record<string, string> { return this.style }
  get isConnected(): boolean { return true }
  contains(node: FakeNode | null): boolean {
    if (!node) return false
    if (node === this) return true
    return this.children.some((child) => child.contains(node))
  }
  /** Fire a bubbling event at this node (React 19 attaches its listeners at the root container). */
  dispatch(type: string, init: Partial<FakeEvent> = {}): FakeEvent {
    const event = new FakeEventImpl(type, { ...init, target: this })
    let node: FakeNode | null = this
    while (node) {
      event.currentTarget = node
      for (const listener of node.listeners.get(type) ?? []) listener(event)
      if (event.cancelBubble) break
      node = node.parentNode
    }
    return event
  }
  /** All descendants including self, in document order. */
  descendants(): FakeNode[] {
    return [this, ...this.children.flatMap((child) => child.descendants())]
  }
  querySelectorAll(selector: string): FakeNode[] {
    return this.descendants().slice(1).filter((node) => matches(node, selector))
  }
  querySelector(selector: string): FakeNode | null { return this.querySelectorAll(selector)[0] ?? null }
}

function matches(node: FakeNode, selector: string): boolean {
  return selector.split(',').some((part) => {
    const clean = part.trim()
    const token = clean.match(/^\.([-\w]+)$/)
    if (token) return node.className.split(/\s+/).includes(token[1])
    const attr = clean.match(/^\[([-\w]+)(?:="([^"]*)")?\]$/)
    if (attr) {
      if (!node.attributes.has(attr[1])) return false
      return attr[2] === undefined || node.attributes.get(attr[1]) === attr[2]
    }
    const tag = clean.match(/^([a-z]+)(?:\[([-\w]+)(?:="([^"]*)")?\])?$/i)
    if (!tag) return false
    if (node.tagName !== tag[1].toUpperCase()) return false
    if (tag[2] && !node.attributes.has(tag[2])) return false
    if (tag[3] !== undefined && node.attributes.get(tag[2]) !== tag[3]) return false
    return true
  })
}

class FakeDocument extends FakeNode {
  activeElement: FakeNode | null = null
  /** React's ChangeEventPlugin uses `oninput in document` to pick its modern path. */
  oninput = null
  constructor() { super('#document') }
  createElement(tagName: string): FakeNode { return new FakeNode(tagName) }
  createElementNS(_ns: string | null, tagName: string): FakeNode { return new FakeNode(tagName) }
  createTextNode(text: string): FakeNode { const node = new FakeNode('#text'); node.value = text; return node }
  createComment(): FakeNode { return new FakeNode('#comment') }
  get body(): FakeNode { return this.children[0] ?? this.appendChild(new FakeNode('body')) }
  get documentElement(): FakeNode { return this }
  get nodeType(): number { return 9 }
  contains(): boolean { return true }
}

export const document = new FakeDocument()
/** Motion's DOM keyframe resolver and Mantine ScrollArea read computed styles. */
const computedStyle = () => ({ getPropertyValue: () => '', opacity: '1', height: 'auto' })

export const window = {
  document,
  Element: FakeNode, Node: FakeNode, HTMLElement: FakeNode,
  HTMLIFrameElement: class HTMLIFrameElement {},
  CompositionEvent: class CompositionEvent {},
  getComputedStyle: computedStyle,
  matchMedia: (query: string) => ({ matches: coarsePointer && query === '(pointer: coarse)', media: query, addEventListener() { /* noop */ }, removeEventListener() { /* noop */ } }),
  setTimeout,
  clearTimeout,
  requestAnimationFrame: (callback: FrameRequestCallback) => setTimeout(() => callback(performance.now()), 16) as unknown as number,
  cancelAnimationFrame: (id: number) => clearTimeout(id),
  addEventListener() { /* noop */ },
  removeEventListener() { /* noop */ },
}
let coarsePointer = false
export function setCoarsePointer(value: boolean) { coarsePointer = value }

/** Install the double on globalThis before importing react-dom/client. */
export function installFakeDom() {
  Object.assign(globalThis, {
    window, document, HTMLElement: FakeNode, Element: FakeNode, Node: FakeNode, Event: FakeEventImpl,
    getComputedStyle: computedStyle,
    MutationObserver: class { observe() { /* noop */ } disconnect() { /* noop */ } },
    ResizeObserver: class { observe() { /* noop */ } unobserve() { /* noop */ } disconnect() { /* noop */ } },
  })
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
}

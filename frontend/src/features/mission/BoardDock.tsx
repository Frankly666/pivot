import { useLayoutEffect, useRef, type ComponentPropsWithoutRef } from 'react'
import { usePresence } from 'motion/react'
import { useReduceMotion } from './boardMotion'
import { dockTiming, mix, reflowRows } from './dockGeometry'
import './boardDock.css'

function measure(list: HTMLElement) {
  const box = list.getBoundingClientRect()
  const cards = Array.from(list.children, node => {
    const rect = node.getBoundingClientRect()
    return { node: node as HTMLElement, x: (rect.left - box.left) / box.width,
      y: rect.top - box.top, width: rect.width / box.width, height: rect.height }
  })
  return { width: box.width, height: box.height, cards }
}

function keepInView(viewport: HTMLElement, card: HTMLElement | null) {
  if (!card || !viewport.contains(card)) return
  const edge = viewport.getBoundingClientRect(), box = card.getBoundingClientRect()
  if (box.top < edge.top || box.height >= edge.height) viewport.scrollTop += box.top - edge.top
  else if (box.bottom > edge.bottom) viewport.scrollTop += box.bottom - edge.bottom
}

/** Read both grid layouts before paint. Only the filtered view participates;
 * regular project lanes own their existing horizontal scroll/reveal behavior. */
function capture(page: HTMLElement, viewport: HTMLElement, space: number, opening: boolean, card: HTMLElement | null) {
  const lists = Array.from(viewport.querySelectorAll<HTMLElement>('.col__list'))
  const origin = viewport.scrollTop
  function layout(split: boolean) {
    page.style.marginInlineEnd = split ? space + 'px' : '0px'
    page.style.setProperty('--board-cell', split ? 'max(212px, 40%)' : '242px')
    viewport.scrollTop = origin
    if (split === opening) keepInView(viewport, card)
    return { scroll: viewport.scrollTop, stacks: lists.map(measure) }
  }
  const full = layout(false), dock = layout(true)
  const stacks = lists.map((list, i) => {
    const a = full.stacks[i], b = dock.stacks[i]
    const rows = reflowRows(a.cards, b.cards, parseFloat(getComputedStyle(list).rowGap) || 0)
    list.dataset.reflow = ''
    return { list, a, b, ...rows }
  })
  const wraps = stacks.some(s => s.wrap)
  const settles = stacks.some(s => s.settle)
  return {
    wraps,
    draw(t: number) {
      const { slide, across, down, settle } = dockTiming(t, wraps, settles)
      const vertical = (from: number, bridge: number, to: number) => mix(mix(from, bridge, down), to, settle)
      page.style.marginInlineEnd = space * slide + 'px'
      for (const { list, a, b, bridge, bottom } of stacks) {
        const width = mix(a.width, b.width, slide)
        list.style.height = vertical(a.height, bottom, b.height) + 'px'
        a.cards.forEach((start, i) => {
          const end = b.cards[i], style = start.node.style
          const x = mix(start.x, end.x, across) * width
          const y = vertical(start.y, bridge[i], end.y)
          style.transform = 'translate3d(' + x + 'px,' + y + 'px,0)'
          style.width = mix(start.width, end.width, across) * width + 'px'
          style.height = vertical(start.height, Math.max(start.height, end.height), end.height) + 'px'
        })
      }
      viewport.scrollTop = mix(full.scroll, dock.scroll, wraps ? down : slide)
    },
    release() {
      page.style.removeProperty('--board-cell')
      page.style.removeProperty('margin-inline-end')
      for (const { list, a } of stacks) {
        delete list.dataset.reflow
        list.style.removeProperty('height')
        for (const { node } of a.cards) {
          node.style.removeProperty('transform')
          node.style.removeProperty('width')
          node.style.removeProperty('height')
        }
      }
      viewport.scrollTop = opening ? dock.scroll : full.scroll
    },
  }
}

/** Keep only the original drawer present while it exits. It immediately
 * stops receiving focus/input. No copy of chat contents or task state. */
export function BoardDock(props: ComponentPropsWithoutRef<'aside'>) {
  const [present, remove] = usePresence()
  const reduce = useReduceMotion()
  const panel = useRef<HTMLElement>(null)
  const progress = useRef(0)
  const selection = useRef<HTMLElement | null>(null)
  useLayoutEffect(() => {
    const node = panel.current
    const root = node?.closest<HTMLElement>('.pivot-workspace')
    const page = root?.querySelector<HTMLElement>('.mission-page')
    if (!node || !root || !page) return
    const target = present ? 1 : 0
    const viewport = page.querySelector<HTMLElement>('.board:not([data-mission-filter="all"]) .col__scroll')
    if (present) selection.current = viewport?.querySelector('[data-peeked=true]') ?? null
    const desktop = matchMedia('(min-width: 768px)').matches
    const finish = () => {
      progress.current = target
      // AnimatePresence records exiting keys in its parent layout effect.
      // A zero-frame reversal must wait for that commit before removal.
      if (!present) queueMicrotask(() => { if (node.inert) remove?.() })
    }
    // Switching between the main drawer and a session question must not
    // create a second animation controlling the same board.
    if (root.querySelectorAll('[data-board-drawer]').length > 1 ||
        progress.current === target || reduce || document.hidden || matchMedia('(prefers-reduced-motion: reduce)').matches) {
      if (desktop && viewport && present) keepInView(viewport, selection.current)
      finish()
      return
    }
    const space = node.getBoundingClientRect().width + (desktop ? 8 : 0)
    const drawerFrame = node.querySelector<HTMLElement>('[data-task-drawer-frame]')
    const slideSpace = Math.max(space, (drawerFrame?.getBoundingClientRect().width ?? 0) + (desktop ? 8 : 0))
    const grid = desktop && viewport ? capture(page, viewport, space, present, selection.current) : null
    const duration = grid?.wraps ? 365 : 255
    const start = performance.now(), from = progress.current
    let frame = 0, released = false
    const clear = () => {
      if (released) return
      released = true
      cancelAnimationFrame(frame)
      window.removeEventListener('resize', settle)
      document.removeEventListener('visibilitychange', settle)
      changes.disconnect()
      node.style.removeProperty('transform')
      grid?.release()
    }
    function settle() {
      clear()
      finish()
    }
    // A different live projection, a new viewport or navigation takes
    // precedence over animation of a now-outdated card geometry.
    const changes = new MutationObserver(entries => {
      if (entries.some(e => e.type === 'attributes' || (e.target as Element).matches('.board,.col__scroll,.col__list'))) settle()
    })
    changes.observe(page, { subtree: true, childList: true, attributeFilter: ['data-mission-filter'] })
    window.addEventListener('resize', settle)
    document.addEventListener('visibilitychange', settle)
    function tick(now: number) {
      const t = Math.max(0, Math.min(1, from + (present ? 1 : -1) * Math.max(0, now - start) / duration))
      progress.current = t
      if (t === target || document.documentElement.dataset.reducedMotion === 'true') { settle(); return }
      const { slide } = dockTiming(t, !!grid?.wraps, false)
      node!.style.transform = 'translate3d(' + slideSpace * (1 - slide) + 'px,0,0)'
      grid?.draw(t)
      frame = requestAnimationFrame(tick)
    }
    tick(start)
    return clear
  }, [present, reduce, remove])
  return <aside {...props} ref={panel} data-board-drawer="" inert={!present} aria-hidden={!present || undefined} />
}

import { useLayoutEffect, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import { taskDrawerWidth, type DrawerSpan } from './dockGeometry'
import './taskDrawer.css'

const compactQuery = '(max-width: 767px), (max-width: 900px) and (pointer: coarse), (min-width: 901px) and (max-height: 480px) and (pointer: coarse)'
type Measure = { base: number; extra: number; span: DrawerSpan | 'stack'; layout: 'stack' | 'split' }

export function TaskDrawerFrame({ span, sidePane, initialLayout = 'split', children }: {
  span: DrawerSpan
  sidePane?: string | null
  initialLayout?: 'stack' | 'split'
  children: ReactNode
}) {
  const ref = useRef<HTMLDivElement>(null)
  const [size, setSize] = useState<Measure>()
  useLayoutEffect(() => {
    const frame = ref.current
    const dock = frame?.closest<HTMLElement>('[data-board-drawer]')
    const root = dock?.parentElement
    const page = root?.querySelector<HTMLElement>('.mission-page')
    const board = page?.querySelector<HTMLElement>('.board')
    if (!dock || !root || !page || !board) return
    const workspace = root
    const media = matchMedia(compactQuery)
    const covered = new Map<HTMLElement, boolean>()
    function expose(el: HTMLElement) {
      const prior = covered.get(el)
      if (prior === undefined) return
      el.inert = prior
      el.removeAttribute('data-task-drawer-covered')
      covered.delete(el)
    }
    function applyCovered(hidden: Iterable<HTMLElement>) {
      const next = new Set(hidden)
      if (next.size === covered.size) {
        let same = true
        for (const el of next) { if (!covered.has(el)) { same = false; break } }
        if (same) return
      }
      covered.forEach((_, el) => { if (!next.has(el)) expose(el) })
      for (const el of next) {
        if (covered.has(el)) continue
        covered.set(el, el.inert)
        el.inert = true
        el.setAttribute('data-task-drawer-covered', '')
      }
    }
    const updateBoardFade = () => {
      const max = Math.max(0, board.scrollWidth - board.clientWidth)
      const x = board.scrollLeft
      const leftVal = String(x > 1)
      const rightVal = String(x < max - 1)
      if (board.dataset.scrollLeft !== leftVal) board.dataset.scrollLeft = leftVal
      if (board.dataset.scrollRight !== rightVal) board.dataset.scrollRight = rightVal
    }
    const setDockWidth = (val: string | null) => {
      if (val === null) {
        if (workspace.style.getPropertyValue('--task-board-dock-width')) workspace.style.removeProperty('--task-board-dock-width')
      } else if (workspace.style.getPropertyValue('--task-board-dock-width') !== val) {
        workspace.style.setProperty('--task-board-dock-width', val)
      }
    }
    const update = () => {
      // Phase 1: Batch DOM reads before any style or dataset writes.
      const maxScroll = Math.max(0, board.scrollWidth - board.clientWidth)
      const scrollX = board.scrollLeft
      const base = dock.getBoundingClientRect().width
      const dockRightCss = parseFloat(getComputedStyle(dock).right) || 0
      const right = root.getBoundingClientRect().right - dockRightCss
      const left = page.getBoundingClientRect().left
      const narrow = media.matches || root.getAttribute('data-peek-layout') === 'float'
      const desktopBoard = !narrow && !!board.closest('[data-desktop-board]')
      const headerButtons = Array.from(page.querySelectorAll<HTMLElement>(':scope > .mc-page-header button'))
        .map(el => ({ el, rect: el.getBoundingClientRect() }))
      const coveredHeader = (edge: number) =>
        headerButtons.filter(({ rect }) => rect.width > 0 && rect.height > 0 && rect.right > edge + .5 && rect.left < right - .5).map(({ el }) => el)

      const needWideMeasure = span !== 'none' && !narrow
      const boardStyle = needWideMeasure ? getComputedStyle(board) : null
      const lanes = needWideMeasure ? Array.from(board.querySelectorAll<HTMLElement>(':scope > .col-wrap')) : []
      const normal = needWideMeasure && board.dataset.missionFilter === 'all'
      const laneWidth = normal && lanes[0] ? lanes[0].getBoundingClientRect().width : 0

      // Phase 2: Batch writes cleanly.
      const leftVal = String(scrollX > 1)
      const rightVal = String(scrollX < maxScroll - 1)
      if (board.dataset.scrollLeft !== leftVal) board.dataset.scrollLeft = leftVal
      if (board.dataset.scrollRight !== rightVal) board.dataset.scrollRight = rightVal
      if (!base) { applyCovered([]); return }

      function flat(layout: Measure['layout']) {
        const obscured = coveredHeader(right - base)
        setDockWidth(desktopBoard ? base + 'px' : null)
        const next: Measure = { base, extra: 0, span: span === 'none' ? 'none' : 'stack', layout }
        setSize(prior => {
          if (!prior && span === 'none' && layout === initialLayout) return prior
          return prior?.span === next.span && prior.base === base && prior.layout === layout ? prior : next
        })
        applyCovered(obscured)
      }
      if (!needWideMeasure || !boardStyle) {
        flat(narrow ? 'stack' : 'split')
        return
      }
      const gap = parseFloat(boardStyle.columnGap) || 0
      const leftPad = parseFloat(boardStyle.paddingInlineStart) || 0
      const rightPad = parseFloat(boardStyle.paddingInlineEnd) || 0
      const limit = parseFloat(boardStyle.getPropertyValue('--desktop-board-lane-max')) || Number.POSITIVE_INFINITY
      const track = laneWidth || Math.min(limit, Math.max(0, (right - left - leftPad - rightPad - 3 * gap) / 4))
      const available = right - left
      if (!track || available - base < track) { flat('stack'); return }
      const next = taskDrawerWidth({ span, base, available, track, gap, leftPad, rightPad })
      setDockWidth(desktopBoard && next.span !== 'workspace' ? (base + next.extra) + 'px' : null)
      setSize(prior => prior?.base === base && prior.span === next.span && prior.extra === next.extra && prior.layout === 'split'
        ? prior : { base, ...next, layout: 'split' })
      const edge = right - base - next.extra
      applyCovered([...(next.span === 'workspace' ? [board] : []), ...coveredHeader(edge)])
    }
    let raf = 0
    let fadeRaf = 0
    const scheduleUpdate = () => {
      if (raf) return
      raf = requestAnimationFrame(() => { raf = 0; update() })
    }
    const scheduleFade = () => {
      if (fadeRaf) return
      fadeRaf = requestAnimationFrame(() => { fadeRaf = 0; updateBoardFade() })
    }
    update()
    const ro = new ResizeObserver(scheduleUpdate)
    ro.observe(root)
    ro.observe(dock)
    const mo = new MutationObserver(scheduleUpdate)
    mo.observe(board, { childList: true, attributes: true, attributeFilter: ['data-mission-filter'] })
    board.addEventListener('scroll', scheduleFade, { passive: true })
    media.addEventListener('change', scheduleUpdate)
    return () => {
      if (raf) cancelAnimationFrame(raf)
      if (fadeRaf) cancelAnimationFrame(fadeRaf)
      root.style.removeProperty('--task-board-dock-width')
      ro.disconnect()
      mo.disconnect()
      board.removeEventListener('scroll', scheduleFade)
      media.removeEventListener('change', scheduleUpdate)
      covered.forEach((_, el) => expose(el))
    }
  }, [span, initialLayout])
  const effective = span === 'none' ? 'none' : size?.span ?? 'none'
  const effectiveLayout = size?.layout ?? initialLayout
  const style = {
    '--task-drawer-extra': (span === 'none' ? 0 : size?.extra ?? 0) + 'px',
    '--task-drawer-chat-width': size ? size.base + 'px' : '100%',
  } as CSSProperties
  return <div ref={ref} className="task-drawer-frame" data-task-drawer-frame="" data-task-drawer-span={effective} data-task-drawer-layout={effectiveLayout} data-side-pane={sidePane ?? undefined} style={style}>
    {children}
  </div>
}

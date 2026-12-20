import { useLayoutEffect, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import { taskDrawerWidth, type DrawerSpan } from './dockGeometry'
import './taskDrawer.css'

const compactQuery = '(max-width: 767px), (max-width: 900px) and (pointer: coarse), (min-width: 901px) and (max-height: 480px) and (pointer: coarse)'
type Measure = { base: number; extra: number; span: DrawerSpan | 'stack'; layout: 'stack' | 'split' }

export function TaskDrawerFrame({ span, children }: { span: DrawerSpan; children: ReactNode }) {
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
      covered.forEach((_, el) => { if (!next.has(el)) expose(el) })
      for (const el of next) {
        if (covered.has(el)) continue
        covered.set(el, el.inert)
        el.inert = true
        el.setAttribute('data-task-drawer-covered', '')
      }
    }
    const update = () => {
      const base = dock.getBoundingClientRect().width
      if (!base) {
        applyCovered([])
        return
      }
      const narrow = media.matches || root.getAttribute('data-peek-layout') === 'float'
      const desktopBoard = !narrow && !!board.closest('[data-desktop-board]')
      // Shrink only the scrollport, not the columns or the surrounding Work layout.
      // The original aside stays the same width. Measure the board, not the
      // growing frame, so changing the preview never feeds back into this read.
      const right = root.getBoundingClientRect().right - (parseFloat(getComputedStyle(dock).right) || 0)
      const left = page.getBoundingClientRect().left
      const coveredHeader = (edge: number) => {
        return Array.from(page.querySelectorAll<HTMLElement>(':scope > .mc-page-header button')).filter(el => {
          const rect = el.getBoundingClientRect()
          return rect.width > 0 && rect.height > 0 && rect.right > edge + .5 && rect.left < right - .5
        })
      }
      function flat(layout: Measure['layout']) {
        if (desktopBoard) workspace.style.setProperty('--task-board-dock-width', base + 'px')
        else workspace.style.removeProperty('--task-board-dock-width')
        const next: Measure = { base, extra: 0, span: span === 'none' ? 'none' : 'stack', layout }
        setSize(prior => prior?.span === next.span && prior.base === base && prior.layout === layout ? prior : next)
        applyCovered(coveredHeader(right - base))
      }
      if (span === 'none' || narrow) {
        flat(narrow ? 'stack' : 'split')
        return
      }

      const boardStyle = getComputedStyle(board)
      const gap = parseFloat(boardStyle.columnGap) || 0
      const leftPad = parseFloat(boardStyle.paddingInlineStart) || 0
      const rightPad = parseFloat(boardStyle.paddingInlineEnd) || 0
      const lanes = Array.from(board.querySelectorAll<HTMLElement>(':scope > .col-wrap'))
      const normal = board.dataset.missionFilter === 'all'
      const laneWidth = normal && lanes[0] ? lanes[0].getBoundingClientRect().width : 0
      // A filtered board may have only one lane in the DOM. Use the existing
      // four-lane rhythm from the full span, not that full-width filtered lane.
      const limit = parseFloat(boardStyle.getPropertyValue('--desktop-board-lane-max')) || Number.POSITIVE_INFINITY
      const track = laneWidth || Math.min(limit, Math.max(0, (right - left - leftPad - rightPad - 3 * gap) / 4))
      const available = right - left
      if (!track || available - base < track) {
        flat('stack')
        return
      }
      const next = taskDrawerWidth({ span, base, available, track, gap, leftPad, rightPad })
      if (desktopBoard && next.span !== 'workspace') {
        root.style.setProperty('--task-board-dock-width', (base + next.extra) + 'px')
      } else root.style.removeProperty('--task-board-dock-width')
      setSize(prior => prior?.base === base && prior.span === next.span && prior.extra === next.extra && prior.layout === 'split'
        ? prior : { base, ...next, layout: 'split' })

      // Keep the board mounted and scrolled to the same position. A covered
      // full-board overlay must not remain in the tab order; docked scrollports
      // clip horizontally without hiding individual lanes mid-scroll.
      const edge = right - base - next.extra
      const hidden = new Set<HTMLElement>([
        ...(next.span === 'workspace' ? [board] : []),
        ...coveredHeader(edge),
      ])
      applyCovered(hidden)
    }
    let raf = 0
    const scheduleUpdate = () => {
      if (raf) return
      raf = requestAnimationFrame(() => {
        raf = 0
        update()
      })
    }
    update()
    const ro = new ResizeObserver(scheduleUpdate)
    ro.observe(root)
    ro.observe(dock)
    // Scroll changes which cards are uncovered. Stream chunks don't affect the
    // width; DOM replacements only keep the coverage of the current board true.
    const mo = new MutationObserver(scheduleUpdate)
    mo.observe(board, { childList: true, subtree: true, attributes: true, attributeFilter: ['data-mission-filter'] })
    board.addEventListener('scroll', scheduleUpdate, { passive: true, capture: true })
    media.addEventListener('change', scheduleUpdate)
    return () => {
      if (raf) cancelAnimationFrame(raf)
      root.style.removeProperty('--task-board-dock-width')
      ro.disconnect()
      mo.disconnect()
      board.removeEventListener('scroll', scheduleUpdate, true)
      media.removeEventListener('change', scheduleUpdate)
      covered.forEach((_, el) => expose(el))
    }
  }, [span])
  const effective = span === 'none' ? 'none' : size?.span ?? 'none'
  const style = {
    '--task-drawer-extra': (span === 'none' ? 0 : size?.extra ?? 0) + 'px',
    '--task-drawer-chat-width': size ? size.base + 'px' : '100%',
  } as CSSProperties
  return <div ref={ref} className="task-drawer-frame" data-task-drawer-frame="" data-task-drawer-span={effective} data-task-drawer-layout={size?.layout} style={style}>
    {children}
  </div>
}

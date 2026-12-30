import { useEffect, useLayoutEffect, useRef, useSyncExternalStore } from 'react'
import { Conversation, WorkBoard } from '../../ui/RailIcons'
import type { ScreenEntry } from '../../registry/screens'
import type { MainView } from './MainSurface'
import { RailActions } from '../../registry/RailActions'
import { PivotBrandMark } from '../../ui/PivotBrandMarks'
import { animatePillStretch } from '../../ui/glidingPill'
import { useMobileTabCollapse } from '../../ui/useMobileTabCollapse'
import type { CurrentUpdateRailProjection } from '../../registry/RailDownloadStatus'
import { useSchedulesUnread } from '../schedules/useSchedulesUnread'
import type { DailyRailIndicator } from './useDailyRailIndicator'

// Adapted from Multica packages/views/layout/app-rail.tsx.
// One decorative glyph per destination. Emphasize the current page with
// the button background and ink, not a second path or heavier stroke.
const RAIL_SPACES = [
  { id: 'work', label: '工作', Icon: WorkBoard },
  { id: 'chat', label: '对话', Icon: Conversation },
] as const

const mobileRail = typeof window === 'undefined' ? null : window.matchMedia?.('(max-width: 767px)')
const useIsoLayoutEffect = typeof window === 'undefined' ? useEffect : useLayoutEffect
function subscribeRail(change: () => void) {
  mobileRail?.addEventListener('change', change)
  return () => mobileRail?.removeEventListener('change', change)
}

interface RailPillBox {
  readonly x: number
  readonly y: number
  readonly w: number
  readonly h: number
  readonly visible: boolean
}

function useRailActivePill(railRef: React.RefObject<HTMLElement | null>, syncKey: string) {
  const pillRef = useRef<HTMLDivElement | null>(null)
  const readyRef = useRef(false)
  const lastRef = useRef<RailPillBox>({ x: 0, y: 0, w: 0, h: 0, visible: false })
  const measureRef = useRef<(instant: boolean) => void>(() => {})

  useEffect(() => {
    const nav = railRef.current
    if (!nav || typeof window === 'undefined') return
    let rafId = 0
    let snapNext = false

    const apply = (instant: boolean) => {
      const pill = pillRef.current
      if (!pill) return
      const lifting = !!nav.querySelector('[data-lifted]')
      const activeEl = lifting
        ? null
        : nav.querySelector<HTMLElement>('button[data-popup-open], button[data-rail-more][data-state="open"]')
          ?? nav.querySelector<HTMLElement>('button[aria-current="page"]')

      let next: RailPillBox
      if (!activeEl) {
        next = { ...lastRef.current, visible: false }
      } else {
        const navRect = nav.getBoundingClientRect()
        const btnRect = activeEl.getBoundingClientRect()
        const w = activeEl.clientWidth
        const h = activeEl.clientHeight
        if (w <= 0 || h <= 0 || btnRect.width <= 0 || btnRect.height <= 0) {
          next = { ...lastRef.current, visible: false }
        } else {
          // Center coordinates stay invariant under press scale(0.95)
          const cx = (btnRect.left + btnRect.right) / 2 - navRect.left + nav.scrollLeft
          const cy = (btnRect.top + btnRect.bottom) / 2 - navRect.top + nav.scrollTop
          next = {
            x: Math.round((cx - w / 2) * 2) / 2,
            y: Math.round((cy - h / 2) * 2) / 2,
            w,
            h,
            visible: true,
          }
        }
      }

      const prev = lastRef.current
      const sizeChanged = prev.w !== next.w || prev.h !== next.h
      const changed = prev.x !== next.x || prev.y !== next.y || sizeChanged || prev.visible !== next.visible
      if (!changed && readyRef.current) return
      lastRef.current = next

      const suppress = instant || !readyRef.current || !prev.visible || (sizeChanged && prev.x === next.x && prev.y === next.y)
      if (suppress) pill.dataset.pillReady = 'false'

      if (next.visible) {
        nav.dataset.pillActive = 'true'
        const moved = !suppress && (Math.abs(prev.x - next.x) > 4 || Math.abs(prev.y - next.y) > 4)
        const horizontalMove = Math.abs(prev.x - next.x) > Math.abs(prev.y - next.y)
        pill.style.width = `${next.w}px`
        pill.style.height = `${next.h}px`
        pill.style.transform = `translate3d(${next.x}px, ${next.y}px, 0)`
        if (moved) animatePillStretch(pill, prev, next, horizontalMove)
        pill.style.opacity = '1'
        if (suppress) {
          requestAnimationFrame(() => {
            if (pillRef.current === pill) {
              pill.dataset.pillReady = 'true'
              readyRef.current = true
            }
          })
        } else {
          pill.dataset.pillReady = 'true'
          readyRef.current = true
        }
      } else {
        pill.style.opacity = '0'
        delete nav.dataset.pillActive
      }
    }

    const schedule = (instant = false) => {
      if (instant) snapNext = true
      if (rafId) cancelAnimationFrame(rafId)
      rafId = requestAnimationFrame(() => {
        rafId = 0
        const doInstant = snapNext
        snapNext = false
        apply(doInstant)
      })
    }

    measureRef.current = (instant) => apply(instant)
    apply(true)

    const onScroll = () => schedule(true)
    nav.addEventListener('scroll', onScroll, { capture: true, passive: true })
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(() => schedule(true)) : null
    ro?.observe(nav)
    const mo = typeof MutationObserver !== 'undefined'
      ? new MutationObserver(() => schedule(false))
      : null
    mo?.observe(nav, {
      subtree: true,
      childList: true,
      attributes: true,
      attributeFilter: ['aria-current', 'data-state', 'data-popup-open', 'data-lifted'],
    })

    return () => {
      if (rafId) cancelAnimationFrame(rafId)
      nav.removeEventListener('scroll', onScroll, true)
      ro?.disconnect()
      mo?.disconnect()
    }
  }, [railRef])

  useIsoLayoutEffect(() => {
    measureRef.current(false)
  }, [syncKey])

  return pillRef
}

export interface AppRailProps {
  readonly onOpenSettings?: () => void
  readonly updateProgress?: CurrentUpdateRailProjection | null
  /** User 20:22: the Magpie mark replaces the disabled 帮助 button in the footer.
   * Clicking it swaps the whole content area right of the rail to the official iframe. */
  readonly onOpenMagpie?: () => void
  /** User Magpie quote: clicking 工作 returns to the work area (no extra exit button). */
  readonly onSelectWork?: () => void
  readonly onSelectChat?: () => void
  readonly chatOpen?: boolean
  readonly chatIndicator?: DailyRailIndicator
  /** AppShell's single mutually exclusive main view; drives the current-item highlight. */
  readonly mainView?: MainView
  readonly workspaceScreens?: readonly ScreenEntry[]
  readonly onSelectScreen?: (id: string) => void
}

export function AppRail({ updateProgress, workspaceScreens, onSelectScreen, onOpenSettings, onOpenMagpie, onSelectWork, onSelectChat, chatOpen, chatIndicator, mainView = 'board' }: AppRailProps) {
  const mobile = useSyncExternalStore(subscribeRail, () => !!mobileRail?.matches, () => false)
  const { collapsed: mobileCollapsed, expand: expandMobileRail } = useMobileTabCollapse(mobile)
  const railRef = useRef<HTMLElement | null>(null)
  const screenIds = workspaceScreens?.map(s => s.id).join(',') ?? ''
  const pillRef = useRailActivePill(railRef, `${mainView}|${chatOpen ? '1' : '0'}|${mobile ? 'm' : 'd'}|${mobileCollapsed ? 'c' : 'e'}|${screenIds}`)
  const unread = useSchedulesUnread(!!workspaceScreens?.some(item => item.id === 'schedules' && item.workspaceIcon))
  const spaces = RAIL_SPACES.map(({ id, label, Icon }) => ({
    id, title: label, label, attrs: { 'data-space': id }, glyph: <Icon className="mc-rail__glyph" size={18} aria-hidden />,
    open: () => id === 'chat' ? onSelectChat?.() : onSelectWork?.(),
  }))
  return (
    <nav ref={railRef} className="mc-rail" data-mc="app-rail" data-mobile-collapsed={mobileCollapsed ? 'true' : undefined}
      onClickCapture={(event) => {
        if (mobile && mobileCollapsed) {
          event.preventDefault()
          event.stopPropagation()
          expandMobileRail()
        }
      }}
      aria-label="应用导航" data-order-list="">
      <div ref={pillRef} className="mc-rail__pill" data-rail-pill aria-hidden="true" />
      <div className="mc-rail__brand" data-rail-brand role="img" aria-label="Pivot" title="Pivot">
        <PivotBrandMark className="mc-rail__brand-mark" />
      </div>
      <RailActions mobile={mobile} updateProgress={updateProgress} mainView={chatOpen && mainView === 'board' ? 'daily' : mainView}
        spaces={spaces} schedulesUnread={unread} chatIndicator={chatIndicator} screens={workspaceScreens ?? []} onSelectScreen={onSelectScreen}
        onOpenSettings={onOpenSettings} onOpenMagpie={onOpenMagpie} />
    </nav>
  )
}

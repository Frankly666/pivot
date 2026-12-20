/* HY4 · Global Super Agent dispatch / conversation — RIGHT peek only.
 *
 * The right surface is Multica's issue-peek FLOATING shell, copied class-for-class
 * from packages/views/issues/components/issue-peek.tsx:340-355:
 *   `absolute z-30 flex flex-col [-webkit-app-region:no-drag]`
 *   `right-2 top-2 w-[min(var(--issue-peek-width),calc(100%-1rem))] overflow-hidden`
 *   `rounded-xl bg-background shadow-[var(--floating-shadow)] ring-1 ring-floating-border`
 *   `above-chat-launcher`, with the host's `[--issue-peek-width:520px]` (:253).
 * DOCKING (the width the content yields) is Multica's IssuePeekHost layout="dock"
 * rule (issue-peek.tsx:240-295, chat-page.tsx:533), kept as pure geometry:
 *   content `marginRight: openId ? DOCK_WIDTH : 0`, `--issue-peek-dock-width`,
 *   `--issue-peek-dock-render-width = min(var(--issue-peek-dock-width), calc(100% - 360px))`,
 *   DOCKED_PEEK_WIDTH min 380 / default 520→816 (dock default widened so the
 *   4th board column is covered) / max 880 (issue-opening-store.ts),
 *   DOCK_MIN_CONTENT = 360, DOCK_MIN_HOST = 380 + 360, DOCK_DIVIDER_STEP = 16.
 *   The dock divider is issue-peek.tsx:740-795 exactly. A host narrower than
 *   DOCK_MIN_HOST falls back to float; board-view.tsx:869's trailing spacer lets
 *   each column scroll clear of the panel.
 *   `flex h-12 shrink-0 items-center gap-2 border-b pr-2 pl-4 text-body`
 *   (hero-board.tsx IssuePeek header, mock-kit.tsx BreadcrumbHeader)
 * The inside is Multica's IssueDetail peek column (issue-detail.tsx:3817-3819,
 * :3964-3969, :4780-4782): `relative flex h-full min-w-0 flex-1 flex-col` →
 * `mx-auto w-full px-6 py-5` + sticky bottom composer (:4674-4698) inside the
 * feed's own donor `activity-scroll` viewport, so the four HUD line tabs are
 * the peek's own content, not a new drawer skin.
 * The activity column is the vendored Multica port with ONE sticky
 * `comment-composer` bottom input wired to the kernel submit adapter.
 *
 * Sources: packages/views/issues/components/issue-peek.tsx,
 * packages/views/issues/components/board-view.tsx,
 * packages/views/chat/chat-page.tsx,
 * packages/core/issues/stores/issue-opening-store.ts,
 * packages/views/layout/{page-header,breadcrumb-header}.tsx,
 * packages/views/issues/components/issue-detail.tsx,
 * packages/ui/components/ui/tabs.tsx,
 * apps/web/features/landing/site/demo/{hero-board,mock-kit}.tsx,
 * packages/views/issues/components/composer-frame.tsx (QUIET_SEND_CLASS),
 * packages/views/issues/components/composer-focus.ts (focus registry).
 */
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import { ChevronRight, CircleHelp, Folder, MoreHorizontal, X } from 'lucide-react'
import { cn } from '../../vendor/multica/components/cn'
import { McIconButton } from '../../ui/multica-primitives'
import type { MessageSubmissionDto, WorkItemDto } from '../../contracts/api'
import type { ConsoleState } from '../../lib/store'
import { MulticaActivityFeed } from './MulticaActivityFeed'
import { HudViews } from './HudViews'
import { buildFeed, messageTaskRef, messageToFeedEntry, type FeedEntry } from './activityFeedAdapter'
import { requestGlobalDispatch, restoreGlobalDispatchFocus, subscribeGlobalSeed, takeGlobalSeed } from './globalDispatch'
import { uid } from '../../lib/ids'
import './GlobalSuperAgentDrawer.css'

/** Multica DOCKED_PEEK_WIDTH (packages/core/issues/stores/issue-opening-store.ts).
 * The dock default is the width that just covers the board's 4th (已归档) column:
 * BOARD_COL_WIDTH 280 + gap-4 16 (board-view.tsx:866) = 296 on top of the donor's
 * 520. Measured on the user's docked shot: 4th column head at x=1802..2118 while
 * the panel starts at 2140, i.e. 520 leaves 296px of it to the left of the panel. */
export const DOCKED_PEEK_WIDTH = { min: 380, default: 816, max: 880 } as const
export function clampDockedPeekWidth(width: number): number {
  return Math.round(Math.min(DOCKED_PEEK_WIDTH.max, Math.max(DOCKED_PEEK_WIDTH.min, width)))
}
/** Room the content keeps beside a docked panel (issue-peek.tsx:73). */
const DOCK_MIN_CONTENT = 360
/** Narrower than this, a docked host floats its panel instead (issue-peek.tsx:75). */
const DOCK_MIN_HOST = DOCKED_PEEK_WIDTH.min + DOCK_MIN_CONTENT
/** The docked width as rendered: never more than leaves the content its room. */
const DOCK_WIDTH = `min(var(--issue-peek-dock-width), calc(100% - ${DOCK_MIN_CONTENT}px))`
const DOCK_DIVIDER_STEP = 16

/** issue-peek.tsx IssuePeekHost: owns the surface's side peek, wraps the content so
 * the panel can position against it, and (layout="dock") makes the content give up
 * the panel's width with marginRight so both stay whole. Chat page's layout rule:
 * `layout={isCompact ? "float" : "dock"}`; too-narrow hosts fall back to float. */
export interface GlobalSuperAgentDrawerProps {
  readonly state: ConsoleState
  readonly onSend: (submission: MessageSubmissionDto) => Promise<unknown>
  readonly onClose: () => void
  /** chat-page.tsx: compact / narrow hosts keep the float layout (never docks). */
  readonly layout?: 'float' | 'dock'
  readonly open?: boolean
  /** The stage content the host gives width to. */
  readonly page?: ReactNode
}

function IssuePeekHost({ children, layout, open, onClose, state, onSend }: {
  children: ReactNode
  layout: 'float' | 'dock'
  open: boolean
  onClose: () => void
  readonly state: ConsoleState
  readonly onSend: (submission: MessageSubmissionDto) => Promise<unknown>
}) {
  const hostRef = useRef<HTMLDivElement>(null)
  const [tooNarrowToDock, setTooNarrowToDock] = useState(false)
  useLayoutEffect(() => {
    const host = hostRef.current
    if (layout !== 'dock' || !host) return
    const measure = () => {
      const width = host.getBoundingClientRect().width
      setTooNarrowToDock(width > 0 && width < DOCK_MIN_HOST)
    }
    measure()
    if (typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(measure)
    observer.observe(host)
    return () => observer.disconnect()
  }, [layout])
  const docked = layout === 'dock' && !tooNarrowToDock
  const [storedWidth, setStoredWidth] = useState<number>(DOCKED_PEEK_WIDTH.default)
  // Follows the pointer while the divider is dragged; saved on release. Reaches the
  // panel and content as a CSS variable, so a drag re-renders neither the panel nor
  // the conversation inside it.
  const [dragWidth, setDragWidth] = useState<number | null>(null)
  const dockWidth = dragWidth ?? storedWidth
  // issue-peek.tsx IssuePeekFollow / board-view.tsx peek spacer: publish the
  // peek-open state on the stage (board-view.tsx keys off the peek host), and
  // when the float panel covers a card, scroll the board sideways by the covered
  // amount (offsetLeft, not the panel's rect: the first frame's rect is still
  // shifted by the slide-in animation). dock needs no auto-scroll: its content
  // yielded the panel's width with marginRight, so the covered columns are
  // reached by the board's own horizontal scroller (trailing spacer below).
  useEffect(() => {
    const host = hostRef.current
    if (!host) return
    host.querySelector('.mission-stage')?.setAttribute('data-peek-open', open ? 'true' : 'false')
    if (!open || docked) return
    const panel = host.querySelector<HTMLElement>('[data-mc="global-super-agent-drawer"]')
    const card = host.querySelector<HTMLElement>('[data-mission-card-id]')
    if (!panel || !card) return
    const panelLeft = host.getBoundingClientRect().left + panel.offsetLeft
    const covered = card.getBoundingClientRect().right - (panelLeft - 16)
    const scroller = card.closest<HTMLElement>('[data-board-scroller], [data-mission-board]')
    if (scroller && covered > 0) scroller.scrollBy?.({ left: covered, behavior: 'smooth' })
  }, [open, docked, layout])

  return (
    <div
      ref={hostRef}
      data-peek-open={open ? '' : undefined}
      data-peek-layout={docked ? 'dock' : 'float'}
      style={{
        ...(docked ? ({
          '--issue-peek-dock-width': `${dockWidth}px`,
          '--issue-peek-dock-render-width': DOCK_WIDTH,
        } as CSSProperties) : {}),
        // issue-peek.tsx `[--issue-peek-width:520px]` on the host — the extracted
        // donor CSS has no generated utility for arbitrary properties, so the
        // variable is published here; panel AND board spacer read the same value.
        // issue-peek.tsx `[--issue-peek-width:520px]`: the FLOAT panel and the
        // board-view.tsx trailing spacer keep the donor's 520px (board-view.tsx:869).
        // Only the docked default widens (--issue-peek-dock-width above); changing the
        // float peek would change the already-accepted compact/767px path.
        '--issue-peek-width': '520px',
        // issue-peek.tsx IssuePeekFollow's 16px breathing room between the
        // panel edge and the column it scrolls into view; also the dock's
        // trailing board spacer, so the last column can clear the viewport.
        '--peek-follow-gap': '16px',
      } as CSSProperties}
      className={cn(
        'group/peek flex min-h-0 flex-1 [--issue-peek-width:520px]',
        docked ? 'flex-row' : 'flex-col',
      )}
    >
      {docked ? (
        // The content gives up the panel's width, easing along with the panel's
        // entry; it follows the divider without easing (issue-peek.tsx:268).
        <div
          data-resizing={dragWidth !== null ? '' : undefined}
          data-peek-content=""
          className="flex min-h-0 min-w-0 flex-1 flex-col transition-[margin] duration-200 ease-[cubic-bezier(0.23,1,0.32,1)] motion-reduce:transition-none data-[resizing]:transition-none"
          style={{
            marginRight: open ? DOCK_WIDTH : 0,
            ...(dragWidth !== null ? { transition: 'none' } : {}),
          }}
        >
          {children}
        </div>
      ) : children}
      {open ? (
        <GlobalSuperAgentPanel
          state={state}
          onSend={onSend}
          docked={docked}
          width={dockWidth}
          onClose={onClose}
          onDockDrag={setDragWidth}
          onDockWidthChange={setStoredWidth}
        />
      ) : null}
    </div>
  )
}

/** issue-peek.tsx:740-795 DockDivider: the docked panel's left edge, dragged (or
 * moved with the arrow keys) to set its width; the content always keeps
 * DOCK_MIN_CONTENT. Donor classes are copied verbatim; the vendored utility
 * extract has no generated rules for some of them, so [data-mc="dock-divider"]
 * in styles/multica-shell.css spells out ONLY those donor values. */
function DockDivider({ panelRef, width, onDrag, onWidthChange }: {
  panelRef: React.RefObject<HTMLElement | null>
  width: number
  onDrag: (width: number | null) => void
  onWidthChange: (width: number) => void
}) {
  const fit = (next: number) => {
    const host = panelRef.current?.parentElement?.getBoundingClientRect().width ?? 0
    return clampDockedPeekWidth(host > 0 ? Math.min(next, host - DOCK_MIN_CONTENT) : next)
  }
  return (
    <div
      role="separator"
      aria-orientation="vertical"
      aria-label="调整对话宽度"
      aria-valuenow={width}
      tabIndex={0}
      data-mc="dock-divider"
      className="group/divider absolute inset-y-0 -left-1.5 z-10 w-3 cursor-col-resize touch-none outline-none"
      onPointerDown={(event) => {
        if (event.button !== 0) return
        event.preventDefault()
        const handle = event.currentTarget
        handle.setPointerCapture(event.pointerId)
        const startX = event.clientX
        const startWidth = width
        let latest = startWidth
        const onMove = (move: PointerEvent) => {
          latest = fit(startWidth + startX - move.clientX)
          onDrag(latest)
        }
        const onUp = () => {
          handle.removeEventListener('pointermove', onMove)
          handle.removeEventListener('pointerup', onUp)
          handle.removeEventListener('pointercancel', onUp)
          onWidthChange(latest)
          onDrag(null)
        }
        handle.addEventListener('pointermove', onMove)
        handle.addEventListener('pointerup', onUp)
        handle.addEventListener('pointercancel', onUp)
      }}
      onKeyDown={(event) => {
        const step = event.key === 'ArrowLeft' ? DOCK_DIVIDER_STEP : event.key === 'ArrowRight' ? -DOCK_DIVIDER_STEP : 0
        if (!step) return
        event.preventDefault()
        onWidthChange(fit(width + step))
      }}
    >
      <span className="absolute inset-y-0 left-1/2 w-px -translate-x-1/2 bg-transparent transition-colors group-hover/divider:bg-brand/50 group-focus-visible/divider:bg-brand group-active/divider:bg-brand" />
    </div>
  )
}

/** Turn-scoped kernel messages (M4 / "dedup global drawer error-wall").
 * The shipped kernel snapshot repeats one gateway error N times; group by
 * turn_id + text + role so the conversation reads as a thread, and dedupe the
 * repeated wall at the message level (the same turn's repeated gateway error
 * collapses to one row).
 *
 * F4 (ui-feedback-rework-1fb59bd): the old code kept ONLY the newest turn's
 * messages, so the scroller never had more than one screen of content and the
 * donor's "跳到最新" affordance (use-jump-to-latest.ts) could never become
 * visible. Donor issue-detail renders its whole `timeline`; this conversation
 * column now renders its whole kernel message history, in chronological order,
 * with the repeated-error wall deduped. No invented CSS or controls. */
export function globalFeed(state: ConsoleState, items: readonly WorkItemDto[] = []): readonly FeedEntry[] {
  void items
  // W-A06: the global drawer shows ONLY kernel `store.messages` with
  // task_ref: null. KERNEL ONLY — no MULTICA_TRIAGE_FEED prepend.
  const messages = state.messages.filter((message) => messageTaskRef(message) === null)
  const seen = new Set<string>()
  const deduped = messages.filter((m) => {
    const key = `${m.role}|${m.text}|${m.status}`
    if (seen.has(key)) return false
    seen.add(key)
    return true
  })
  return buildFeed(deduped.map(messageToFeedEntry), false)
}

/** HY4 · The right conversation is a Multica side peek. The host wraps the
 * whole stage (page + board); in dock layout it gives up the panel's width with
 * marginRight while the panel keeps the donor's floating shell. One width system:
 * --issue-peek-width / --issue-peek-dock-width drive the panel AND the board's
 * trailing spacer / follow-scroll. */
export function GlobalSuperAgentDrawer({ state, onSend, onClose, layout = 'float', open = true, page }: GlobalSuperAgentDrawerProps) {
  return (
    <IssuePeekHost layout={layout} open={open} onClose={onClose} state={state} onSend={onSend}>
      {page}
    </IssuePeekHost>
  )
}

function GlobalSuperAgentPanel({ state, onSend, onClose, docked, width, onDockDrag, onDockWidthChange }: {
  readonly state: ConsoleState
  readonly onSend: (submission: MessageSubmissionDto) => Promise<unknown>
  readonly onClose: () => void
  readonly docked: boolean
  readonly width: number
  readonly onDockDrag: (width: number | null) => void
  readonly onDockWidthChange: (width: number) => void
}) {
  const feed = useMemo(() => globalFeed(state), [state.messages])
  const rootRef = useRef<HTMLElement>(null)
  const restoreFrame = useRef<number | null>(null)
  const helpButtonRef = useRef<HTMLButtonElement>(null)
  const [helpOpen, setHelpOpen] = useState(false)
  /* SA-84 #2: the rail input's text lands in this drawer's donor composer. The vendored
   * ContentEditor is an uncontrolled textarea, so the value goes through the native value setter
   * plus an `input` event — the donor's own onUpdate → draft store path then owns it. */
  const applySeed = useCallback((text: string) => {
    const input = rootRef.current?.querySelector<HTMLTextAreaElement>('[data-mc="comment-composer-input"]')
    if (!input) return
    const prototype = typeof HTMLTextAreaElement !== 'undefined' ? HTMLTextAreaElement.prototype : Object.getPrototypeOf(input)
    Object.getOwnPropertyDescriptor(prototype, 'value')?.set?.call(input, text)
    if (typeof input.dispatchEvent === 'function') {
      input.dispatchEvent(new Event('input', { bubbles: true }))
    } else {
      (input as unknown as { dispatch?: (type: string) => void }).dispatch?.('input')
    }
  }, [])
  useEffect(() => subscribeGlobalSeed(applySeed), [applySeed])
  useEffect(() => { const seed = takeGlobalSeed(); if (seed) applySeed(seed) }, [applySeed])
  const closePanel = useCallback(() => {
    restoreGlobalDispatchFocus(rootRef.current)
    onClose()
  }, [onClose])
  useEffect(() => {
    if (restoreFrame.current !== null && typeof cancelAnimationFrame === 'function') {
      cancelAnimationFrame(restoreFrame.current)
      restoreFrame.current = null
    }
    return () => {
      const drawer = rootRef.current
      if (drawer && drawer.isConnected === false) { restoreGlobalDispatchFocus(drawer); return }
      if (typeof requestAnimationFrame !== 'function') { restoreGlobalDispatchFocus(drawer); return }
      restoreFrame.current = requestAnimationFrame(() => {
        restoreFrame.current = null
        if (typeof document !== 'undefined' && document.querySelector?.('[data-mc="global-super-agent-drawer"]')) return
        restoreGlobalDispatchFocus(drawer)
      })
    }
  }, [])

  useEffect(() => {
    const onKey = (event: globalThis.KeyboardEvent) => {
      if (event.key !== 'Escape' || event.defaultPrevented || event.isComposing || event.keyCode === 229 || event.repeat) return
      if (helpOpen) {
        event.preventDefault()
        event.stopPropagation()
        setHelpOpen(false)
        helpButtonRef.current?.focus({ preventScroll: true })
        return
      }
      closePanel()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [closePanel, helpOpen])

  /** W-A06: ONE kernel submit adapter — Multica's Leave-a-comment →
   * dispatch.sendMessage with `task_ref: null` (global Super Agent turn). */
  const submit = async (text: string) => {
    return await onSend({ client_message_id: `sa62-${uid('msg')}`, text, task_ref: null, attachments: [] })
  }

  return (
    // issue-peek.tsx:340-355 IssuePeekPanel's FLOAT shell, verbatim. Docking is
    // the host's marginRight geometry (see IssuePeekHost), not a second shell:
    // the panel keeps its donor radius/ring/shadow/background and only takes
    // the dock's width. 3a60ef4's inline rewrite of this element (kept by
    // 7212d87) was the ugly full-height borderless box. The few donor utilities
    // the vendored extract lacks are spelled out in
    // [data-mc="global-super-agent-drawer"] CSS.
    <aside className="absolute z-30 flex flex-col [-webkit-app-region:no-drag] right-2 top-2 w-[min(var(--issue-peek-width),calc(100%-1rem))] overflow-hidden rounded-xl bg-background shadow-[var(--floating-shadow)] ring-1 ring-floating-border above-chat-launcher"
      data-mc="global-super-agent-drawer" data-right-drawer="global" data-peek-panel={docked ? 'dock' : 'float'} style={{
        // issue-peek.tsx:248 / DOCK_WIDTH: the dock's content yields exactly the
        // panel's width, so the same WIDTH system drives both sides. Only the
        // width changes; the shell's radius/ring/shadow/background stay donor.
        width: docked ? 'var(--issue-peek-dock-render-width)' : 'min(var(--issue-peek-width), calc(100% - 1rem))',
      }} ref={rootRef} role="dialog" aria-modal="false" aria-labelledby="global-super-agent-title" aria-describedby={helpOpen ? 'global-super-agent-help' : undefined}>
      <h2 id="global-super-agent-title" className="sr-only">Super Agent 全局对话</h2>
      {docked ? <DockDivider panelRef={rootRef} width={width} onDrag={onDockDrag} onWidthChange={onDockWidthChange} /> : null}
      {/* page-header.tsx:150-165 PageHeader / breadcrumb-header.tsx:46-71
          BreadcrumbHeader: `flex h-12 shrink-0 items-center gap-2 border-b
          bg-background text-body` + PAGE_GUTTER (px-4 both edges). */}
      <header data-mc="page-header" className="flex h-12 shrink-0 items-center gap-2 border-b border-border bg-background text-body px-4">
        <div className="flex flex-1 items-center gap-1.5 min-w-0">
          <span className="flex min-w-0 items-center gap-1 text-muted-foreground hover:text-foreground transition-colors shrink-0">
            <Folder className="size-3.5 shrink-0" aria-hidden="true" />
            <span className="truncate">Super Agent</span>
          </span>
          <ChevronRight className="size-3 shrink-0 text-faint-foreground" aria-hidden="true" />
          <span className="flex min-w-0 truncate font-medium text-foreground">全局对话</span>
        </div>
        <div className="flex items-center gap-1 shrink-0">
          <button ref={helpButtonRef} type="button" data-drawer-header-action="" data-mc="global-drawer-help"
            aria-label="使用说明" title="使用说明" aria-expanded={helpOpen} aria-controls="global-super-agent-help"
            onClick={() => setHelpOpen((open) => !open)}>
            <CircleHelp size={16} aria-hidden="true" />
          </button>
          <button type="button" data-drawer-header-action="" data-mc="global-drawer-close"
            aria-label="关闭" title="关闭 (Esc)" onClick={closePanel}>
            <X size={16} aria-hidden="true" />
          </button>
          {/* Step 2: the demo mock-kit HeaderButton tree-shake guard is replaced
              by the product icon-button port (packages/ui/components/common/
              icon-button.tsx → ui/multica-primitives.tsx McIconButton). */}
          <span hidden><McIconButton label="更多操作"><MoreHorizontal className="size-4.5" /></McIconButton></span>
        </div>
      </header>
      <div id="global-super-agent-help" className="global-super-agent-drawer__help" role="note" hidden={!helpOpen}>
        <CircleHelp size={16} aria-hidden="true" />
        <div className="global-super-agent-drawer__help-body">
          <p>可在全局对话中提问或交代新任务。需要后台执行时，任务会出现在看板中，进度和结果以看板为准。</p>
          <button type="button" className="global-super-agent-drawer__help-close"
            onClick={() => { setHelpOpen(false); helpButtonRef.current?.focus({ preventScroll: true }) }}>知道了</button>
        </div>
      </div>
      {/* issue-detail.tsx:4780-4782 peek wrap → :3817-3819 detailContent →
          :3964-3969 the peek's `mx-auto w-full px-6 py-5` reading column.
          This drawer is ONLY the conversation, so the donor's own activity
          scroller (`MulticaActivityFeed > [data-mc="activity-scroll"]`) is the
          scroll viewport and its sticky composer is :4674-4698; adding the
          issue-detail title/properties scroll viewport on top would pin the
          composer to the middle. The four HUD tabs are the column's content. */}
      <div className="flex flex-1 min-h-0">
        <div data-mc="issue-detail" data-view="peek" className="relative flex h-full min-w-0 flex-1 flex-col">
          <div className="mx-auto w-full px-6 py-5 flex min-h-full flex-col" data-mc="drawer-column">
            {/* W-A06: ONE kernel-only Multica activity surface (store.messages
                with task_ref:null). Demo story/gallery/PR fixture stay off. */}
            {/* SA-84 #1: the feed column fills the drawer; its sticky composer
                is pushed to the bottom by [data-right-drawer="global"] CSS. */}
            <div className="flex flex-1 min-h-0 flex-col" data-sa84-drawer-feed="">
              {/* HY4 HUD: four Multica line tabs at the top of the drawer
                  content; the conversation column keeps the ONE donor
                  composer at the bottom. */}
              <HudViews state={state} conversation={
                <MulticaActivityFeed entries={feed} onSubmit={submit} issueId="global" kernel />
              } />
            </div>
          </div>
        </div>
      </div>
    </aside>
  )
}

/** Re-export the focus request so the rail/header New path stays a single call. */
export { requestGlobalDispatch }

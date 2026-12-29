/* SA-41 · Multica app shell chrome, re-copied from the FULL clone /workspace/multica.
 *
 * Sources (structure, order, wording, geometry, class recipes):
 *   packages/views/layout/app-rail.tsx (nav w-14, 34px workspace tile, compose/search,
 *     RAIL_ICON_BUTTON_CLASS size-9 rounded-lg, RailSpaceLink size-12 + text-micro label,
 *     footer HelpLauncher / Settings / AccountMenu), rail-styles.ts, rail-workspaces.tsx
 *   packages/views/layout/space-panel.tsx (w-(--sidebar-width) column + border-r),
 *   packages/views/layout/panels/work-panel.tsx (PanelHeader + PanelBody + Inbox / Views / Projects),
 *   packages/views/layout/panels/views-section.tsx (PanelSection Views + BuiltinViewRow + All views),
 *   packages/views/layout/panels/work-tree.tsx (ProjectsSection + TreeRow + All N projects),
 *   packages/views/layout/panels/sidebar-tree.tsx (TREE_CHILD_ROW_CLASS, nested issue list),
 *   packages/views/layout/panel-nav.tsx (PanelHeader h-12 pl-5, PanelBody px-2 pb-4,
 *     PanelSection mt-5 h-7 pl-3, PANEL_ROW_CLASS, panelRowStateClass, PanelCount),
 *   packages/views/issue-views/builtin-views.tsx (BUILTIN_VIEW_ICON),
 *   packages/views/locales/zh-Hans/layout.json + issues.json (my_issues / my_agents / all_issues),
 *   packages/ui/styles/tokens.css + theme-variables.css (--ds-* mapping in design-system.css).
 *
 * Tailwind/shadcn is NOT used in Pivot: the vendor utility strings are translated 1:1 into
 * plain CSS in multica-shell.css using the existing --ds-* variables. Pivot kernel data is
 * wired in place of Multica's Query stores (see kernel hooks in IMPLEMENTATION-NOTES.md).
 */
import { memo, useCallback, useEffect, useId, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import {
  Archive, CircleCheck, CircleDot, FolderKanban, Inbox, LayoutGrid,
  Ellipsis, StickyNote,
  Check, ChevronDown, PanelLeft, PanelLeftClose, Search, X,
} from 'lucide-react'
import { Conversation, WorkBoard } from '../../ui/RailIcons'
import type { WorkItemDto } from '../../contracts/api'
import type { ConsoleDispatch, MissionViewControls } from '../../registry/types'
import type { MissionFilter } from '../../lib/missionCounts'
import type { MissionProjection } from '../mission/missionProjection'
import type { ScreenEntry } from '../../registry/screens'
import type { MainView } from './MainSurface'
import { RailActions } from '../../registry/RailActions'
import { PivotBrandMark } from '../../ui/PivotBrandMarks'
import { usePopupRef, useViewTitle } from '../../ui/usePopupMotion'
import { animatePillStretch } from '../../ui/glidingPill'
import { useMobileTabCollapse } from '../../ui/useMobileTabCollapse'
import type { CurrentUpdateRailProjection } from '../../registry/RailDownloadStatus'
import { useSchedulesUnread } from '../schedules/useSchedulesUnread'
import type { DailyRailIndicator } from './useDailyRailIndicator'
import { keepDialogFocus } from '../../ui/keepDialogFocus'
import { isPlainEnterSubmit } from '../mission/keyboardIntent'
import { workProjects } from './workProjects'
export { workProjects, type WorkProject } from './workProjects'
import { QuickDispatch } from '../mission/QuickDispatch'
import { requestGlobalDispatch } from '../mission/globalDispatch'
import { searchShortcutLabel } from './shellModel'
import {
  summarizeWorkers, workerReadinessDetail, workerReadinessLabel, workerReadinessTone,
} from './DesktopStatusBar'
import './multica-chrome.css'

export type WorkViewKey = 'my_issues' | 'my_agents' | 'all_issues' | 'completed' | 'archived'
export const WORK_VIEW_KEYS: readonly WorkViewKey[] = ['all_issues', 'my_issues', 'my_agents', 'completed', 'archived']
/** packages/views/issue-views/builtin-views.tsx BUILTIN_VIEW_ICON (lucide equivalents). */
export const WORK_VIEW_META: Readonly<Record<WorkViewKey, { label: string; Icon: typeof LayoutGrid; filter: MissionFilter | null }>> = {
  completed: { label: '已完成', Icon: CircleCheck, filter: 'completed' },
  archived: { label: '已归档', Icon: Archive, filter: 'archived' },
  my_issues: { label: '待你处理', Icon: Inbox, filter: 'attention' },
  my_agents: { label: '进行中', Icon: CircleDot, filter: 'running' },
  all_issues: { label: '全部任务', Icon: LayoutGrid, filter: 'all' },
}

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

function relativeTime(iso: string, now: number): string {
  const stamp = new Date(iso).getTime()
  if (!Number.isFinite(stamp)) return ''
  const minutes = Math.max(0, Math.round((now - stamp) / 60000))
  if (minutes < 1) return '刚刚'
  if (minutes < 60) return `${minutes} 分钟前`
  const hours = Math.round(minutes / 60)
  if (hours < 24) return `${hours} 小时前`
  const days = Math.round(hours / 24)
  return `${days} 天前`
}

export interface WorkPanelProps {
  readonly viewsOpen?: boolean
  readonly onViewsOpenChange?: (open: boolean) => void
  readonly collapsed?: boolean
  readonly onToggleCollapse?: () => void
  readonly mobileOpen?: boolean
  readonly onCloseMobile?: () => void
  readonly onOpenSearch?: (trigger: HTMLButtonElement) => void
  readonly onOpenDispatch?: (trigger: HTMLButtonElement) => void
  readonly workOptions?: WorkOptionsProps
  readonly items: readonly WorkItemDto[]
  readonly counts: Readonly<Record<MissionFilter, number>>
  readonly projection: MissionProjection
  readonly activeView: WorkViewKey
  readonly onSelectView: (view: WorkViewKey) => void
  readonly activeProjectId: string | null
  readonly onSelectProject: (id: string | null) => void
  readonly onOpenDetail: (item: WorkItemDto) => void
  readonly peekedId: string | null
  readonly mission?: MissionViewControls
  readonly connected?: boolean
  readonly initialLoading?: boolean
  readonly onSendMessage?: ConsoleDispatch['sendMessage']
  readonly now?: number
}

/** Work views and projects share the panel above quick dispatch. */
export const WorkPanel = memo(function WorkPanel({
  items, counts, activeView, onSelectView, activeProjectId, onSelectProject, viewsOpen = true, onViewsOpenChange,
  collapsed = false, onToggleCollapse,
  onOpenDetail, peekedId, mission, connected, initialLoading, onSendMessage, now = Date.now(), mobileOpen, onCloseMobile,
  onOpenSearch, onOpenDispatch, workOptions,
}: WorkPanelProps) {
  const [projectsOpen, setProjectsOpen] = useState(true)
  const [expandedProject, setExpandedProject] = useState<string | null>(null)
  const projects = workProjects(items)
  const toggleProject = useCallback((id: string) => setExpandedProject((current) => current === id ? null : id), [])
  const shortcut = searchShortcutLabel()
  const isCollapsed = collapsed && !mobileOpen
  return (
    <aside className="mc-panel" data-mc="sidebar" data-state={isCollapsed ? 'collapsed' : 'expanded'}
      aria-hidden={isCollapsed ? true : undefined} inert={isCollapsed ? true : undefined}
      aria-label="工作" id="work-panel"
      onKeyDown={mobileOpen ? keepDialogFocus : undefined}
      role={mobileOpen ? 'dialog' : undefined} aria-modal={mobileOpen || undefined} data-mobile-open={mobileOpen || undefined}>
      <div className="mc-panel__inner">
      <header className="mc-panel__header">
        <h2>工作</h2>
        {workOptions && <WorkOptions {...workOptions} onOpenExecutors={() => mission?.onOpenSettingsPane?.('executors')} />}
        {!mobileOpen && onToggleCollapse && (
          <button type="button" className="mc-panel__collapse" data-work-sidebar-toggle="collapse"
            aria-controls="work-panel" aria-expanded={!isCollapsed} aria-label="收起工作侧边栏" title="收起侧边栏"
            onClick={onToggleCollapse}>
            <PanelLeftClose size={16} aria-hidden="true" />
          </button>
        )}
        {mobileOpen && <button type="button" autoFocus className="mobile-board-control mc-panel__close" data-guide="close-panel" aria-label="关闭工作面板" onClick={onCloseMobile}><X size={20} /></button>}
      </header>
      <div className="mc-panel__body" data-mc="panel-body">
        {onOpenSearch && <button type="button" className="mc-row mc-panel__search" data-work-search
          aria-keyshortcuts="Meta+K Control+K" title={`搜索任务 ${shortcut}`}
          onClick={event => onOpenSearch(event.currentTarget)}>
          <Search size={16} aria-hidden="true" /><span className="mc-row__label">搜索任务</span>
          <kbd className="mc-panel__kbd" aria-hidden="true">{shortcut}</kbd>
        </button>}

        {/* views-section.tsx: PanelSection Views + the three built-in rows. SA-84 #9: no 全部视图 footer. */}
        <section className="mc-section" aria-labelledby="mc-views-heading">
          <div className="mc-section__head">
            <button type="button" className="mc-section__toggle" aria-expanded={viewsOpen} aria-controls="mc-views-list" onClick={() => onViewsOpenChange?.(!viewsOpen)}>
              <ChevronDown size={14} className={viewsOpen ? 'is-open' : ''} aria-hidden="true" /><h3 id="mc-views-heading">视图</h3>
            </button>
          </div>
          {viewsOpen ? (
            <ul className="mc-panel__list" id="mc-views-list" aria-label="视图">
              {WORK_VIEW_KEYS.map((key) => {
                const meta = WORK_VIEW_META[key]
                const active = !activeProjectId && activeView === key
                const count = counts[meta.filter ?? 'all']
                return (
                  <li key={key}>
                    <button type="button" className="mc-row" data-mc="nav-item" data-active={active ? 'true' : 'false'} data-work-view={key}
                      aria-current={active ? 'page' : undefined} aria-label={`${meta.label}，${count} 项`} onClick={() => onSelectView(key)}>
                      <meta.Icon size={15} strokeWidth={1.6} aria-hidden="true" />
                      <span className="mc-row__label">{meta.label}</span>
                      <span className="mc-row__count" aria-hidden="true">{count}</span>
                    </button>
                  </li>
                )
              })}
            </ul>
          ) : null}
        </section>

        {/* work-tree.tsx ProjectsSection. SA-84 #9: an empty 项目 block is not rendered at all. */}
        {projects.length > 0 ? (
        <section className="mc-section" aria-labelledby="mc-projects-heading">
          <div className="mc-section__head">
            <button type="button" className="mc-section__toggle" aria-expanded={projectsOpen} aria-controls="mc-projects-list" onClick={() => setProjectsOpen((v) => !v)}>
              <ChevronDown size={14} className={projectsOpen ? 'is-open' : ''} aria-hidden="true" /><h3 id="mc-projects-heading">项目</h3>
            </button>
          </div>
          {projectsOpen ? (
            <ul className="mc-panel__list" id="mc-projects-list" aria-label="项目">
              {projects.map((project) => {
                const active = activeProjectId === project.id
                const expanded = expandedProject === project.id
                return (
                  <li key={project.id} className="mc-tree">
                    <div className="mc-row mc-tree__row" data-mc="nav-item" data-active={active ? 'true' : 'false'}>
                      <button type="button" className="mc-tree__caret" aria-label={`${expanded ? '收起' : '展开'} ${project.title} 的任务`} aria-expanded={expanded} onClick={() => toggleProject(project.id)}><ChevronDown size={14} className={expanded ? 'is-open' : ''} /></button>
                      <button type="button" className="mc-tree__link" data-work-project={project.id} aria-current={active ? 'page' : undefined} onClick={() => onSelectProject(active ? null : project.id)}>
                        <FolderKanban size={16} aria-hidden="true" /><span className="mc-row__label">{project.title}</span><span className="mc-row__count">{project.count}</span>
                      </button>
                    </div>
                    {expanded ? (
                      <ul className="mc-tree__children" data-sidebar-list={project.id}>
                        {project.items.slice(0, 5).map((issue) => (
                          <li key={issue.id}>
                            <button type="button" className="mc-tree__issue" data-sidebar-issue-id={issue.id} data-active={peekedId === issue.id ? 'true' : 'false'} title={relativeTime(issue.updated_at, now)} onClick={() => onOpenDetail(issue)}>
                              <span className="mc-tree__issue-dot" aria-hidden="true" /><span className="mc-row__label">{issue.goal}</span>
                            </button>
                          </li>
                        ))}
                        {project.items.length > 5 ? <li className="mc-tree__more"><button type="button" onClick={() => onSelectProject(project.id)}>查看全部 {project.count} 项</button></li> : null}
                        {project.items.length === 0 ? <li className="mc-tree__more">没有任务</li> : null}
                      </ul>
                    ) : null}
                  </li>
                )
              })}
              <li><span className="mc-row mc-row--foot" data-mc="nav-item" data-active="false"><span className="mc-row__icon-spacer" /><span className="mc-row__label">全部 {projects.length} 个项目</span></span></li>
            </ul>
          ) : null}
        </section>
        ) : null}
      </div>
      {onSendMessage && <footer className="mc-panel__footer">
        <QuickDispatch connected={!!connected} initialLoading={initialLoading} send={onSendMessage}
          onExpand={onOpenDispatch} onSent={() => { onCloseMobile?.(); requestGlobalDispatch() }} />
      </footer>}
      {mission?.onOpenSettingsPane ? <span className="mc-panel__kernel-hook" data-work-panel-settings-hook hidden /> : null}
      </div>
    </aside>
  )
})

interface WorkOptionsProps {
  readonly connected: boolean
  readonly initialLoading?: boolean
  readonly paused: boolean
  readonly onlineWorkers: number
  readonly workerTotal: number
  readonly workerHeartbeat?: number
  readonly notesOpen?: boolean
  readonly notesText?: string
  readonly onToggleNotes?: () => void
  readonly onNotesTextChange?: (text: string) => void
  readonly onSendNotesToComposer?: (text: string) => void
  readonly onTogglePause?: () => void
  readonly onOpenExecutors?: () => void
}

/** Shared between the visible Work heading and the compact board header. */
function WorkOptions({
  connected, initialLoading, paused, onlineWorkers, workerTotal, workerHeartbeat, notesOpen, notesText = '',
  onToggleNotes, onNotesTextChange, onSendNotesToComposer, onTogglePause, onOpenExecutors,
}: WorkOptionsProps) {
  const [open, setOpen] = useState(false)
  const hostRef = useRef<HTMLDivElement>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)
  const menuId = useId()
  const workPopup = usePopupRef(triggerRef)
  const summary = summarizeWorkers(onlineWorkers, workerTotal, workerHeartbeat)
  const workerLabel = workerReadinessLabel(summary)
  const workerTone = workerReadinessTone(summary)
  const workerDetail = workerReadinessDetail(summary)
  const workerNote = summary.heartbeat === undefined
    ? '有节点尚未就绪'
    : summary.heartbeat > 0 ? '有节点上报但未就绪' : '节点未上报心跳'
  useEffect(() => {
    if (!open) return
    const outside = (event: PointerEvent) => {
      if (event.target instanceof Node && !hostRef.current?.contains(event.target)) setOpen(false)
    }
    const escape = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || event.isComposing || event.defaultPrevented) return
      event.preventDefault()
      event.stopPropagation()
      setOpen(false)
      triggerRef.current?.focus({ preventScroll: true })
    }
    document.addEventListener('pointerdown', outside)
    document.addEventListener('keydown', escape)
    return () => {
      document.removeEventListener('pointerdown', outside)
      document.removeEventListener('keydown', escape)
    }
  }, [open])
  return (
    <div className="mc-work-options" ref={hostRef}>
      <button type="button" className="mc-page-header__icon" data-work-options
        ref={triggerRef} aria-label="工作选项" title="工作选项" aria-haspopup="dialog"
        aria-expanded={open} aria-controls={open ? menuId : undefined} onClick={() => setOpen(!open)}>
        <Ellipsis size={17} aria-hidden="true" />
      </button>
      {open && <div ref={workPopup} className="mc-display" data-mc="work-options" id={menuId} role="dialog" aria-label="工作选项">
        <div className="mc-display__section">
          <div className="mc-display__foot">
            <span>活跃节点</span>
            <span className="mc-display__status" data-tone={workerTone} title={workerDetail}>
              {initialLoading ? '读取中' : connected ? workerLabel : '未连接'}
            </span>
          </div>
          {connected && !initialLoading && summary.known && summary.ready < summary.total ? (
            <div className="mc-display__note" data-tone={workerTone} title={workerDetail}>
              <span>{workerNote}</span>
              {onOpenExecutors && <button type="button" className="mc-display__link" onClick={() => { setOpen(false); onOpenExecutors() }}>查看</button>}
            </div>
          ) : null}
          <div className="mc-display__foot"><span>接收新任务</span>
            <button type="button" className="mc-display__btn" disabled={!connected || !onTogglePause}
              aria-pressed={paused} aria-label={paused ? '恢复接收新任务' : '暂停接收新任务'} onClick={onTogglePause}>{paused ? '恢复' : '暂停'}</button>
          </div>
          <button type="button" className="mc-display__action" aria-expanded={!!notesOpen} onClick={onToggleNotes}>
            <StickyNote size={15} aria-hidden="true" /><span>便签</span>
          </button>
          {notesOpen && <div className="mc-display__notes">
            <textarea className="mc-display__pad" aria-label="便签内容" value={notesText} placeholder="记下临时想法或任务要点…"
              title="Enter 送入输入框 · Shift+Enter 换行" aria-keyshortcuts="Enter"
              onChange={event => onNotesTextChange?.(event.target.value)}
              onKeyDown={event => {
                if (!isPlainEnterSubmit({
                  key: event.key,
                  shiftKey: event.shiftKey,
                  repeat: event.repeat,
                  isComposing: event.nativeEvent.isComposing,
                  keyCode: event.keyCode || event.nativeEvent.keyCode,
                })) return
                if (!notesText.trim()) return
                event.preventDefault()
                setOpen(false)
                onSendNotesToComposer?.(notesText.trim())
              }} />
            <button type="button" className="mc-display__btn" disabled={!notesText.trim()}
              onClick={() => { setOpen(false); onSendNotesToComposer?.(notesText.trim()) }}>送入输入框</button>
          </div>}
        </div>
      </div>}
    </div>
  )
}

export interface PageHeaderProps extends WorkOptionsProps {
  readonly primaryAction?: React.ReactNode
  readonly viewPickerAvailable?: boolean
  readonly sidebarVisible?: boolean
  readonly sidebarCollapsed?: boolean
  readonly onToggleSidebar?: () => void
  readonly onOpenPanel?: () => void
  readonly panelOpen?: boolean
  readonly onOpenSearch?: (trigger: HTMLButtonElement) => void
  readonly onOpenExecutors?: () => void
  readonly onFilter?: (key: WorkViewKey) => void
  readonly title: string
  readonly counts: Readonly<Record<MissionFilter, number>>
}

/** The compact header keeps the actions which aren't reachable in a persistent sidebar. */
export function PageHeader({
  viewPickerAvailable = true, sidebarVisible = false, sidebarCollapsed = false, onToggleSidebar, onFilter, onOpenExecutors, onOpenPanel, panelOpen,
  onOpenSearch, title, counts, primaryAction, ...workOptions
}: PageHeaderProps) {
  const { connected, initialLoading, paused, onlineWorkers, workerTotal, workerHeartbeat } = workOptions
  const [filterOpen, setFilterOpen] = useState(false)
  const filterRef = useRef<HTMLButtonElement>(null)
  const menuRef = useRef<HTMLDivElement>(null)
  const filterPopup = usePopupRef(filterRef,menuRef)
  const titleRef = useViewTitle(title)
  const optionRefs = useRef<Array<HTMLButtonElement | null>>([])
  const shortcut = searchShortcutLabel()
  const summary = summarizeWorkers(onlineWorkers, workerTotal, workerHeartbeat)
  const workerLabel = workerReadinessLabel(summary)
  const activeKey = WORK_VIEW_KEYS.find(key => WORK_VIEW_META[key].label === title)
  const showWorkerAttention = connected && !initialLoading && !paused && summary.known && summary.ready === 0
  const workerAttentionLabel = summary.total === 0 ? '暂无执行节点 · 去设置' : workerLabel
  const workerTone = summary.total === 0 ? 'muted' : workerReadinessTone(summary)
  const workerDetail = workerReadinessDetail(summary, onOpenExecutors ? ' · 查看执行节点' : '')

  useEffect(() => { if (!viewPickerAvailable) setFilterOpen(false) }, [viewPickerAvailable])
  useEffect(() => {
    if (!filterOpen) return
    const onPointer = (event: PointerEvent) => {
      if (event.target instanceof Node && !menuRef.current?.contains(event.target) && !filterRef.current?.contains(event.target)) setFilterOpen(false)
    }
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || event.isComposing || event.defaultPrevented) return
      event.preventDefault()
      setFilterOpen(false)
      filterRef.current?.focus({ preventScroll: true })
    }
    document.addEventListener('pointerdown', onPointer)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('pointerdown', onPointer)
      document.removeEventListener('keydown', onKey)
    }
  }, [filterOpen])
  useEffect(() => {
    if (!filterOpen) return
    const index = Math.max(0, WORK_VIEW_KEYS.findIndex(key => key === (activeKey ?? 'all_issues')))
    optionRefs.current[index]?.focus({ preventScroll: true })
  }, [filterOpen, activeKey])

  function moveFilterFocus(from: number, step: number) {
    const next = (from + step + WORK_VIEW_KEYS.length) % WORK_VIEW_KEYS.length
    optionRefs.current[next]?.focus({ preventScroll: true })
  }

  return (
    <header ref={titleRef} className="mc-page-header" data-mc="page-header">
      {onOpenPanel && <button type="button" className="mobile-board-control" aria-controls="work-panel"
        aria-label="项目与快捷派活" aria-expanded={!!panelOpen} onClick={() => { setFilterOpen(false); onOpenPanel() }}><PanelLeft size={19} /></button>}
      {sidebarCollapsed && onToggleSidebar && (
        <button type="button" className="mc-page-header__sidebar-toggle" data-work-sidebar-toggle="expand"
          aria-controls="work-panel" aria-expanded={false} aria-label="展开工作侧边栏" title="展开侧边栏"
          onClick={onToggleSidebar}>
          <PanelLeft size={16} aria-hidden="true" />
        </button>
      )}
      {viewPickerAvailable ? <button type="button" className="mc-page-header__title" ref={filterRef} aria-expanded={filterOpen} title="筛选任务"
        aria-haspopup="menu" onClick={() => setFilterOpen(!filterOpen)}>
        <LayoutGrid size={15} strokeWidth={1.6} aria-hidden="true" /><span>{title}</span><ChevronDown size={13} strokeWidth={1.6} aria-hidden="true" />
      </button> : <div className="mc-page-header__title"><span>{title}</span></div>}
      {initialLoading ? <span className="pivot-capacity" data-tone="muted"><span className="pivot-capacity__dot" aria-hidden="true" />读取中</span>
        : !connected ? <span className="pivot-capacity" data-tone="danger"><span className="pivot-capacity__dot" aria-hidden="true" />离线</span>
        : paused ? <span className="pivot-capacity" data-tone="wait"><span className="pivot-capacity__dot" aria-hidden="true" />已暂停</span>
        : showWorkerAttention ? (onOpenExecutors
          ? <button type="button" className="pivot-capacity pivot-capacity--action" data-tone={workerTone} onClick={onOpenExecutors}
              aria-label={`${workerAttentionLabel}，查看执行节点`} title={workerDetail}>
              <span className="pivot-capacity__dot" aria-hidden="true" />{workerAttentionLabel}
            </button>
          : <span className="pivot-capacity" data-tone={workerTone} title={workerDetail}>
              <span className="pivot-capacity__dot" aria-hidden="true" />{workerAttentionLabel}
            </span>)
        : null}
      <div className="mc-page-header__spacer" />
      {primaryAction}
      {!sidebarVisible && (
        <div className="mc-page-header__tools">
          {onOpenSearch && <button type="button" className="mobile-board-control" data-work-search data-mobile-search aria-label="搜索任务"
            aria-keyshortcuts="Meta+K Control+K" title={`搜索任务 ${shortcut}`}
            onClick={event => { setFilterOpen(false); onOpenSearch(event.currentTarget) }}><Search size={19} aria-hidden="true" /></button>}
          <WorkOptions {...workOptions} onOpenExecutors={onOpenExecutors} />
        </div>
      )}
      {viewPickerAvailable && filterOpen ? (
        /* Count info may only live in a header-triggered menu, never as a permanent row. */
        <div className="mc-display" data-mc="filter-popover" ref={filterPopup} role="menu" aria-label="筛选与计数"
          onKeyDown={event => {
            const index = optionRefs.current.findIndex(node => node === document.activeElement)
            if (index < 0) return
            if (event.key === 'ArrowDown') { event.preventDefault(); moveFilterFocus(index, 1) }
            else if (event.key === 'ArrowUp') { event.preventDefault(); moveFilterFocus(index, -1) }
            else if (event.key === 'Home') { event.preventDefault(); optionRefs.current[0]?.focus({ preventScroll: true }) }
            else if (event.key === 'End') { event.preventDefault(); optionRefs.current[WORK_VIEW_KEYS.length - 1]?.focus({ preventScroll: true }) }
          }}>
          <div className="mc-display__section">
            {WORK_VIEW_KEYS.map((key, index) => {
              const meta = WORK_VIEW_META[key]
              const selected = activeKey === key
              return <button type="button" key={key} ref={node => { optionRefs.current[index] = node }}
                role="menuitemradio" aria-checked={selected} className="mc-display__action" data-work-filter={key}
                onClick={() => { onFilter?.(key); setFilterOpen(false); filterRef.current?.focus({ preventScroll: true }) }}>
                <meta.Icon size={15} strokeWidth={1.6} aria-hidden="true" />
                <span className="mc-display__action-label">{meta.label}</span>
                <span className="mc-display__count">{counts[meta.filter ?? 'all']}</span>
                {selected && <Check size={14} aria-hidden="true" className="mc-display__check" />}
              </button>
            })}
          </div>
          <div className="mc-display__hint"><span>全局搜索</span><kbd>{shortcut}</kbd></div>
        </div>
      ) : null}
    </header>
  )
}

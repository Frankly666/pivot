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
import { useCallback, useEffect, useId, useRef, useState, useSyncExternalStore } from 'react'
import {
  Archive, CircleCheck, Bot, CircleUser, FolderKanban, ListTodo,
  Ellipsis, StickyNote, BookOpenText,
  ChevronDown, PanelLeft, Search, X, SquareKanban, MessageCircle,
} from 'lucide-react'
import type { WorkItemDto } from '../../contracts/api'
import type { ConsoleDispatch, MissionViewControls } from '../../registry/types'
import type { MissionFilter } from '../../lib/missionCounts'
import type { MissionProjection } from '../mission/missionProjection'
import type { ScreenEntry } from '../../registry/screens'
import type { MainView } from './MainSurface'
import { RailActions } from '../../registry/RailActions'
import type { CurrentUpdateRailProjection } from '../../registry/RailDownloadStatus'
import { useSchedulesUnread } from '../schedules/useSchedulesUnread'
import { keepDialogFocus } from '../../ui/keepDialogFocus'
import { workProjects } from './workProjects'
export { workProjects, type WorkProject } from './workProjects'
import { QuickDispatch } from '../mission/QuickDispatch'
import { requestGlobalDispatch } from '../mission/globalDispatch'

export type WorkViewKey = 'my_issues' | 'my_agents' | 'all_issues' | 'completed' | 'archived'
export const WORK_VIEW_KEYS: readonly WorkViewKey[] = ['all_issues', 'my_issues', 'my_agents', 'completed', 'archived']
/** packages/views/issue-views/builtin-views.tsx BUILTIN_VIEW_ICON (lucide equivalents). */
export const WORK_VIEW_META: Readonly<Record<WorkViewKey, { label: string; Icon: typeof Bot; filter: MissionFilter | null }>> = {
  completed: { label: '已完成', Icon: CircleCheck, filter: 'completed' },
  archived: { label: '已归档', Icon: Archive, filter: 'archived' },
  my_issues: { label: '待你处理', Icon: CircleUser, filter: 'attention' },
  my_agents: { label: '进行中', Icon: Bot, filter: 'running' },
  all_issues: { label: '全部任务', Icon: ListTodo, filter: 'all' },
}

// One decorative glyph per destination. Emphasize the current page with
// the button background and ink, not a second path or heavier stroke.
const RAIL_SPACES = [
  { id: 'work', label: '工作', Icon: SquareKanban },
  { id: 'chat', label: '对话', Icon: MessageCircle },
] as const

const mobileRail = typeof window === 'undefined' ? null : window.matchMedia?.('(max-width: 767px)')
function subscribeRail(change: () => void) {
  mobileRail?.addEventListener('change', change)
  return () => mobileRail?.removeEventListener('change', change)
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
  /** AppShell's single mutually exclusive main view; drives the current-item highlight. */
  readonly mainView?: MainView
  readonly workspaceScreens?: readonly ScreenEntry[]
  readonly onSelectScreen?: (id: string) => void
}

export function AppRail({ updateProgress, workspaceScreens, onSelectScreen, onOpenSettings, onOpenMagpie, onSelectWork, onSelectChat, chatOpen, mainView = 'board' }: AppRailProps) {
  const mobile = useSyncExternalStore(subscribeRail, () => !!mobileRail?.matches, () => false)
  const unread = useSchedulesUnread(!!workspaceScreens?.some(item => item.id === 'schedules' && item.workspaceIcon))
  const spaces = RAIL_SPACES.map(({ id, label, Icon }) => ({
    id, title: label, label, attrs: { 'data-space': id }, glyph: <Icon className="mc-rail__glyph" size={18} aria-hidden />,
    open: () => id === 'chat' ? onSelectChat?.() : onSelectWork?.(),
  }))
  return (
    <nav className="mc-rail" data-mc="app-rail" aria-label="应用导航" data-order-list="">
      <div className="mc-rail__brand" data-rail-brand aria-label="Pivot" title="Pivot">
        <svg className="mc-rail__brand-mark" viewBox="0 0 32 32" fill="none" aria-hidden="true">
          <defs>
            <linearGradient id="pivot-brand-pillar" x1="7.5" y1="6.4" x2="12.5" y2="25.6" gradientUnits="userSpaceOnUse">
              <stop offset="0%" stopColor="var(--pivot-mark-pillar-start)" />
              <stop offset="100%" stopColor="var(--pivot-mark-pillar-end)" />
            </linearGradient>
            <linearGradient id="pivot-brand-wing" x1="14.5" y1="6.4" x2="24.5" y2="19.2" gradientUnits="userSpaceOnUse">
              <stop offset="0%" stopColor="var(--pivot-mark-wing-start)" />
              <stop offset="100%" stopColor="var(--pivot-mark-wing-end)" />
            </linearGradient>
            <linearGradient id="pivot-brand-core" x1="14.5" y1="12.4" x2="18.1" y2="21.4" gradientUnits="userSpaceOnUse">
              <stop offset="0%" stopColor="var(--pivot-mark-core-start)" />
              <stop offset="100%" stopColor="var(--pivot-mark-core-end)" />
            </linearGradient>
          </defs>
          <path fill="url(#pivot-brand-pillar)" d="M7.5 9.2L12.5 6.4V22.8L7.5 25.6V9.2Z" />
          <path fill="url(#pivot-brand-wing)" d="M14.5 6.4H22.8C23.85 6.4 24.7 7.25 24.7 8.3V16.4L19.7 19.2V11.2H14.5V6.4Z" />
          <path fill="url(#pivot-brand-core)" d="M14.5 14.4L18.1 12.4V19.4L14.5 21.4V14.4Z" />
        </svg>
      </div>
      <RailActions mobile={mobile} updateProgress={updateProgress} mainView={chatOpen && mainView === 'board' ? 'daily' : mainView}
        spaces={spaces} schedulesUnread={unread} screens={workspaceScreens ?? []} onSelectScreen={onSelectScreen}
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

/** work-panel.tsx + space-panel.tsx: 280px panel, h-12 header, Inbox / 视图 / 项目, bottom dispatch. */
export function WorkPanel({
  items, counts, activeView, onSelectView, activeProjectId, onSelectProject, viewsOpen = true, onViewsOpenChange,
  onOpenDetail, peekedId, mission, connected, initialLoading, onSendMessage, now = Date.now(), mobileOpen, onCloseMobile,
  onOpenSearch, onOpenDispatch, workOptions,
}: WorkPanelProps) {
  const [projectsOpen, setProjectsOpen] = useState(true)
  const [expandedProject, setExpandedProject] = useState<string | null>(null)
  const projects = workProjects(items)
  const toggleProject = useCallback((id: string) => setExpandedProject((current) => current === id ? null : id), [])
  return (
    <aside className="mc-panel" data-mc="sidebar" data-state="expanded" aria-label="工作" id="work-panel"
      onKeyDown={mobileOpen ? keepDialogFocus : undefined}
      role={mobileOpen ? 'dialog' : undefined} aria-modal={mobileOpen || undefined} data-mobile-open={mobileOpen || undefined}>
      <header className="mc-panel__header"><h2>工作</h2>
        {workOptions && <WorkOptions {...workOptions} />}
        {mobileOpen && <button type="button" autoFocus className="mobile-board-control" aria-label="关闭工作面板" onClick={onCloseMobile}><X size={20} /></button>}
      </header>
      <div className="mc-panel__body" data-mc="panel-body">
        {onOpenSearch && <button type="button" className="mc-row mc-panel__search" data-work-search
          onClick={event => onOpenSearch(event.currentTarget)}>
          <Search size={15} aria-hidden="true" /><span className="mc-row__label">搜索任务</span>
        </button>}

        {/* views-section.tsx: PanelSection Views + the three built-in rows. SA-84 #9: no 全部视图 footer. */}
        <section className="mc-section" aria-labelledby="mc-views-heading">
          <div className="mc-section__head">
            <button type="button" className="mc-section__toggle" aria-expanded={viewsOpen} aria-controls="mc-views-list" onClick={() => onViewsOpenChange?.(!viewsOpen)}><ChevronDown size={14} className={viewsOpen ? 'is-open' : ''} aria-hidden="true" /><h3 id="mc-views-heading">视图</h3></button>
          </div>
          {viewsOpen ? (
            <ul className="mc-panel__list" id="mc-views-list" aria-label="视图">
              {WORK_VIEW_KEYS.map((key) => {
                const meta = WORK_VIEW_META[key]
                return (
                  <li key={key}>
                    <button type="button" className="mc-row" data-mc="nav-item" data-active={!activeProjectId && activeView === key ? 'true' : 'false'} data-work-view={key} aria-current={!activeProjectId && activeView === key ? 'page' : undefined} onClick={() => onSelectView(key)}>
                      <meta.Icon size={16} aria-hidden="true" />
                      <span className="mc-row__label">{meta.label}</span>
                      <span className="mc-row__count">{counts[meta.filter ?? 'all']}</span>
                    </button>
                  </li>
                )
              })}
            </ul>
          ) : null}
        </section>

        {mission?.pluginShortcut && <button type="button" data-plugin-shortcut={mission.pluginShortcut.plugin}
          className="mc-row" title="打开已注册的研究插件详情"
          onClick={() => { if (mobileOpen) onCloseMobile?.(); mission.pluginShortcut?.open() }}>
          <BookOpenText size={16} aria-hidden /><span className="mc-row__label">{mission.pluginShortcut.label}</span>
        </button>}

        {/* work-tree.tsx ProjectsSection. SA-84 #9: an empty 项目 block is not rendered at all. */}
        {projects.length > 0 ? (
        <section className="mc-section" aria-labelledby="mc-projects-heading">
          <div className="mc-section__head">
            <button type="button" className="mc-section__toggle" aria-expanded={projectsOpen} aria-controls="mc-projects-list" onClick={() => setProjectsOpen((v) => !v)}><ChevronDown size={14} className={projectsOpen ? 'is-open' : ''} aria-hidden="true" /><h3 id="mc-projects-heading">项目</h3></button>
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
    </aside>
  )
}

interface WorkOptionsProps {
  readonly connected: boolean
  readonly initialLoading?: boolean
  readonly paused: boolean
  readonly onlineWorkers: number
  readonly workerTotal: number
  readonly notesOpen?: boolean
  readonly notesText?: string
  readonly onToggleNotes?: () => void
  readonly onNotesTextChange?: (text: string) => void
  readonly onSendNotesToComposer?: (text: string) => void
  readonly onTogglePause?: () => void
}

/** Shared between the visible Work heading and the compact board header. */
function WorkOptions({
  connected, initialLoading, paused, onlineWorkers, workerTotal, notesOpen, notesText = '',
  onToggleNotes, onNotesTextChange, onSendNotesToComposer, onTogglePause,
}: WorkOptionsProps) {
  const [open, setOpen] = useState(false)
  const hostRef = useRef<HTMLDivElement>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)
  const menuId = useId()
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
        ref={triggerRef} aria-label="工作选项" title="工作选项"
        aria-expanded={open} aria-controls={open ? menuId : undefined} onClick={() => setOpen(!open)}>
        <Ellipsis size={17} aria-hidden="true" />
      </button>
      {open && <div className="mc-display" data-mc="work-options" id={menuId} role="group" aria-label="工作选项">
        <div className="mc-display__section">
          <div className="mc-display__foot"><span>活跃节点</span><span>{initialLoading ? '读取中' : connected ? `${onlineWorkers} / ${workerTotal} 在线` : '未连接'}</span></div>
          <div className="mc-display__foot"><span>接收新任务</span>
            <button type="button" className="mc-display__btn" disabled={!connected || !onTogglePause}
              aria-label={paused ? '恢复接收新任务' : '暂停接收新任务'} onClick={onTogglePause}>{paused ? '恢复' : '暂停'}</button>
          </div>
          <button type="button" className="mc-display__action" aria-expanded={!!notesOpen} onClick={onToggleNotes}>
            <StickyNote size={14} aria-hidden="true" /><span>便签</span>
          </button>
          {notesOpen && <div className="mc-display__notes">
            <textarea className="mc-display__pad" aria-label="便签内容" value={notesText} placeholder="记下临时想法或任务要点…"
              onChange={event => onNotesTextChange?.(event.target.value)} />
            <button type="button" className="mc-display__btn" disabled={!notesText.trim()}
              onClick={() => { setOpen(false); onSendNotesToComposer?.(notesText.trim()) }}>送入输入框</button>
          </div>}
        </div>
      </div>}
    </div>
  )
}

export interface PageHeaderProps extends WorkOptionsProps {
  readonly viewPickerAvailable?: boolean
  readonly sidebarVisible?: boolean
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
  viewPickerAvailable = true, sidebarVisible = false, onFilter, onOpenExecutors, onOpenPanel, panelOpen,
  onOpenSearch, title, counts, ...workOptions
}: PageHeaderProps) {
  const { connected, initialLoading, paused, onlineWorkers } = workOptions
  const [filterOpen, setFilterOpen] = useState(false)
  const filterRef = useRef<HTMLButtonElement>(null)
  const menuRef = useRef<HTMLDivElement>(null)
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
  return (
    <header className="mc-page-header" data-mc="page-header">
      {onOpenPanel && <button type="button" className="mobile-board-control" aria-controls="work-panel"
        aria-label="项目与快捷派活" aria-expanded={!!panelOpen} onClick={() => { setFilterOpen(false); onOpenPanel() }}><PanelLeft size={19} /></button>}
      {viewPickerAvailable ? <button type="button" className="mc-page-header__title" ref={filterRef} aria-expanded={filterOpen} title="筛选任务"
        onClick={() => setFilterOpen(!filterOpen)}>
        <ListTodo size={16} aria-hidden="true" /><span>{title}</span><ChevronDown size={12} aria-hidden="true" />
      </button> : <div className="mc-page-header__title"><span>{title}</span></div>}
      {initialLoading ? <span className="pivot-capacity">读取中</span>
        : !connected || paused ? <span className="pivot-capacity">{paused ? '已暂停' : '离线'}</span>
        : !onlineWorkers && <button className="pivot-capacity" type="button" onClick={onOpenExecutors}
            title="查看执行节点设置">暂无在线节点 · 去设置</button>}
      <div className="mc-page-header__spacer" />
      {!sidebarVisible && <>
        {onOpenSearch && <button type="button" className="mobile-board-control" data-work-search data-mobile-search aria-label="搜索任务"
          onClick={event => { setFilterOpen(false); onOpenSearch(event.currentTarget) }}><Search size={19} aria-hidden="true" /></button>}
        <div className="mc-page-header__tools">
          <WorkOptions {...workOptions} />
        </div>
      </>}
      {viewPickerAvailable && filterOpen ? (
        /* Count info may only live in a header-triggered menu, never as a permanent row. */
        <div className="mc-display" data-mc="filter-popover" ref={menuRef} role="dialog" aria-label="筛选与计数">
          <div className="mc-display__section">
            {WORK_VIEW_KEYS.map((key) => <button type="button" key={key} className="mc-display__action"
              onClick={() => { onFilter?.(key); setFilterOpen(false) }}>
              {WORK_VIEW_META[key].label} <span>{counts[WORK_VIEW_META[key].filter ?? 'all']}</span>
            </button>)}
          </div>
        </div>
      ) : null}
    </header>
  )
}

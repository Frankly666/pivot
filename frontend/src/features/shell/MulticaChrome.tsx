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
import { useCallback, useEffect, useRef, useState } from 'react'
import {
  Archive, CircleCheck, Bot, CircleUser, FolderKanban, ListTodo,
  Palette, Settings, StickyNote,
  SquarePen, ChevronDown, PanelRight,
} from 'lucide-react'
import type { WorkItemDto } from '../../contracts/api'
import type { ConsoleDispatch, MissionViewControls } from '../../registry/types'
import type { MissionFilter } from '../../lib/missionCounts'
import type { MissionProjection } from '../mission/missionProjection'
import { RailActions } from '../../registry/RailActions'
import { MagpieMark } from './MagpieMark'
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

function WorkIcon() {
  return <svg aria-hidden width="20" height="20" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="1.75" fill="none" strokeLinejoin="round">
    <rect x="2.25" y="4" width="4.5" height="12" rx="1.45"/>
    <rect x="9.75" y="4" width="4.5" height="16" rx="1.45"/>
    <rect x="17.25" y="4" width="4.5" height="8.5" rx="1.45"/>
  </svg>
}
function DialogueIcon() {
  return <svg aria-hidden width="20" height="20" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="1.75" fill="none" strokeLinecap="round" strokeLinejoin="round">
    <path d="M8.7 18.9 4 21l.9-4.8A7 7 0 0 1 2.6 11c0-5 3.6-8 9.4-8s9.4 3 9.4 8-3.6 8.2-9.4 8.2c-1.2 0-2.2-.1-3.3-.3Z"/>
    <path d="M8.1 9.1h7.8m-7.8 4h4.7"/>
  </svg>
}
const RAIL_SPACES = [
  { id: 'work', label: '工作', Icon: WorkIcon },
  { id: 'chat', label: '对话', Icon: DialogueIcon },
] as const

export interface AppRailProps {
  readonly onOpenSettings?: () => void
  /** User 20:22: the Magpie mark replaces the disabled 帮助 button in the footer.
   * Clicking it swaps the whole content area right of the rail to the official iframe. */
  readonly onOpenMagpie?: () => void
  /** User Magpie quote: clicking 工作 returns to the work area (no extra exit button). */
  readonly onSelectWork?: () => void
  readonly onSelectChat?: () => void
  readonly chatOpen?: boolean
  /** AppShell's single mutually exclusive main view; drives the current-item highlight. */
  readonly mainView?: 'board' | 'daily' | 'settings' | 'worker' | 'magpie'
}

/** app-rail.tsx: 56px column, 48px space links, footer.
 * SA-84 #4: no MC avatar in the footer. User 19:44: the rail shows only 工作 / 对话 / 自动化 —
 * no workspace letter, no search button, no 收件箱 / 团队. User 20:19: no compose input here.
 * ui-logo-1458: the approved user P icon in its own light rounded-square base sits
 * ABOVE the three spaces (not a button, no Magpie behavior). Its 34px geometry
 * follows Multica's rail-workspaces.tsx:174-183 / app-rail.tsx and the local
 * .mc-rail__workspace token, but the class is mc-rail__brand (that old letter
 * tile was removed by user 19:44 and must not come back). */
export function AppRail({ onOpenSettings, onOpenMagpie, onSelectWork, onSelectChat, chatOpen, mainView = 'board' }: AppRailProps) {
  const magpieActive = mainView === 'magpie'
  return (
    <nav className="mc-rail" data-mc="app-rail" aria-label="应用导航">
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
      <ul className="mc-rail__spaces">
        {RAIL_SPACES.map(({ id, label, Icon }) => {
          const open = id === 'chat' ? onSelectChat : onSelectWork
          return (
            <li key={id}>
              <button
                type="button"
                className="mc-rail__space"
                data-space={id}
                aria-current={id === (chatOpen ? 'chat' : 'work') && (mainView === 'board' || mainView === 'daily') ? 'page' : undefined}
                aria-label={label}
                title={label}
                onClick={open}
              >
                <Icon />
                <span className="mc-rail__space-label">{label}</span>
              </button>
            </li>
          )
        })}
      </ul>
      <nav className="topbar__nav" aria-label="总控台入口" hidden />
      <div className="mc-rail__footer">
        {/* User 20:22 · the disabled 帮助 button is now the Magpie trigger. It is NOT a
         * fourth space: the three tabs above stay 工作 / 对话 / 自动化. */}
        <button
          type="button"
          className="mc-rail__icon"
          data-rail-magpie
          data-active={magpieActive ? 'true' : 'false'}
          aria-label="Magpie 官方工作台"
          aria-current={magpieActive ? 'page' : undefined}
          title="Magpie 官方工作台"
          onClick={() => onOpenMagpie?.()}
        ><MagpieMark size={18} /></button>
        <RailActions />
        <button type="button" className="mc-rail__icon" data-rail-settings data-active={mainView === 'settings'} aria-current={mainView === 'settings' ? 'page' : undefined} aria-label="设置" title="设置" onClick={onOpenSettings}><Settings size={18} /></button>
      </div>
    </nav>
  )
}

/** Only repository-backed tasks belong to a project. */
export interface WorkProject {
  readonly id: string
  readonly title: string
  readonly count: number
  readonly items: readonly WorkItemDto[]
}

/** Kernel hook: best available Pivot grouping for the Multica 项目 tree. */
export function workProjects(items: readonly WorkItemDto[]): readonly WorkProject[] {
  const groups = new Map<string, WorkItemDto[]>()
  for (const item of items) {
    const key = item.repo?.trim()
    if (!key) continue
    const bucket = groups.get(key)
    if (bucket) bucket.push(item)
    else groups.set(key, [item])
  }
  return [...groups.entries()]
    .sort((a, b) => b[1].length - a[1].length || a[0].localeCompare(b[0]))
    .map(([title, group]) => ({ id: `project:${title}`, title, count: group.length, items: group }))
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
  readonly onSendMessage?: ConsoleDispatch['sendMessage']
  readonly now?: number
}

/** work-panel.tsx + space-panel.tsx: 280px panel, h-12 header, Inbox / 视图 / 项目, bottom dispatch. */
export function WorkPanel({
  items, counts, activeView, onSelectView, activeProjectId, onSelectProject,
  onOpenDetail, peekedId, mission, connected, onSendMessage, now = Date.now(),
}: WorkPanelProps) {
  const [viewsOpen, setViewsOpen] = useState(true)
  const [projectsOpen, setProjectsOpen] = useState(true)
  const [expandedProject, setExpandedProject] = useState<string | null>(null)
  const projects = workProjects(items)
  const toggleProject = useCallback((id: string) => setExpandedProject((current) => current === id ? null : id), [])
  return (
    <aside className="mc-panel" data-mc="sidebar" data-state="expanded" aria-label="工作">
      <header className="mc-panel__header"><h2>工作</h2></header>
      <div className="mc-panel__body" data-mc="panel-body">
        {/* SA-84 #9: the Inbox notification block is gone. */}

        {/* views-section.tsx: PanelSection Views + the three built-in rows. SA-84 #9: no 全部视图 footer. */}
        <section className="mc-section" aria-labelledby="mc-views-heading">
          <div className="mc-section__head">
            <button type="button" className="mc-section__toggle" aria-expanded={viewsOpen} aria-controls="mc-views-list" onClick={() => setViewsOpen((v) => !v)}><ChevronDown size={14} className={viewsOpen ? 'is-open' : ''} aria-hidden="true" /><h3 id="mc-views-heading">视图</h3></button>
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
        <QuickDispatch connected={!!connected} send={onSendMessage} onSent={() => requestGlobalDispatch()} />
      </footer>}
      {mission?.onOpenSettingsPane ? <span className="mc-panel__kernel-hook" data-work-panel-settings-hook hidden /> : null}
    </aside>
  )
}

export interface PageHeaderProps {
  readonly onOpenExecutors?: () => void
  readonly onFilter?: (key: WorkViewKey) => void
  readonly title: string
  readonly counts: Readonly<Record<MissionFilter, number>>
  readonly connected: boolean
  readonly paused: boolean
  readonly onlineWorkers: number
  readonly workerTotal: number
  readonly notesOpen?: boolean
  readonly notesText?: string
  readonly onToggleNotes?: () => void
  readonly onNotesTextChange?: (text: string) => void
  readonly onSendNotesToComposer?: (text: string) => void
  readonly onOpenSettings?: () => void
  readonly onOpenAppearance?: () => void
  readonly onTogglePause?: () => void
  /** User 14:20 · the main-brain model select moved into the settings page
   * (SettingsModal's 主脑模型 row); no model props on this header any more. */
}

/** page-header.tsx PageHeader: flex h-12 shrink-0 items-center gap-2 border-b + PAGE_GUTTER.
 * SA-42 D: the live Multica issues header content is 1:1 — left = view icon + title +
 * chevron + ONE filter icon; right cluster `flex shrink-0 items-center gap-1` =
 * IssueDisplayControls iconOnly (PanelRight-style LayoutIcon) + new-issue IconButton
 * (SquarePen), nothing else. Kernel fields (在线脉搏 / counts / 工作台 / 外观 / 设置 /
 * 便签 / 最近任务 / counts) moved into the display popover — Multica
 * `PopoverContent align="end" className="w-88 p-3"` shape with spacing-separated
 * sections and no dividers. Search moved to the rail SearchButton + ⌘K palette. */
export function PageHeader({
  onFilter, onOpenExecutors,
  title, counts, connected, paused, onlineWorkers, workerTotal,
  notesOpen = false, notesText = '', onToggleNotes, onNotesTextChange,
  onSendNotesToComposer, onOpenSettings, onOpenAppearance, onTogglePause,
}: PageHeaderProps) {
  const [displayOpen, setDisplayOpen] = useState(false)
  const [filterOpen, setFilterOpen] = useState(false)
  const hostRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!displayOpen && !filterOpen) return
    const onPointer = (event: PointerEvent) => {
      if (!hostRef.current?.contains(event.target as Node)) { setDisplayOpen(false); setFilterOpen(false) }
    }
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') { setDisplayOpen(false); setFilterOpen(false) }
    }
    document.addEventListener('pointerdown', onPointer)
    document.addEventListener('keydown', onKey)
    return () => { document.removeEventListener('pointerdown', onPointer); document.removeEventListener('keydown', onKey) }
  }, [displayOpen, filterOpen])
  const statusText = !connected ? '离线' : paused ? '已暂停接收' : `在线 · ${onlineWorkers} 个执行节点`
  return (
    <header className="mc-page-header" data-mc="page-header" ref={hostRef}>
      <button type="button" className="mc-page-header__title" aria-expanded={filterOpen} title="筛选任务"
        onClick={() => { setFilterOpen(!filterOpen); setDisplayOpen(false) }}>
        <ListTodo size={16} aria-hidden="true" /><span>{title}</span><ChevronDown size={12} aria-hidden="true" />
      </button>
      {!connected || paused ? <span className="pivot-capacity">{paused ? '已暂停' : '离线'}</span>
        : !onlineWorkers && <button className="pivot-capacity" type="button" onClick={onOpenExecutors}
            title="查看执行节点设置">暂无在线节点 · 去设置</button>}
      <div className="mc-page-header__spacer" />
      {/* view-header.tsx right cluster: exactly two icon buttons (Display + New).
       * User 14:20: the main-brain model select is gone from this header — it is a
       * 主脑模型 row in settings, since that model is rarely changed. */}
      <div className="mc-page-header__tools">
        <button type="button" className="mc-page-header__icon" data-mc="display-trigger" aria-label="显示选项" title="显示选项" aria-expanded={displayOpen} onClick={() => { setDisplayOpen((open) => !open); setFilterOpen(false) }}><PanelRight size={16} /></button>
        <button type="button" className="mc-page-header__icon" aria-label="新建任务" title="新建任务" onClick={() => requestGlobalDispatch()}><SquarePen size={16} /></button>
      </div>
      {filterOpen ? (
        /* Count info may only live in a header-triggered menu, never as a permanent row. */
        <div className="mc-display" data-mc="filter-popover" role="dialog" aria-label="筛选与计数">
          <div className="mc-display__section">
            {WORK_VIEW_KEYS.map((key) => <button type="button" key={key} className="mc-display__action"
              onClick={() => { onFilter?.(key); setFilterOpen(false) }}>
              {WORK_VIEW_META[key].label} <span>{counts[WORK_VIEW_META[key].filter ?? 'all']}</span>
            </button>)}
          </div>
        </div>
      ) : null}
      {displayOpen ? (
        /* issues-header.tsx IssueDisplayControls: align="end" w-88 p-3, space-y-3
         * sections (spacing separates sections — no dividers). */
        <div className="mc-display" data-mc="display-popover" role="dialog" aria-label="显示选项">
          <div className="mc-display__section">
            <div className="mc-display__row"><span className="mc-display__status-dot" data-state={connected ? 'done' : 'archived'} aria-hidden="true" /><span>{statusText}</span></div>
            <div className="mc-display__row"><span>执行中的任务</span><span className="mc-display__num">{counts.running}</span></div>
            <div className="mc-display__row"><span>等待决定</span><span className="mc-display__num">{counts.attention}</span></div>
            <div className="mc-display__row"><span>已收尾的任务</span><span className="mc-display__num">{counts.completed}</span></div>
            <div className="mc-display__foot"><span>活跃节点</span><span>{connected ? `${onlineWorkers} / ${workerTotal} 在线` : '未连接'}</span></div>
            <div className="mc-display__foot"><span>接收新任务</span><button type="button" className="mc-display__btn" disabled={!connected} onClick={onTogglePause}>{paused ? '恢复' : '暂停'}</button></div>
          </div>
          <div className="mc-display__section">
            {/* SA-84 #5: the 工作台 entry is gone — the model lives in settings. */}
            <button type="button" className="mc-display__action" onClick={onOpenAppearance}><Palette size={14} aria-hidden="true" /><span>外观</span></button>
            <button type="button" className="mc-display__action" onClick={onOpenSettings}><Settings size={14} aria-hidden="true" /><span>设置</span></button>
            <button type="button" className="mc-display__action" aria-expanded={notesOpen} onClick={onToggleNotes}><StickyNote size={14} aria-hidden="true" /><span>便签</span></button>
            {notesOpen ? (
              <div className="mc-display__notes">
                <textarea className="mc-display__pad" value={notesText} placeholder="记下临时想法或任务要点…" onChange={(event) => onNotesTextChange?.(event.target.value)} />
                <button type="button" className="mc-display__btn" disabled={!notesText.trim()} onClick={() => onSendNotesToComposer?.(notesText.trim())}>送入输入框</button>
              </div>
            ) : null}
          </div>
        </div>
      ) : null}
    </header>
  )
}

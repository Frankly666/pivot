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
import { useCallback, useState } from 'react'
import {
  Bot, CircleHelp, CircleUser, FolderKanban, Inbox, LayoutPanelLeft, ListTodo,
  MessageSquare, MoreHorizontal, Plus, Search, Settings, SlidersHorizontal,
  SquarePen, Users, Zap, ChevronDown, PanelRight, PenLine,
} from 'lucide-react'
import type { WorkItemDto } from '../../contracts/api'
import type { MissionViewControls } from '../../registry/types'
import type { MissionFilter } from '../../lib/missionCounts'
import type { MissionProjection } from '../mission/missionProjection'

export type WorkViewKey = 'my_issues' | 'my_agents' | 'all_issues'
export const WORK_VIEW_KEYS: readonly WorkViewKey[] = ['my_issues', 'my_agents', 'all_issues']
/** packages/views/issue-views/builtin-views.tsx BUILTIN_VIEW_ICON (lucide equivalents). */
export const WORK_VIEW_META: Readonly<Record<WorkViewKey, { label: string; Icon: typeof Bot; filter: MissionFilter | null }>> = {
  my_issues: { label: '我的任务', Icon: CircleUser, filter: 'attention' },
  my_agents: { label: '我的智能体在做', Icon: Bot, filter: 'running' },
  all_issues: { label: '全部任务', Icon: ListTodo, filter: 'all' },
}

/** Multica rail space order (RAIL_SPACES), with the Chinese target's 收件箱 row first. */
const RAIL_SPACES = [
  { id: 'inbox', label: '收件箱', Icon: Inbox, badge: 3 },
  { id: 'work', label: '工作', Icon: LayoutPanelLeft },
  { id: 'team', label: '团队', Icon: Users },
  { id: 'chat', label: '聊天', Icon: MessageSquare },
  { id: 'autopilots', label: '自动化', Icon: Zap },
] as const

export interface AppRailProps {
  readonly onOpenSettings?: () => void
  readonly onOpenAppearance?: () => void
  readonly onOpenWorkbench?: () => void
  readonly onSearch?: () => void
  readonly onDispatchFocus?: () => void
  readonly attentionCount?: number
}

/** app-rail.tsx: 56px column, 34px workspace tile, two 36px icon actions, 48px space links, footer. */
export function AppRail({ onOpenSettings, onOpenAppearance, onOpenWorkbench, onSearch, onDispatchFocus, attentionCount = 0 }: AppRailProps) {
  return (
    <nav className="mc-rail" data-mc="app-rail" aria-label="应用导航" data-kernel-status="离线 · 无真实数据">
      <button type="button" className="mc-rail__workspace" data-mc="rail-workspace" aria-label="工作区：Pivot" title="Pivot 工作区" onClick={onOpenWorkbench}>A</button>
      <div className="mc-rail__actions">
        <button type="button" className="mc-rail__icon" data-action="new-issue" aria-label="新建任务" title="新建任务" onClick={onDispatchFocus}><SquarePen size={18} /></button>
        <button type="button" className="mc-rail__icon" data-action="search" aria-label="搜索" title="搜索 (⌘K)" onClick={onSearch}><Search size={18} /></button>
      </div>
      <ul className="mc-rail__spaces">
        {RAIL_SPACES.map(({ id, label, Icon, ...rest }) => {
          const badge = 'badge' in rest ? rest.badge : undefined
          const inert = id !== 'work'
          return (
            <li key={id}>
              <button
                type="button"
                className="mc-rail__space"
                data-space={id}
                aria-current={id === 'work' ? 'page' : undefined}
                aria-label={label}
                aria-disabled={inert || undefined}
                title={inert ? `${label}（暂未接入）` : label}
              >
                <Icon size={20} aria-hidden="true" />
                <span className="mc-rail__space-label">{label}</span>
                {id === 'inbox' && attentionCount > 0 ? <span className="mc-rail__badge" aria-hidden="true">{Math.min(attentionCount, 99)}</span> : null}
                {id === 'inbox' && attentionCount === 0 && badge ? <span className="mc-rail__badge" aria-hidden="true">{badge}</span> : null}
              </button>
            </li>
          )
        })}
      </ul>
      <nav className="topbar__nav" aria-label="总控台入口" hidden />
      <div className="mc-rail__footer">
        <button type="button" className="mc-rail__icon" aria-label="帮助" title="帮助" disabled><CircleHelp size={18} /></button>
        <button type="button" className="mc-rail__icon" data-rail-settings aria-label="设置" title="设置" onClick={onOpenSettings}><Settings size={18} /></button>
        <button type="button" className="mc-rail__avatar" aria-label="账户与外观" title="账户与外观" onClick={onOpenAppearance}>MC</button>
      </div>
    </nav>
  )
}

/** Multica "project" rows derived from the only grouping Pivot's kernel exposes (repo / plugin). */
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
    const key = item.repo?.trim() || item.plugin?.trim() || '无项目'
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
  readonly children?: React.ReactNode
  readonly now?: number
}

/** work-panel.tsx + space-panel.tsx: 280px panel, h-12 header, Inbox / 视图 / 项目, bottom dispatch. */
export function WorkPanel({
  items, counts, projection, activeView, onSelectView, activeProjectId, onSelectProject,
  onOpenDetail, peekedId, mission, children, now = Date.now(),
}: WorkPanelProps) {
  const [viewsOpen, setViewsOpen] = useState(true)
  const [projectsOpen, setProjectsOpen] = useState(true)
  const [expandedProject, setExpandedProject] = useState<string | null>(null)
  const projects = workProjects(items)
  const attention = counts.attention
  const openCount = projection.sections.reduce((sum, section) => sum + section.count, 0)
  const toggleProject = useCallback((id: string) => setExpandedProject((current) => current === id ? null : id), [])
  return (
    <aside className="mc-panel" data-mc="sidebar" data-state="expanded" aria-label="工作">
      <header className="mc-panel__header"><h2>工作</h2></header>
      <div className="mc-panel__body" data-mc="panel-body">
        {/* inbox-section.tsx: Inbox heading + tabs + empty state. */}
        <section className="mc-section mc-section--inbox" aria-labelledby="mc-inbox-heading">
          <div className="mc-section__head"><h3 id="mc-inbox-heading">Inbox</h3><span className="mc-section__head-actions"><CircleHelp size={14} /><Inbox size={14} /></span></div>
          <div className="mc-inbox__tabs"><span className="mc-inbox__tab is-active">Inbox</span><span className="mc-inbox__tab">Snoozed</span><span className="mc-inbox__tab">Archived</span></div>
          <p className="mc-inbox__empty">{attention > 0 ? `${attention} 项待你处理 · ${openCount} 项进行中` : 'No notifications'}</p>
        </section>

        {/* views-section.tsx: PanelSection Views + built-in rows + All views footer. */}
        <section className="mc-section" aria-labelledby="mc-views-heading">
          <div className="mc-section__head">
            <button type="button" className="mc-section__toggle" aria-expanded={viewsOpen} aria-controls="mc-views-list" onClick={() => setViewsOpen((v) => !v)}><ChevronDown size={14} className={viewsOpen ? 'is-open' : ''} aria-hidden="true" /><h3 id="mc-views-heading">视图</h3></button>
            <button type="button" className="mc-section__add" aria-label="新建视图" title="新建视图" disabled><Plus size={14} /></button>
          </div>
          {viewsOpen ? (
            <ul className="mc-panel__list" id="mc-views-list" aria-label="视图">
              {WORK_VIEW_KEYS.map((key) => {
                const meta = WORK_VIEW_META[key]
                return (
                  <li key={key}>
                    <button type="button" className="mc-row" data-mc="nav-item" data-active={activeView === key ? 'true' : 'false'} data-work-view={key} aria-current={activeView === key ? 'page' : undefined} onClick={() => onSelectView(key)}>
                      <meta.Icon size={16} aria-hidden="true" />
                      <span className="mc-row__label">{meta.label}</span>
                      {key === 'all_issues' ? <span className="mc-row__count">{counts.all}</span> : null}
                    </button>
                  </li>
                )
              })}
              <li><span className="mc-row mc-row--foot" data-mc="nav-item" data-active="false"><span className="mc-row__icon-spacer" /><span className="mc-row__label">全部视图</span><span className="mc-row__count">3</span></span></li>
            </ul>
          ) : null}
        </section>

        {/* work-tree.tsx ProjectsSection: PanelSection 项目 + TreeRow + nested issue list + All N projects. */}
        <section className="mc-section" aria-labelledby="mc-projects-heading">
          <div className="mc-section__head">
            <button type="button" className="mc-section__toggle" aria-expanded={projectsOpen} aria-controls="mc-projects-list" onClick={() => setProjectsOpen((v) => !v)}><ChevronDown size={14} className={projectsOpen ? 'is-open' : ''} aria-hidden="true" /><h3 id="mc-projects-heading">项目</h3></button>
            <button type="button" className="mc-section__add" aria-label="新建项目" title="新建项目" disabled><Plus size={14} /></button>
          </div>
          {projectsOpen ? (
            <ul className="mc-panel__list" id="mc-projects-list" aria-label="项目">
              {projects.length === 0 ? (
                <li><span className="mc-row mc-row--foot" data-mc="nav-item" data-active="false"><FolderKanban size={16} /><span className="mc-row__label">无项目</span></span></li>
              ) : projects.map((project) => {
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
                        {project.items.length > 5 ? <li className="mc-tree__more">还有 {project.items.length - 5} 项</li> : null}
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
      </div>
      {/* Dual-input rule (SA-41 §2): global Super Agent dispatch lives at the bottom of THIS panel. */}
      <div className="mc-panel__dispatch" data-left-dispatch>{children}</div>
      {mission?.onOpenSettingsPane ? <span className="mc-panel__kernel-hook" data-work-panel-settings-hook hidden /> : null}
    </aside>
  )
}

export interface PageHeaderProps {
  readonly title: string
  readonly subtitle?: string
  readonly counts: Readonly<Record<MissionFilter, number>>
  readonly connected: boolean
  readonly onlineWorkers?: number
  readonly workerTotal?: number
  readonly searchQuery: string
  readonly onSearchChange: (query: string) => void
  readonly onToggleNotes?: () => void
  readonly onOpenWorkbench?: () => void
  readonly onOpenSettings?: () => void
  readonly onOpenAppearance?: () => void
  readonly onOpenDetail?: (item: WorkItemDto) => void
  readonly recent?: readonly WorkItemDto[]
  readonly now?: number
}

/** page-header.tsx PageHeader: flex h-12 shrink-0 items-center gap-2 border-b + PAGE_GUTTER,
 * plus the live Multica issues header's title/filter/display/new-issue affordances.
 * Kernel fields (在线 · N 执行机 / counts / ⌘K search) are re-attached here, not in the old topbar. */
export function PageHeader({
  title, subtitle, counts, connected, onlineWorkers = 0, workerTotal = 0,
  searchQuery, onSearchChange, onToggleNotes, onOpenWorkbench, onOpenSettings,
  onOpenAppearance, onOpenDetail, recent = [], now = Date.now(),
}: PageHeaderProps) {
  const [pulseOpen, setPulseOpen] = useState(false)
  const [recentOpen, setRecentOpen] = useState(false)
  return (
    <header className="mc-page-header" data-mc="page-header">
      <button type="button" className="mc-page-header__title" aria-expanded="true" title={title}>
        <ListTodo size={16} aria-hidden="true" /><span>{title}</span><ChevronDown size={12} aria-hidden="true" />
      </button>
      <button type="button" className="mc-page-header__icon" aria-label="筛选" title="筛选"><SlidersHorizontal size={14} /></button>
      <button type="button" className="mc-page-header__status" data-kernel-pulse aria-expanded={pulseOpen} aria-label="任务脉搏" title="任务脉搏" onClick={() => setPulseOpen((v) => !v)}>
        <span className="mc-page-header__status-dot" data-state={connected ? 'done' : 'archived'} aria-hidden="true" />
        <span>{connected ? `在线 · ${onlineWorkers} 执行机` : '离线 · 无真实数据'}</span>
      </button>
      {pulseOpen ? (
        <div className="mc-pulse" role="dialog" aria-label="任务脉搏">
          <div className="mc-pulse__row"><span>执行中的任务</span><span>{counts.running}</span></div>
          <div className="mc-pulse__row"><span>等待决定</span><span>{counts.attention}</span></div>
          <div className="mc-pulse__row"><span>已收尾的任务</span><span>{counts.completed}</span></div>
          <div className="mc-pulse__foot">活跃节点 {connected ? `${onlineWorkers} / ${workerTotal} 在线` : '未连接'}</div>
        </div>
      ) : null}
      <div className="mc-page-header__spacer" />
      <label className="mc-page-header__search">
        <Search size={14} aria-hidden="true" />
        <input type="search" value={searchQuery} placeholder="搜索任务…" aria-label="搜索任务" onChange={(event) => onSearchChange(event.target.value)} />
        <kbd>⌘K</kbd>
      </label>
      <div className="mc-page-header__tools">
        <button type="button" className="mc-page-header__icon" aria-label="显示选项" title="显示选项" onClick={onToggleNotes}><PanelRight size={16} /></button>
        <button type="button" className="mc-page-header__icon" aria-label="工作台" title="工作台" onClick={onOpenWorkbench}><LayoutPanelLeft size={16} /></button>
        <button type="button" className="mc-page-header__icon" aria-label="外观" title="外观" onClick={onOpenAppearance}><SlidersHorizontal size={16} /></button>
        <button type="button" className="mc-page-header__icon" aria-label="设置" title="设置" onClick={onOpenSettings}><Settings size={16} /></button>
        <button type="button" className="mc-page-header__icon" aria-label="新建任务" title="新建任务" onClick={() => document.querySelector<HTMLTextAreaElement>('.mc-panel__dispatch textarea')?.focus()}><PenLine size={16} /></button>
        {recent.length > 0 ? (
          <div className="mc-recent">
            <button type="button" className="mc-page-header__icon" aria-label="最近任务" aria-expanded={recentOpen} onClick={() => setRecentOpen((v) => !v)}><MoreHorizontal size={16} /></button>
            {recentOpen ? (
              <div className="mc-recent__menu" role="menu" aria-label="最近任务">
                {recent.slice(0, 6).map((item) => (
                  <button type="button" role="menuitem" key={item.id} className="mc-recent__row" onClick={() => { setRecentOpen(false); onOpenDetail?.(item) }}>
                    <span className="mc-recent__label">{item.goal}</span><span className="mc-recent__time">{relativeTime(item.updated_at, now)}</span>
                  </button>
                ))}
              </div>
            ) : null}
          </div>
        ) : null}
      </div>
      {subtitle ? <span className="mc-page-header__subtitle" hidden>{subtitle}</span> : null}
    </header>
  )
}

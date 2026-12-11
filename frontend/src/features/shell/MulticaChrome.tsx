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
  Bell, Bot, CalendarClock, CircleUser, FolderKanban, Layers, ListTodo,
  Palette, Plus, Settings, SlidersHorizontal, StickyNote,
  SquarePen, ChevronDown, PanelRight, Search,
} from 'lucide-react'
import { uid } from '../../lib/ids'
import { submitWithReconciliation } from '../../lib/submissions'
import { KernelTransport } from '../../lib/transport'
import type { WorkItemDto } from '../../contracts/api'
import type { ConsoleDispatch, MissionViewControls } from '../../registry/types'
import type { MissionFilter } from '../../lib/missionCounts'
import type { MissionProjection } from '../mission/missionProjection'
import { MulticaCommentComposer } from '../mission/MulticaActivityFeed'
import { MagpieMark } from './MagpieMark'
import { requestGlobalDispatch } from '../mission/globalDispatch'

export type WorkViewKey = 'my_issues' | 'my_agents' | 'all_issues'
export const WORK_VIEW_KEYS: readonly WorkViewKey[] = ['my_issues', 'my_agents', 'all_issues']
/** packages/views/issue-views/builtin-views.tsx BUILTIN_VIEW_ICON (lucide equivalents). */
export const WORK_VIEW_META: Readonly<Record<WorkViewKey, { label: string; Icon: typeof Bot; filter: MissionFilter | null }>> = {
  my_issues: { label: '我的任务', Icon: CircleUser, filter: 'attention' },
  my_agents: { label: '我的智能体在做', Icon: Bot, filter: 'running' },
  all_issues: { label: '全部任务', Icon: ListTodo, filter: 'all' },
}

/** Orca rail DOM/geometry/click semantics, translated into Pivot's plain-CSS rail:
 * AppRail.tsx:332-429 (toolbar `flex min-h-0 flex-1 flex-col items-center justify-between
 * overflow-hidden pt-2 pb-1`, top/bottom groups `flex flex-col items-center gap-3.5`),
 * AppRailFrame.tsx:28-48 (w-10 = 40px, bg-worktree-sidebar, after: right hairline),
 * AppRailButton.tsx:7-8,65-75 (size-7 tile, icon 15 / stroke 1.75, aria-current='page',
 * data-app-rail-item, active/inactive/hover fills),
 * app-rail-layout.ts:5 (APP_RAIL_WIDTH = 40),
 * app-rail-navigation.ts:102-117 (activateListRailItem: re-click active toggles the list,
 * from elsewhere return to the list — Pivot's 工作 button is that return-to-work action).
 * Only three Pivot spaces (工作 / 聊天 / 自动化) are ported; Orca's login / Discord /
 * restart / GitHub / check-updates / menu, wordmark and destination overflow are NOT. */
const RAIL_SPACES = [
  { id: 'work', label: '工作', Icon: Layers },
  { id: 'chat', label: '聊天', Icon: Bell },
  { id: 'autopilots', label: '自动化', Icon: CalendarClock },
] as const

export interface AppRailProps {
  readonly onOpenSettings?: () => void
  /** User 20:22: the Magpie mark replaces the disabled 帮助 button in the footer.
   * Clicking it swaps the whole content area right of the rail to the official iframe. */
  readonly onOpenMagpie?: () => void
  /** While Magpie owns the content area, no space reads as the current page. */
  readonly magpieActive?: boolean
  /** Orca activateListRailItem-shaped: selecting 工作 returns from Magpie to the work area. */
  readonly onSelectSpace?: (id: 'work' | 'chat' | 'autopilots') => void
  readonly activeSpace?: 'work' | 'chat' | 'autopilots'
}

/** 40px icon-only rail, brand tile on top, Magpie + 设置 at the bottom. No Orca Tailwind:
 * the geometry/state recipes live in orca-left-rail.css under [data-orca-left-rail-host]. */
export function AppRail({
  onOpenSettings,
  onOpenMagpie,
  magpieActive,
  onSelectSpace,
  activeSpace = 'work',
}: AppRailProps) {
  return (
    <nav className="orca-rail" data-mc="app-rail" data-orca-left-rail-host data-kernel-status="离线 · 无真实数据" aria-label="应用导航">
      <div className="orca-rail__toolbar" role="toolbar" aria-orientation="vertical" aria-label="应用工具">
        <div className="orca-rail__group orca-rail__group--top">
          <div className="orca-rail__brand" data-rail-brand aria-hidden="true"><img className="orca-rail__brand-img" src="/pivot2/images/user-pivot-icon.png" alt="" /></div>
          {RAIL_SPACES.map(({ id, label, Icon }) => {
            const inert = id !== 'work'
            return (
              <button
                key={id}
                type="button"
                className="orca-rail__button"
                data-space={id}
                aria-label={label}
                title={inert ? `${label}（暂未接入）` : label}
                aria-current={!magpieActive && id === activeSpace ? 'page' : undefined}
                aria-disabled={inert || undefined}
                data-app-rail-item={id}
                onClick={() => onSelectSpace?.(id)}
              >
                <Icon size={15} strokeWidth={1.75} aria-hidden="true" />
              </button>
            )
          })}
        </div>
        <div className="orca-rail__group orca-rail__group--bottom mc-rail__footer">
          {/* User 20:22 · the disabled 帮助 button is now the Magpie trigger. It is NOT a
           * fourth space: the three tabs above stay 工作 / 聊天 / 自动化. */}
          <button
            type="button"
            className="orca-rail__button"
            data-rail-magpie
            aria-label="Magpie 官方工作台"
            title="Magpie 官方工作台"
            aria-current={magpieActive ? 'page' : undefined}
            data-active={magpieActive ? 'true' : undefined}
            data-app-rail-item="magpie"
            onClick={() => onOpenMagpie?.()}
          ><MagpieMark size={15} /></button>
          <button
            type="button"
            className="orca-rail__button"
            data-rail-settings
            aria-label="设置"
            title="设置"
            data-app-rail-item="settings"
            onClick={onOpenSettings}
          ><Settings size={15} strokeWidth={1.75} aria-hidden="true" /></button>
        </div>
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
  /** User 20:19 · the bottom composer is the SAME donor composer as the right drawer,
   * so it needs the same kernel send adapter (global Super Agent turn). */
  readonly onSendMessage?: (submission: Parameters<ConsoleDispatch['sendMessage']>[0]) => Promise<unknown>
  readonly now?: number
}

/** User 20:19 · same kernel submit adapter as GlobalSuperAgentDrawer.submit:
 * Multica's Leave-a-comment → dispatch.sendMessage with `task_ref: null`. */
function submitGlobalComment(onSendMessage: WorkPanelProps['onSendMessage'], text: string): Promise<unknown> | void {
  if (onSendMessage) return onSendMessage({ client_message_id: `sa62-${uid('msg')}`, text, task_ref: null, attachments: [] })
  const transport = new KernelTransport()
  return submitWithReconciliation(transport, { client_message_id: `sa62-${uid('msg')}`, text, task_ref: null, attachments: [] })
}

/** Orca-shaped expanded left sidebar chrome (only the chrome; Pivot kernel wiring stays):
 * sidebar/chrome/SidebarNav.tsx:101-138 (nav + 搜索 button),
 * sidebar/SidebarSectionHeader.tsx:56-118 (section headers + fold/actions),
 * sidebar/SidebarContentViewport.tsx:10-30 + sidebar/index.tsx:305-338 (scroll viewport),
 * sidebar/chrome/SidebarHeader.tsx:98-180 + SidebarBotsSplit.tsx:167-180 (Bots/Projects divider),
 * bots/SidebarBotsSection.tsx:244-305 + bots/BotSidebarNewMenu.tsx:45-53 (Bots header with +),
 * sidebar/worktree-list/listing/EmptyState.tsx:20-52 (未找到工作区). */
export function WorkPanel({
  items, counts, activeView, onSelectView, activeProjectId, onSelectProject,
  onOpenDetail, peekedId, mission, onSendMessage, now = Date.now(),
}: WorkPanelProps) {
  const [viewsOpen, setViewsOpen] = useState(true)
  const [projectsOpen, setProjectsOpen] = useState(true)
  const [botsOpen, setBotsOpen] = useState(true)
  const [expandedProject, setExpandedProject] = useState<string | null>(null)
  const projects = workProjects(items)
  const toggleProject = useCallback((id: string) => setExpandedProject((current) => current === id ? null : id), [])
  return (
    <aside className="mc-panel" data-mc="sidebar" data-state="expanded" aria-label="工作" data-orca-left-rail-host>
      {/* SidebarNav.tsx:101-138 · the search button opens Pivot's existing ⌘K command palette. */}
      <div className="orca-panel__nav" data-sidebar-navigation>
        <button type="button" className="orca-panel__search" aria-label="搜索" title="搜索" onClick={() => mission?.onOpenSearch?.()}>
          <Search size={16} strokeWidth={1.75} aria-hidden="true" />
          <span className="orca-panel__search-label">搜索</span>
        </button>
      </div>
      <div className="orca-panel__body mc-panel__body" data-mc="panel-body" data-sidebar-content-viewport>
        {/* SA-84 #9: the Inbox notification block is gone. */}
        {/* F2 · SidebarBotsSection.tsx:244-305 + SidebarBotsSplit.tsx:167-180：
         * Bots 分区标题行（SidebarSectionHeader 的 mt-2 h-8 px-2 gap-1.5、
         * 标题 pl-2 pr-0.5、actions gap-1 的 icon-xs + / Plus size-3），随后是
         * 贯穿整列的 border-b 分隔线（border-worktree-sidebar-section-divider）。
         * dfe00fd 把该行 mt-2 覆盖为 0、+ 按钮 disabled、divider 只跨内缩宽度。 */}
        <div className="orca-panel__bots" data-sidebar-bots-split>
          <div className="orca-panel__header" data-sidebar-section-header="bots">
            <div className="orca-panel__header-main" data-sidebar-section="bots">
              {/* SidebarSectionHeader.tsx:77-102 / sidebar-section-fold.tsx:58-80：
               * fold 按钮 absolute inset-0 覆盖整个标题格，data-sidebar-section-fold={sectionId}，
               * 后随 SidebarSectionFoldChevron 的 size-3 箭头（span size-5 rounded-md）。 */}
              <button type="button" className="orca-panel__fold" aria-label={botsOpen ? '收起 Bots' : '展开 Bots'} aria-expanded={botsOpen} data-sidebar-section-fold="bots" onClick={() => setBotsOpen((v) => !v)} />
              <span className="orca-panel__title" data-sidebar-section-title="bots">Bots</span>
              <span className="orca-panel__fold-chevron" aria-hidden="true"><ChevronDown size={12} /></span>
            </div>
            <button type="button" className="orca-panel__add" aria-label="新建 Bot" title="新建 Bot" disabled><Plus size={12} aria-hidden="true" /></button>
          </div>
          <div className="orca-panel__divider" data-sidebar-section-divider="bots" aria-hidden="true" />
          {/* SidebarBotsSplit.tsx:183-239：Bots/Projects 接缝的 resize handle。
           * role=separator / tabIndex=0 / aria-orientation=horizontal / aria-valuenow=88
           * （SIDEBAR_BOTS_MIN_HEIGHT），absolute inset-x-0 -bottom-1 h-2 cursor-row-resize，
           * 内层 1px divider 在 hover/focus 时换成 --worktree-sidebar-ring。 */}
          <div className="orca-panel__resize-handle" role="separator" tabIndex={0} aria-orientation="horizontal" aria-valuenow={88} aria-label="调整 Bots 与项目的高度" data-sidebar-bots-resize-handle>
            <span className="orca-panel__resize-line" aria-hidden="true" />
          </div>
        </div>

        {/* views-section.tsx: PanelSection Views + the three built-in rows. */}
        <section className="mc-section" aria-labelledby="mc-views-heading">
          <div className="orca-panel__header mc-section__head" data-sidebar-section-header="views">
            <div className="orca-panel__header-main" data-sidebar-section="views">
              <button type="button" className="orca-panel__fold" aria-label={viewsOpen ? '收起视图' : '展开视图'} aria-expanded={viewsOpen} aria-controls="mc-views-list" data-sidebar-section-fold="views" onClick={() => setViewsOpen((v) => !v)} />
              <h3 className="orca-panel__title" id="mc-views-heading" data-sidebar-section-title="views">视图</h3>
              <span className="orca-panel__fold-chevron" aria-hidden="true"><ChevronDown size={12} /></span>
            </div>
            <button type="button" className="mc-section__add" aria-label="新建视图" title="新建视图" disabled><Plus size={12} /></button>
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
            </ul>
          ) : null}
        </section>

        {/* work-tree.tsx ProjectsSection. EmptyState.tsx:20-52 · 未找到工作区 when no projects. */}
        {projects.length > 0 ? (
        <section className="mc-section" aria-labelledby="mc-projects-heading" data-sidebar-projects-list data-worktree-sidebar-container>
          <div className="orca-panel__header mc-section__head" data-sidebar-section-header="projects">
            <div className="orca-panel__header-main" data-sidebar-section="projects">
              <button type="button" className="orca-panel__fold" aria-label={projectsOpen ? '收起项目' : '展开项目'} aria-expanded={projectsOpen} aria-controls="mc-projects-list" data-sidebar-section-fold="projects" onClick={() => setProjectsOpen((v) => !v)} />
              <h3 className="orca-panel__title" id="mc-projects-heading" data-sidebar-section-title="projects">项目</h3>
              <span className="orca-panel__fold-chevron" aria-hidden="true"><ChevronDown size={12} /></span>
            </div>
            <button type="button" className="mc-section__add" aria-label="新建项目" title="新建项目" disabled><Plus size={12} /></button>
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
        ) : (
        /* FAIL-1 · WorktreeList.tsx:293-294 / EmptyState.tsx:20-52：
         * 只有项目列表为空（sectionRows.length === 0 || filtersHideAllRows）才渲染空态。
         * 外层 data-worktree-sidebar-container 是 `relative min-h-0 flex-1` 的列表容器
         * （VirtualizedWorktreeViewport.tsx:372-376 与 EmptyState.tsx:20-23 同形），
         * 内层是 `flex flex-col items-center gap-2 px-4 py-6 text-center text-[11px]
         * text-muted-foreground` 的「未找到工作区」文案。有项目时 Orca 无空态。 */
        <div className="orca-panel__workspace-list" data-worktree-sidebar-container>
          <div className="orca-panel__empty" data-sidebar-empty-state="workspaces">未找到工作区</div>
        </div>
        )}
      </div>
      {/* User 20:19 · the Work panel BOTTOM owns the input now, not the narrow rail.
       * Import-only reuse of the right drawer's MulticaCommentComposer (donor
       * CommentInput, same attach/send/focus behavior); no rail-only mini input. */}
      <footer className="mc-panel__footer" data-mc="work-panel-composer">
        <MulticaCommentComposer
          issueId="global"
          onSubmit={(text) => submitGlobalComment(onSendMessage, text)}
        />
      </footer>
      {/* SA-44 · Reserved fixed tab shell (视图 / 项目): no conversation input here. */}
      {mission?.onOpenSettingsPane ? <span className="mc-panel__kernel-hook" data-work-panel-settings-hook hidden /> : null}
    </aside>
  )
}

export interface PageHeaderProps {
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
  const statusText = !connected ? '离线 · 无真实数据' : paused ? '已暂停接收' : `在线 · ${onlineWorkers} worker`
  return (
    <header className="mc-page-header" data-mc="page-header" ref={hostRef}>
      <button type="button" className="mc-page-header__title" aria-expanded="true" title={title}>
        <ListTodo size={16} aria-hidden="true" /><span>{title}</span><ChevronDown size={12} aria-hidden="true" />
      </button>
      <button type="button" className="mc-page-header__icon" aria-label="筛选" title="筛选" aria-expanded={filterOpen} onClick={() => { setFilterOpen((open) => !open); setDisplayOpen(false) }}><SlidersHorizontal size={14} /></button>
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
            <div className="mc-display__row"><span>全部</span><span className="mc-display__num">{counts.all}</span></div>
            <div className="mc-display__row"><span>待你处理</span><span className="mc-display__num">{counts.attention}</span></div>
            <div className="mc-display__row"><span>进行中</span><span className="mc-display__num">{counts.running}</span></div>
            <div className="mc-display__row"><span>已收尾的任务</span><span className="mc-display__num">{counts.completed}</span></div>
            <div className="mc-display__row"><span>已归档</span><span className="mc-display__num">{counts.archived}</span></div>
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

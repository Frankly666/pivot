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
  Bot, CircleUser, FolderKanban, LayoutPanelLeft, ListTodo,
  MessageSquare, Palette, Plus, Settings, SlidersHorizontal, StickyNote,
  SquarePen, Zap, ChevronDown, PanelRight,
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

/** Multica rail space order (RAIL_SPACES). User 19:44: the rail keeps only 工作 / 聊天 / 自动化 —
 * 收件箱 (with its badge) and 团队 are gone. */
const RAIL_SPACES = [
  { id: 'work', label: '工作', Icon: LayoutPanelLeft },
  { id: 'chat', label: '聊天', Icon: MessageSquare },
  { id: 'autopilots', label: '自动化', Icon: Zap },
] as const

export interface AppRailProps {
  readonly onOpenSettings?: () => void
  /** User 20:22: the Magpie mark replaces the disabled 帮助 button in the footer.
   * Clicking it swaps the whole content area right of the rail to the official iframe. */
  readonly onOpenMagpie?: () => void
  /** User Magpie quote: clicking 工作 returns to the work area (no extra exit button). */
  readonly onSelectWork?: () => void
  /** AppShell's single mutually exclusive main view; drives the current-item highlight. */
  readonly mainView?: 'board' | 'settings' | 'worker' | 'magpie'
}

/** app-rail.tsx: 56px column, 48px space links, footer.
 * SA-84 #4: no MC avatar in the footer. User 19:44: the rail shows only 工作 / 聊天 / 自动化 —
 * no workspace letter, no search button, no 收件箱 / 团队. User 20:19: no compose input here.
 * ui-logo-1458: the approved user P icon in its own light rounded-square base sits
 * ABOVE the three spaces (not a button, no Magpie behavior). Its 34px geometry
 * follows Multica's rail-workspaces.tsx:174-183 / app-rail.tsx and the local
 * .mc-rail__workspace token, but the class is mc-rail__brand (that old letter
 * tile was removed by user 19:44 and must not come back). */
export function AppRail({ onOpenSettings, onOpenMagpie, onSelectWork, mainView = 'board' }: AppRailProps) {
  const magpieActive = mainView === 'magpie'
  return (
    <nav className="mc-rail" data-mc="app-rail" aria-label="应用导航" data-kernel-status="离线 · 无真实数据">
      <div className="mc-rail__brand" data-rail-brand aria-label="Pivot" title="Pivot">
        <img src={`${import.meta.env.BASE_URL}images/user-pivot-icon.png`} alt="Pivot" width={34} height={34} />
      </div>
      <ul className="mc-rail__spaces">
        {RAIL_SPACES.map(({ id, label, Icon }) => {
          const inert = id !== 'work'
          return (
            <li key={id}>
              <button
                type="button"
                className="mc-rail__space"
                data-space={id}
                aria-current={id === 'work' && !magpieActive ? 'page' : undefined}
                aria-label={label}
                aria-disabled={inert || undefined}
                title={inert ? `${label}（暂未接入）` : label}
                onClick={id === 'work' && !inert ? () => onSelectWork?.() : undefined}
              >
                {/* User 14:20 · smaller space glyph: Multica's own `size-4` (16px),
                 * the icon size of its nav rows and panel icons
                 * (panel-nav.tsx:371 `[&_svg:not([class*='size-'])]:size-4`,
                 * mock-kit.tsx:311, views-section.tsx:485), instead of
                 * RailSpaceLink's `size-5` (20px, app-rail.tsx:249).
                 * The size-12 button, the label and the footer are untouched. */}
                <Icon size={16} aria-hidden="true" />
                <span className="mc-rail__space-label">{label}</span>
              </button>
            </li>
          )
        })}
      </ul>
      <nav className="topbar__nav" aria-label="总控台入口" hidden />
      <div className="mc-rail__footer">
        {/* User 20:22 · the disabled 帮助 button is now the Magpie trigger. It is NOT a
         * fourth space: the three tabs above stay 工作 / 聊天 / 自动化. */}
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
        <button type="button" className="mc-rail__icon" data-rail-settings aria-label="设置" title="设置" onClick={onOpenSettings}><Settings size={18} /></button>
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

/** work-panel.tsx + space-panel.tsx: 280px panel, h-12 header, Inbox / 视图 / 项目, bottom dispatch. */
export function WorkPanel({
  items, counts, activeView, onSelectView, activeProjectId, onSelectProject,
  onOpenDetail, peekedId, mission, onSendMessage, now = Date.now(),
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
            </ul>
          ) : null}
        </section>

        {/* work-tree.tsx ProjectsSection. SA-84 #9: an empty 项目 block is not rendered at all. */}
        {projects.length > 0 ? (
        <section className="mc-section" aria-labelledby="mc-projects-heading">
          <div className="mc-section__head">
            <button type="button" className="mc-section__toggle" aria-expanded={projectsOpen} aria-controls="mc-projects-list" onClick={() => setProjectsOpen((v) => !v)}><ChevronDown size={14} className={projectsOpen ? 'is-open' : ''} aria-hidden="true" /><h3 id="mc-projects-heading">项目</h3></button>
            <button type="button" className="mc-section__add" aria-label="新建项目" title="新建项目" disabled><Plus size={14} /></button>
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
        ) : null}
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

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
  Bot, CircleHelp, CircleUser, FolderKanban, Inbox, LayoutPanelLeft, ListTodo,
  MessageSquare, Palette, Plus, Search, Settings, SlidersHorizontal, StickyNote,
  SquarePen, Users, Zap, ChevronDown, PanelRight,
} from 'lucide-react'
import type { WorkItemDto } from '../../contracts/api'
import type { MissionViewControls } from '../../registry/types'
import type { MissionFilter } from '../../lib/missionCounts'
import type { MissionProjection } from '../mission/missionProjection'
import { requestGlobalDispatch } from '../mission/globalDispatch'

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
  readonly onSearch?: () => void
  readonly onDispatchFocus?: () => void
  readonly attentionCount?: number
}

/** app-rail.tsx: 56px column, 34px workspace tile, two 36px icon actions, 48px space links, footer.
 * SA-84 #4: no MC avatar in the footer; #12: the workspace letter is not a Magpie trigger. */
export function AppRail({ onOpenSettings, onSearch, onDispatchFocus, attentionCount = 0 }: AppRailProps) {
  const [draft, setDraft] = useState('')
  /* SA-84 #2 · the rail's compose entry is a real input: type here, then Enter (or the SquarePen)
   * opens the right drawer through the existing requestGlobalDispatch path and hands the typed
   * text to the drawer's composer. An empty submit only opens the drawer (onDispatchFocus). */
  const submit = () => {
    const text = draft.trim()
    setDraft('')
    if (text) requestGlobalDispatch(text)
    else onDispatchFocus?.()
  }
  return (
    <nav className="mc-rail" data-mc="app-rail" aria-label="应用导航" data-kernel-status="离线 · 无真实数据">
      {/* SA-84 #12: the workspace letter is an identity mark only — it never opens Magpie. */}
      <span className="mc-rail__workspace" data-mc="rail-workspace" aria-label="工作区：Pivot" title="Pivot 工作区">A</span>
      <div className="mc-rail__actions">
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
        {/* SA-84 #2 · rail compose in the old MC avatar slot: a focusable, typeable textarea.
         * Click it, type, Enter → the right drawer opens with the text in its composer. */}
        <div className="mc-rail__compose" data-mc="rail-compose" data-action="new-issue">
          <textarea
            className="mc-rail__compose-input"
            data-slot="input"
            rows={3}
            value={draft}
            placeholder="输入…"
            aria-label="新建任务 / 对话输入"
            title="直接打字；回车在右侧对话中继续"
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={(event) => {
              if (event.nativeEvent.isComposing) return
              if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); submit() }
            }}
          />
          <button type="button" className="mc-rail__icon" aria-label="在右侧对话中继续" title="在右侧对话中继续（回车）" onClick={submit}><SquarePen size={18} /></button>
        </div>
        <button type="button" className="mc-rail__icon" aria-label="帮助" title="帮助" disabled><CircleHelp size={18} /></button>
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
  readonly now?: number
}

/** work-panel.tsx + space-panel.tsx: 280px panel, h-12 header, Inbox / 视图 / 项目, bottom dispatch. */
export function WorkPanel({
  items, counts, activeView, onSelectView, activeProjectId, onSelectProject,
  onOpenDetail, peekedId, mission, now = Date.now(),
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
  /** SA-84 #5 · main-brain model as ONE select in this header. `modelOptions` are the verified
   * catalog ids; the saved model is always kept in the list even when the catalog is not verified. */
  readonly model?: string | null
  readonly modelOptions?: readonly string[]
  readonly onChangeModel?: (model: string) => void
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
  model = null, modelOptions = [], onChangeModel,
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
      {/* SA-84 #5 · the main-brain model is ONE plain select here (select.tsx SelectTrigger recipe,
       * size=sm); choosing an option saves it through the kernel. Only verified catalog ids can be
       * chosen; the saved model stays in the list even when the catalog is not verified. */}
      <label className="mc-page-header__model" data-mc="main-brain-model">
        <select
          className="mc-page-header__model-select"
          data-slot="select-trigger"
          data-size="sm"
          aria-label="主脑模型"
          title="主脑模型（下一条消息生效）"
          value={model ?? ''}
          disabled={modelOptions.length === 0}
          onChange={(event) => { if (event.target.value) onChangeModel?.(event.target.value) }}
        >
          {!model ? <option value="">未选择模型</option> : null}
          {model && !modelOptions.includes(model) ? <option value={model}>{model}</option> : null}
          {modelOptions.map((id) => <option key={id} value={id}>{id}</option>)}
        </select>
        <ChevronDown size={16} aria-hidden="true" className="mc-page-header__model-chevron" />
      </label>
      {/* view-header.tsx right cluster: exactly two icon buttons (Display + New). */}
      <div className="mc-page-header__tools">
        <button type="button" className="mc-page-header__icon" data-mc="display-trigger" aria-label="显示选项" title="显示选项" aria-expanded={displayOpen} onClick={() => { setDisplayOpen((open) => !open); setFilterOpen(false) }}><PanelRight size={16} /></button>
        <button type="button" className="mc-page-header__icon" aria-label="新建任务" title="新建任务" onClick={requestGlobalDispatch}><SquarePen size={16} /></button>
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
            {/* SA-84 #5: the 工作台 entry is gone — the model lives in the header select. */}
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

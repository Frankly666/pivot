import { memo, useCallback, useRef, useState } from 'react'
import { ChevronDown, FolderKanban, PanelLeftClose, Search, X } from 'lucide-react'
import type { WorkItemDto } from '../../contracts/api'
import type { ConsoleDispatch, MissionViewControls } from '../../registry/types'
import type { MissionFilter } from '../../lib/missionCounts'
import type { MissionProjection } from '../mission/missionProjection'
import { keepDialogFocus } from '../../ui/keepDialogFocus'
import { useVerticalScrollFade, VerticalScrollCue } from '../../ui/overflowCraft'
import { QuickDispatch } from '../mission/QuickDispatch'
import { requestGlobalDispatch } from '../mission/globalDispatch'
import { searchShortcutLabel } from './shellModel'
import { workProjects } from './workProjects'
import { WORK_VIEW_KEYS, WORK_VIEW_META, type WorkViewKey } from './multicaChromeTypes'
import { WorkOptions, type WorkOptionsProps } from './MulticaChromeWorkOptions'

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
  const bodyRef = useRef<HTMLDivElement>(null)
  const bodyFade = useVerticalScrollFade(bodyRef, [items.length, projects.length, viewsOpen, projectsOpen, expandedProject])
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
      <div ref={bodyFade.ref} className="mc-panel__body p2-scroll-fade-v" data-mc="panel-body" {...bodyFade.dataAttrs}>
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
      <VerticalScrollCue {...bodyFade} className="mc-panel__scroll-cue" />
      {onSendMessage && <footer className="mc-panel__footer">
        <QuickDispatch connected={!!connected} initialLoading={initialLoading} send={onSendMessage}
          onExpand={onOpenDispatch} onSent={() => { onCloseMobile?.(); requestGlobalDispatch() }} />
      </footer>}
      {mission?.onOpenSettingsPane ? <span className="mc-panel__kernel-hook" data-work-panel-settings-hook hidden /> : null}
      </div>
    </aside>
  )
})

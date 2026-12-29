import { useEffect, useRef, useState } from 'react'
import { Check, ChevronDown, LayoutGrid, PanelLeft, Search } from 'lucide-react'
import type { MissionFilter } from '../../lib/missionCounts'
import { usePopupRef, useViewTitle } from '../../ui/usePopupMotion'
import { searchShortcutLabel } from './shellModel'
import { summarizeWorkers, workerReadinessDetail, workerReadinessLabel, workerReadinessTone } from './DesktopStatusBar'
import { WORK_VIEW_KEYS, WORK_VIEW_META, type WorkViewKey } from './multicaChromeTypes'
import { WorkOptions, type WorkOptionsProps } from './MulticaChromeWorkOptions'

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

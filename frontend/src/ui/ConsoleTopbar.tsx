/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-ui__ConsoleTopbar.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:616 (data-act="stream-bottom")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
/** Console topbar: brand, live pill (pulse popover), filter pills, search, notes, Magpie, theme, settings. */

import { useEffect, useRef, useState, type CSSProperties, type RefObject } from 'react'
import type { PluginCatalogDto } from '../contracts/api'
import type { ConsoleState } from '../lib/store'
import { MISSION_FILTERS, type MissionFilter } from '../lib/missionCounts'
import type { ThemeMode } from '../lib/prefs'
import { accessLabel } from '../lib/labels'
import { ChevronDownGlyph, MoreGlyph, NoteGlyph, PaletteGlyph, PivotMark, SearchGlyph, SettingsGlyph } from './primitives'

const ACTIVE_WINDOW_MS = 10 * 60 * 1000
const PULSE_ROWS: readonly { readonly id: MissionFilter; readonly label: string }[] = [
  { id: 'attention', label: '待拍板' },
  { id: 'running', label: '进行中' },
  { id: 'completed', label: '已完成' },
]

/** Workers that are usable and heartbeat-seen within the last 10 minutes. */
export function activeWorkerCount(workers: ConsoleState['workers'], now: number): number {
  return workers.filter((w) => !w.revoked && !w.paused && w.last_seen_at !== null && now - new Date(w.last_seen_at).getTime() <= ACTIVE_WINDOW_MS).length
}

export interface ConsoleTopbarProps {
  readonly connected: boolean
  readonly paused: boolean
  readonly onlineWorkers: number
  readonly workerTotal: number
  readonly plugins: readonly PluginCatalogDto[]
  readonly filter: MissionFilter
  readonly counts: Readonly<Record<MissionFilter, number>>
  readonly searchQuery: string
  readonly notesOpen: boolean
  readonly notesText: string
  readonly theme?: ThemeMode
  readonly onSelectFilter: (filter: MissionFilter) => void
  readonly onSearchChange: (query: string) => void
  readonly onToggleNotes: () => void
  readonly onNotesTextChange: (text: string) => void
  readonly onSendNotesToComposer: (text: string) => void
  readonly onTogglePause: () => void
  /** Legacy prop name: opens settings at the appearance pane. */
  readonly onToggleTheme: () => void
  readonly onOpenWorkbench: () => void
  readonly onOpenSettings: () => void
  readonly onBrandClick: () => void
  readonly workbenchTriggerRef?: RefObject<HTMLButtonElement | null>
}

export function ConsoleTopbar({
  connected,
  paused,
  onlineWorkers,
  workerTotal,
  plugins,
  filter,
  counts,
  searchQuery,
  notesOpen,
  notesText,
  onSelectFilter,
  onSearchChange,
  onToggleNotes,
  onNotesTextChange,
  onSendNotesToComposer,
  onTogglePause,
  onToggleTheme,
  onOpenWorkbench,
  onOpenSettings,
  onBrandClick,
  workbenchTriggerRef,
}: ConsoleTopbarProps) {
  const searchRef = useRef<HTMLInputElement>(null)
  const [pulseOpen, setPulseOpen] = useState(false)
  const [moreOpen, setMoreOpen] = useState(false)

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        if (document.querySelector('[aria-modal="true"]')) return
        event.preventDefault()
        searchRef.current?.focus()
      }
      if (event.key === 'Escape') {
        setPulseOpen(false)
        setMoreOpen(false)
        if (document.activeElement === searchRef.current) { onSearchChange(''); searchRef.current?.blur() }
        if (notesOpen) onToggleNotes()
      }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [notesOpen, onToggleNotes])

  const statusText = !connected ? '离线 · 无真实数据' : paused ? '已暂停接收' : `在线 · ${onlineWorkers} 执行机`
  const dotState = !connected ? 'archived' : paused ? 'attention' : 'done'
  const pulseState = !connected ? '离线' : paused ? '已暂停' : '运行中'

  return (
    <header className="topbar">
      <div className="topbar__left">
        <button type="button" className="brand" onClick={onBrandClick} aria-label="Pivot 总控台">
          <PivotMark />
          <span>Pivot</span>
        </button>
        <div className="pop-host">
          <button type="button" className="status-pill" aria-expanded={pulseOpen} aria-label="任务脉搏" title={statusText} onClick={() => setPulseOpen((open) => !open)}>
            <span className="dot" data-state={dotState} aria-hidden="true" />
            <span>{statusText}</span>
            <ChevronDownGlyph />
          </button>
          {pulseOpen ? (
            <div className="pop pop--left" role="dialog" aria-label="任务脉搏">
              <div className="pop__head"><span>任务脉搏</span><em>{pulseState}</em></div>
              {PULSE_ROWS.map((row) => (
                <button key={row.id} type="button" className="pop__row" aria-pressed={filter === row.id} onClick={() => { onSelectFilter(filter === row.id ? 'all' : row.id); setPulseOpen(false) }}>
                  <span className="dot" data-state={row.id === 'completed' ? 'done' : row.id} aria-hidden="true" />
                  <span>{row.label}</span>
                  <span className="num">{counts[row.id]}</span>
                </button>
              ))}
              <div className="pop__foot"><span>活跃节点</span><span>{connected ? `${onlineWorkers} / ${workerTotal} 在线` : '未连接'}</span></div>
              <div className="pop__foot">
                <span>接收新任务</span>
                <button type="button" className="pivot-btn" disabled={!connected} onClick={onTogglePause}>{paused ? '恢复' : '暂停'}</button>
              </div>
              <div className="pop__foot pop__foot--stack">
                <span>已接入插件</span>
                {plugins.map((plugin) => (
                  <span key={plugin.name} className="pop__plugin"><span>{plugin.name}</span><span>{accessLabel(plugin.access)}</span></span>
                ))}
              </div>
            </div>
          ) : null}
        </div>
      </div>

      <div className="filters" role="tablist" aria-label="按状态筛选" style={{ '--filter-cols': MISSION_FILTERS.length } as CSSProperties}>
        {MISSION_FILTERS.map((entry) => (
          <button
            key={entry.id}
            type="button"
            role="tab"
            className="filter"
            aria-selected={filter === entry.id}
            onClick={() => onSelectFilter(entry.id)}
          >
            <span>{entry.label}</span>
            <span className="filter__count">{counts[entry.id]}</span>
          </button>
        ))}
      </div>

      <div className="topbar__right">
        <label className="topbar-search">
          <SearchGlyph />
          <input
            ref={searchRef}
            type="search"
            value={searchQuery}
            placeholder="搜索任务或关键字… (⌘K)"
            aria-label="搜索任务"
            onChange={(event) => onSearchChange(event.target.value)}
          />
        </label>
        <div className="pop-host">
          <button type="button" className="icon-btn" aria-label="随手便签" aria-expanded={notesOpen} onClick={onToggleNotes}>
            <NoteGlyph />
          </button>
          {notesOpen ? (
            <div className="pop pop--wide" role="dialog" aria-label="随手便签">
              <div className="pop__head"><span>随手便签</span><em>内存暂存</em></div>
              <textarea className="pop__pad" value={notesText} placeholder="记下临时想法或任务要点…" onChange={(event) => onNotesTextChange(event.target.value)} />
              <div className="pop__actions">
                <button type="button" className="pivot-btn is-primary" disabled={!notesText.trim()} onClick={() => onSendNotesToComposer(notesText.trim())}>送入输入框</button>
              </div>
            </div>
          ) : null}
        </div>
        <button ref={workbenchTriggerRef} type="button" className="icon-btn icon-btn--text workbench-trigger" aria-label="Magpie 工作台" onClick={onOpenWorkbench}>
          <span>Magpie 工作台</span>
        </button>
        <button type="button" className="icon-btn" aria-label="外观" title="外观" onClick={onToggleTheme}>
          <PaletteGlyph />
        </button>
        <button type="button" className="icon-btn" aria-label="设置" title="设置" onClick={onOpenSettings}>
          <SettingsGlyph />
        </button>
        {/* Narrow screens hide the text trigger; the overflow menu keeps the workbench reachable. */}
        <div className="pop-host topbar-more">
          <button type="button" className="icon-btn" aria-label="更多" title="更多" aria-expanded={moreOpen} onClick={() => setMoreOpen((open) => !open)}>
            <MoreGlyph />
          </button>
          {moreOpen ? (
            <div className="pop pop--menu" role="menu" aria-label="更多">
              <button type="button" role="menuitem" className="pop__row" onClick={() => { setMoreOpen(false); onOpenWorkbench() }}>Magpie 工作台</button>
            </div>
          ) : null}
        </div>
      </div>
    </header>
  )
}

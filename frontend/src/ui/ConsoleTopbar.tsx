/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-ui__ConsoleTopbar.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:616 (data-act="stream-bottom")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
/** spec-lib-25-kanban quiet 48px topbar: PivotMark + wordmark + status pill + optional motto.
 * Filter pills, search and the unlabeled icon stack moved to / were removed from here.
 */

import { useState } from 'react'
import type { PluginCatalogDto } from '../contracts/api'
import type { ConsoleState } from '../lib/store'
import type { MissionFilter } from '../lib/missionCounts'
import { accessLabel } from '../lib/labels'
import { ChevronDownGlyph, PivotMark } from './primitives'

const ACTIVE_WINDOW_MS = 10 * 60 * 1000
/** Neutral readouts (not filters): no status-selection vocabulary in the quiet topbar. */
const PULSE_ROWS: readonly { readonly id: MissionFilter; readonly label: string }[] = [
  { id: 'attention', label: '等待决定' },
  { id: 'running', label: '执行中的任务' },
  { id: 'completed', label: '已收尾的任务' },
]
export const TOPBAR_MOTTO = '把注意力，留给重要的决定'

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
  readonly counts: Readonly<Record<MissionFilter, number>>
  /** Legacy no-op props accepted from older callers (no filter/search UI in the quiet topbar). */
  readonly filter?: MissionFilter
  readonly searchQuery?: string
  readonly notesOpen?: boolean
  readonly notesText?: string
  readonly theme?: string
  readonly onSelectFilter?: (filter: MissionFilter) => void
  readonly onSearchChange?: (query: string) => void
  readonly onToggleNotes?: () => void
  readonly onNotesTextChange?: (text: string) => void
  readonly onSendNotesToComposer?: (text: string) => void
  readonly onToggleTheme?: () => void
  readonly onOpenWorkbench?: () => void
  readonly onOpenSettings?: () => void
  readonly onTogglePause: () => void
  readonly onBrandClick: () => void
}

export function ConsoleTopbar({
  connected, paused, onlineWorkers, workerTotal, plugins, counts, onTogglePause, onBrandClick,
}: ConsoleTopbarProps) {
  const [pulseOpen, setPulseOpen] = useState(false)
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
                <div key={row.id} className="pop__row" aria-label={row.label}>
                  <span className="dot" data-state={row.id === 'completed' ? 'done' : row.id} aria-hidden="true" />
                  <span>{row.label}</span>
                  <span className="num">{counts[row.id]}</span>
                </div>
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
        <span className="topbar__motto">{TOPBAR_MOTTO}</span>
      </div>
      <div className="topbar__right" />
    </header>
  )
}

/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-ui__ConsoleTopbar.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:616 (data-act="stream-bottom")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
/** Quiet 48px topbar: brand + status pill left; 便签/工作台/外观/设置 pinned far right
 * (.topbar__right). SA-23 kept the four entries left after the status pill — user reject moved them right.
 * SA-42 D: this legacy topbar is not mounted in the Multica shell; the status pulse and
 * the four entries live in the PageHeader display popover, search in the rail palette.
 */

import { useEffect, useState } from 'react'
import { LayoutPanelLeft, Palette, Settings, StickyNote } from 'lucide-react'
import type { PluginCatalogDto } from '../contracts/api'
import type { ConsoleState } from '../lib/store'
import type { MissionFilter } from '../lib/missionCounts'
import { accessLabel } from '../lib/labels'
import { Button, ChevronDownGlyph, PivotMark } from './primitives'
import { isPlainEnterSubmit } from '../features/mission/keyboardIntent'

const ACTIVE_WINDOW_MS = 10 * 60 * 1000
/** Neutral readouts (not filters): no status-selection vocabulary in the quiet topbar. */
const PULSE_ROWS: readonly { readonly id: MissionFilter; readonly label: string }[] = [
  { id: 'attention', label: '等待决定' },
  { id: 'running', label: '执行中的任务' },
  { id: 'completed', label: '已收尾的任务' },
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
  readonly counts: Readonly<Record<MissionFilter, number>>
  /** Legacy no-op props accepted from older callers (no filter UI in the quiet topbar). */
  readonly filter?: MissionFilter
  readonly theme?: string
  readonly onSelectFilter?: (filter: MissionFilter) => void
  readonly onToggleTheme?: () => void
  readonly searchQuery?: string
  readonly onSearchChange?: (query: string) => void
  readonly notesOpen?: boolean
  readonly notesText?: string
  readonly onToggleNotes?: () => void
  readonly onNotesTextChange?: (text: string) => void
  readonly onSendNotesToComposer?: (text: string) => void
  readonly onOpenWorkbench?: () => void
  readonly onOpenAppearance?: () => void
  readonly onOpenSettings?: () => void
  readonly onTogglePause: () => void
  readonly onBrandClick: () => void
}

export function ConsoleTopbar({
  connected, paused, onlineWorkers, workerTotal, plugins, counts,
  notesOpen = false, notesText = '',
  onToggleNotes, onNotesTextChange, onSendNotesToComposer,
  onOpenWorkbench, onOpenAppearance, onOpenSettings,
  onTogglePause, onBrandClick,
}: ConsoleTopbarProps) {
  const [pulseOpen, setPulseOpen] = useState(false)
  const statusText = !connected ? '离线 · 无真实数据' : paused ? '已暂停接收' : `在线 · ${onlineWorkers} worker`
  const dotState = !connected ? 'archived' : paused ? 'attention' : 'done'
  const pulseState = !connected ? '离线' : paused ? '已暂停' : '运行中'
  // Esc closes the notes popover (⌘K opens the rail search palette).
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && notesOpen) onToggleNotes?.()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [notesOpen, onToggleNotes])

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
      </div>

      <div className="topbar__right">
        <nav className="topbar__nav" aria-label="总控台入口">
          <div className="pop-host">
            <button type="button" className={`tool${notesOpen ? ' is-on' : ''}`} aria-label="便签" aria-expanded={notesOpen} title="便签" onClick={onToggleNotes}>
              <StickyNote size={15} aria-hidden="true" /><span className="tool__word">便签</span>
            </button>
            {notesOpen ? (
              <div className="pop pop--wide" role="dialog" aria-label="随手便签">
                <div className="pop__head"><span>随手便签</span><em>内存暂存</em></div>
                <textarea className="pop__pad" value={notesText} placeholder="记下临时想法或任务要点…"
                  title="Enter 送入输入框 · Shift+Enter 换行" aria-keyshortcuts="Enter"
                  onChange={(event) => onNotesTextChange?.(event.target.value)}
                  onKeyDown={(event) => {
                    if (!isPlainEnterSubmit({
                      key: event.key,
                      shiftKey: event.shiftKey,
                      repeat: event.repeat,
                      isComposing: event.nativeEvent.isComposing,
                      keyCode: event.keyCode || event.nativeEvent.keyCode,
                    })) return
                    if (!notesText.trim()) return
                    event.preventDefault()
                    onSendNotesToComposer?.(notesText.trim())
                  }} />
                <div className="pop__actions">
                  <Button tone="primary" disabled={!notesText.trim()} onClick={() => onSendNotesToComposer?.(notesText.trim())}>送入输入框</Button>
                </div>
              </div>
            ) : null}
          </div>
          <button type="button" className="tool" aria-label="工作台" title="工作台" onClick={onOpenWorkbench}>
            <LayoutPanelLeft size={15} aria-hidden="true" /><span className="tool__word">工作台</span>
          </button>
          <button type="button" className="tool" aria-label="外观" title="外观" onClick={onOpenAppearance}>
            <Palette size={15} aria-hidden="true" /><span className="tool__word">外观</span>
          </button>
          <button type="button" className="tool" aria-label="设置" title="设置" onClick={onOpenSettings}>
            <Settings size={15} aria-hidden="true" /><span className="tool__word">设置</span>
          </button>
        </nav>
      </div>
    </header>
  )
}

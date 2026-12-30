import { useEffect, useId, useRef, useState } from 'react'
import { Ellipsis, StickyNote } from 'lucide-react'
import { usePopupRef } from '../../ui/usePopupMotion'
import { isPlainEnterSubmit } from '../mission/keyboardIntent'
import { summarizeWorkers, workerReadinessDetail, workerReadinessLabel, workerReadinessTone } from './DesktopStatusBar'

export interface WorkOptionsProps {
  readonly connected: boolean
  readonly initialLoading?: boolean
  readonly paused: boolean
  readonly onlineWorkers: number
  readonly workerTotal: number
  readonly workerHeartbeat?: number
  readonly notesOpen?: boolean
  readonly notesText?: string
  readonly onToggleNotes?: () => void
  readonly onNotesTextChange?: (text: string) => void
  readonly onSendNotesToComposer?: (text: string) => void
  readonly onTogglePause?: () => void
  readonly onOpenExecutors?: () => void
}

/** Shared between the visible Work heading and the compact board header. */
export function WorkOptions({
  connected, initialLoading, paused, onlineWorkers, workerTotal, workerHeartbeat, notesOpen, notesText = '',
  onToggleNotes, onNotesTextChange, onSendNotesToComposer, onTogglePause, onOpenExecutors,
}: WorkOptionsProps) {
  const [open, setOpen] = useState(false)
  const hostRef = useRef<HTMLDivElement>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)
  const menuId = useId()
  const workPopup = usePopupRef(triggerRef)
  const summary = summarizeWorkers(onlineWorkers, workerTotal, workerHeartbeat)
  const workerLabel = workerReadinessLabel(summary)
  const workerTone = workerReadinessTone(summary)
  const workerDetail = workerReadinessDetail(summary)
  const workerNote = summary.heartbeat === undefined
    ? '有节点尚未就绪'
    : summary.heartbeat > 0 ? '有节点上报但未就绪' : '节点未上报心跳'
  useEffect(() => {
    if (!open) return
    const outside = (event: PointerEvent) => {
      if (event.target instanceof Node && !hostRef.current?.contains(event.target)) setOpen(false)
    }
    const escape = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || event.isComposing || event.defaultPrevented) return
      event.preventDefault()
      event.stopPropagation()
      setOpen(false)
      triggerRef.current?.focus({ preventScroll: true })
    }
    document.addEventListener('pointerdown', outside)
    document.addEventListener('keydown', escape)
    return () => {
      document.removeEventListener('pointerdown', outside)
      document.removeEventListener('keydown', escape)
    }
  }, [open])
  return (
    <div className="mc-work-options" ref={hostRef}>
      <button type="button" className="mc-page-header__icon" data-work-options
        ref={triggerRef} aria-label="工作选项" title="工作选项" aria-haspopup="dialog"
        aria-expanded={open} aria-controls={open ? menuId : undefined} onClick={() => setOpen(!open)}>
        <Ellipsis size={17} aria-hidden="true" />
      </button>
      {open && <div ref={workPopup} className="mc-display" data-mc="work-options" id={menuId} role="dialog" aria-label="工作选项">
        <div className="mc-display__section">
          <div className="mc-display__foot">
            <span>活跃节点</span>
            <span className="mc-display__status" data-tone={workerTone} title={workerDetail}>
              {initialLoading ? '读取中' : connected ? workerLabel : '未连接'}
            </span>
          </div>
          {connected && !initialLoading && summary.known && summary.ready < summary.total ? (
            <div className="mc-display__note" data-tone={workerTone} title={workerDetail}>
              <span>{workerNote}</span>
              {onOpenExecutors && <button type="button" className="mc-display__link" onClick={() => { setOpen(false); onOpenExecutors() }}>查看</button>}
            </div>
          ) : null}
          <div className="mc-display__foot"><span>接收新任务</span>
            <button type="button" className="mc-display__btn" disabled={!connected || !onTogglePause}
              aria-pressed={paused} aria-label={paused ? '恢复接收新任务' : '暂停接收新任务'} onClick={onTogglePause}>{paused ? '恢复' : '暂停'}</button>
          </div>
          <button type="button" className="mc-display__action" aria-expanded={!!notesOpen} onClick={onToggleNotes}>
            <StickyNote size={15} aria-hidden="true" /><span>便签</span>
          </button>
          {notesOpen && <div className="mc-display__notes">
            <textarea className="mc-display__pad" aria-label="便签内容" value={notesText} placeholder="记下临时想法或任务要点…"
              title="Enter 送入输入框 · Shift+Enter 换行" aria-keyshortcuts="Enter"
              onChange={event => onNotesTextChange?.(event.target.value)}
              onKeyDown={event => {
                if (!isPlainEnterSubmit({
                  key: event.key,
                  shiftKey: event.shiftKey,
                  repeat: event.repeat,
                  isComposing: event.nativeEvent.isComposing,
                  keyCode: event.keyCode || event.nativeEvent.keyCode,
                })) return
                if (!notesText.trim()) return
                event.preventDefault()
                setOpen(false)
                onSendNotesToComposer?.(notesText.trim())
              }} />
            <button type="button" className="mc-display__btn" disabled={!notesText.trim()}
              onClick={() => { setOpen(false); onSendNotesToComposer?.(notesText.trim()) }}>送入输入框</button>
          </div>}
        </div>
      </div>}
    </div>
  )
}

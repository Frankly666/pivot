import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { AlertCircle, Bell, Check, Info, X } from 'lucide-react'
import './CraftToast.css'

export type CraftToastTone = 'neutral' | 'ok' | 'wait' | 'danger'

interface ToastItem {
  readonly id: string
  readonly kind: 'status' | 'undo' | 'progress'
  readonly text: string
  readonly restoredText?: string
  readonly tone: CraftToastTone
  readonly durationMs: number
  readonly createdAt: number
  readonly undone?: boolean
  readonly progress?: number
  readonly stageText?: string
  readonly stageVisible?: boolean
  readonly revealed?: boolean
  readonly actionLabel?: string
  readonly onAction?: () => void
  readonly onUndo?: () => void
}

interface NotificationItem {
  readonly id: string
  readonly title: string
  readonly body: string
  readonly tone: CraftToastTone
  readonly createdAt: number
}

type Listener = () => void
const listeners = new Set<Listener>()
let toastList: ToastItem[] = []
let notificationList: NotificationItem[] = []
let seq = 0
const timers = new Map<string, number>()

function emit() {
  listeners.forEach((fn) => fn())
}

function clearTimer(id: string) {
  const handle = timers.get(id)
  if (handle !== undefined) {
    window.clearTimeout(handle)
    timers.delete(id)
  }
}

function scheduleStage(id: string, delayMs = 1000) {
  if (typeof window === 'undefined') return
  const key = `${id}:stage`
  clearTimer(key)
  timers.set(key, window.setTimeout(() => {
    toastList = toastList.map(item => item.id === id ? { ...item, stageVisible: true } : item)
    timers.delete(key)
    emit()
  }, delayMs))
}

export function dismissCraftToast(id: string) {
  clearTimer(id)
  clearTimer(`${id}:stage`)
  clearTimer(`${id}:reveal`)
  const next = toastList.filter((item) => item.id !== id)
  if (next.length === toastList.length) return
  toastList = next
  emit()
}

export function pushStatusToast(text: string, tone: CraftToastTone = 'ok', durationMs = 3000): string {
  const id = `ct-${++seq}`
  const item: ToastItem = { id, kind: 'status', text, tone, durationMs, createdAt: Date.now() }
  toastList = [...toastList.slice(-2), item]
  emit()
  if (typeof window !== 'undefined') {
    timers.set(id, window.setTimeout(() => dismissCraftToast(id), durationMs))
  }
  return id
}

export function pushProgressToast(text: string, initialProgress = 12, options?: {
  readonly delayMs?: number
  readonly stageText?: string
}): string {
  const id = `ct-${++seq}`
  const delayed = options !== undefined
  const item: ToastItem = { id, kind: 'progress', text, tone: 'neutral', durationMs: 0, createdAt: Date.now(), progress: Math.max(0, Math.min(100, initialProgress)), stageText: options?.stageText, stageVisible: false, revealed: !delayed }
  toastList = [...toastList.slice(-2), item]
  emit()
  if (delayed && typeof window !== 'undefined') {
    const revealKey = `${id}:reveal`
    timers.set(revealKey, window.setTimeout(() => {
      toastList = toastList.map(row => row.id === id ? { ...row, revealed: true } : row)
      timers.delete(revealKey)
      emit()
      scheduleStage(id)
    }, options?.delayMs ?? 500))
  } else scheduleStage(id)
  return id
}

export function updateProgressToast(
  id: string,
  patch: {
    readonly text?: string
    readonly progress?: number
    readonly done?: boolean
    readonly tone?: CraftToastTone
    readonly actionLabel?: string
    readonly onAction?: () => void
    readonly stageText?: string
  },
): void {
  clearTimer(id)
  toastList = toastList.map((row) => {
    if (row.id !== id) return row
    const nextProgress = patch.done ? 100 : patch.progress ?? row.progress
    return {
      ...row,
      text: patch.text ?? row.text,
      progress: nextProgress,
      tone: patch.tone ?? (patch.done ? 'ok' : row.tone),
      stageText: patch.stageText ?? row.stageText,
      stageVisible: patch.done ? false : row.stageVisible,
      actionLabel: patch.actionLabel ?? row.actionLabel,
      onAction: patch.onAction ?? row.onAction,
      kind: patch.done ? 'status' : row.kind,
    }
  })
  emit()
  if (patch.done && typeof window !== 'undefined') {
    clearTimer(`${id}:reveal`)
    clearTimer(`${id}:stage`)
    timers.set(id, window.setTimeout(() => dismissCraftToast(id), 3600))
  }
}

export function pushUndoToast({
  text,
  restoredText = '已恢复',
  onUndo,
  durationMs = 5000,
}: {
  readonly text: string
  readonly restoredText?: string
  readonly onUndo: () => void
  readonly durationMs?: number
}): string {
  const id = `ct-${++seq}`
  const item: ToastItem = { id, kind: 'undo', text, restoredText, tone: 'neutral', durationMs, createdAt: Date.now(), onUndo }
  toastList = [...toastList.slice(-2), item]
  emit()
  if (typeof window !== 'undefined') timers.set(id, window.setTimeout(() => dismissCraftToast(id), durationMs))
  return id
}

export function pushCraftNotification(title: string, body: string, tone: CraftToastTone = 'neutral'): string {
  const id = `cn-${++seq}`
  notificationList = [{ id, title, body, tone, createdAt: Date.now() }, ...notificationList].slice(0, 5)
  emit()
  if (typeof window !== 'undefined' && window.matchMedia?.('(max-width: 767px)').matches) {
    window.setTimeout(() => dismissCraftNotification(id), 3200)
  }
  return id
}

export function dismissCraftNotification(id: string) {
  notificationList = notificationList.filter((item) => item.id !== id)
  emit()
}

export function clearCraftNotifications() {
  if (!notificationList.length) return
  notificationList = []
  emit()
}

export function CraftToastHost() {
  const [, setTick] = useState(0)
  const [expanded, setExpanded] = useState(false)
  const stackRef = useRef<HTMLDivElement>(null)
  const leaveTimer = useRef<number | null>(null)
  const [heights, setHeights] = useState<number[]>([])

  useEffect(() => {
    const refresh = () => setTick((n) => n + 1)
    listeners.add(refresh)
    return () => { listeners.delete(refresh); if (leaveTimer.current !== null) window.clearTimeout(leaveTimer.current) }
  }, [])
  useEffect(() => { if (notificationList.length <= 1) setExpanded(false) }, [notificationList.length])
  useLayoutEffect(() => {
    const stack = stackRef.current
    if (!stack) return
    const next = Array.from(stack.children, (el) => (el as HTMLElement).offsetHeight)
    setHeights((prev) => (prev.length === next.length && prev.every((v, i) => v === next[i]) ? prev : next))
  }, [notificationList.length, notificationList[0]?.id, expanded])

  const openStack = () => { if (leaveTimer.current !== null) { window.clearTimeout(leaveTimer.current); leaveTimer.current = null }; setExpanded(true) }
  const scheduleClose = () => { if (leaveTimer.current !== null) window.clearTimeout(leaveTimer.current); leaveTimer.current = window.setTimeout(() => { leaveTimer.current = null; setExpanded(false) }, 150) }
  const cardHeights = notificationList.map((_, i) => heights[i] || 76)
  let stackY = 0
  const offsets = cardHeights.map((h, i) => { const y = stackY; stackY += h + 8; return expanded ? y : i * 12 })
  const stackHeight = notificationList.length === 0 ? 0
    : expanded ? stackY - 8 : cardHeights[0] + Math.min(notificationList.length - 1, 3) * 12

  const triggerUndo = (item: ToastItem) => {
    if (item.undone) return
    clearTimer(item.id)
    item.onUndo?.()
    toastList = toastList.map((row) => row.id === item.id ? { ...row, undone: true, text: item.restoredText ?? '已恢复', tone: 'ok' } : row)
    emit()
    if (typeof window !== 'undefined') timers.set(item.id, window.setTimeout(() => dismissCraftToast(item.id), 1800))
  }

  return (
    <>
      {notificationList.length > 0 && (
        <aside
          className="craft-notifs"
          data-expanded={expanded ? 'true' : undefined}
          aria-label="系统通知"
          onMouseEnter={openStack}
          onMouseLeave={scheduleClose}
          onFocus={openStack}
          onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setExpanded(false) }}
        >
          <div ref={stackRef} className="craft-notifs__stack" style={{ height: `${stackHeight}px` }}>
            {notificationList.map((item, idx) => (
              <div
                key={item.id}
                className="craft-notif"
                data-tone={item.tone}
                data-stacked={!expanded && idx > 0 ? 'true' : undefined}
                style={{ '--notif-y': `${offsets[idx]}px`, '--notif-scale': expanded ? 1 : Math.max(0.84, 1 - idx * 0.045), zIndex: 20 - idx } as React.CSSProperties}
                role="status"
              >
                <div className="craft-notif__card">
                  <span className="craft-notif__icon" aria-hidden="true">
                    {item.tone === 'danger' ? <AlertCircle size={14} /> : <Bell size={14} />}
                  </span>
                  <div className="craft-notif__copy"><strong>{item.title}</strong><p>{item.body}</p></div>
                  <button type="button" className="craft-notif__close" aria-label="关闭通知" onClick={() => dismissCraftNotification(item.id)}>
                    <X size={13} aria-hidden="true" />
                  </button>
                </div>
              </div>
            ))}
          </div>
          {notificationList.length > 1 && expanded && (
            <button type="button" className="craft-notifs__clear" onClick={clearCraftNotifications}>全部清除</button>
          )}
        </aside>
      )}
      {toastList.length > 0 && (
        <div className="craft-toasts" aria-live="polite" aria-atomic="false">
          {toastList.map((item) => (
            <div key={item.id} className="craft-toast" data-kind={item.kind} data-tone={item.tone} data-undone={item.undone ? 'true' : undefined} data-revealed={item.revealed === false ? 'false' : 'true'} role="status">
              <span className="craft-toast__glyph" aria-hidden="true">
                {item.tone === 'ok' || item.undone
                  ? <Check size={14} strokeWidth={2.2} className="craft-toast__check" />
                  : item.tone === 'danger'
                    ? <AlertCircle size={14} />
                    : <Info size={14} />}
              </span>
              <span className="craft-toast__text">{item.text}</span>
              {item.kind === 'progress' && (
                <>
                  <span className="craft-toast__progress" aria-hidden="true">
                    <span className="craft-toast__progress-fill" style={{ transform: `scaleX(${Math.max(0, Math.min(100, item.progress ?? 0)) / 100})` }} />
                  </span>
                  {item.stageVisible && <span className="craft-toast__stage">{item.stageText ?? `处理中 · ${Math.round(item.progress ?? 0)}%`}</span>}
                </>
              )}
              {item.kind === 'status' && item.actionLabel && item.onAction && (
                <button type="button" className="craft-toast__undo" onClick={() => { item.onAction?.(); dismissCraftToast(item.id) }}>
                  <span>{item.actionLabel}</span>
                </button>
              )}
              {item.kind === 'undo' && !item.undone && (
                <button type="button" className="craft-toast__undo" onClick={() => triggerUndo(item)}>
                  <span className="craft-toast__ring" style={{ '--ring-dur': `${item.durationMs}ms` } as React.CSSProperties} aria-hidden="true">
                    <span className="craft-toast__ring-half craft-toast__ring-half--right"><span className="craft-toast__ring-arc craft-toast__ring-arc--right" /></span>
                    <span className="craft-toast__ring-half craft-toast__ring-half--left"><span className="craft-toast__ring-arc craft-toast__ring-arc--left" /></span>
                  </span>
                  <span>撤销</span>
                </button>
              )}
            </div>
          ))}
        </div>
      )}
    </>
  )
}

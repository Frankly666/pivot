import { useRef, useState } from 'react'
import { ChevronDown, Loader2 } from 'lucide-react'
import type { TaskPriority, WorkItemDto } from '../../contracts/api'
import { uid } from '../../lib/ids'
import type { ConsoleDispatch } from '../../registry/types'
import { isSessionGateCard } from './sessionGates'
import './priority.css'

const levels = [0, 1, 2, 3] as const
const names = ['紧急', '高', '普通', '低'] as const

export function PriorityIcon({ priority }: { readonly priority: number }) {
  return <svg className="card__priority-icon" data-mc="priority-icon" data-priority={priority}
    viewBox="0 0 16 16" width="14" height="14" fill="currentColor" aria-hidden="true">
    {[5, 8.5, 12].map((height, index) => <rect key={index} x={1.5 + index * 5} y={14 - height}
      width="3" height={height} rx=".85" opacity={index < 3 - priority ? 1 : 0.3} />)}
  </svg>
}

export interface PrioritySelection {
  value?: TaskPriority
  onChange: (value: TaskPriority | undefined) => void
  busy?: boolean
}

/** A native picker keeps desktop keyboard navigation and the phone's system sheet. */
export function PriorityPicker({ label, value, automatic, onChange, disabled, busy, pill, className, 'data-kernel-pill': kernelPill }: PrioritySelection & {
  label: string
  automatic?: boolean
  disabled?: boolean
  pill?: boolean
  className?: string
  'data-kernel-pill'?: string
}) {
  const title = value === undefined ? '自动（由系统判断）' : 'P' + value + ' ' + names[value]
  const classes = ['priority-field', pill ? 'priority-field--pill mission-peek__pill' : '', className ?? ''].filter(Boolean).join(' ')
  return <label className={classes} title={label + ' · ' + title} data-priority={value ?? 'auto'}
    data-busy={busy ? 'true' : undefined} data-disabled={disabled ? 'true' : undefined} data-kernel-pill={kernelPill}>
    <PriorityIcon priority={value ?? 3} />
    <b aria-hidden="true">{value === undefined ? '自动' : 'P' + value}</b>
    {busy ? <Loader2 className="priority-field__spinner" size={12} aria-hidden="true" /> : <ChevronDown className="priority-field__chevron" size={12} aria-hidden="true" />}
    <select aria-label={label} disabled={disabled || busy} aria-busy={busy} value={value ?? ''}
      onChange={event => {
        const selected = event.currentTarget.value
        const level = levels.find(p => String(p) === selected)
        if (level !== undefined || (automatic && selected === '')) onChange(level)
      }}>
      {automatic && <option value="">自动（由系统判断）</option>}
      {levels.map(p => <option key={p} value={p}>P{p} {names[p]}</option>)}
    </select>
  </label>
}

export function TaskPriorityEditor({ desktop, item, connected, save }: {
  desktop?: boolean
  item: WorkItemDto
  connected: boolean
  save?: ConsoleDispatch['setTaskPriority']
}) {
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState<TaskPriority>()
  const pending = useRef(false)
  const attempt = useRef<{ level: TaskPriority; id: string } | null>(null)
  if (isSessionGateCard(item.id)) return null
  const priority = levels.find(p => p === item.priority)
  if (priority === undefined) return null
  if (!save || !['queued', 'working', 'waiting'].includes(item.state)) {
    return <span className="priority-fixed" title={'优先级：' + names[priority]}>
      <PriorityIcon priority={priority} />
      {(desktop || priority < 2) && <span className="card__priority">{'P' + priority}</span>}
    </span>
  }

  async function change(level?: TaskPriority) {
    if (!save || level === undefined || level === priority || !connected || pending.current) return
    pending.current = true
    setBusy(true)
    setFailure(undefined)
    // Hold the last command ID across an ambiguous network failure. Never optimistically
    // move this card: the checked task response or a fresh SSE event drives its order.
    if (attempt.current?.level !== level) attempt.current = { level, id: uid('cmd') }
    try {
      await save(item, level, attempt.current.id)
      attempt.current = null
    } catch {
      setFailure(level)
    } finally {
      pending.current = false
      setBusy(false)
    }
  }
  return <>
    <PriorityPicker label={'调整优先级：' + item.goal} value={priority} onChange={change} disabled={!connected} busy={busy} />
    {failure !== undefined && failure !== priority && <span className="priority-failure" role="alert">保存失败，请重选</span>}
  </>
}

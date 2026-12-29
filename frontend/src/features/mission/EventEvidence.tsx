import type { KeyboardEvent } from 'react'
import { ChevronDown } from 'lucide-react'
import type { TaskEventDto } from '../../contracts/api'
import { formatClock, isHeartbeatEvent, sortEvents } from '../../lib/labels'
import { displaySummary } from './summaryText'
import './eventEvidence.css'

export type DetailState = 'loading' | 'ready' | 'refreshing' | 'failed' | 'stale'

export function isProbeMarkerPath(path: string | null | undefined) {
  return Boolean(path && /^watchdog:[a-z_]+$/.test(path.trim()))
}

export function DetailNotice({ state }: { state: DetailState }) {
  if (state === 'ready') return null
  const messages = {
    loading: '正在加载执行记录…',
    refreshing: '正在更新，暂时显示上次记录。',
    failed: '暂时无法读取执行记录。',
    stale: '执行记录尚未同步。',
  }
  return <div className="evidence-notice" data-detail-state={state}>{messages[state]}</div>
}

// A path may come from a read, and a Write reports only its input length.
// Never parse the caption, raw tool arguments or a report to fill the gaps.
function record(event: TaskEventDto) {
  if (event.thinking || isHeartbeatEvent(event.kind)) return null
  const path = event.path?.trim()
  const added = count(event.additions)
  const removed = count(event.deletions)
  if (isProbeMarkerPath(path) && added == null && removed == null) return null
  if (!path && added == null && removed == null) return null
  return { path, added, removed }
}

function count(value?: number | null) {
  return value != null && Number.isSafeInteger(value) && value >= 0 ? value : null
}

function FileRow({ fields }: { fields: NonNullable<ReturnType<typeof record>> }) {
  const { path, added, removed } = fields
  const probe = isProbeMarkerPath(path)
  return <div data-event-evidence="">
    {path ? probe ? <span>{displaySummary(path)}</span> : <code><span dir="auto">{path}</span></code> : <span>未提供路径</span>}
    {added != null && <span aria-label={`请求新增 ${added} 行`}>+{added}</span>}
    {removed != null && <span aria-label={`请求删除 ${removed} 行`}>−{removed}</span>}
  </div>
}

export function EventEvidence({ event }: { event: TaskEventDto }) {
  const fields = record(event)
  if (!fields) return null
  return <div className="evidence-entry">
    <span>{fields.added != null || fields.removed != null ? '工具请求 · 非写入结果' : '工具路径'}</span>
    <FileRow fields={fields} />
  </div>
}

export function closeDetails(event: KeyboardEvent<HTMLDetailsElement>) {
  if (event.key !== 'Escape' || event.defaultPrevented || event.nativeEvent.isComposing || !event.currentTarget.open) return
  event.preventDefault()
  event.currentTarget.open = false
  event.currentTarget.querySelector('summary')?.focus({ preventScroll: true })
}

export function fileRecords(events: readonly TaskEventDto[]) {
  const seen = new Set<string>()
  return sortEvents(events).flatMap(event => {
    const fields = record(event)
    if (!fields || seen.has(event.id)) return []
    seen.add(event.id)
    return [{ id: event.id, date: event.occurred_at, fields }]
  })
}

export function TaskEvidence({ rows, state }: { rows: ReturnType<typeof fileRecords>; state: DetailState }) {
  if (!rows.length || state === 'loading' || state === 'failed') return <DetailNotice state={state} />
  return <details data-task-evidence="" onKeyDown={closeDetails}>
    <summary>工具记录<small>{rows.length} 条</small>
      {state !== 'ready' && <small>上次记录</small>}
      <ChevronDown size={15} aria-hidden />
    </summary>
    <p>按调用列出本任务各轮记录。行数来自单次请求，不代表已写入或最终差异。</p>
    <ol>{rows.map(({ id, date, fields }) => <li key={id}>
      <time dateTime={date}>{formatClock(date)}</time>
      <FileRow fields={fields} />
    </li>)}</ol>
  </details>
}

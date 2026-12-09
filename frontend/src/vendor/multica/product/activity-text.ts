/** Adapted from Multica packages/views/issues/components/activity-text.ts. */
import { isBuiltInIssueStatus } from '../stubs/core/issue-statuses/index'
import type { TimelineEntry } from '../stubs/core/types'

export type ActivityTextEntry = Pick<
  TimelineEntry,
  'action' | 'details' | 'actor_type' | 'actor_id'
> & { coalesced_count?: number }

const STATUS_ZH: Record<string, string> = {
  backlog: '待办池', todo: '待处理', in_progress: '进行中', in_review: '审查中',
  done: '已完成', blocked: '已阻塞', cancelled: '已取消',
  // Multica landing ACM-151 workflow labels (demo-zh / activityFeedAdapter)
  inbox: '待处理', repro: '复现', fix: '修复', reply: '回复', resolved: '已解决',
}

export function statusLabel(status: string, _t?: unknown, resolveLabel?: (k: string) => string): string {
  if (resolveLabel) return resolveLabel(status)
  if (STATUS_ZH[status]) return STATUS_ZH[status]
  if (isBuiltInIssueStatus(status)) return STATUS_ZH[status] ?? status
  return status
}

export function formatActivity(
  entry: ActivityTextEntry,
  _t?: unknown,
  _locale?: string,
  resolveActorName?: (type: string, id: string) => string,
  resolveStatusLabel?: (statusKey: string) => string,
): string {
  const details = (entry.details ?? {}) as Record<string, string>
  const name = (type: string, id: string) => resolveActorName?.(type, id) ?? id
  // SA-62 W-A02: kernel ledger rows carry their real summary + Chinese kind
  // label in details. Show them on the donor status/tool row instead of the
  // donor's generic "更新了任务" default; no new DOM/CSS.
  if (details.label && details.summary) return `${details.label}：${details.summary}`
  if (details.summary) return details.summary
  if (details.label) return details.label
  switch (entry.action) {
    case 'created':
      return '创建了任务'
    case 'status_changed': {
      const from = statusLabel(details.from ?? '', undefined, resolveStatusLabel)
      const to = details.to_label || statusLabel(details.to ?? '', undefined, resolveStatusLabel)
      return `状态从 ${from} 改为 ${to}`
    }
    case 'priority_changed':
      return `将优先级改为 ${details.to ?? ''}`
    case 'task_completed':
      return '完成了运行'
    case 'task_failed':
      return '运行失败'
    case 'assigned':
      return `指派给 ${name(details.assignee_type ?? 'agent', details.assignee_id ?? details.to ?? '')}`
    default:
      return entry.action ?? '更新了任务'
  }
}

export function squadHandoffNote(): string | null {
  return null
}

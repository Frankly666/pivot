/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-lib__labels.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:230 (data-act="filter")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
/** User-facing wording shared by the card and the detail, so one task always reads the same. */

import type { WorkItemDto } from '../contracts/api'

export const STATE_LABELS: Record<WorkItemDto['state'], string> = {
  queued: '排队中',
  working: '进行中',
  waiting: '待拍板',
  done: '已完成',
  failed: '已失败',
  cancelled: '已取消',
}

export const ACCESS_LABELS: Record<WorkItemDto['access'], string> = {
  readonly: '只读',
  worktree: '改代码',
  external: '对外发布',
}

/** Same wording for a raw value from any DTO; an unknown value is shown as-is rather than hidden. */
export function accessLabel(access: string): string {
  return (ACCESS_LABELS as Record<string, string>)[access] ?? access
}

/** Open-gate wording; both surfaces use it so a waiting task never reads as plain "待拍板". */
export function gateLabel(kind: string | undefined): string | null {
  if (kind === 'review') return '待验收'
  if (kind === 'approval') return '待批准'
  if (kind === 'clarify') return '等你回答'
  return null
}

/** Raw ledger event kinds shown in Chinese; an unknown kind falls back to「事件」. */
const EVENT_LABELS: Readonly<Record<string, string>> = {
  task_created: '创建任务',
  job_leased: 'Worker 领取',
  coordination: '协调决策',
  coordination_failed: '协调失败',
  job_reassigned: '重新分配',
  job_dispatched: '派发步骤',
  probe_corrected: '探针纠偏',
  probe_review: '探针复核',
  terminal_returned: '已交还工作区',
  progress: '执行进度',
  artifact_registered: '登记产物',
  completed: '执行完成',
  blocked: '需要你回答',
  transient_error: '临时错误',
  terminal_failure: '执行失败',
  task_cancelled: '任务取消',
  event_rejected: '事件被拒',
  lease_expired: '租约过期',
  upstream_failed: '上游失败',
  probe_blocked: '探针拦截',
  watchdog_alert: '异常提醒',
  watchdog_blocked: '探针拦截',
  turn_recorded: '主脑回合',
  turn_stop_requested: '请求中止',
  gate_approve: '已批准',
  gate_reject: '已驳回',
  gate_accept: '已采纳',
  gate_rework: '已返工',
  gate_answer: '已回答',
}

export function eventLabel(kind: string): string {
  return EVENT_LABELS[kind] ?? '事件'
}

/** Heartbeats carry no step information; the timeline drops them. */
export function isHeartbeatEvent(kind: string): boolean {
  return kind === 'heartbeat'
}

/** `router` / `user` / `wrk_…` → a short actor word; unknown ids are not shown. */
export function actorLabel(actor: string): string | null {
  if (actor === 'router') return '主脑'
  if (actor === 'user') return '你'
  if (actor.startsWith('wrk_')) return 'Worker'
  return null
}

export function formatClock(iso: string): string {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  return date.toLocaleTimeString('zh-CN', { hour12: false, hour: '2-digit', minute: '2-digit', second: '2-digit' })
}

/** Oldest first; ties keep the ledger order. */
export function sortEvents<T extends { readonly occurred_at: string }>(events: readonly T[]): T[] {
  return events
    .map((event, index) => ({ event, index, time: new Date(event.occurred_at).getTime() }))
    .sort((a, b) => (a.time === b.time ? a.index - b.index : a.time - b.time))
    .map((entry) => entry.event)
}

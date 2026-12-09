/* SA-44 · Kernel adapter for the Multica activity feed port.
 *
 * Multica sources (types + mapping hooks):
 *   packages/core/types/activity.ts (TimelineEntry: type/actor_type/actor_id/
 *     created_at/actor_name/actor_avatar_url/action/details/content/...)
 *   packages/core/types/comment.ts (CommentType, CommentAuthorType, Reaction)
 *   packages/views/issues/surface/activity.ts (deriveIssueSurfaceActivity /
 *     selectIssueTasks: per-issue running/queued agent task snapshot)
 *   packages/views/issues/hooks/use-issue-timeline.ts (issueTimelineOptions,
 *     sortTimelineEntriesAsc, commentToTimelineEntry, WS event payloads)
 *   packages/views/issues/components/activity-text.ts (formatActivity,
 *     statusLabel: status_changed/created/task_completed/task_failed/...)
 *   packages/views/issues/components/process-activity-block.tsx (ProcessEvent,
 *     ProcessRowRenderContext: resolveStatusLabel/Category/Color/Icon, timeAgo)
 *   packages/core/types/github (GitHubPullRequest: additions/deletions,
 *     checks, state — rendered by pull-request-list.tsx / hero-blocks.tsx)
 *   apps/web/features/landing/site/demo/hero-demo.tsx (the ACM-151 story:
 *     created → comment → status → comment → status → ... → status)
 *   apps/web/features/landing/site/demo/hero-blocks.tsx (rich attachment blocks)
 *   apps/web/features/landing/i18n/demo-zh.ts (zh-Hans copy for that story)
 *
 * Pivot kernel hooks (display-only, conversation flow may stay mock):
 *   - WorkItemDto (state/iteration/updated_at/goal/latest_result/blocker/
 *     next_action/artifacts/repo/plugin) → issue row + status transitions
 *   - TaskEventDto (id/kind/summary/actor/occurred_at/path/additions/deletions)
 *     → TimelineEntry "activity" rows + worker output comments
 *   - MessageDto / MessageSubmissionDto (dispatch.sendMessage, turn_id,
 *     task_ref, attachments) → comment rows / global drawer thread
 *   - ArtifactDto (kind/uri/sha256/title/size) → attachment blocks
 *   - GateDto / cardActions (approval/clarify/review) → status machine hook
 *   - SSE `turn` / `message` / `task` events → live activity invalidation
 *     (useTaskEvents already re-reads on the selected row's updated_at stamp)
 *   - PR links: TaskEventDto.summary/path + ArtifactDto.uri are the only
 *     existing kernel carriers; `issuePullRequestsOptions` has no Pivot
 *     equivalent, so PR cards are fed through `FeedAttachment.pr` below.
 */

import type { ArtifactDto, GateDto, MessageDto, TaskEventDto, WorkItemDto } from '../../contracts/api'
import { eventLabel, gateLabel, isHeartbeatEvent, STATE_LABELS } from '../../lib/labels'
import type { ConsoleState } from '../../lib/store'

/* ── Multica types, ported 1:1 (packages/core/types/activity.ts + comment.ts) ── */
export type FeedAuthorType = 'member' | 'agent' | 'system'
export type FeedCommentType = 'comment' | 'status_change' | 'progress_update' | 'system'

export interface FeedReaction {
  readonly id: string
  readonly actor_type: string
  readonly actor_id: string
  readonly emoji: string
}

export interface FeedActor {
  readonly type: FeedAuthorType
  readonly id: string
  readonly name: string
  readonly initials?: string
  /** Multica landing mock-kit.tsx: agent avatar shows the provider Mark
   * (Codex / Claude Code / OpenCode …); the port maps it to a lucide glyph. */
  readonly provider?: string
  readonly avatar_url?: string
}

/** Rich attachment blocks from hero-blocks.tsx: chart / checklist / PR / reports / replies. */
export type FeedAttachment =
  | { readonly kind: 'chart'; readonly title: string; readonly aside?: string; readonly timeout?: string; readonly points: readonly (readonly [number, number])[]; readonly xTicks: readonly number[]; readonly maxX: number; readonly maxY: number }
  | { readonly kind: 'checklist'; readonly title: string; readonly aside?: string; readonly items: readonly string[] }
  | { readonly kind: 'bar-list'; readonly title: string; readonly aside?: string; readonly bars: readonly { readonly label: string; readonly value: number }[] }
  /** pull-request row recipes (hero-blocks.tsx PullRequest + pull-request-list.tsx stats/checks). */
  | { readonly kind: 'pr'; readonly number: number; readonly title: string; readonly added: number; readonly removed: number; readonly checks: readonly string[]; readonly state?: string; readonly html_url?: string }
  | { readonly kind: 'commit'; readonly sha: string; readonly title: string; readonly added?: number; readonly removed?: number; readonly checks?: readonly string[] }
  | { readonly kind: 'reports'; readonly title: string; readonly aside?: string; readonly reports: readonly { readonly source: 'Intercom' | 'Discord'; readonly from: string; readonly quote: string }[] }
  | { readonly kind: 'sent'; readonly people: readonly { readonly initials: string; readonly name: string }[] }
  | { readonly kind: 'file'; readonly title: string; readonly uri?: string; readonly size?: number }
  | { readonly kind: 'load-chart'; readonly title: string; readonly aside?: string; readonly limit: number; readonly max: number; readonly values: readonly number[] }

/** TimelineEntry (Multica core/types/activity.ts) + the display-only block field. */
export interface FeedEntry {
  readonly type: 'activity' | 'comment'
  readonly id: string
  readonly actor_type: FeedAuthorType
  readonly actor_id: string
  readonly created_at: string
  readonly actor_name?: string
  readonly actor_avatar_url?: string
  readonly action?: string
  readonly details?: Readonly<Record<string, unknown>>
  readonly content?: string
  readonly parent_id?: string | null
  readonly comment_type?: FeedCommentType
  readonly reactions?: readonly FeedReaction[]
  readonly attachments?: readonly FeedAttachment[]
  readonly coalesced_count?: number
  readonly actor?: FeedActor
  /** process-activity-block.tsx handoff_to_id nested row. */
  readonly handoff?: { readonly actor: FeedActor; readonly startedRun: boolean }
}

/* ── Multica workflow actors (apps/web/features/landing/site/demo/mock-kit.tsx) ── */
export const FEED_ACTORS = {
  TRIAGE: { type: 'agent', id: 'agent:triage', name: 'Triage Agent', provider: 'OpenCode' },
  QA: { type: 'agent', id: 'agent:qa', name: 'QA Agent', provider: 'Codex' },
  BACKEND: { type: 'agent', id: 'agent:backend', name: 'Backend Agent', provider: 'Claude Code' },
  FRONTEND: { type: 'agent', id: 'agent:frontend', name: 'Frontend Agent', provider: 'Cursor' },
  LEAD: { type: 'agent', id: 'agent:lead', name: 'Lead Agent', provider: 'Antigravity' },
  MIA: { type: 'member', id: 'member:mia', name: 'Mia Chen', initials: 'MC' },
} as const satisfies Readonly<Record<string, FeedActor>>

/** Multica hero statuses (triage workflow, demo-zh.ts `hero.triage.statuses`). */
export const STATUS_NAMES: Readonly<Record<string, string>> = {
  inbox: '待处理', repro: '复现', fix: '修复', reply: '回复', resolved: '已解决',
  queued: STATE_LABELS.queued, working: STATE_LABELS.working, waiting: '待你处理',
  done: STATE_LABELS.done, failed: STATE_LABELS.failed, cancelled: STATE_LABELS.cancelled,
}
export const resolveStatusLabel = (key: string): string => STATUS_NAMES[key] ?? key
export const resolveStatusCategory = (key: string): string =>
  key === 'resolved' || key === 'done' ? 'done' : key === 'inbox' || key === 'queued' ? 'unstarted' : 'started'
/** CustomStatusIcon color (hero-demo.tsx TRIAGE_STATUSES) + status-icon.tsx. */
export const resolveStatusColor = (key: string): string =>
  ({ inbox: '#64748b', repro: '#f97316', fix: '#3b82f6', reply: '#8b5cf6', resolved: '#22c55e' })[key] ?? '#64748b'
export const resolveStatusIcon = (key: string): string =>
  ({ inbox: 'dotted', repro: 'half', fix: 'half', reply: 'three_quarters', resolved: 'check' })[key] ?? 'circle'

/** demo-zh.ts app.ago (zh-Hans relative time), same as Multica's timeAgo. */
export function feedTimeAgo(iso: string, now = Date.now()): string {
  const stamp = new Date(iso).getTime()
  if (!Number.isFinite(stamp)) return '刚刚'
  const minutes = Math.max(0, Math.round((now - stamp) / 60000))
  if (minutes < 1) return '刚刚'
  if (minutes < 60) return `${minutes} 分钟前`
  const hours = Math.round(minutes / 60)
  if (hours < 24) return `${hours} 小时前`
  return `${Math.round(hours / 24)} 天前`
}

/* ── Kernel → Multica timeline mapping ── */

/** packages/views/issues/hooks/use-issue-timeline.ts sortTimelineEntriesAsc. */
export function sortFeedEntries(entries: readonly FeedEntry[]): readonly FeedEntry[] {
  return [...entries].sort((a, b) => a.created_at.localeCompare(b.created_at) || a.id.localeCompare(b.id))
}

/** SA-62 W1 (W-A09): the kernel's `POST /user/messages` body carries `task_ref`
 * but `MessageDto` has no dedicated field; `blocks` is the only ledger carrier
 * shipped today (e.g. `{kind:'task', task_id}`). Read it defensively so a
 * future DTO field works without another adapter change. */
export function messageTaskRef(message: MessageDto): string | null {
  const candidate = (message as MessageDto & { readonly task_ref?: string | null }).task_ref
  if (typeof candidate === 'string' && candidate) return candidate
  for (const block of message.blocks ?? []) {
    const id = block.task_ref ?? block.task_id
    if (typeof id === 'string' && id) return id
  }
  return null
}

/** commentToTimelineEntry: a kernel message becomes a Multica comment row. */
export function messageToFeedEntry(message: MessageDto): FeedEntry {
  return {
    type: 'comment',
    id: message.id,
    actor_type: message.role === 'assistant' ? 'agent' : 'member',
    actor_id: message.role === 'assistant' ? 'super-agent' : 'user:primary',
    actor_name: message.role === 'assistant' ? 'Super Agent' : '胥帅',
    created_at: message.created_at,
    content: message.text,
    comment_type: 'comment',
    actor: message.role === 'assistant'
      ? { type: 'agent', id: 'super-agent', name: 'Super Agent', provider: 'WorkBuddy' }
      : { type: 'member', id: 'user:primary', name: '胥帅', initials: 'MC' },
  }
}

/** SA-62 W-A02: kernel ledger kinds → Multica donor process-row actions.
 * `status_changed` is the donor's only status-machine row (StatusIcon + from/to
 * label); gate/tool/terminal kinds become `task_completed` / `task_failed` /
 * `created`; everything else is a `progress_update` tool row. */
const KERNEL_ACTION: Readonly<Record<string, string>> = {
  task_created: 'created',
  job_leased: 'progress_update',
  progress: 'progress_update',
  artifact_registered: 'progress_update',
  completed: 'task_completed',
  terminal_failure: 'task_failed',
  upstream_failed: 'task_failed',
  lease_expired: 'task_failed',
  event_rejected: 'task_failed',
  task_cancelled: 'task_failed',
  blocked: 'status_changed',
  turn_recorded: 'progress_update',
  turn_stop_requested: 'progress_update',
  transient_error: 'progress_update',
  gate_approve: 'task_completed',
  gate_reject: 'task_completed',
  gate_accept: 'task_completed',
  gate_rework: 'task_completed',
  gate_answer: 'task_completed',
}

/** SA-62 W-A03: a real open gate becomes a `status_changed` row (waiting state)
 * carrying its gate id, so the peek sheet can resolve it by kernel id. */
export function gateToFeedEntry(gate: GateDto): FeedEntry {
  const label = gateLabel(gate.kind) ?? '待你处理'
  return {
    type: 'activity',
    id: `gate:${gate.id}`,
    actor_type: 'system',
    actor_id: 'kernel',
    actor_name: '内核',
    created_at: gate.created_at,
    action: 'status_changed',
    details: {
      from: 'working', to: 'waiting', to_label: label,
      summary: label, kind: `gate_${gate.kind}`, gate_id: gate.id, gate_kind: gate.kind,
    },
    actor: { type: 'system', id: 'kernel', name: '内核' },
  }
}

/** `GET /user/tasks/{id}` gates for this task, open ones first as gate rows. */
export function feedGates(gates: readonly GateDto[], taskId: string): readonly FeedEntry[] {
  return gates.filter((gate) => gate.task_id === taskId && gate.state === 'open').map(gateToFeedEntry)
}

/** TaskEventDto → TimelineEntry "activity" (activity-text.ts formatActivity fields).
 * W-A02: heartbeats have no step information and are dropped at the adapter
 * seam, not only in TaskTimeline; the raw kind + Chinese label ride in details. */
export function taskEventToFeedEntry(event: TaskEventDto): FeedEntry {
  const diff = event.additions != null || event.deletions != null
  return {
    type: 'activity',
    id: event.id,
    actor_type: event.actor === 'user' || event.actor === 'router' ? 'system' : 'agent',
    actor_id: event.actor || 'worker',
    actor_name: event.actor || '工作机',
    created_at: event.occurred_at,
    action: (diff ? 'code_committed' : KERNEL_ACTION[event.kind]) ?? 'progress_update',
    details: {
      summary: event.summary,
      label: eventLabel(event.kind),
      path: event.path ?? undefined,
      additions: event.additions ?? undefined,
      deletions: event.deletions ?? undefined,
      kind: event.kind,
    },
    actor: { type: 'agent', id: event.actor || 'worker', name: event.actor || '工作机' },
  }
}

/** W-A02 adapter-level heartbeat drop (labels.isHeartbeatEvent). */
export function kernelEventsWithoutHeartbeats(events: readonly TaskEventDto[]): readonly TaskEventDto[] {
  return events.filter((event) => !isHeartbeatEvent(event.kind))
}

/** Step3 cut1: the task dialog speaks as the team lead, not the global Super Agent. */
const TASK_DIALOG_ASSISTANT_NAME = '小组长'

/** `messageToFeedEntry` for a single task's conversation (W-A09). */
export function taskMessagesToFeedEntries(messages: readonly MessageDto[], taskId: string): readonly FeedEntry[] {
  return messages
    .filter((message) => messageTaskRef(message) === taskId)
    .map((message) => {
      const entry = messageToFeedEntry(message)
      if (message.role !== 'assistant') return entry
      return {
        ...entry,
        actor_name: TASK_DIALOG_ASSISTANT_NAME,
        actor: { type: 'agent', id: 'super-agent', name: TASK_DIALOG_ASSISTANT_NAME, provider: 'WorkBuddy' },
      }
    })
}

/** W-A08: state label used in kernel status rows, same wording as the board. */
export const kernelStateLabel = (state: WorkItemDto['state']): string => STATE_LABELS[state] ?? state

/** WorkItemDto.state → Multica status_changed detail (state machine hook). */
export function itemStatusDetail(item: WorkItemDto): Readonly<Record<string, unknown>> {
  return { from: 'inbox', to: item.state, source: 'kernel', identifier: item.id }
}

/** ArtifactDto → hero-blocks.tsx / comment-card.tsx AttachmentList file block.
 * W-A04: keep the kernel `uri` so the feed's file block can download via the
 * sole transport href resolver. DiffStat-only: no fake PR checks are invented. */
export function artifactToFeedAttachment(artifact: ArtifactDto): FeedAttachment {
  const isDiff = /pr|pull|github|commit|diff/i.test(`${artifact.kind} ${artifact.uri} ${artifact.title}`)
  if (isDiff) return { kind: 'commit', sha: artifact.sha256.slice(0, 7), title: artifact.title }
  return { kind: 'file', title: artifact.title, uri: artifact.uri, size: artifact.size }
}

/** packages/views/issues/surface/activity.ts deriveIssueSurfaceActivity, per-issue slice. */
export function issueSurfaceActivity(state: ConsoleState, issueId: string): { running: readonly WorkItemDto[]; queued: readonly WorkItemDto[] } {
  const mine = state.items.filter((item) => item.id === issueId)
  return {
    running: mine.filter((item) => item.state === 'working'),
    queued: mine.filter((item) => item.state === 'queued'),
  }
}

/* ── Display-only story (apps/web/features/landing/site/demo/hero-demo.tsx, FEEDBACK workflow) ──
 * Verbatim copy from apps/web/features/landing/i18n/demo-zh.ts and verbatim block
 * shapes from hero-blocks.tsx. USER-MULTICA-ACTIVITY-FEED.png is the ACM-151
 * activity feed open state; this is its Multica source, not a screenshot guess. */

/* demo-zh.ts app.ago.now: the ACM-151 story reads 「刚刚」 like the donor
 * hero-board.tsx TimelineRow; no frozen wall-clock stamp. */
const ago = (_index: number) => new Date().toISOString()

/** The full 9-entry triage story (created + 4 agent comments + 4 status rows). */
export const MULTICA_TRIAGE_FEED: readonly FeedEntry[] = [
  {
    type: 'activity', id: 'feed-created', actor_type: 'system', actor_id: 'autopilot:feedback',
    actor_name: '反馈汇总', created_at: ago(0), action: 'created',
    details: { handoff_to_id: 'agent:triage' },
    actor: { type: 'system', id: 'autopilot:feedback', name: '反馈汇总' },
    handoff: { actor: FEED_ACTORS.TRIAGE, startedRun: true },
  },
  {
    type: 'comment', id: 'feed-grouped', actor_type: 'agent', actor_id: FEED_ACTORS.TRIAGE.id,
    actor_name: FEED_ACTORS.TRIAGE.name, created_at: ago(1),
    content: '不是重复问题，已设为紧急。', actor: FEED_ACTORS.TRIAGE,
    attachments: [{
      kind: 'reports', title: '合并的反馈', aside: '合并 3 条',
      reports: [
        { source: 'Intercom', from: 'Northwind', quote: '导出 1.4 万行一直转圈' },
        { source: 'Intercom', from: 'Globex', quote: 'CSV 下载直接失败' },
        { source: 'Discord', from: '@dana', quote: '还有人遇到导出超时吗？' },
      ],
    }],
  },
  {
    type: 'activity', id: 'feed-status-repro', actor_type: 'agent', actor_id: FEED_ACTORS.TRIAGE.id,
    actor_name: FEED_ACTORS.TRIAGE.name, created_at: ago(2), action: 'status_changed',
    details: { from: 'inbox', to: 'repro', handoff_to_id: 'agent:qa' },
    actor: FEED_ACTORS.TRIAGE, handoff: { actor: FEED_ACTORS.QA, startedRun: true },
  },
  {
    type: 'comment', id: 'feed-reproduced', actor_type: 'agent', actor_id: FEED_ACTORS.QA.id,
    actor_name: FEED_ACTORS.QA.name, created_at: ago(3),
    content: '已复现：导出是在请求里同步执行的。', actor: FEED_ACTORS.QA,
    attachments: [{
      kind: 'chart', title: '导出耗时与行数', aside: '预发环境，1.2 万行', timeout: '超时 30 秒',
      points: [[0, 0], [2, 2], [4, 6], [6, 11], [8, 17], [10, 25], [12, 34]],
      xTicks: [0, 4, 8, 12], maxX: 12, maxY: 36,
    }],
  },
  {
    type: 'activity', id: 'feed-status-fix', actor_type: 'agent', actor_id: FEED_ACTORS.QA.id,
    actor_name: FEED_ACTORS.QA.name, created_at: ago(4), action: 'status_changed',
    details: { from: 'repro', to: 'fix', handoff_to_id: 'agent:backend' },
    actor: FEED_ACTORS.QA, handoff: { actor: FEED_ACTORS.BACKEND, startedRun: true },
  },
  {
    type: 'comment', id: 'feed-fixed', actor_type: 'agent', actor_id: FEED_ACTORS.BACKEND.id,
    actor_name: FEED_ACTORS.BACKEND.name, created_at: ago(5),
    content: '导出改成后台任务执行了。', actor: FEED_ACTORS.BACKEND,
    attachments: [{ kind: 'pr', number: 326, title: '大文件 CSV 导出改为流式', added: 96, removed: 31, checks: ['构建', '148 个测试', 'Lint'] }],
  },
  {
    type: 'activity', id: 'feed-status-reply', actor_type: 'agent', actor_id: FEED_ACTORS.BACKEND.id,
    actor_name: FEED_ACTORS.BACKEND.name, created_at: ago(6), action: 'status_changed',
    details: { from: 'fix', to: 'reply', handoff_to_id: 'agent:triage' },
    actor: FEED_ACTORS.BACKEND, handoff: { actor: FEED_ACTORS.TRIAGE, startedRun: true },
  },
  {
    type: 'comment', id: 'feed-replied', actor_type: 'agent', actor_id: FEED_ACTORS.TRIAGE.id,
    actor_name: FEED_ACTORS.TRIAGE.name, created_at: ago(7),
    content: '已逐一通知反馈的人。', actor: FEED_ACTORS.TRIAGE,
    attachments: [{ kind: 'sent', people: [{ initials: 'NR', name: 'Northwind' }, { initials: 'GX', name: 'Globex' }, { initials: 'DA', name: '@dana' }] }],
  },
  {
    type: 'activity', id: 'feed-status-resolved', actor_type: 'agent', actor_id: FEED_ACTORS.TRIAGE.id,
    actor_name: FEED_ACTORS.TRIAGE.name, created_at: ago(8), action: 'status_changed',
    details: { from: 'reply', to: 'resolved' }, actor: FEED_ACTORS.TRIAGE,
  },
]

/** Rich blocks not used by the ACM-151 story but ported in full (hero-blocks.tsx). */
export const MULTICA_UNUSED_BLOCKS: readonly FeedAttachment[] = [
  { kind: 'checklist', title: '开发计划', aside: '3 步', items: ['每个 API 密钥一个令牌桶', '计数器统一放在 Redis', '超限返回 429 和 Retry-After 头'] },
  { kind: 'bar-list', title: '夜间失败分布', aside: '42 次 CI', bars: [{ label: '结账测试超时', value: 18 }, { label: 'Webhook 重试抖动', value: 12 }, { label: 'Token 刷新竞态', value: 7 }] },
  { kind: 'load-chart', title: '预发环境每分钟请求数', aside: '上限 100', limit: 100, max: 500, values: [60, 80, 120, 180, 260, 340, 420, 480, 500, 500, 460, 380] },
  { kind: 'commit', sha: 'a1b2c3d', title: '公开 API 限流', added: 184, removed: 12, checks: ['构建', '212 个测试', 'Lint'] },
  { kind: 'file', title: 'scratch-diff.txt' },
]

/** Adapter seam: kernel entries are appended to the display story when available. */
export function buildFeed(kernelEntries: readonly FeedEntry[] = [], includeStory = true): readonly FeedEntry[] {
  return sortFeedEntries(includeStory ? [...MULTICA_TRIAGE_FEED, ...kernelEntries] : kernelEntries)
}

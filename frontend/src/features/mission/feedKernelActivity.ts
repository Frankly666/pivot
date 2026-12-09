/* SA-44 · Kernel → Multica activity feed hook map (display-only seam).
 *
 * SA-62 W0 W-A01–A04/A08/A09: this is now the ONLY source for the live peek
 * feed. `useTaskEvents` → `TaskDetailDto.events` (+ gates/task) → this adapter
 * → `buildFeed(..., false)` → the vendored Multica donor feed JSX.
 *
 * Sources: packages/views/issues/hooks/use-issue-timeline.ts (issueTimelineOptions
 * + commentToTimelineEntry), packages/views/issues/surface/activity.ts
 * (deriveIssueSurfaceActivity), packages/views/issues/components/activity-text.ts
 * (formatActivity), packages/views/issues/components/pull-request-list.tsx
 * (PR +/- checks), packages/core/issues/queries.ts issueKeys.timeline.
 */
import type { ArtifactDto, GateDto, MessageDto, TaskDetailDto, TaskEventDto, WorkItemDto } from '../../contracts/api'
import {
  artifactToFeedAttachment, feedGates, itemStatusDetail, kernelEventsWithoutHeartbeats,
  kernelStateLabel, sortFeedEntries, taskEventToFeedEntry, taskMessagesToFeedEntries,
  type FeedAttachment, type FeedEntry,
} from './activityFeedAdapter'

/** One kernel event may carry a DiffStat → a Multica commit attachment block.
 * W-A10 (cheap DiffStat-only downgrade): +/- only when the event really has
 * them; no PR URL, no invented checks. */
export function eventAttachment(event: TaskEventDto): FeedAttachment | null {
  if (event.additions == null && event.deletions == null) return null
  return {
    kind: 'commit', sha: event.id.slice(0, 7), title: event.path ?? event.summary,
    added: event.additions ?? undefined, removed: event.deletions ?? undefined,
  }
}

export interface KernelFeedInput {
  readonly item: WorkItemDto
  readonly events: readonly TaskEventDto[]
  /** `TaskDetailDto.gates` (open gates → status/gate rows, W-A03). */
  readonly gates?: readonly GateDto[]
  /** `store.messages` with task_ref / blocks (W-A09, optional W1). */
  readonly messages?: readonly MessageDto[]
}

/** Full kernel projection for ONE task. Conversations can stay mock; this maps
 * the real hooks so the right drawer can be switched over later. */
export function feedKernelActivity(input: KernelFeedInput): readonly FeedEntry[] {
  const { item, events, gates = [], messages = [] } = input
  // W-A02: heartbeats are dropped in the adapter path, not only TaskTimeline.
  const rows: FeedEntry[] = kernelEventsWithoutHeartbeats(events).map((event) => {
    const base = taskEventToFeedEntry(event)
    const attachment = eventAttachment(event)
    return attachment ? { ...base, attachments: [attachment] } : base
  })
  // W-A03: open gate rows ride the feed; resolution stays in the peek sheet.
  rows.push(...feedGates(gates, item.id))
  // W-A04: WorkItemDto.artifacts → attachment blocks with the real kernel uri.
  const artifacts: readonly FeedAttachment[] = item.artifacts.map(artifactToFeedAttachment)
  if (artifacts.length) {
    rows.push({
      type: 'comment', id: `${item.id}-artifacts`, actor_type: 'agent', actor_id: item.plugin || 'worker',
      actor_name: '工作机', created_at: item.updated_at, content: '任务产物',
      attachments: artifacts,
      actor: { type: 'agent', id: item.plugin || 'worker', name: '工作机' },
    })
  }
  // W-A09: kernel conversation messages bound to this task become comment bubbles.
  rows.push(...taskMessagesToFeedEntries(messages, item.id))
  // W-A08: one status row, anchored to the task's real updated_at (not now()).
  rows.push({
    type: 'activity', id: `${item.id}-state-${item.iteration}`, actor_type: 'system', actor_id: 'kernel',
    actor_name: '内核', created_at: item.updated_at, action: 'status_changed',
    details: { ...itemStatusDetail(item), to_label: kernelStateLabel(item.state) },
    actor: { type: 'system', id: 'kernel', name: '内核' },
  })
  return sortFeedEntries(rows)
}

/** W-A01 seam for `TaskDetailDto` (the whole GET /user/tasks/{id} body). */
export function feedFromTaskDetail(detail: TaskDetailDto, messages: readonly MessageDto[] = []): readonly FeedEntry[] {
  return feedKernelActivity({ item: detail.task, events: detail.events, gates: detail.gates, messages })
}

/** Multica issueKeys.timeline equivalent: a stable per-task key for invalidation. */
export const feedTimelineKey = (taskId: string) => `feed:timeline:${taskId}`

/** Kernel artifact DTO → attachment block (kept for the artifact renderer seam). */
export const feedArtifact = (artifact: ArtifactDto) => artifactToFeedAttachment(artifact)

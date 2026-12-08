/* SA-44 · Kernel → Multica activity feed hook map (display-only seam).
 *
 * Sources: packages/views/issues/hooks/use-issue-timeline.ts (issueTimelineOptions
 * + commentToTimelineEntry), packages/views/issues/surface/activity.ts
 * (deriveIssueSurfaceActivity), packages/views/issues/components/activity-text.ts
 * (formatActivity), packages/views/issues/components/pull-request-list.tsx
 * (PR +/- checks), packages/core/issues/queries.ts issueKeys.timeline.
 *
 * Pivot's kernel already exposes TaskEventDto via useTaskEvents; the adapter
 * converts those rows into Multica TimelineEntry "activity" rows and lifts the
 * structured diff counts into a PR/commit card, so the display shell can later
 * be fed by nothing but real events. WorkItemDto.artifacts become attachment
 * blocks; state/iteration/updated_at become status_changed details.
 */
import type { ArtifactDto, TaskEventDto, WorkItemDto } from '../../contracts/api'
import { artifactToFeedAttachment, itemStatusDetail, taskEventToFeedEntry, type FeedAttachment, type FeedEntry } from './activityFeedAdapter'

/** One kernel event may carry a diff → a Multica PR/commit attachment block. */
export function eventAttachment(event: TaskEventDto): FeedAttachment | null {
  if (event.additions == null && event.deletions == null) return null
  return {
    kind: 'commit', sha: event.id.slice(0, 7), title: event.path ?? event.summary,
    added: event.additions ?? undefined, removed: event.deletions ?? undefined,
  }
}

/** Full kernel projection for ONE task. Conversations can stay mock; this maps
 * the real hooks so the right drawer can be switched over later. */
export function feedKernelActivity(item: WorkItemDto, events: readonly TaskEventDto[], now = new Date().toISOString()): readonly FeedEntry[] {
  const rows: FeedEntry[] = events.map((event) => {
    const base = taskEventToFeedEntry(event)
    const attachment = eventAttachment(event)
    return attachment ? { ...base, attachments: [attachment] } : base
  })
  const artifacts: readonly FeedAttachment[] = item.artifacts.map(artifactToFeedAttachment)
  if (artifacts.length) {
    rows.push({
      type: 'comment', id: `${item.id}-artifacts`, actor_type: 'agent', actor_id: item.plugin || 'worker',
      actor_name: '工作机', created_at: item.updated_at, content: '任务产物',
      attachments: artifacts,
      actor: { type: 'agent', id: item.plugin || 'worker', name: '工作机' },
    })
  }
  rows.push({
    type: 'activity', id: `${item.id}-state-${item.iteration}`, actor_type: 'system', actor_id: 'kernel',
    actor_name: '内核', created_at: now, action: 'status_changed', details: itemStatusDetail(item),
    actor: { type: 'system', id: 'kernel', name: '内核' },
  })
  return rows
}

/** Multica issueKeys.timeline equivalent: a stable per-task key for invalidation. */
export const feedTimelineKey = (taskId: string) => `feed:timeline:${taskId}`

/** Kernel artifact DTO → attachment block (kept for the artifact renderer seam). */
export const feedArtifact = (artifact: ArtifactDto) => artifactToFeedAttachment(artifact)

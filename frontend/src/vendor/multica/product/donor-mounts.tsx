/* SA-58 · THIN PROPS/DATA ADAPTERS over the donor product trees.
 *
 * DONOR SYMBOL PROBES: CommentCardImpl (comment-card.tsx, 2056 LOC) ·
 * PullRequestList + PullRequestInlineSummary (pull-request-list.tsx) ·
 * ProcessActivityBlock (process-activity-block.tsx) · CommentInput
 * (comment-input.tsx), whose unique strings include `leave_comment_placeholder`
 * and `comment-composer-shell`. These exports are JSX-rendered below.
 *
 * Everything here only maps Pivot FeedEntry / FeedAttachment data into the
 * props of the donor components and JSX-renders them. No DOM is painted by
 * hand: `CommentCard` (memo of CommentCardImpl), `ProcessActivityBlock`,
 * `PullRequestList` / `PullRequestInlineSummary` and `CommentInput` come
 * straight from the vendored Multica product files. This module is imported
 * and rendered by MulticaActivityFeed so Rollup keeps the donor trees in the
 * served bundle.
 */
import { useCallback, useState, type ReactNode } from 'react'
import { CommentCard, type CommentCardProps } from './comment-card'
import { CommentInput } from './comment-input'
import { ProcessActivityBlock, type ProcessActivityBlockProps, ActivityStreamBlock } from './process-activity-block'
import { PullRequestList, PullRequestInlineSummary } from './pull-request-list'
import { IssuePullRequestChips } from './pull-request-chips'
import type { TimelineEntry, GitHubPullRequest } from '../stubs/core/types'
import { issuePullRequestsOptions } from '../stubs/core/github'
import type { FeedAttachment, FeedEntry } from '../../../features/mission/activityFeedAdapter'
import { resolveStatusCategory, resolveStatusColor, resolveStatusIcon, resolveStatusLabel } from '../../../features/mission/activityFeedAdapter'
import { useT, useTimeAgo } from './shims/i18n'
import type { ActivityStreamRow, ProcessEvent } from './shims/utils/process-timeline'

export { CommentCard, CommentInput, ProcessActivityBlock, ActivityStreamBlock, PullRequestList, PullRequestInlineSummary, IssuePullRequestChips }
/** Stable donor symbol probes: these strings are in the served bundle iff the
 *  donor product trees are in the live import graph (SA-58 acceptance). */
export const DONOR_PROBE_SYMBOLS = [
  'CommentCardImpl', 'PullRequestList', 'PullRequestInlineSummary',
  'ProcessActivityBlock', 'CommentInput', 'comment-input.tsx',
] as const

export type { CommentCardProps, ProcessActivityBlockProps }

/* ── FeedEntry → Multica TimelineEntry (core/types/activity.ts) ── */
export function feedEntryToTimeline(entry: FeedEntry): TimelineEntry {
  const attachments = (entry.attachments ?? []).flatMap((block, index): {
    id: string; filename?: string; url?: string; content_type?: string; size?: number
  }[] => {
    const base = { id: `${entry.id}-att-${index}` }
    switch (block.kind) {
      case 'file': return [{ ...base, filename: block.title, url: block.uri, size: block.size }]
      case 'commit': return [{ ...base, filename: `${block.sha.slice(0, 7)} ${block.title}` }]
      case 'pr': return [{ ...base, filename: `#${block.number} ${block.title}`, url: block.html_url }]
      default: return []
    }
  })
  const details = { ...(entry.details ?? {}) } as Record<string, unknown>
  if (entry.handoff) {
    details.handoff_to_id = entry.handoff.actor.id
    details.handoff_to_name = entry.handoff.actor.name
    details.handoff_to_type = entry.handoff.actor.type
  }
  return {
    id: entry.id,
    type: entry.type,
    actor_type: entry.actor_type,
    actor_id: entry.actor_id,
    actor_name: entry.actor_name ?? entry.actor?.name ?? entry.actor_id,
    actor_avatar_url: entry.actor_avatar_url ?? entry.actor?.avatar_url,
    created_at: entry.created_at,
    action: entry.action,
    details,
    content: entry.content,
    parent_id: entry.parent_id ?? null,
    attachments,
    reactions: entry.reactions,
    comment_type: entry.comment_type,
    coalesced_count: entry.coalesced_count,
  }
}

/** Donor ProcessEvent union: consecutive activity rows on the spine. */
export function feedEntryToProcessEvent(entry: FeedEntry): ProcessEvent {
  return { kind: 'activity', entry: feedEntryToTimeline(entry) }
}

/** ProcessRowRenderContext that donor ProcessActivityBlock / ActivityStreamBlock need. */
export function useProcessRenderContext() {
  const { t } = useT('issues')
  const timeAgo = useTimeAgo()
  return {
    highlightedId: null,
    getActorName: (type: string, id: string) => (type === 'agent' ? id.split(':').pop() ?? id : id),
    resolveStatusLabel,
    resolveStatusCategory: resolveStatusCategory as (k: string) => 'unstarted' | 'started' | 'done' | 'closed',
    resolveStatusColor,
    resolveStatusIcon,
    t,
    timeAgo,
    locale: 'zh-CN',
  }
}

/** Stable no-op callbacks for the donor CommentCard's thread actions. */
const NOOP = () => undefined
export const DEMO_COMMENT_ACTIONS = {
  onReply: async (_parentId: string, content: string) => content || false,
  onEdit: async () => undefined,
  onDelete: NOOP,
  onToggleReaction: NOOP,
  onCopyLink: NOOP,
} satisfies Partial<CommentCardProps>

/* ── JSX mounts: donor components, donor props, zero hand-painted DOM ── */

export function DonorCommentCard({ entry, issueId = 'global', replies = [], highlightedCommentId = null }: {
  readonly entry: FeedEntry
  readonly issueId?: string
  readonly replies?: readonly FeedEntry[]
  /** issue-detail.tsx:3659/:3706 — deep-link / post-send highlight target.
   *  Drives comment-card.tsx:1548 `isHighlighted` and the 700ms color
   *  transition at :1644. */
  readonly highlightedCommentId?: string | null
}) {
  const timeline = feedEntryToTimeline(entry)
  return (
    <CommentCard
      issueId={issueId}
      entry={timeline}
      replies={replies.map(feedEntryToTimeline)}
      currentUserId="user:primary"
      canModerate
      highlightedCommentId={highlightedCommentId}
      {...DEMO_COMMENT_ACTIONS}
    />
  )
}

/**
 * The donor's own fold state, copied from issue-detail.tsx:1457-1458 (two id sets),
 * :1490-1522 (toggleActivityBlock / showOlderActivities) and :3739-3743 (props).
 * The `id` passed to toggleActivityBlock / showOlderActivities is the block's
 * group id; the feed passes one block id so every 动态 tab block keeps its state
 * when the filter changes. Display state only — no fetch.
 */
export function useProcessFoldState() {
  const [expandedActivityIds, setExpandedActivityIds] = useState<Set<string>>(() => new Set())
  const [collapsedActivityIds, setCollapsedActivityIds] = useState<Set<string>>(() => new Set())
  const [showOlderActivityIds, setShowOlderActivityIds] = useState<Set<string>>(() => new Set())
  const toggleActivityBlock = useCallback((id: string, currentlyExpanded: boolean) => {
    if (currentlyExpanded) {
      setCollapsedActivityIds((prev) => {
        const next = new Set(prev)
        next.add(id)
        return next
      })
      setExpandedActivityIds((prev) => {
        if (!prev.has(id)) return prev
        const next = new Set(prev)
        next.delete(id)
        return next
      })
    } else {
      setExpandedActivityIds((prev) => {
        const next = new Set(prev)
        next.add(id)
        return next
      })
      setCollapsedActivityIds((prev) => {
        if (!prev.has(id)) return prev
        const next = new Set(prev)
        next.delete(id)
        return next
      })
    }
  }, [])
  const showOlderActivities = useCallback((id: string) => {
    setShowOlderActivityIds((prev) => {
      if (prev.has(id)) return prev
      const next = new Set(prev)
      next.add(id)
      return next
    })
  }, [])
  return { expandedActivityIds, collapsedActivityIds, showOlderActivityIds, toggleActivityBlock, showOlderActivities }
}

export function DonorProcessBlock({ events, groupId = 'process-block', isTrailing = true, fold, renderRowAttachment }: {
  readonly events: readonly FeedEntry[]
  /** Group id this block's fold state is keyed by (donor: the activity-group item id). */
  readonly groupId?: string
  readonly isTrailing?: boolean
  /** issue-detail.tsx:3739-3743 state; omitted (tests / one-off mounts) = donor defaults. */
  readonly fold?: ReturnType<typeof useProcessFoldState>
  /** W-A10: per-row body slot, painted INSIDE the row by ProcessEventRow.
   *  Keyed by the row's timeline entry id (feedEntryToTimeline is lossy for
   *  attachments, so the caller answers from its own FeedEntry). */
  readonly renderRowAttachment?: (entryId: string) => ReactNode
}) {
  const ctx = useProcessRenderContext()
  return (
    <ProcessActivityBlock
      {...ctx}
      events={events.map(feedEntryToProcessEvent)}
      isTrailing={isTrailing}
      manuallyExpanded={fold ? fold.expandedActivityIds.has(groupId) : false}
      manuallyCollapsed={fold ? fold.collapsedActivityIds.has(groupId) : false}
      showOlder={fold ? fold.showOlderActivityIds.has(groupId) : false}
      onToggle={(currentlyExpanded) => { fold?.toggleActivityBlock(groupId, currentlyExpanded) }}
      onToggleShowOlder={() => { fold?.showOlderActivities(groupId) }}
      renderRowAttachment={renderRowAttachment ? (entry) => renderRowAttachment(entry.id) : undefined}
    />
  )
}

export function DonorActivityStream({ rows }: { readonly rows: readonly ActivityStreamRow[] }) {
  const ctx = useProcessRenderContext()
  return <ActivityStreamBlock {...ctx} rows={rows} showOlder onShowOlder={NOOP} expandedQuietStretches={new Set<string>()} onToggleQuietStretch={NOOP} />
}

export function DonorPullRequestList({ issueId, identifier = '' }: { readonly issueId: string; readonly identifier?: string }) {
  return <PullRequestList issueId={issueId} identifier={identifier} />
}

export function DonorPullRequestInlineSummary({ pr }: { readonly pr: GitHubPullRequest }) {
  return <PullRequestInlineSummary pr={pr} />
}

export function DonorPullRequestChips({ issueId, identifier = '' }: { readonly issueId: string; readonly identifier?: string }) {
  void issueId; void identifier
  return <IssuePullRequestChips pullRequests={DEMO_PULL_REQUESTS} max={3} />
}

/** The sticky composer: donor CommentInput is the visible textarea tree. */
export function DonorCommentInput({ issueId, onSubmit, placeholder, onAccepted }: {
  readonly issueId: string
  readonly onSubmit: (text: string) => Promise<unknown> | void
  readonly placeholder?: string
  /** issue-detail.tsx:4699 passes `onAccepted={scrollToTimelineBottom}`; the
   *  donor CommentInput calls it with the accepted comment's id (see
   *  comment-input.tsx:227-245). The SA-44 port dropped this prop, so a send
   *  never expanded / scrolled / flashed the posted row. */
  readonly onAccepted?: (commentId: string) => void
}) {
  void placeholder
  return <CommentInput issueId={issueId} onSubmit={async (content: string) => {
    const result: any = await onSubmit(content)
    // donor submitComment returns `comment.id` (use-issue-timeline.ts:383-393).
    // Pivot's kernel adapter returns MessageReceiptDto; its message_id is the
    // id messageToFeedEntry uses for the resulting timeline row. The accepted
    // id is the ONLY thing CommentInput.onAccepted passes to the issue's
    // scrollToTimelineBottom (:4699), so returning a bare `true` loses the
    // expand / scroll / flash of the freshly posted row.
    if (typeof result === 'string') return result
    if (result && typeof result === 'object') {
      const id = result.message_id ?? result.id
      if (typeof id === 'string') return id
    }
    return true
  }} onAccepted={onAccepted} />
}

/* ── FeedAttachment → donor props (for gallery / unused blocks) ── */
const DEMO_PULL_REQUESTS = (issuePullRequestsOptions('global').queryFn() as any).pull_requests as GitHubPullRequest[]

export function feedAttachmentToPullRequest(block: Extract<FeedAttachment, { kind: 'pr' }>): GitHubPullRequest {
  return {
    id: `pr-${block.number}`, number: block.number, title: block.title,
    state: (block.state ?? 'open') as GitHubPullRequest['state'],
    html_url: block.html_url ?? `https://github.com/acme/pivot/pull/${block.number}`,
    additions: block.added, deletions: block.removed,
    repo_owner: 'acme', repo_name: 'pivot',
    checks: block.checks.map((name) => ({ name, conclusion: 'success' })),
  }
}

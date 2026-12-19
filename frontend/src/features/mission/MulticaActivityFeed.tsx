/* SA-58 · Donor JSX mount of the Multica activity/comment/PR/composer trees.
 *
 * The right-drawer feed JSX-renders the real donor product components:
 *   comment-card.tsx            → CommentCard (memo of CommentCardImpl)
 *   process-activity-block.tsx  → ProcessActivityBlock
 *   pull-request-list.tsx       → PullRequestList / PullRequestInlineSummary
 *   comment-input.tsx           → CommentInput (the ONE visible textarea)
 * via product/donor-mounts.tsx, which is a props/data adapter ONLY (no DOM).
 * Cards, PR rows, process rows and the composer are painted by donor JSX; the
 * adapter below only maps Pivot FeedEntry → donor TimelineEntry/ProcessEvent.
 *
 * HY4 · the conversation column follows the donor issue-detail.tsx peek column
 * (issue-detail.tsx:3968 `mx-auto w-full px-6 py-5`, :4404-4477 activity
 * section, :4614 timeline, :4641-4703 sticky composer) and its donor children:
 *   comment-card.tsx            → the message card (`data-mc="comment"` Card)
 *   comment-input.tsx           → the 「留下评论...」 composer
 *   composer-frame.tsx          → the h-9 toolbar / QUIET_SEND_CLASS
 *   composer-dock.tsx           → the floating "jump to latest" dock
 *   use-run-comment-motion.ts   → WAAPI reveal (fast/ease-out, reduced-motion)
 * The donor's `my-8 border-t` divider (:4402) belongs AFTER the issue title,
 * properties and description; a global conversation has none of those, so the
 * `mt-8 border-t pt-6` wrapper that used to open the 动态 section is gone. */
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { Bot } from 'lucide-react'
import { EarlierRows, useHistoryWindow } from '../../ui/HistoryWindow'
import { TRAILING_PROCESS_VISIBLE_LIMIT } from '../../vendor/multica/product/shims/utils/process-timeline'
import { cn } from '../../vendor/multica/components/cn'
import { UI_MOTION_DURATION } from '../../vendor/multica/stubs/ui/lib/motion'
import { revealElement } from '../../vendor/multica/product/shims/use-run-comment-motion'
/* SA-58 step 2 · demo imports that STAY. Each was checked against
 * /workspace/multica for a product counterpart and none is usable without
 * losing visible display; see RESULT.md:
 *   FeedAvatar / AvatarStack — the product avatar is ActorAvatar
 *     (packages/ui/components/common/actor-avatar.tsx), but the vendored port
 *     (components/actor-avatar.tsx) hardcodes data-type="member", voids
 *     actorType/avatarUrl and always paints initials, so it cannot show the
 *     agent Bot glyph / provider mark the demo Avatar paints.
 *   PROVIDER_MARKS — product ProviderLogo is keyed by lowercase slug and
 *     imports 7 static assets; no display-name → mark map exists.
 *   ENTER — landing-page entrance only. The product comment rows mount still and
 *     reveal through revealElement (comment-card.tsx:1411, :1567; useRunCommentMotion),
 *     so the 300ms slide-in + 40ms stagger is NOT applied to timeline rows.
 *   PullRequest (hero-blocks PR attachment card) — landing-page only, no
 *     product counterpart. product/pull-request-list.tsx
 *     (PullRequestInlineSummary / PullRequestList) and
 *     product/pull-request-chips.tsx (IssuePullRequestChips) only paint a
 *     state icon + #number (or a sidebar row that fetches by issue id); none of
 *     them can carry this card's title, +added/−removed row and the per-check
 *     rows, so switching would lose visible display. Kept as-is for display.
 *   Checklist / LoadChart / BarList / TimeoutChart / ReportCluster / Replies
 *     — hero-blocks only; these carry live feed display, so they stay rather
 *     than dropping the blocks from the UI. */
import { FeedAvatar, AvatarStack as DonorAvatarStack, PROVIDER_MARKS } from '../../vendor/multica/demo/mock-kit'
import {
  Checklist as DonorChecklist,
  PullRequest as DonorPullRequest,
  LoadChart as DonorLoadChart,
  BarList as DonorBarList,
  TimeoutChart as DonorTimeoutChart,
  ReportCluster as DonorReportCluster,
  Replies as DonorReplies,
} from '../../vendor/multica/demo/hero-blocks'
import { useT } from '../../vendor/multica/product/shims/i18n'
import { QUIET_SEND_CLASS } from '../../vendor/multica/product/composer-frame'
import { setComposerUploadHandler } from '../../vendor/multica/product/composer-upload'
import { COMPOSER_DOCK_GAP, ComposerDock, JumpToLatestButton } from '../../vendor/multica/product/composer-dock'
import { useJumpToLatest } from '../../vendor/multica/product/shims/hooks/use-jump-to-latest'
import { useNewCommentsWhileAway } from '../../vendor/multica/product/shims/hooks/use-new-comments-while-away'
import { useCommentBodyFoldStore } from '../../vendor/multica/stubs/core/issues/stores'
import { StatusIcon } from '../../vendor/multica/product/status-icon'
import { CommitCard, PullRequestChip } from '../../vendor/multica/product/pull-request-card'
import { registerGlobalComposerFocus } from './composerFocusBridge'
import type { CardAction } from '../../contracts/api'
import { KernelTransport } from '../../lib/transport'
import {
  CommentCard, CommentInput, ProcessActivityBlock, PullRequestList, PullRequestInlineSummary,
  DonorCommentCard, DonorProcessBlock, useProcessFoldState, DonorPullRequestList, DonorPullRequestInlineSummary,
  DonorCommentInput, feedAttachmentToPullRequest, DONOR_PROBE_SYMBOLS,
} from '../../vendor/multica/product/donor-mounts'
import type {
  FeedActor, FeedAttachment, FeedEntry,
} from './activityFeedAdapter'
import { MULTICA_UNUSED_BLOCKS } from './activityFeedAdapter'
import {
  resolveStatusCategory, resolveStatusColor, resolveStatusIcon,
} from './activityFeedAdapter'

/* Keep donor symbols in this module's live import graph as type-level
 * references to the JSX mounts above (Rollup tree-shake guard). */
void [CommentCard, CommentInput, ProcessActivityBlock, PullRequestList, PullRequestInlineSummary]

/* ── Working chip keeps the donor layout/classes (AvatarStack + isWorking frame) ── */
/** SA-62 W0 rework: on the kernel path the actor is product-neutral (`Worker`,
 * no provider mark) so no Multica demo actor / competitor name paints on a live
 * header. Demo/gallery callers may still pass FEED_ACTORS.TRIAGE (kernel=false). */
export const FEED_ACTORS_KERNEL_WORKER: FeedActor = {
  type: 'agent', id: 'kernel:worker', name: 'Worker', provider: '',
}

export function FeedWorkingChip({ actor, label }: { readonly actor: FeedActor; readonly label?: string }) {
  const { t } = useT('issues')
  const actors = [{ ...actor, kind: actor.type === 'member' ? 'member' as const : 'agent' as const, initials: actor.initials ?? actor.name.slice(0, 2), provider: actor.provider ?? '' }]
  return (
    <span className="flex h-7 items-center gap-1.5 rounded-md bg-brand/5 px-1.5 animate-in fade-in duration-300 motion-reduce:animate-none" data-mc="issue-working-chip">
      <DonorAvatarStack actors={actors as never} size={16} />
      <span className="text-caption whitespace-nowrap text-info">{label ?? t(($: any) => $.agent_live.is_working, { name: actor.name })}</span>
    </span>
  )
}

/** Product StatusIcon mount (Multica status-icon.tsx) for callers that only have a status key. */
export function FeedCustomStatusIcon({ status, className = 'h-4 w-4 shrink-0' }: { readonly status?: string; readonly className?: string }) {
  const key = status ?? 'todo'
  return (
    <StatusIcon
      status={key}
      category={resolveStatusCategory(key) as 'unstarted' | 'started' | 'done' | 'closed'}
      color={resolveStatusColor(key)}
      icon={resolveStatusIcon(key)}
      className={className}
    />
  )
}

/** W-A04: kernel `ArtifactDto.uri` → donor AttachmentList file block with the
 * SOLE transport href resolver (no new HTTP client). Same donor classes. */
function AttachmentFile({ block }: { readonly block: Extract<FeedAttachment, { kind: 'file' }> }) {
  const href = block.uri ? new KernelTransport().resolveHref(block.uri) : undefined
  return (
    <div className="mt-2.5 rounded-lg border border-border bg-muted/30 px-3 py-2 text-caption" data-mc="attachment-file">
      {href ? <a href={href} target="_blank" rel="noopener noreferrer" data-kernel-artifact="file" title={block.title}>{block.title}</a> : block.title}
      {block.size != null ? <span className="ml-1.5 text-muted-foreground">{block.size} B</span> : null}
    </div>
  )
}

/* ── Attachment blocks: donor hero-blocks / PR list for PR entries ── */
function AttachmentList({ attachments }: { readonly attachments: readonly FeedAttachment[] }) {
  return (
    <>
      {attachments.map((block, index) => {
        const key = `${block.kind}-${index}`
        switch (block.kind) {
          case 'checklist':
            return <DonorChecklist key={key} title={block.title} items={[...block.items]} />
          case 'pr':
            return (
              <div key={key} data-mc="pull-request-attachment" className="mt-2.5 rounded-lg border border-border">
                <span className="px-3 py-2"><DonorPullRequestInlineSummary pr={feedAttachmentToPullRequest(block)} /></span>
                <PrAttachmentRecipe number={block.number} title={block.title} added={block.added} removed={block.removed} checks={block.checks} state={block.state} htmlUrl={block.html_url} />
              </div>
            )
          case 'commit':
            return <CommitCard key={key} sha={block.sha} title={block.title} added={block.added} removed={block.removed} checks={block.checks} />
          case 'load-chart':
            return <DonorLoadChart key={key} />
          case 'bar-list':
            return <DonorBarList key={key} title={block.title} aside={block.aside ?? ''} bars={block.bars.map((b) => ({ label: b.label, value: b.value }))} />
          case 'reports':
            return <DonorReportCluster key={key} reports={block.reports.map((r) => ({ source: r.source, from: r.from, quote: r.quote }))} />
          case 'sent':
            return <div key={key} data-mc="sent-list"><DonorReplies people={block.people.map((p) => ({ initials: p.initials, name: p.name }))} /></div>
          case 'chart':
            return <div key={key} data-mc="attachment-chart"><div data-mc="attachment-chart"><DonorTimeoutChart /></div></div>
          case 'file':
            return (
              <AttachmentFile key={key} block={block} />
            )
          default:
            return null
        }
      })}
    </>
  )
}

/** PR attachment card recipe (hero-blocks PullRequest), fed by donor PR summary.
 *  Landing-page only, no product counterpart; kept to preserve display. */
function PrAttachmentRecipe({ number, title, added, removed, checks, state = 'open', htmlUrl }: {
  readonly number: number; readonly title: string; readonly added: number; readonly removed: number
  readonly checks: readonly string[]; readonly state?: string; readonly htmlUrl?: string
}) {
  void [state, htmlUrl]
  return <DonorPullRequest number={number} title={title} added={added} removed={removed} checks={[...checks]} />
}

/** Thin data adapter: Pivot FeedEntry → donor card JSX (no hand-painted card).
 *  The card itself is donor comment-card.tsx's `Card data-mc="comment"`. The
 *  wrapper below is the donor timeline row: issue-detail.tsx:4614 `mt-4` +
 *  Virtuoso's `flex flex-col gap-3`, and use-run-comment-motion.ts's
 *  `revealElement(..., UI_MOTION_DURATION.fast * 1000, 4)` for an arriving row
 *  (issue-detail.tsx:1637 useNewRunIds → comment-card.tsx:1280
 *  useRunCommentMotion). First mount stays still, reduced motion is a no-op.
 *  The attachment indent is the donor's own `mt-1.5 pl-12 pr-4
 *  max-md:pl-3 max-md:pr-3` (comment-card.tsx:1175). */
function CommentCardFromEntry({ entry, issueId, highlightedCommentId }: { readonly entry: FeedEntry; readonly issueId?: string; readonly highlightedCommentId?: string | null }) {
  const rowRef = useRef<HTMLDivElement>(null)
  const knownIds = useRef<Set<string> | null>(null)
  // The feed owns the "which rows are new" state the donor's useNewRunIds
  // would derive from commentTasks; same rule: no reveal on the initial mount.
  const mounted = knownIds.current !== null
  const newRow = mounted && !knownIds.current!.has(entry.id)
  useEffect(() => {
    const known = knownIds.current ?? (knownIds.current = new Set<string>())
    known.add(entry.id)
  }, [entry.id])
  useEffect(() => {
    if (!newRow) return
    const anim = revealElement(rowRef.current, UI_MOTION_DURATION.fast * 1000, 4)
    return () => { anim?.cancel() }
  }, [newRow, entry.id])
  return (
    <div ref={rowRef} data-mc="comment-timeline-row">
      <DonorCommentCard entry={entry} issueId={issueId} highlightedCommentId={highlightedCommentId} />
      <div data-mc="comment-attachments" className="mt-1.5 pl-12 pr-4 max-md:pl-3 max-md:pr-3">
        <AttachmentList attachments={entry.attachments ?? []} />
      </div>
    </div>
  )
}

export function FeedEntryRow({ entry }: { readonly entry: FeedEntry }) {
  if (entry.type === 'comment') return <CommentCardFromEntry entry={entry} />
  return <DonorProcessBlock events={[entry]} />
}

export function ActivityFilterTabs({ value, onChange, discussionCount, processEventCount }: {
  readonly value: 'all' | 'comments' | 'activity'
  readonly onChange: (next: 'all' | 'comments' | 'activity') => void
  readonly discussionCount: number
  readonly processEventCount: number
}) {
  const { t } = useT('issues')
  // Labels and classes are the donor's own (issue-detail.tsx:4417-4421, :4432-4443):
  // 全部 / 仅评论 / 系统动态 from locales/zh-Hans/issues.json timeline.filter_*.
  const tabs = [
    { value: 'all' as const, label: t(($: any) => $.timeline.filter_all), count: null },
    { value: 'comments' as const, label: t(($: any) => $.timeline.filter_comments), count: discussionCount },
    { value: 'activity' as const, label: t(($: any) => $.timeline.filter_activity), count: processEventCount },
  ]
  return (
    <div role="tablist" aria-label={t(($: any) => $.timeline.filter_label)} data-timeline-filter className="inline-flex items-center gap-0.5 rounded-md bg-muted p-0.5">
      {tabs.map((tab, index) => {
        const active = value === tab.value
        return (
          <button key={tab.value} type="button" role="tab" aria-selected={active} tabIndex={active ? 0 : -1}
            onClick={() => onChange(tab.value)}
            onKeyDown={event => {
              if (!['Home', 'End', 'ArrowLeft', 'ArrowRight'].includes(event.key)) return
              event.preventDefault()
              const next = event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1
                : (index + (event.key === 'ArrowLeft' ? -1 : 1) + tabs.length) % tabs.length
              event.currentTarget.parentElement?.querySelectorAll('button')[next]?.focus()
              onChange(tabs[next]!.value)
            }}
            className={cn(
              'inline-flex items-center gap-1 whitespace-nowrap rounded-sm px-2 py-0.5 text-caption font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
              active ? 'bg-surface text-foreground shadow-[var(--surface-shadow)]' : 'text-muted-foreground hover:text-foreground',
            )}>
            <span>{tab.label}</span>
            {tab.count !== null ? <span className="text-micro tabular-nums text-muted-foreground">{tab.count}</span> : null}
          </button>
        )
      })}
    </div>
  )
}

/**
 * The visible composer is donor CommentInput (comment-input.tsx), wrapped by a
 * registration effect for the focus bridge. `MulticaCommentComposer` is a
 * backwards-compatible name for callers, not a local shell.
 */
export function MulticaCommentComposer({ onSubmit, issueId = 'global', placeholder, disabled = false, onAttach, onAccepted }: {
  readonly onSubmit: (text: string) => Promise<unknown> | void
  readonly issueId?: string
  readonly placeholder?: string
  readonly disabled?: boolean
  readonly onAttach?: (files: readonly File[]) => void
  readonly onAccepted?: (commentId: string) => void
}) {
  const hostRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const focus = () => {
      const input = hostRef.current?.querySelector<HTMLTextAreaElement>('[data-mc="comment-composer-input"]')
      if (typeof input?.focus === 'function') {
        input.focus({ preventScroll: true })
        return
      }
      // The donor registered the same editor; this fallback covers a mount
      // whose child effect has not run yet.
      const inputByTag = hostRef.current?.querySelector<HTMLTextAreaElement>('textarea')
      inputByTag?.focus?.({ preventScroll: true })
    }
    const unregister = registerGlobalComposerFocus(issueId, focus)
    return unregister
  }, [issueId])
  useEffect(() => {
    const input = hostRef.current?.querySelector<HTMLElement>('[data-mc="comment-composer-input"]')
    if (!input) return
    if (disabled) {
      input.setAttribute('disabled', '')
      input.setAttribute('aria-disabled', 'true')
    } else {
      input.removeAttribute('disabled')
      input.removeAttribute('aria-disabled')
    }
  }, [disabled, issueId])
  // W-A04 donor data flow (comment-input.tsx:375 → shims/editor useLazyEditor
  // → composer-upload.ts): the donor FileUploadButton's own hidden input calls
  // onSelect(file) → lazy.uploadOrQueue([file]), which this host registers to
  // the SOLE KernelTransport upload path. No capture-phase click interception,
  // no second file input, no local button: the composer's DOM is donor JSX.
  useEffect(() => {
    setComposerUploadHandler(disabled ? null : (onAttach ?? null))
    return () => setComposerUploadHandler(null)
  }, [disabled, onAttach])
  const submit = useCallback(async (text: string) => {
    if (disabled) return false
    return onSubmit(text)
  }, [disabled, onSubmit])
  return (
    <div ref={hostRef} data-mc="comment-composer-host" data-testid="comment-composer-shell"
      data-disabled={disabled ? 'true' : undefined} aria-disabled={disabled || undefined}>
      <DonorCommentInput key={issueId} issueId={issueId} onSubmit={submit} placeholder={placeholder} onAccepted={onAccepted} />
      {disabled ? <span data-mc="composer-disabled" className="sr-only" /> : null}
    </div>
  )
}

function StickyComposer({ children }: { readonly children: ReactNode }) {
  // issue-detail.tsx:4674-4703 — `mt-4`, sticky bottom-0 and the 16px fade
  // above (before:bottom-full before:h-4) exactly cover that gap at rest.
  // -mb-5 is the peek's column-padding swallow (issue-detail.tsx:4682).
  // `relative` is load-bearing: the donor `ComposerDock` is `absolute`, and
  // `bottom-full` measures from this box's top edge.
  return (
    <div className="sticky bottom-0 z-10 bg-background pb-4 mt-4 -mb-5 before:pointer-events-none before:absolute before:inset-x-0 before:bottom-full before:h-4 before:bg-gradient-to-t before:from-background before:to-transparent relative"
      data-composer-dock-anchor="">
      {children}
    </div>
  )
}

/** Unused Multica display blocks embedded in the timeline context (no museum
 *  sibling label / dashed gallery). All four donor product trees are painted
 *  here too, so the donor JSX is visible in the default feed. */
export function MulticaUnusedBlocksGallery({ blocks, issueId = 'global' }: { readonly blocks: readonly FeedAttachment[]; readonly issueId?: string }) {
  const demoProcess: FeedEntry[] = [
    { type: 'activity', id: 'unused-status-1', actor_type: 'agent', actor_id: 'a1', actor_name: 'Triage Agent', created_at: new Date().toISOString(), action: 'status_changed', details: { from: 'todo', to: 'in_progress', handoff_to_id: 'agent:coder', handoff_to_name: 'Codex' } },
    { type: 'activity', id: 'unused-status-2', actor_type: 'member', actor_id: 'm1', actor_name: 'Nora', created_at: new Date().toISOString(), action: 'status_changed', details: { from: 'in_progress', to: 'in_review' } },
    { type: 'activity', id: 'unused-created', actor_type: 'member', actor_id: 'm1', actor_name: 'Nora', created_at: new Date().toISOString(), action: 'created', details: {} },
  ]
  const demoComment: FeedEntry = {
    type: 'comment', id: 'unused-image-comment', actor_type: 'agent', actor_id: 'agent:coder',
    actor_name: 'Codex', created_at: new Date().toISOString(), content: '带图评论示例（附件格）',
    attachments: [{ kind: 'file', title: 'screenshot.png' }, { kind: 'file', title: 'diagram.svg' }],
  }
  return (
    <div data-mc="activity-blocks" className="flex flex-col gap-3" aria-label="Multica activity blocks">
      {/* donor process-activity-block.tsx */}
      <DonorProcessBlock events={demoProcess} />
      {/* donor comment-card.tsx (AttachmentList → data-comment-image-list) */}
      <DonorCommentCard entry={demoComment} issueId={issueId} />
      {/* donor pull-request-list.tsx + pull-request-chips.tsx */}
      <DonorPullRequestList issueId={issueId} identifier="ACM-151" />
      <div className="flex flex-wrap gap-1.5">
        <PullRequestChip number={184} title="公开 API 限流" />
        <PullRequestChip number={191} title="Retry-After" state="merged" />
      </div>
      <CommitCard sha="a1b2c3d" title="公开 API 限流" added={184} removed={12} checks={['构建', '212 个测试', 'Lint']} />
      {/* hero-blocks charts / sent / checklist */}
      <DonorChecklist title="开发计划" items={['每个 API 密钥一个令牌桶', '计数器统一放在 Redis', '超限返回 429 和 Retry-After 头']} />
      <DonorLoadChart />
      <DonorBarList title="夜间失败分布" aside="42 次 CI" bars={[{ label: '结账测试超时', value: 18 }, { label: 'Webhook 重试抖动', value: 12 }, { label: 'Token 刷新竞态', value: 7 }]} />
      <div data-mc="attachment-chart"><DonorTimeoutChart /></div>
      <DonorReportCluster reports={[{ source: 'Intercom', from: '商家 A', quote: '结账偶发 429' }, { source: 'Discord', from: '#ops', quote: '夜间告警增多' }]} />
      <div data-mc="sent-list"><DonorReplies people={[{ initials: 'NR', name: 'Nora' }, { initials: 'GX', name: 'Greg' }, { initials: 'DA', name: 'Dana' }]} /></div>
      <DonorPullRequest number={192} title="限流仪表盘" added={88} removed={4} checks={['构建', '类型检查']} />
      <AttachmentList attachments={blocks} />
      {/* ComposerDock + JumpToLatest (product composer-dock.tsx) */}
      <div className="relative h-14" data-mc="composer-dock-demo">
        <ComposerDock className="bottom-1" jump={<JumpToLatestButton onClick={() => undefined} label="跳到最新" count={3} />} />
      </div>
    </div>
  )
}

interface ActivityFeedProps {
  readonly entries: readonly FeedEntry[]
  readonly onSubmit: (text: string) => Promise<unknown> | void
  readonly issueId?: string
  readonly placeholder?: string
  readonly disabled?: boolean
  readonly composer?: boolean
  /** SA-62 W-A01: true on the live kernel peek path — suppress demo story /
   *  gallery / ACM-151 PR fixture so only real events are shown. */
  readonly kernel?: boolean
  /** W-A01 optional empty state: useTaskEvents status. */
  readonly status?: 'loading' | 'ready' | 'failed'
  /** W-A03: gate row → peek CardSheet (resolveGate via cardActionRunner). */
  readonly gateAction?: CardAction | null
  readonly onGateAction?: (action: CardAction) => void
  /** W-A04: donor ComposerDoc file button → KernelTransport.uploadAttachment. */
  readonly onUpload?: (files: readonly File[]) => void
  /** Step3 cut2: task-dialog-only slot rendered directly under a comment row
   * (the 小组长 assistant comment). Undefined on the global drawer, so the
   * global drawer's feed is unchanged. */
  readonly afterComment?: (entry: FeedEntry) => ReactNode
  /** Step3 cut2: task-dialog-only slot at the bottom of the timeline (sub-tasks). */
  readonly timelineFooter?: ReactNode
}

export function MulticaActivityFeed(props: ActivityFeedProps) {
  return <ActivityFeed key={props.issueId ?? 'global'} {...props} />
}

function ActivityFeed({ entries, onSubmit, issueId = 'global', placeholder, disabled, composer = true, kernel = false, status = 'ready', gateAction, onGateAction, onUpload, afterComment, timelineFooter }: ActivityFeedProps) {
  const { t } = useT('issues')
  const [filter, setFilter] = useState<'all' | 'comments' | 'activity'>('all')
  // Step3 dialog: the process block's fold state lives with the feed, keyed by
  // issueId (donor: the activity-group item id; this feed has ONE such block).
  const fold = useProcessFoldState()
  // issue-detail.tsx:1286-1300 callback ref + state: the scroller's element
  // (not the ref) is what useJumpToLatest observes.
  // issue-detail.tsx:2056 useJumpToLatest + :3800-3805 jumpToLatestButton:
  // the dock's round button only exists while the reader is away from the
  // newest row (more than one screen below, back within half a screen).
  const [scrollEl, setScrollEl] = useState<HTMLDivElement | null>(null)
  // packages/views/issues/hooks/use-jump-to-latest.ts — desktop has no
  // nearTopOnly, and the newest rows are always mounted.
  // `jump` re-pins the bottom for JUMP_FOLLOW_MS=2000ms until the reader takes
  // over (wheel/touch/pointer/key); the old single scrollTop write lost late
  // content, and the inline measure had no nearTopOnly / tailPending contract.
  const jumpToLatestState = useJumpToLatest(scrollEl)
  /* issue-detail.tsx:2062-2066 — the dock's count is keyed to `away`, not
   * `visible`. Donor useNewCommentsWhileAway takes `timeline`; this feed's
   * `entries` are its own TimelineEntry-shaped rows. */
  const newComments = useNewCommentsWhileAway(entries, {
    ready: status === 'ready', away: jumpToLatestState.away, userId: 'user:primary', resetKey: issueId,
  })
  // issue-detail.tsx:1411-1418 scrollToTimelineBottom + :2166-2181 flashJumpTarget
  // (2000ms), :2116-2165 pendingPostedCommentId scroll effect.
  const [pendingPostedCommentId, setPendingPostedCommentId] = useState<string | null>(null)
  // A receipt may arrive before its SSE echo. Keep the exact id until
  // mounted or cancelled, never target an unrelated activity row.
  const commentRef = useRef<HTMLDivElement>(null)
  const [highlightedId, setHighlightedId] = useState<string | null>(null)
  const flashTimerRef = useRef<number | null>(null)
  useEffect(() => () => { if (flashTimerRef.current !== null) window.clearTimeout(flashTimerRef.current) }, [])
  const scrollToTimelineBottom = useCallback((commentId: string) => {
    setFilter((prev) => (prev === 'activity' ? 'all' : prev))
    useCommentBodyFoldStore.getState().expand(commentId)
    setPendingPostedCommentId(commentId)
    setHighlightedId(commentId)
    if (flashTimerRef.current !== null) window.clearTimeout(flashTimerRef.current)
    flashTimerRef.current = window.setTimeout(() => setHighlightedId(null), 2000)
  }, [])
  const { comments, activities } = useMemo(() => {
    const comments: FeedEntry[] = [], activities: FeedEntry[] = []
    for (const entry of entries) (entry.type === 'comment' ? comments : activities).push(entry)
    return { comments, activities }
  }, [entries])
  const discussionCount = comments.length
  const processEventCount = activities.length
  const showTabs = discussionCount > 0 && processEventCount > 0
  const activeFilter = showTabs ? filter : 'all'
  const history = useHistoryWindow(comments, { scope: issueId, id: entry => entry.id, target: pendingPostedCommentId })
  const process = useHistoryWindow(activities, {
    scope: issueId, id: entry => entry.id, initial: TRAILING_PROCESS_VISIBLE_LIMIT, follow: true,
  })
  const commentShown = activeFilter === 'activity' ? [] : history.shown
  const processShown = activeFilter === 'comments' ? [] : process.shown
  const pendingVisible = !!pendingPostedCommentId && commentShown.some(row => row.id === pendingPostedCommentId)
  /* issue-detail.tsx:2315-2330 onJumpToLatest / jumpToLatestLabel: with
   * comments that arrived while away, jump to the first of them; otherwise
   * use the donor jump hook's rAF re-pin. */
  const firstNewCommentId = newComments.ids[0]
  const clearNewComments = newComments.clear
  const jumpLatest = jumpToLatestState.jump
  const onJumpToLatest = useCallback(() => {
    if (firstNewCommentId) {
      clearNewComments()
      setFilter((prev) => (prev === 'activity' ? 'all' : prev))
      setPendingPostedCommentId(firstNewCommentId)
      return
    }
    jumpLatest()
  }, [firstNewCommentId, clearNewComments, jumpLatest])
  const jumpToLatestLabel = newComments.ids.length > 0
    ? t(($: any) => $.timeline.new_comments_other, { count: newComments.ids.length })
    : t(($: any) => $.timeline.jump_to_latest)

  /* issue-detail.tsx:2116-2165 — a freshly posted comment is aligned so its
   * bottom sits just above the sticky composer; the first jump materializes the
   * row at its estimated height, and the 100ms repeat aligns with the measured
   * height. `scrollContainerEl` stays out of the deps: a container re-measure
   * would cancel the scroll mid-flight. Pivot has no Virtuoso, so the equivalent
   * of `scrollToIndex({ index, align: 'end', offset })` is computed on this
   * feed's own scroller: `target` is the row's bottom aligned with the
   * container's bottom, minus the donor's composer + dock offset. */
  const scrollElRef = useRef<HTMLDivElement | null>(null)
  scrollElRef.current = scrollEl
  const composerRef = useRef<HTMLDivElement | null>(null)
  useEffect(() => {
    if (!pendingPostedCommentId) return

    let timer: number | undefined
    let cancelled = false
    const scrollEnd = () => {
      if (cancelled) return
      const container = scrollElRef.current
      const row = commentRef.current
      const composerHeight = composerRef.current?.getBoundingClientRect().height ?? 0
      // issue-detail.tsx:2138-2141: COMPOSER_DOCK_GAP is composer-dock.tsx:13's 12px.
      const group = composerRef.current?.parentElement?.querySelector('[data-inbox-bar]')
      const offset = composerHeight + (group ? group.getBoundingClientRect().height + COMPOSER_DOCK_GAP : 0)
      const target = row && container
        ? Math.max(0, container.scrollTop + row.getBoundingClientRect().bottom - container.getBoundingClientRect().bottom + offset)
        : (container?.scrollHeight ?? 0) - (container?.clientHeight ?? 0)
      if (container) container.scrollTop = target
    }
    const container = scrollElRef.current
    const stopOnUserInput = () => {
      cancelled = true
      cancelAnimationFrame(frame)
      if (timer !== undefined) window.clearTimeout(timer)
      setPendingPostedCommentId(null)
    }
    const userEvents = ['wheel', 'touchstart', 'pointerdown', 'keydown'] as const
    for (const type of userEvents) container?.addEventListener(type, stopOnUserInput, { passive: true })
    // Bound the wait for a missing echo. User input always takes priority.
    if (!pendingVisible) timer = window.setTimeout(() => setPendingPostedCommentId(null), 2000)
    const frame = !pendingVisible ? 0 : requestAnimationFrame(() => {
      scrollEnd()
      timer = window.setTimeout(() => {
        scrollEnd()
        setPendingPostedCommentId(null)
      }, 100)
    })
    return () => {
      cancelled = true
      cancelAnimationFrame(frame)
      if (timer !== undefined) window.clearTimeout(timer)
      for (const type of userEvents) container?.removeEventListener(type, stopOnUserInput)
    }
  }, [pendingPostedCommentId, pendingVisible])

  /* W-A10: DiffStat-only downgrade cards for the activity rows. The kernel
   * adapter hangs a `kind: 'commit'` block on the `type: 'activity'` row, but
   * the donor process row paints the row text only. The card is therefore
   * rendered INSIDE the row it belongs to, through the donor row's own body
   * slot (process-activity-block.tsx ProcessEventRow → data-mc="activity-attachments"),
   * the process-row counterpart of CommentCardFromEntry's comment-attachments
   * and of hero-demo.tsx putting <PullRequest/> inside the entry body.
   *
   * Because the slot is painted per visible row by the donor block itself:
   *   - a folded / truncated block cannot leak the cards of the rows it hides;
   *   - a row without additions / deletions renders no card and no empty box;
   *   - no checks, no PR URL. */
  const processById = useMemo(() => new Map(processShown.map(entry => [entry.id, entry])), [processShown])
  const renderActivityRowAttachment = useCallback((entryId: string): ReactNode => {
    const entry = processById.get(entryId)
    const commits = (entry?.attachments ?? []).filter((block) => block.kind === 'commit')
    if (commits.length === 0) return null
    return <AttachmentList attachments={commits} />
  }, [processById])
  // Keep the task run summary available when its dispatch comment is
  // outside the page or filtered out. Never duplicate a visible row's slot.
  const activitySlotNode = (() => {
    if (!afterComment) return null
    const hidden = activeFilter === 'activity' ? comments.length : history.start
    for (let i = 0; i < hidden; i++) {
      const node = afterComment(comments[i]!)
      if (node != null) return node
    }
    return null
  })()

  /* Step3 dialog rework · the feed opens at the TOP, like the donor.
   *
   * This used to be a `useEffect` that scrolled the activity scroller to
   * `scrollHeight` on every `shown.length` change, so the tabs and the
   * 「展开更早」 control started above the fold.
   *
   * Donor: packages/views/issues/components/issue-detail.tsx:3155-3168
   *   useIssueDetailScrollRestore({ …, disabled: isPeek || pendingHighlight || !!readingAnchor })
   *   // A peek always opens at the top: it is a glance, not a place to return to.
   * and issue-detail.tsx:2078-2080 `skipRestore: isPeek` / `ownsTimelineScroll = isPeek …`.
   * Donor never scrolls the timeline to the bottom on open — the only
   * `align: "end"` jump (:2141) is a freshly POSTED comment, and the only
   * `scrollTo` on the container (:2906) goes to top: 0. So the effect is gone.
   * `scrollEl` stays: it is still the scroller for 「跳到最新」 below,
   * whose visibility follows use-jump-to-latest.ts. */

  return (
    <div className="flex flex-1 min-h-0 flex-col" data-mc="issue-activity" data-comment-images="thumbnails" data-donor-symbols={DONOR_PROBE_SYMBOLS.join(',')}>
      <div ref={setScrollEl} data-mc="activity-scroll" className="flex-1 min-h-0 overflow-y-auto">
        <div className="px-6 py-5">
          {/* issue-detail.tsx:4404-4477. NO `my-8 border-t` / `mt-8 pt-6` here:
              that divider belongs after the issue's title, properties and
              description, which a conversation column does not have. The
              peek's own `px-6 py-5` (:3968) is the only top gap. */}
          <div data-mc="activity-section">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2.5">
                <h2 className="text-title-sm font-semibold">{t(($: any) => $.detail.activity_section)}</h2>
                {showTabs ? (
                  <ActivityFilterTabs value={filter} onChange={setFilter} discussionCount={discussionCount} processEventCount={processEventCount} />
                ) : null}
              </div>
            </div>
            {/* issue-detail.tsx:4614 `mt-4` + TimelineSkeleton's `flex flex-col gap-3` (:536). */}
            <div className="mt-4 flex flex-col gap-3" data-mc="activity-timeline">
              {processShown.length > 0 && !fold.collapsedActivityIds.has(issueId) &&
                <EarlierRows history={process} noun="动态" onOlder={() => fold.showOlderActivities(issueId)} />}
              {processShown.length > 0 ? (
                <DonorProcessBlock
                  events={processShown}
                  groupId={issueId}
                  fold={fold}
                  renderRowAttachment={renderActivityRowAttachment}
                />
              ) : null}
              {commentShown.length > 0 && <EarlierRows history={history} noun="评论" />}
              {commentShown.map((entry) => (
                <div key={entry.id} ref={entry.id === pendingPostedCommentId ? commentRef : undefined}>
                  <CommentCardFromEntry entry={entry} issueId={issueId} highlightedCommentId={highlightedId} />
                  {afterComment?.(entry) ?? null}
                </div>
              ))}
              {activitySlotNode}
              {timelineFooter ?? null}
              {/* SA-62 W-A01: the demo ACM-151 PR fixture and unused-blocks
                  gallery are demo-only. On the live kernel peek path they must
                  never replace or obscure real events; DiffStat-only commit
                  cards still come from the real event attachments above. */}
              {!kernel ? <DonorPullRequestList issueId={issueId} identifier="ACM-151" /> : null}
            </div>
            {kernel && status === 'loading' ? <p className="text-caption text-muted-foreground" data-kernel-feed="loading">正在读取任务事件…</p> : null}
            {kernel && status === 'failed' ? <p className="text-caption text-muted-foreground" role="alert" data-kernel-feed="failed">任务事件读取失败，请稍后重试。</p> : null}
            {kernel && status === 'ready' && entries.length === 0 ? <p className="text-caption text-muted-foreground" data-kernel-feed="empty">暂无任务事件</p> : null}
            {kernel ? (
              <div className="mt-2" data-kernel-feed="events" data-kernel-feed-count={entries.length} />
            ) : null}
            {kernel && gateAction && onGateAction ? (
              <button type="button" className="inline-flex items-center gap-1.5 rounded-md bg-brand/5 px-2 py-1 text-caption text-info" data-kernel-gate-action onClick={() => onGateAction(gateAction)}>{gateAction.label}</button>
            ) : null}
            {!kernel ? <MulticaUnusedBlocksGallery blocks={MULTICA_UNUSED_BLOCKS} issueId={issueId} /> : null}
          </div>
          {composer ? (
            <StickyComposer>
              <div className="relative" ref={composerRef}>
                {/* issue-detail.tsx:4691 + composer-dock.tsx:13 (gap 12px):
                    `bottom-full mb-3`, and the button only while away. */}
                <ComposerDock
                  className="bottom-full mb-3"
                  jump={jumpToLatestState.visible ? <JumpToLatestButton onClick={onJumpToLatest} label={jumpToLatestLabel} count={newComments.ids.length} /> : null}
                />
                <MulticaCommentComposer key={issueId} issueId={issueId} onSubmit={onSubmit} onAccepted={scrollToTimelineBottom} placeholder={placeholder} disabled={disabled} onAttach={onUpload} />
              </div>
            </StickyComposer>
          ) : null}
        </div>
      </div>
    </div>
  )
}

export function FeedComposerDock({ children, className = '' }: { readonly children?: ReactNode; readonly className?: string }) {
  return <ComposerDock className={className} jump={children ?? <span />} />
}
export function FeedJumpToLatest({ onClick, label, count = 0 }: { readonly onClick: () => void; readonly label: string; readonly count?: number }) {
  return <JumpToLatestButton onClick={onClick} label={label} count={count} />
}

export { FeedAvatar, PROVIDER_MARKS, Bot, DonorPullRequest, StatusIcon, QUIET_SEND_CLASS }

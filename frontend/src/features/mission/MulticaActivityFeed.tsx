/* SA-44 B1 · Product-component mount of Multica activity/comment/PR tree.
 *
 * The right-drawer feed IMPORTS and RENDERS Multica product mounts under
 * src/vendor/multica/product (StatusIcon, ComposerDock, CommentCard,
 * ProcessActivityBlock, PullRequestCard, activity-text) and demo/hero-blocks
 * (Checklist / LoadChart / BarList / TimeoutChart / ReportCluster / Replies).
 * This file is the Pivot adapter (FeedEntry → product props + single kernel
 * submit). No hand-drawn .mc-feed timeline; unused display blocks are
 * painted by default (BRIEF (b)).
 */
import { useEffect, useRef, useState, type ReactNode } from 'react'
import {
  ArrowUp, Bot, Paperclip,
} from 'lucide-react'
import { cn } from '../../vendor/multica/components/cn'
import { FeedAvatar, AvatarStack as DonorAvatarStack, useDemoCopy, PROVIDER_MARKS, ENTER } from '../../vendor/multica/demo/mock-kit'
import {
  Checklist as DonorChecklist,
  PullRequest as DonorPullRequest,
  LoadChart as DonorLoadChart,
  BarList as DonorBarList,
  TimeoutChart as DonorTimeoutChart,
  ReportCluster as DonorReportCluster,
  Replies as DonorReplies,
} from '../../vendor/multica/demo/hero-blocks'
import { QUIET_SEND_CLASS, useComposerFocus } from '../../vendor/multica/product/composer-frame'
import { ComposerDock, JumpToLatestButton } from '../../vendor/multica/product/composer-dock'
import { StatusIcon } from '../../vendor/multica/product/status-icon'
import { CommentCard, CommentReply } from '../../vendor/multica/product/comment-card'
import { ProcessActivityBlock, ProcessEventRow, type ProcessEventMount } from '../../vendor/multica/product/process-activity'
import { PullRequestCard, CommitCard, PullRequestChip } from '../../vendor/multica/product/pull-request-card'
import { registerGlobalComposerFocus } from './composerFocusBridge'
import type {
  FeedActor, FeedAttachment, FeedEntry,
} from './activityFeedAdapter'
import { MULTICA_UNUSED_BLOCKS } from './activityFeedAdapter'
import {
  feedTimeAgo, resolveStatusCategory, resolveStatusColor, resolveStatusIcon,
} from './activityFeedAdapter'

/* ── Working chip uses donor AvatarStack + PROVIDER_MARKS ── */
export function FeedWorkingChip({ actor }: { readonly actor: FeedActor }) {
  const { app } = useDemoCopy()
  const actors = [{ ...actor, kind: actor.type === 'member' ? 'member' as const : 'agent' as const, initials: actor.initials ?? actor.name.slice(0, 2), provider: actor.provider ?? '' }]
  return (
    <span className="flex h-7 items-center gap-1.5 rounded-md bg-brand/5 px-1.5 animate-in fade-in duration-300 motion-reduce:animate-none" data-mc="issue-working-chip">
      <DonorAvatarStack actors={actors as never} size={16} />
      <span className="text-caption whitespace-nowrap text-info">{app.isWorking.replace('{name}', actor.name)}</span>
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

/* ── Attachment blocks: prefer Multica product / hero-blocks mounts ── */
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
              <PullRequestCard
                key={key}
                number={block.number}
                title={block.title}
                added={block.added}
                removed={block.removed}
                checks={block.checks}
                state={block.state}
                htmlUrl={block.html_url}
              />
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
              <div key={key} className="mt-2.5 rounded-lg border border-border bg-muted/30 px-3 py-2 text-caption" data-mc="attachment-file">
                {block.title}
              </div>
            )
          default:
            return null
        }
      })}
    </>
  )
}

function toProcessEvent(entry: FeedEntry): ProcessEventMount {
  const details = (entry.details ?? {}) as Record<string, string>
  return {
    id: entry.id,
    action: entry.action,
    actorType: entry.actor_type,
    actorId: entry.actor_id,
    actorName: entry.actor_name ?? entry.actor?.name ?? entry.actor_id,
    actorInitials: entry.actor?.initials,
    createdAt: entry.created_at,
    timeLabel: feedTimeAgo(entry.created_at),
    details,
    handoff: entry.handoff
      ? { name: entry.handoff.actor.name, initials: entry.handoff.actor.initials, startedRun: entry.handoff.startedRun }
      : undefined,
  }
}

function CommentCardFromEntry({ entry }: { readonly entry: FeedEntry }) {
  return (
    <CommentCard
      id={entry.id}
      actorType={entry.actor_type}
      actorId={entry.actor_id}
      actorName={entry.actor_name ?? entry.actor?.name ?? entry.actor_id}
      actorInitials={entry.actor?.initials}
      timeLabel={feedTimeAgo(entry.created_at)}
      content={(
        <>
          {entry.content}
          <AttachmentList attachments={entry.attachments ?? []} />
        </>
      )}
    />
  )
}

export function FeedEntryRow({ entry }: { readonly entry: FeedEntry }) {
  if (entry.type === 'comment') return <CommentCardFromEntry entry={entry} />
  return <ProcessEventRow event={toProcessEvent(entry)} />
}

export function ActivityFilterTabs({ value, onChange, discussionCount, processEventCount }: {
  readonly value: 'all' | 'comments' | 'activity'
  readonly onChange: (next: 'all' | 'comments' | 'activity') => void
  readonly discussionCount: number
  readonly processEventCount: number
}) {
  const tabs = [
    { value: 'all' as const, label: '全部', count: null },
    { value: 'comments' as const, label: '评论', count: discussionCount },
    { value: 'activity' as const, label: '动态', count: processEventCount },
  ]
  return (
    <div role="tablist" aria-label="筛选时间线" data-timeline-filter className="inline-flex items-center gap-0.5 rounded-md bg-muted p-0.5">
      {tabs.map((tab) => (
        <button key={tab.value} type="button" role="tab" aria-selected={value === tab.value} onClick={() => onChange(tab.value)}
          className={cn('inline-flex items-center gap-1 rounded-xs px-2 py-0.5 text-caption font-medium transition-colors focus-visible:ring-2', value === tab.value ? 'bg-card text-foreground shadow-[var(--surface-shadow)]' : 'text-muted-foreground')}>
          <span>{tab.label}</span>
          {tab.count !== null ? <span className="text-micro tabular-nums text-muted-foreground">{tab.count}</span> : null}
        </button>
      ))}
    </div>
  )
}

/**
 * Multica CommentInput static shell + composer-frame ComposerToolbar.
 * ONE sticky visible input per right surface; kernel onSubmit underneath.
 */
export function MulticaCommentComposer({ onSubmit, issueId = 'global', placeholder, disabled = false, onAttach }: {
  readonly onSubmit: (text: string) => Promise<unknown> | void
  readonly issueId?: string
  readonly placeholder?: string
  readonly disabled?: boolean
  readonly onAttach?: (files: readonly File[]) => void
}) {
  const { app } = useDemoCopy()
  const copy = placeholder ?? app.leaveComment
  const [text, setText] = useState('')
  const [sending, setSending] = useState(false)
  const { focused, focusProps } = useComposerFocus()
  const editorRef = useRef<HTMLTextAreaElement>(null)
  const fileRef = useRef<HTMLInputElement>(null)
  const canSend = !!text.trim() && !sending && !disabled
  useEffect(() => registerGlobalComposerFocus(issueId, () => editorRef.current?.focus()), [issueId])
  const submit = async () => {
    if (!canSend) return
    const clean = text.trim()
    setSending(true)
    try { await onSubmit(clean); setText('') } finally { setSending(false) }
  }
  return (
    <div data-mc="comment-composer" data-testid="comment-composer-shell" {...focusProps}
      className={cn('relative flex flex-col rounded-lg bg-card ring-1 transition-shadow', focused ? 'ring-foreground/25' : 'ring-border')}>
      <div className={cn('flex-1 min-h-0 overflow-y-auto px-3 py-2', sending && 'pointer-events-none opacity-60')} aria-busy={sending || undefined}>
        <div className="rich-text-editor text-body">
          <textarea ref={editorRef} rows={1} aria-label={copy} placeholder={copy} value={text} data-mc="comment-composer-input"
            className="block w-full resize-none border-0 bg-transparent p-0 text-body leading-relaxed text-foreground outline-none placeholder:text-muted-foreground"
            onChange={(event) => setText(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); void submit() }
            }} />
        </div>
      </div>
      <div className="flex h-9 items-center gap-1 px-1.5 pb-1" data-composer-toolbar>
        <div className="flex-1" />
        <button type="button" data-composer-idle-tools="" aria-label="添加附件" title="添加附件" onClick={() => fileRef.current?.click()}
          className="inline-flex size-6 shrink-0 items-center justify-center rounded-md text-muted-foreground hover:bg-muted">
          <Paperclip size={14} className="size-3.5" aria-hidden="true" />
        </button>
        <button type="button" aria-label="发送" title="发送" disabled={!canSend} onClick={() => void submit()}
          className={cn('inline-flex size-6 shrink-0 items-center justify-center rounded-md bg-primary text-primary-foreground', QUIET_SEND_CLASS)}>
          <ArrowUp size={14} className="size-3.5" aria-hidden="true" />
        </button>
      </div>
      <input ref={fileRef} type="file" hidden multiple onChange={(event) => { onAttach?.(Array.from(event.target.files ?? [])); event.target.value = '' }} />
    </div>
  )
}

function StickyComposer({ children }: { readonly children: ReactNode }) {
  return (
    <div className="sticky bottom-0 z-10 bg-background pb-4 mt-4 before:pointer-events-none before:absolute before:inset-x-0 before:bottom-full before:h-4 before:bg-gradient-to-t before:from-background before:to-transparent relative"
      data-composer-dock-anchor="">
      {children}
    </div>
  )
}

/**
 * Unused Multica display blocks — VISIBLE by default (BRIEF (b)).
 * Owner may delete later; for pixel verify they must paint in shots.
 */
export function MulticaUnusedBlocksGallery({ blocks }: { readonly blocks: readonly FeedAttachment[] }) {
  const processDemo: ProcessEventMount[] = [
    {
      id: 'unused-status-1', action: 'status_changed', actorType: 'agent', actorId: 'a1', actorName: 'Triage Agent',
      createdAt: new Date().toISOString(), timeLabel: '刚刚',
      details: { from: 'todo', to: 'in_progress' },
      handoff: { name: 'Codex', initials: 'CX', startedRun: true },
    },
    {
      id: 'unused-status-2', action: 'status_changed', actorType: 'member', actorId: 'm1', actorName: 'Nora',
      createdAt: new Date().toISOString(), timeLabel: '1 分钟前',
      details: { from: 'in_progress', to: 'in_review' },
    },
    {
      id: 'unused-created', action: 'created', actorType: 'member', actorId: 'm1', actorName: 'Nora',
      createdAt: new Date().toISOString(), timeLabel: '2 分钟前', details: {},
    },
  ]
  return (
    <div data-mc="unused-donor-blocks" className="mt-6 flex flex-col gap-3 border-t border-dashed border-border pt-4" aria-label="Multica unused display blocks">
      <div className="text-caption font-medium text-muted-foreground">Multica 展示块（默认可验）</div>
      {/* Process spine + status rows + handoff */}
      <ProcessActivityBlock events={processDemo} expanded summaryLabel="3 条动态 · 含交接" timeSpan="刚刚" />
      {/* Image-style comment + reply */}
      <CommentCard
        id="unused-image-comment"
        actorType="agent"
        actorId="agent:coder"
        actorName="Codex"
        actorInitials="CX"
        timeLabel="刚刚"
        content={(
          <>
            <p>带图评论示例（附件格）</p>
            <div data-comment-image-list className="mt-2.5 flex flex-col items-start gap-2">
              <div className="overflow-hidden rounded-md border border-border bg-muted/40" style={{ width: 180, height: 100 }} data-mc="attachment-image" />
              <div className="overflow-hidden rounded-md border border-border bg-muted/40" style={{ width: 120, height: 80 }} data-mc="attachment-image" />
            </div>
            <CommentReply id="unused-reply" actorName="Nora" actorInitials="NR" timeLabel="刚刚" content="收到，继续。" />
          </>
        )}
      />
      {/* PR + chip + commit */}
      <PullRequestCard number={184} title="公开 API 限流" added={214} removed={18} checks={['构建', '212 个测试', 'Lint']} />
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
      {/* ComposerDock + JumpToLatest painted (product composer-dock.tsx) */}
      <div className="relative h-14 rounded-lg border border-dashed border-border" data-mc="composer-dock-demo">
        <ComposerDock
          className="bottom-1"
          jump={<JumpToLatestButton onClick={() => undefined} label="跳到最新" count={3} />}
        />
      </div>
    </div>
  )
}

export function MulticaActivityFeed({ entries, onSubmit, issueId, placeholder, disabled, composer = true }: {
  readonly entries: readonly FeedEntry[]
  readonly onSubmit: (text: string) => Promise<unknown> | void
  readonly issueId?: string
  readonly placeholder?: string
  readonly disabled?: boolean
  readonly composer?: boolean
}) {
  const { app } = useDemoCopy()
  const [filter, setFilter] = useState<'all' | 'comments' | 'activity'>('all')
  const scrollRef = useRef<HTMLDivElement>(null)
  const discussionCount = entries.filter((entry) => entry.type === 'comment').length
  const processEventCount = entries.length - discussionCount
  const shown = filter === 'comments' ? entries.filter((entry) => entry.type === 'comment')
    : filter === 'activity' ? entries.filter((entry) => entry.type === 'activity') : entries
  const processShown = shown.filter((e) => e.type === 'activity')
  const commentShown = shown.filter((e) => e.type === 'comment')

  useEffect(() => {
    const el = scrollRef.current
    if (el && typeof el.scrollTo === 'function') el.scrollTo({ top: el.scrollHeight, behavior: 'auto' })
  }, [shown.length])

  return (
    <div className="flex flex-1 min-h-0 flex-col" data-mc="issue-activity" data-comment-images="thumbnails">
      <div ref={scrollRef} data-mc="activity-scroll" className="flex-1 min-h-0 overflow-y-auto">
        <div className="px-6 py-5">
          <div className="mt-8 border-t border-border pt-6">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2.5">
                <h2 className="text-title-sm font-semibold">{app.activity}</h2>
                {discussionCount > 0 && processEventCount > 0 ? (
                  <ActivityFilterTabs value={filter} onChange={setFilter} discussionCount={discussionCount} processEventCount={processEventCount} />
                ) : null}
              </div>
            </div>
            <div className="mt-4 flex flex-col gap-3" data-mc="activity-timeline">
              {/* Process spine group when viewing activity/all */}
              {filter !== 'comments' && processShown.length > 0 ? (
                <ProcessActivityBlock
                  events={processShown.map(toProcessEvent)}
                  expanded
                  summaryLabel={`${processShown.length} 条动态`}
                />
              ) : null}
              {commentShown.map((entry, index) => (
                <div key={entry.id} className={ENTER} style={{ animationDelay: `${index * 40}ms` }}>
                  <CommentCardFromEntry entry={entry} />
                </div>
              ))}
              {filter === 'all' ? null : null}
              {filter === 'comments' || filter === 'activity' ? null : (
                /* When mixed filter already rendered process+comments above; also paint leftover order if needed */
                null
              )}
            </div>
            {/* Unused Multica blocks visible by default inside the feed for pixel verify */}
            <MulticaUnusedBlocksGallery blocks={MULTICA_UNUSED_BLOCKS} />
          </div>
          {composer ? (
            <StickyComposer>
              <div className="relative">
                <ComposerDock
                  className="bottom-full mb-1"
                  jump={<JumpToLatestButton onClick={() => scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: 'smooth' })} label="跳到最新" count={0} />}
                />
                <MulticaCommentComposer issueId={issueId} onSubmit={onSubmit} placeholder={placeholder} disabled={disabled} />
              </div>
            </StickyComposer>
          ) : null}
        </div>
      </div>
    </div>
  )
}

export function FeedComposerDock({ children, className = '' }: { readonly children?: ReactNode; readonly className?: string }) {
  return (
    <ComposerDock className={className} jump={children ?? <span />} />
  )
}
export function FeedJumpToLatest({ onClick, label, count = 0 }: { readonly onClick: () => void; readonly label: string; readonly count?: number }) {
  return <JumpToLatestButton onClick={onClick} label={label} count={count} />
}

export { FeedAvatar, PROVIDER_MARKS, Bot, DonorPullRequest, StatusIcon }

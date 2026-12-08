/* SA-44 · FULL SOURCE PORT of Multica's issue activity / conversation display.
 *
 * Every display capability of the right drawer is copied from /workspace/multica:
 *   apps/web/features/landing/site/demo/hero-board.tsx (IssuePeek, TimelineRow,
 *     Pill, Entry: peek shell, activity section, comment card, status row + handoff,
 *     bottom "Leave a comment" bar with paperclip + send)
 *   apps/web/features/landing/site/demo/hero-blocks.tsx (Block, Checklist,
 *     PullRequest, LoadChart, BarList, TimeoutChart, ReportCluster, Replies, Legend)
 *   packages/views/issues/components/comment-card.tsx (CommentCard / CommentRow:
 *     data-mc="comment", rounded-xl border bg-card, header avatar + name + timeAgo,
 *     body text-body leading-relaxed, AttachmentList)
 *   packages/views/issues/components/comment-input.tsx (CommentInput:
 *     data-mc="comment-composer", relative flex flex-col rounded-lg bg-card ring-1,
 *     static shell, ComposerToolbar + QUIET_SEND_CLASS)
 *   packages/views/issues/components/composer-frame.tsx (ComposerToolbar h-9 gap-1
 *     px-1.5 pb-1, ComposerTools, useComposerFocus, QUIET_SEND_CLASS)
 *   packages/views/issues/components/composer-dock.tsx (ComposerDock / JumpToLatest)
 *   packages/views/issues/components/process-activity-block.tsx (ProcessEventRow,
 *     ProcessActivityBlock, ActivityStreamBlock: status icon lead, actor name,
 *     formatActivity text, handoff nested row, timeAgo, spine)
 *   packages/views/issues/components/activity-text.ts (formatActivity / statusLabel)
 *   packages/views/issues/components/pull-request-list.tsx (PullRequestRow: +/-,
 *     verdict pills, checks), pull-request-chips.tsx (PULL_REQUEST_STATE_ICON)
 *   packages/views/issues/components/issue-detail.tsx (activity section header,
 *     timeline filter tabs, sticky bottom-0 composer, key={id}, ComposerDock)
 *   packages/views/issues/surface/activity.ts, hooks/use-sticky-composer.ts
 *   packages/core/types/{activity,comment}.ts (TimelineEntry shape)
 *   apps/web/features/landing/site/demo/mock-kit.tsx (Avatar / PROVIDER_MARKS)
 *   apps/web/features/landing/i18n/demo-zh.ts (zh-Hans wording)
 *
 * Class strings are preserved verbatim as `className` (utility-for-utility
 * translated into sa44-activity-feed.css, no Tailwind/shadcn stack); CSS custom
 * properties map onto the existing --ds-* / --mc-* tokens. Kernel adapters live
 * in activityFeedAdapter.ts — conversation flow may be mock / existing events.
 */
import { useEffect, useRef, useState } from 'react'
import {
  ArrowUp, Bot, Check, CircleCheck, CornerDownRight, GitPullRequest,
  MessageCircle, Paperclip, Zap,
} from 'lucide-react'
import type {
  FeedActor, FeedAttachment, FeedEntry,
} from './activityFeedAdapter'
import {
  feedTimeAgo, resolveStatusCategory, resolveStatusColor, resolveStatusIcon, resolveStatusLabel,
} from './activityFeedAdapter'

/* ── mock-kit.tsx Avatar / PROVIDER_MARKS ── */
const PROVIDER_GLYPH: Readonly<Record<string, string>> = {
  Codex: '◍', 'Claude Code': '✳', OpenCode: '▣', Cursor: '◆', Antigravity: '✺', WorkBuddy: '✦',
}
function Avatar({ actor, size = 24 }: { readonly actor?: FeedActor; readonly size?: 16 | 20 | 24 | 28 }) {
  if (!actor) return <span className="mc-avatar mc-avatar--agent" style={{ width: size, height: size }}><Bot size={size * 0.58} /></span>
  if (actor.type === 'member') {
    return <span className="mc-avatar mc-avatar--member" style={{ width: size, height: size }}>{actor.initials ?? actor.name.slice(0, 2)}</span>
  }
  return (
    <span className="mc-avatar mc-avatar--agent" style={{ width: size, height: size }} aria-label={actor.provider ?? actor.name}>
      <span aria-hidden="true">{PROVIDER_GLYPH[actor.provider ?? ''] ?? '✳'}</span>
    </span>
  )
}

function AvatarStack({ actors }: { readonly actors: readonly FeedActor[] }) {
  return (
    <span className="inline-flex shrink-0 items-center -space-x-1">
      {actors.map((actor) => (
        <span key={actor.id} className="inline-flex rounded-full ring-[1.5px] ring-background"><Avatar actor={actor} size={16} /></span>
      ))}
    </span>
  )
}

/* ── status-icon.tsx / CustomStatusIcon (hero-board.tsx) ── */
function CustomStatusIcon({ status, className = 'h-4 w-4 shrink-0' }: { readonly status?: string; readonly className?: string }) {
  const color = resolveStatusColor(status ?? '')
  const category = resolveStatusCategory(status ?? '')
  const glyph = resolveStatusIcon(status ?? '')
  const ring = glyph === 'check' ? color : 'transparent'
  return (
    <span className={`mc-status-icon ${className}`} data-category={category} data-glyph={glyph} style={{ color, borderColor: color, background: ring }} aria-hidden="true" />
  )
}

/* ═════════ hero-blocks.tsx rich blocks (ported in full, including unused ones) ═════════ */
function Block({ title, aside, children }: { readonly title: string; readonly aside?: React.ReactNode; readonly children: React.ReactNode }) {
  return (
    <div className="mt-2.5 rounded-lg border border-border bg-muted/30 p-3">
      <div className="mb-2.5 flex items-center justify-between text-caption">
        <span className="font-medium">{title}</span>
        {aside ? <span className="text-muted-foreground">{aside}</span> : null}
      </div>
      {children}
    </div>
  )
}

function Checklist({ title, items }: { readonly title: string; readonly items: readonly string[] }) {
  return (
    <Block title={title} aside={`${items.length} 步`}>
      <ul className="flex flex-col gap-1.5 text-caption">
        {items.map((item) => (
          <li key={item} className="flex items-center gap-2">
            <span className="flex size-3.5 shrink-0 items-center justify-center rounded-sm border border-border bg-background" />
            {item}
          </li>
        ))}
      </ul>
    </Block>
  )
}

/** hero-blocks.tsx PullRequest; pull-request-list.tsx +/- and checks. */
function PullRequest({ block }: { readonly block: Extract<FeedAttachment, { kind: 'pr' }> }) {
  return (
    <div className="mt-2.5 rounded-lg border border-border" data-mc="pull-request-card">
      <div className="flex items-center gap-2 px-3 py-2 text-caption">
        <GitPullRequest size={14} className="size-3.5 shrink-0 text-success" aria-hidden="true" />
        <span className="min-w-0 flex-1 truncate font-medium">#{block.number} {block.title}</span>
        <span className="text-success tabular-nums">+{block.added}</span>
        <span className="text-destructive tabular-nums">−{block.removed}</span>
      </div>
      <div className="flex items-center gap-3 border-t border-border px-3 py-1.5 text-micro text-muted-foreground">
        {block.checks.map((check) => (
          <span key={check} className="flex items-center gap-1">
            <CircleCheck size={12} className="size-3 text-success" aria-hidden="true" />
            {check}
          </span>
        ))}
      </div>
    </div>
  )
}

/** pull-request-list.tsx / pull-request-chips.tsx commit card (+/-, checks). */
function Commit({ block }: { readonly block: Extract<FeedAttachment, { kind: 'commit' }> }) {
  return (
    <div className="mt-2.5 rounded-lg border border-border" data-mc="commit-card">
      <div className="flex items-center gap-2 px-3 py-2 text-caption">
        <GitPullRequest size={14} className="size-3.5 shrink-0 text-success" aria-hidden="true" />
        <span className="min-w-0 flex-1 truncate font-medium">{block.title}</span>
        <span className="text-micro text-muted-foreground tabular-nums">{block.sha}</span>
        {block.added != null ? <span className="text-success tabular-nums">+{block.added}</span> : null}
        {block.removed != null ? <span className="text-destructive tabular-nums">−{block.removed}</span> : null}
      </div>
      {block.checks?.length ? (
        <div className="flex items-center gap-3 border-t border-border px-3 py-1.5 text-micro text-muted-foreground">
          {block.checks.map((check) => <span key={check} className="flex items-center gap-1"><CircleCheck size={12} className="size-3 text-success" />{check}</span>)}
        </div>
      ) : null}
    </div>
  )
}

/** hero-blocks.tsx LoadChart: stacked bars (served / 429 above the line). */
function LoadChart({ block }: { readonly block: Extract<FeedAttachment, { kind: 'load-chart' }> }) {
  return (
    <Block title={block.title} aside={<span className="flex items-center gap-3"><Legend className="bg-brand">已处理</Legend><Legend className="bg-destructive/60">429</Legend></span>}>
      <div className="relative flex h-24 items-end gap-1.5">
        <div className="absolute inset-x-0 border-t border-dashed border-foreground/40" style={{ bottom: `${(block.limit / block.max) * 100}%` }}>
          <span className="absolute -top-4 left-0 text-micro text-muted-foreground">上限 100</span>
        </div>
        {block.values.map((value, index) => {
          const served = Math.min(value, block.limit)
          return (
            <div key={index} className="flex flex-1 origin-bottom flex-col justify-end" style={{ height: `${(value / block.max) * 100}%` }}>
              {value > block.limit ? <div className="rounded-t-[2px] bg-destructive/60" style={{ flexGrow: value - block.limit }} /> : null}
              <div className={value > block.limit ? 'bg-brand' : 'bg-brand rounded-t-[2px]'} style={{ flexGrow: served }} />
            </div>
          )
        })}
      </div>
    </Block>
  )
}

function BarList({ block }: { readonly block: Extract<FeedAttachment, { kind: 'bar-list' }> }) {
  const max = Math.max(...block.bars.map((bar) => bar.value))
  return (
    <Block title={block.title} aside={block.aside}>
      <div className="flex flex-col gap-2">
        {block.bars.map((bar) => (
          <div key={bar.label} className="grid grid-cols-[128px_1fr_24px] items-center gap-2 text-caption">
            <span className="truncate">{bar.label}</span>
            <span className="h-2 overflow-hidden rounded-full bg-muted"><span className="block h-full origin-left rounded-full bg-brand" style={{ width: `${(bar.value / max) * 100}%` }} /></span>
            <span className="text-right text-muted-foreground tabular-nums">{bar.value}</span>
          </div>
        ))}
      </div>
    </Block>
  )
}

/** hero-blocks.tsx TimeoutChart: export time against row count. */
function TimeoutChart({ block }: { readonly block: Extract<FeedAttachment, { kind: 'chart' }> }) {
  const w = 300
  const h = 84
  const x = (rows: number) => (rows / block.maxX) * w
  const y = (seconds: number) => h - (seconds / block.maxY) * h
  const path = block.points.map(([rows, seconds], index) => `${index ? 'L' : 'M'}${x(rows).toFixed(1)} ${y(seconds).toFixed(1)}`).join(' ')
  const last = block.points[block.points.length - 1]
  const timeoutY = block.maxY - (Number((block.timeout ?? '').match(/\d+/)?.[0] ?? 30))
  return (
    <Block title={block.title} aside={block.aside}>
      <svg viewBox={`0 0 ${w} ${h + 14}`} className="block w-full overflow-visible" data-mc="attachment-chart" role="img" aria-label={block.title}>
        <line x1="0" x2={w} y1={y(30)} y2={y(30)} className="stroke-destructive/60" strokeDasharray="4 3" />
        <text x={0} y={y(30) - 4} className="fill-muted-foreground text-[10px]">{block.timeout}</text>
        <path d={path} className="fill-none stroke-brand" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
        {last ? <circle cx={x(last[0])} cy={y(last[1])} r="3.5" className="fill-destructive" /> : null}
        {block.xTicks.map((rows) => (
          <text key={rows} x={x(rows)} y={h + 12} textAnchor={rows === block.maxX ? 'end' : rows === 0 ? 'start' : 'middle'} className="fill-muted-foreground text-[10px]">{rows}k</text>
        ))}
      </svg>
      <span hidden>{timeoutY}</span>
    </Block>
  )
}

const SOURCE_TONE = { Intercom: 'bg-sky-500', Discord: 'bg-indigo-500' } as const
function ReportCluster({ block }: { readonly block: Extract<FeedAttachment, { kind: 'reports' }> }) {
  return (
    <Block title={block.title} aside={block.aside}>
      <ul className="flex flex-col gap-1.5">
        {block.reports.map((report) => (
          <li key={report.from} className="flex items-center gap-2 rounded-md bg-background px-2 py-1.5 text-caption shadow-[var(--surface-shadow)]">
            <span className={`flex size-4 shrink-0 items-center justify-center rounded-sm text-white ${SOURCE_TONE[report.source]}`}><MessageCircle size={10} /></span>
            <span className="min-w-0 flex-1 truncate">“{report.quote}”</span>
            <span className="shrink-0 text-muted-foreground">{report.from}</span>
          </li>
        ))}
      </ul>
    </Block>
  )
}

/** hero-blocks.tsx Replies — 通知 Sent 列表（头像行 + 已发送）. */
function Replies({ block }: { readonly block: Extract<FeedAttachment, { kind: 'sent' }> }) {
  return (
    <div className="mt-2.5 flex items-center gap-3 rounded-lg border border-border px-3 py-2 text-caption" data-mc="sent-list">
      <span className="flex -space-x-1.5">
        {block.people.map((person) => (
          <span key={person.name} className="flex size-6 items-center justify-center rounded-full bg-muted text-micro font-medium ring-2 ring-background">{person.initials}</span>
        ))}
      </span>
      <span className="min-w-0 flex-1 truncate text-muted-foreground">{block.people.map((person) => person.name).join(', ')}</span>
      <span className="flex items-center gap-1 text-success"><Check size={14} className="size-3.5" aria-hidden="true" />已发送</span>
    </div>
  )
}

/** comment-card.tsx AttachmentList + hero-blocks.tsx Block. */
function AttachmentList({ attachments }: { readonly attachments: readonly FeedAttachment[] }) {
  return (
    <>
      {attachments.map((block, index) => {
        switch (block.kind) {
          case 'chart': return <TimeoutChart key={index} block={block} />
          case 'checklist': return <Checklist key={index} title={block.title} items={block.items} />
          case 'bar-list': return <BarList key={index} block={block} />
          case 'pr': return <PullRequest key={index} block={block} />
          case 'commit': return <Commit key={index} block={block} />
          case 'reports': return <ReportCluster key={index} block={block} />
          case 'sent': return <Replies key={index} block={block} />
          case 'load-chart': return <LoadChart key={index} block={block} />
          case 'file': return (
            <Block key={index} title={block.title} aside={block.size != null ? `${block.size} B` : undefined}>
              <span className="text-caption text-muted-foreground">{block.uri ?? '附件'}</span>
            </Block>
          )
        }
      })}
    </>
  )
}

function Legend({ className, children }: { readonly className: string; readonly children: React.ReactNode }) {
  return <span className="flex items-center gap-1"><span className={`size-2 rounded-[2px] ${className}`} />{children}</span>
}

/* ═════════ process-activity-block.tsx / hero-board.tsx TimelineRow ═════════ */
function activityText(entry: FeedEntry): string {
  const details = entry.details ?? {}
  switch (entry.action) {
    case 'created': return '创建了这个任务'
    case 'status_changed': return `状态从 ${resolveStatusLabel(String(details.from ?? '?'))} 改为 ${resolveStatusLabel(String(details.to ?? '?'))}`
    case 'code_committed': return `提交了代码 ${String(details.path ?? details.summary ?? '')}`
    default: return String(details.summary ?? entry.action ?? '')
  }
}

/** process-activity-block.tsx ProcessEventRow + TimelineHandoff nested row. */
function ProcessEventRow({ entry }: { readonly entry: FeedEntry }) {
  const isStatusChange = entry.action === 'status_changed'
  const to = String(entry.details?.to ?? '')
  const lead = isStatusChange ? <CustomStatusIcon status={to} />
    : entry.action === 'created' ? <Zap size={14} className="h-3.5 w-3.5" aria-hidden="true" />
      : <Avatar actor={entry.actor} size={16} />
  return (
    <div className="text-label text-muted-foreground" data-process-event-row>
      <div className="flex items-center">
        <div className="relative z-10 mr-2 flex w-4 shrink-0 justify-center bg-background">{lead}</div>
        <div className="flex min-w-0 flex-1 items-center gap-1">
          <span className="shrink-0 font-medium text-foreground">{entry.actor_name ?? entry.actor?.name ?? entry.actor_id}</span>
          <span className="truncate">{activityText(entry)}</span>
          <span className="shrink-0 cursor-default text-caption tabular-nums ml-auto">{feedTimeAgo(entry.created_at)}</span>
        </div>
      </div>
      {entry.handoff ? (
        <div className="mt-1 ml-6 flex flex-wrap items-center gap-1.5 text-caption">
          <CornerDownRight size={12} className="size-3 shrink-0" aria-hidden="true" />
          <span>已交给</span>
          <Avatar actor={entry.handoff.actor} size={16} />
          <span className="font-medium text-foreground">{entry.handoff.actor.name}</span>
          <span>{entry.handoff.startedRun ? '并开始运行' : '（成员，不启动运行）'}</span>
        </div>
      ) : null}
    </div>
  )
}

/** hero-board.tsx TimelineRow comment shell = comment-card.tsx CommentCard. */
function CommentCard({ entry }: { readonly entry: FeedEntry }) {
  return (
    <div className="overflow-clip rounded-xl border border-border bg-card" data-mc="comment" data-author-type={entry.actor_type}>
      <div className="flex items-center gap-2.5 px-4 max-md:px-3 pt-3 pb-2" data-comment-header>
        <Avatar actor={entry.actor} size={24} />
        <span className="shrink-0 cursor-pointer text-body font-medium">{entry.actor_name ?? entry.actor?.name ?? entry.actor_id}</span>
        <span className="shrink-0 text-label text-muted-foreground cursor-default">{feedTimeAgo(entry.created_at)}</span>
      </div>
      <div className="px-4 max-md:px-3 pb-3 text-body leading-relaxed text-foreground" data-comment-content={entry.id}>
        {entry.content}
        <AttachmentList attachments={entry.attachments ?? []} />
      </div>
    </div>
  )
}

export function FeedEntryRow({ entry }: { readonly entry: FeedEntry }) {
  return entry.type === 'comment' ? <CommentCard entry={entry} /> : <ProcessEventRow entry={entry} />
}

/* ═════════ issue-detail.tsx activity section + composer ═════════ */
/** issue-detail.tsx timeline filter tablist (data-timeline-filter). */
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
        <button key={tab.value} type="button" role="tab" aria-selected={value === tab.value} onClick={() => onChange(tab.value)} className={`mc-feed__tab${value === tab.value ? ' is-active' : ''}`}>
          <span>{tab.label}</span>
          {tab.count !== null ? <span className="text-micro tabular-nums text-muted-foreground">{tab.count}</span> : null}
        </button>
      ))}
    </div>
  )
}

/** comment-input.tsx CommentInput + composer-frame.tsx ComposerToolbar. */
function CommentComposer({ onSubmit, placeholder = '留下评论...' }: {
  readonly onSubmit?: (text: string) => void
  readonly placeholder?: string
}) {
  const [text, setText] = useState('')
  const [focused, setFocused] = useState(false)
  const fileRef = useRef<HTMLInputElement>(null)
  const canSend = !!text.trim()
  const submit = () => {
    if (!canSend) return
    onSubmit?.(text.trim())
    setText('')
  }
  return (
    <div data-mc="comment-composer" className={`relative flex flex-col rounded-lg bg-card ring-1 ${focused ? 'ring-foreground/25' : 'ring-border'}`}
      onFocus={() => setFocused(true)} onBlur={(event) => { if (!event.currentTarget.contains(event.relatedTarget)) setFocused(false) }}>
      <div className="flex-1 min-h-0 overflow-y-auto px-3 py-2">
        <div className="rich-text-editor text-body">
          <input className="mc-feed__comment-input" aria-label={placeholder} data-mc="comment-composer-input" type="text" placeholder={placeholder} value={text}
            onChange={(event) => setText(event.target.value)}
            onKeyDown={(event) => { if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); submit() } }} />
        </div>
      </div>
      <div className="flex h-9 items-center gap-1 px-1.5 pb-1" data-composer-toolbar>
        <div className="flex-1" />
        <button type="button" className="mc-feed__tool" aria-label="添加附件" title="添加附件" onClick={() => fileRef.current?.click()}><Paperclip size={14} className="size-3.5" /></button>
        <button type="button" className={`mc-feed__send ${'disabled:opacity-100 disabled:bg-muted disabled:text-faint-foreground'}`} aria-label="发送" title="发送" disabled={!canSend} onClick={submit}><ArrowUp size={14} className="size-3.5" /></button>
      </div>
      <input ref={fileRef} type="file" hidden multiple />
    </div>
  )
}

/** hero-board.tsx IssuePeek footer: shrink-0 px-6 pt-2 pb-4 + one-line leave-comment bar. */
function PeekLeaveComment({ onSubmit }: { readonly onSubmit?: (text: string) => void }) {
  return (
    <div className="shrink-0 px-6 pt-2 pb-4" data-mc="peek-composer">
      <CommentComposer onSubmit={onSubmit} />
    </div>
  )
}

/** issue-detail.tsx data-mc="issue-activity" + hero-board.tsx IssuePeek content. */
export function MulticaActivityFeed({ entries, onComment, placeholder }: {
  readonly entries: readonly FeedEntry[]
  readonly onComment?: (text: string) => void
  readonly placeholder?: string
}) {
  const [filter, setFilter] = useState<'all' | 'comments' | 'activity'>('all')
  const scrollRef = useRef<HTMLDivElement>(null)
  const discussionCount = entries.filter((entry) => entry.type === 'comment').length
  const processEventCount = entries.length - discussionCount
  const shown = filter === 'comments' ? entries.filter((entry) => entry.type === 'comment')
    : filter === 'activity' ? entries.filter((entry) => entry.type === 'activity') : entries
  // hero-board.tsx IssuePeek: newest entry stays in view the way a reader would scroll.
  useEffect(() => {
    const el = scrollRef.current
    if (el && typeof el.scrollTo === 'function') el.scrollTo({ top: el.scrollHeight, behavior: 'auto' })
  }, [shown.length])
  return (
    <div className="mc-feed" data-mc="issue-activity" data-comment-images="thumbnails">
      <div className="mc-feed__scroll" ref={scrollRef}>
        <div className="px-6 py-5">
          <div className="mt-8 border-t border-border pt-6">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2.5">
                <h2 className="text-title-sm font-semibold">动态</h2>
                {discussionCount > 0 && processEventCount > 0 ? (
                  <ActivityFilterTabs value={filter} onChange={setFilter} discussionCount={discussionCount} processEventCount={processEventCount} />
                ) : null}
              </div>
            </div>
            <div className="mt-4 flex flex-col gap-3" data-mc="activity-timeline">
              {shown.map((entry) => <div key={entry.id} className="mc-feed__entry"><FeedEntryRow entry={entry} /></div>)}
            </div>
          </div>
        </div>
      </div>
      <PeekLeaveComment onSubmit={onComment} />
      {placeholder ? <span hidden>{placeholder}</span> : null}
    </div>
  )
}

/** issue-peek.tsx header working chip: Triage Agent 在工作 (FEED-2 / BOARD-PEEK). */
export function FeedWorkingChip({ actor }: { readonly actor: FeedActor }) {
  return (
    <span className="flex h-7 items-center gap-1.5 rounded-md bg-brand/5 px-1.5" data-mc="issue-working-chip">
      <AvatarStack actors={[actor]} />
      <span className="text-caption whitespace-nowrap text-info">{actor.name} 在工作</span>
    </span>
  )
}

export { Avatar as FeedAvatar, CustomStatusIcon as FeedCustomStatusIcon, CommentComposer as FeedCommentComposer }

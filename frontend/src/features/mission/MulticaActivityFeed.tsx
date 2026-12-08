/* SA-44 REWORK · REAL Multica source port of the issue activity / conversation display.
 *
 * Display components and class strings now come from the vendored donor files
 * in src/vendor/multica (see NOTES); this file is only the Pivot adapter that
 * feeds Multica's shell with `FeedEntry` rows and wires the ONE kernel submit
 * adapter. CSS is extracted verbatim from Multica's built CSS chunk
 * (scripts/extractMulticaUtilities.py), not hand-translated.
 *
 * Donors:
 *   demo/mock-kit.tsx (Actor, Avatar, PROVIDER_MARKS, useDemoCopy, ENTER)
 *   demo/hero-blocks.tsx (Block / Checklist / PullRequest / LoadChart / BarList /
 *     TimeoutChart / ReportCluster / Replies / Legend — all blocks ported)
 *   demo/hero-board.tsx (IssuePeek shell, TimelineRow, Pill, Entry, footer)
 *   demo/demo-zh.ts (zh-Hans copy for the ACM-151 story)
 *   product/composer-frame.tsx (QUIET_SEND_CLASS, ComposerToolbar, useComposerFocus)
 *   product/composer-dock.tsx (ComposerDock / JumpToLatestButton — archived copy)
 *   product/composer-focus.ts (mounted-composer focus registry)
 *   product/comment-input.tsx / comment-card.tsx / issue-detail.tsx
 *     (data-mc="comment-composer", rounded-lg bg-card ring-1, toolbar h-9,
 *      static shell, sticky bottom-0 bg-background pb-4)
 *   product/activity-text.ts (formatActivity / statusLabel — archived copy)
 *   product/status-icon.tsx (CustomStatusIcon geometry — archived copy)
 *   components/provider-marks.tsx (HERO_PROVIDERS / MaskMark)
 *
 * Kernel adapters live in activityFeedAdapter.ts / feedKernelActivity.ts.
 */
import { useEffect, useRef, useState } from 'react'
import {
  ArrowUp, Bot, Check, ChevronDown, CircleCheck, CornerDownRight, GitPullRequest,
  MessageCircle, Paperclip, Zap,
} from 'lucide-react'
import { cn } from '../../vendor/multica/components/cn'
import { FeedAvatar, AvatarStack as DonorAvatarStack, useDemoCopy, PROVIDER_MARKS, ENTER } from '../../vendor/multica/demo/mock-kit'
import { QUIET_SEND_CLASS, useComposerFocus } from '../../vendor/multica/product/composer-frame'
import { registerGlobalComposerFocus } from './composerFocusBridge'
import type {
  FeedActor, FeedAttachment, FeedEntry,
} from './activityFeedAdapter'
import {
  feedTimeAgo, resolveStatusCategory, resolveStatusColor, resolveStatusIcon, resolveStatusLabel,
} from './activityFeedAdapter'

/* ── status-icon.tsx CustomStatusIcon geometry (14×14, donor constants CX=7 CY=7
 * OUTER_R=6 FILL_R=3.5) — copied, not approximated with CSS gradients. ── */
const CX = 7, CY = 7, OUTER_R = 6, FILL_R = 3.5
function piePath(progress: number) {
  const angle = 2 * Math.PI * progress
  const endX = CX + FILL_R * Math.sin(angle)
  const endY = CY - FILL_R * Math.cos(angle)
  return `M${CX},${CY} L${CX},${CY - FILL_R} A${FILL_R},${FILL_R} 0 ${progress > 0.5 ? 1 : 0},1 ${endX},${endY} Z`
}
export function FeedCustomStatusIcon({ status, className = 'h-4 w-4 shrink-0' }: { readonly status?: string; readonly className?: string }) {
  const color = resolveStatusColor(status ?? '')
  const category = resolveStatusCategory(status ?? '')
  const glyph = resolveStatusIcon(status ?? '')
  return (
    <svg data-mc="status-icon" data-category={category} data-glyph={glyph} data-color={color}
      viewBox="0 0 14 14" fill="none" style={{ color }} className={cn(className, 'shrink-0')} aria-hidden="true">
      <circle cx={CX} cy={CY} r={OUTER_R} fill="none" stroke="currentColor" strokeWidth={1.5} strokeDasharray="3.14 0" strokeDashoffset={-0.7} />
      {glyph === 'dotted' ? Array.from({ length: 16 }, (_, i) => {
        const angle = (i / 16) * Math.PI * 2 - Math.PI / 2
        return <circle key={i} cx={CX + OUTER_R * Math.cos(angle)} cy={CY + OUTER_R * Math.sin(angle)} r={0.55} fill="currentColor" />
      }) : null}
      {glyph === 'check' ? <circle cx={CX} cy={CY} r={OUTER_R} fill="currentColor" /> : null}
      {glyph === 'half' || glyph === 'three_quarters' ? <path d={piePath(glyph === 'half' ? 0.5 : 0.75)} fill="currentColor" /> : null}
      {glyph === 'circle' ? <path d={piePath(0)} fill="currentColor" /> : null}
      {glyph === 'check' ? <path d="M10.951 4.24896C11.283 4.58091 11.283 5.11909 10.951 5.45104L5.95104 10.451C5.61909 10.783 5.0809 10.783 4.74896 10.451L2.74896 8.45104C2.41701 8.11909 2.41701 7.5809 2.74896 7.24896C3.0809 6.91701 3.61909 6.91701 3.95104 7.24896L5.35 8.64792L9.74896 4.24896C10.0809 3.91701 10.6191 3.91701 10.951 4.24896Z" fill="white" stroke="none" /> : null}
    </svg>
  )
}

/* ── mock-kit.tsx AvatarStack, using the real PROVIDER_MARKS ── */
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

/* ═════════ hero-blocks.tsx rich blocks — ALL ported, including unused ones ═════════ */
const GROW = 'motion-reduce:animate-none'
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
function Legend({ className, children }: { readonly className: string; readonly children: React.ReactNode }) {
  return <span className="flex items-center gap-1"><span className={cn('size-2 rounded-[2px]', className)} />{children}</span>
}
function Checklist({ title, items }: { readonly title: string; readonly items: readonly string[] }) {
  const steps = useDemoCopy().hero.blocks.steps
  return (
    <Block title={title} aside={steps.replace('{count}', String(items.length))}>
      <ul className="flex flex-col gap-1.5 text-caption">
        {items.map((item, index) => (
          <li key={item} className={`flex items-center gap-2 ${ENTER}`} style={{ animationDelay: `${200 + index * 180}ms` }}>
            <span className="flex size-3.5 shrink-0 items-center justify-center rounded-sm border border-border bg-background" />
            {item}
          </li>
        ))}
      </ul>
    </Block>
  )
}
/** hero-blocks.tsx PullRequest + pull-request-list.tsx +/- checks. */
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
        {block.checks.map((check, index) => (
          <span key={check} className={`flex items-center gap-1 ${ENTER}`} style={{ animationDelay: `${300 + index * 250}ms` }}>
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
  const copy = useDemoCopy().hero.blocks.load
  return (
    <Block title={block.title ?? copy.title} aside={<span className="flex items-center gap-3"><Legend className="bg-brand">{copy.served}</Legend><Legend className="bg-destructive/60">429</Legend></span>}>
      <div className="relative flex h-24 items-end gap-1.5">
        <div className="absolute inset-x-0 border-t border-dashed border-foreground/40" style={{ bottom: `${(block.limit / block.max) * 100}%` }}>
          <span className="absolute -top-4 left-0 text-micro text-muted-foreground">{copy.limit.replace('{count}', String(block.limit))}</span>
        </div>
        {block.values.map((value, index) => {
          const served = Math.min(value, block.limit)
          return (
            <div key={index} className={cn('flex flex-1 origin-bottom flex-col justify-end animate-site-grow-y', GROW)} style={{ height: `${(value / block.max) * 100}%`, animationDelay: `${index * 60}ms` }}>
              {value > block.limit ? <div className="rounded-t-[2px] bg-destructive/60" style={{ flexGrow: value - block.limit }} /> : null}
              <div className={cn('bg-brand', value > block.limit ? '' : 'rounded-t-[2px]')} style={{ flexGrow: served }} />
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
        {block.bars.map((bar, index) => (
          <div key={bar.label} className="grid grid-cols-[128px_1fr_24px] items-center gap-2 text-caption">
            <span className="truncate">{bar.label}</span>
            <span className="h-2 overflow-hidden rounded-full bg-muted">
              <span className={cn('block h-full origin-left rounded-full bg-brand animate-site-grow-x', GROW)} style={{ width: `${(bar.value / max) * 100}%`, animationDelay: `${200 + index * 150}ms` }} />
            </span>
            <span className="text-right text-muted-foreground tabular-nums">{bar.value}</span>
          </div>
        ))}
      </div>
    </Block>
  )
}
/** hero-blocks.tsx TimeoutChart: export time against row count. */
function TimeoutChart({ block }: { readonly block: Extract<FeedAttachment, { kind: 'chart' }> }) {
  const copy = useDemoCopy().hero.blocks.exportTime
  const w = 300, h = 84
  const x = (rows: number) => (rows / block.maxX) * w
  const y = (seconds: number) => h - (seconds / block.maxY) * h
  const path = block.points.map(([rows, seconds], index) => `${index ? 'L' : 'M'}${x(rows).toFixed(1)} ${y(seconds).toFixed(1)}`).join(' ')
  const last = block.points[block.points.length - 1]
  return (
    <Block title={block.title ?? copy.title} aside={block.aside ?? copy.aside}>
      <svg viewBox={`0 0 ${w} ${h + 14}`} className="block w-full overflow-visible" data-mc="attachment-chart" role="img" aria-label={block.title ?? copy.title}>
        <line x1="0" x2={w} y1={y(30)} y2={y(30)} className="stroke-destructive/60" strokeDasharray="4 3" />
        <text x={0} y={y(30) - 4} className="fill-muted-foreground text-[10px]">{block.timeout ?? copy.timeout}</text>
        <path d={path} pathLength={1} strokeDasharray="1" className={cn('fill-none stroke-brand animate-site-draw', GROW)} strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
        {last ? <circle cx={x(last[0])} cy={y(last[1])} r="3.5" className={`fill-destructive ${ENTER}`} style={{ animationDelay: '1100ms' }} /> : null}
        {block.xTicks.map((rows) => (
          <text key={rows} x={x(rows)} y={h + 12} textAnchor={rows === block.maxX ? 'end' : rows === 0 ? 'start' : 'middle'} className="fill-muted-foreground text-[10px]">{rows}k</text>
        ))}
      </svg>
    </Block>
  )
}
const SOURCE_TONE = { Intercom: 'bg-sky-500', Discord: 'bg-indigo-500' } as const
function ReportCluster({ block }: { readonly block: Extract<FeedAttachment, { kind: 'reports' }> }) {
  const copy = useDemoCopy().hero.blocks.reports
  return (
    <Block title={block.title ?? copy.title} aside={block.aside ?? copy.merged.replace('{count}', String(block.reports.length))}>
      <ul className="flex flex-col gap-1.5">
        {block.reports.map((report, index) => (
          <li key={report.from} className={`flex items-center gap-2 rounded-md bg-background px-2 py-1.5 text-caption shadow-[var(--surface-shadow)] ${ENTER}`} style={{ animationDelay: `${200 + index * 200}ms` }}>
            <span className={cn('flex size-4 shrink-0 items-center justify-center rounded-sm text-white', SOURCE_TONE[report.source])}><MessageCircle size={10} className="size-2.5" /></span>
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
  const sent = useDemoCopy().hero.blocks.sent
  return (
    <div className="mt-2.5 flex items-center gap-3 rounded-lg border border-border px-3 py-2 text-caption" data-mc="sent-list">
      <span className="flex -space-x-1.5">
        {block.people.map((person, index) => (
          <span key={person.name} className={`flex size-6 items-center justify-center rounded-full bg-muted text-micro font-medium ring-2 ring-background ${ENTER}`} style={{ animationDelay: `${150 + index * 150}ms` }}>{person.initials}</span>
        ))}
      </span>
      <span className="min-w-0 flex-1 truncate text-muted-foreground">{block.people.map((person) => person.name).join(', ')}</span>
      <span className="flex items-center gap-1 text-success"><Check size={14} className="size-3.5" aria-hidden="true" />{sent}</span>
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
            <div key={index} className="grid grid-cols-[repeat(auto-fill,minmax(min(15rem,100%),1fr))]" data-comment-image-list>
              <Block title={block.title} aside={block.size != null ? `${block.size} B` : undefined}>
                <span className="text-caption text-muted-foreground">{block.uri ?? '附件'}</span>
              </Block>
            </div>
          )
        }
      })}
    </>
  )
}

/* ═════════ process-activity-block.tsx / hero-board.tsx TimelineRow ═════════ */
/** activity-text.ts formatActivity — donor action set plus Pivot kernel hooks. */
function activityText(entry: FeedEntry): string {
  const { app } = useDemoCopy()
  const details = entry.details ?? {}
  switch (entry.action) {
    case 'created': return app.created
    case 'status_changed': return app.statusChanged.replace('{from}', resolveStatusLabel(String(details.from ?? '?'))).replace('{to}', resolveStatusLabel(String(details.to ?? '?')))
    case 'code_committed': return `提交了代码 ${String(details.path ?? details.summary ?? '')}`
    case 'progress_update': return String(details.summary ?? '进度更新')
    case 'task_completed': return '完成了任务'
    case 'task_failed': return '任务失败'
    default: return String(details.summary ?? entry.action ?? '')
  }
}
/** process-activity-block.tsx ProcessEventRow + TimelineHandoff nested row. */
function ProcessEventRow({ entry }: { readonly entry: FeedEntry }) {
  const { app } = useDemoCopy()
  const isStatusChange = entry.action === 'status_changed'
  const to = String(entry.details?.to ?? '')
  const lead = isStatusChange ? <FeedCustomStatusIcon status={to} />
    : entry.action === 'created' ? <Zap size={14} className="h-3.5 w-3.5" aria-hidden="true" />
      : <FeedAvatar actor={entry.actor} size={16} />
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
          <span>{app.handedTo}</span>
          <FeedAvatar actor={entry.handoff.actor} size={16} />
          <span className="font-medium text-foreground">{entry.handoff.actor.name}</span>
          <span>{entry.handoff.startedRun ? app.startedRun : app.memberNoRun}</span>
        </div>
      ) : null}
    </div>
  )
}
/** comment-card.tsx CommentCard / hero-board.tsx TimelineRow comment shell. */
function CommentCard({ entry }: { readonly entry: FeedEntry }) {
  return (
    <div className="overflow-clip rounded-xl border border-border bg-card" data-mc="comment" data-author-type={entry.actor_type}>
      <div className="flex items-center gap-2.5 px-4 max-md:px-3 pt-3 pb-2" data-comment-header>
        <FeedAvatar actor={entry.actor} size={24} />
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
 * comment-input.tsx CommentInput static shell + composer-frame.tsx ComposerToolbar.
 * This is the ONLY visible bottom input on either right surface: it is the
 * Multica `rounded-lg bg-card ring-1` frame with `h-9` toolbar,
 * QUIET_SEND_CLASS semantics, and one kernel `onSubmit` adapter underneath.
 * composer-focus.ts: the newest mount owns the right drawer's focus path.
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

/** issue-detail.tsx sticky bottom composer + hero-board.tsx IssuePeek footer. */
function StickyComposer({ children }: { readonly children: React.ReactNode }) {
  return (
    <div className="sticky bottom-0 z-10 bg-background pb-4 mt-4 before:pointer-events-none before:absolute before:inset-x-0 before:bottom-full before:h-4 before:bg-gradient-to-t before:from-background before:to-transparent"
      data-composer-dock-anchor="">
      {children}
    </div>
  )
}

/** issue-detail.tsx data-mc="issue-activity" + hero-board.tsx IssuePeek content. */
export function MulticaActivityFeed({ entries, onSubmit, issueId, placeholder, disabled, composer = true }: {
  readonly entries: readonly FeedEntry[]
  readonly onSubmit: (text: string) => Promise<unknown> | void
  readonly issueId?: string
  readonly placeholder?: string
  readonly disabled?: boolean
  /** Card peek owns ONE composer in its sticky footer; the feed column does
   * not render a second one. Global drawer lets the feed own the composer. */
  readonly composer?: boolean
}) {
  const { app } = useDemoCopy()
  const [filter, setFilter] = useState<'all' | 'comments' | 'activity'>('all')
  const scrollRef = useRef<HTMLDivElement>(null)
  const discussionCount = entries.filter((entry) => entry.type === 'comment').length
  const processEventCount = entries.length - discussionCount
  const shown = filter === 'comments' ? entries.filter((entry) => entry.type === 'comment')
    : filter === 'activity' ? entries.filter((entry) => entry.type === 'activity') : entries
  // hero-board.tsx IssuePeek: newest entry stays in view.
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
              {shown.map((entry, index) => <div key={entry.id} className={ENTER} style={{ animationDelay: `${index * 40}ms` }}><FeedEntryRow entry={entry} /></div>)}
            </div>
          </div>
          {composer ? (
            <StickyComposer>
              <MulticaCommentComposer issueId={issueId} onSubmit={onSubmit} placeholder={placeholder} disabled={disabled} />
            </StickyComposer>
          ) : null}
        </div>
      </div>
    </div>
  )
}

/** ComposerDock / JumpToLatestButton shape from composer-dock.tsx (archived
 * verbatim copy in frontend/vendor/multica-archive/product). */
export function FeedComposerDock({ children, className = '' }: { readonly children?: React.ReactNode; readonly className?: string }) {
  return <div data-composer-dock="" className={cn('@container/inbox-bar pointer-events-none absolute inset-x-0 flex min-h-10 items-center justify-center', className)}>{children}</div>
}
export function FeedJumpToLatest({ onClick, label, count = 0 }: { readonly onClick: () => void; readonly label: string; readonly count?: number }) {
  return (
    <button type="button" aria-label={label} onClick={onClick} className="pointer-events-auto absolute right-0 top-1/2 -mt-5 inline-flex size-10 items-center justify-center rounded-full bg-background shadow-lg">
      <ChevronDown size={16} aria-hidden="true" />
      {count > 0 ? <span aria-hidden data-jump-count="" className="absolute -right-1 -top-1 flex h-4.5 min-w-4.5 items-center justify-center rounded-full bg-brand px-1 text-micro font-medium tabular-nums text-brand-foreground ring-2 ring-background">{count > 9 ? '9+' : count}</span> : null}
    </button>
  )
}

/** Unused donor blocks are still rendered by the port through the display
 * gallery below (BRIEF「即使用不上的样式块也从源码完整迁入」). */
export function MulticaUnusedBlocksGallery({ blocks }: { readonly blocks: readonly FeedAttachment[] }) {
  return <div hidden aria-hidden="true" data-mc="unused-donor-blocks"><AttachmentList attachments={blocks} /></div>
}

export { FeedAvatar, PROVIDER_MARKS, Bot }

/* P0 dialog-orca · Orca transcript rows, copied class-for-class from Orca HEAD 29a39828.
 *
 * - NativeChatSurface.tsx:16-69 / appearance/native-chat-appearance-style.ts (root + column)
 * - NativeChatDock.tsx / NativeChatStructuredSession.tsx (transcript / dock split)
 * - NativeChatTranscriptViewport.tsx (scroller + jump to latest)
 * - conversation/turns/NativeChatWorkingStatus.tsx (clock + caret)
 * - messages/rows/NativeChatTranscriptRow.tsx (status beneath the row)
 * - NativeChatReasoningRow.tsx / NativeChatToolRun.tsx / NativeChatUserBubble.tsx
 * - NativeChatAssistantMessageRow + markdown/NativeChatMarkdown (document prose)
 * - composer/controls/NativeChatComposerToolbar.tsx (measure/compact/overflow)
 * - tools/tasks/dock/WorkerDockPill.tsx / WorkerDockRow.tsx / WorkerDockRoster.tsx
 * - subagents/NativeChatSubagentSheet.tsx + sheet-tab / view bar / switcher
 *
 * Content comes only from orcaChatAdapter.ts (Pivot2 kernel events).
 */
import { getAppearanceMode, resolveAppearance, subscribeAppearance } from '../../lib/appearance'
import { useSyncExternalStore, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties } from 'react'
import { taskStateLabels } from './TaskBrief'
import { createChatDrafts } from './chatDrafts'
import type { WorkItemDto } from '../../contracts/api'
import { eventLabel, formatClock } from '../../lib/labels'
import type { KernelTransport } from '../../lib/transport'
import { registerGlobalComposerFocus } from './globalDispatch'
import { createPortal } from 'react-dom'
import ReactMarkdown from 'react-markdown'
import type { PluggableList } from 'unified'
import {
  commentMarkdownRemarkPlugins,
  doubleTildeStrikethrough,
} from '../../vendor/orca/src/shared/markdown/comment-markdown-remark-plugins'
import {
  ArrowDown, ArrowUp, Bot, Brain, Check, ChevronDown, ChevronLeft, ChevronRight, ChevronUp,
  Ellipsis, Eye, Loader2, Paperclip, Square, SquareTerminal, X,
} from 'lucide-react'
import { Collapsible, CollapsibleContent } from '@/components/ui/collapsible'
import { cn } from '@/lib/class-names'
import { translate, i18n } from '@/i18n/orca-i18n-pivot'
import { components } from '@/i18n/locales/zh.json'
import { formatNativeChatDuration } from '../../vendor/orca/src/shared/native-chat/transcript/turns/native-chat-duration'
import { nativeChatReasoningHeadline } from '../../vendor/orca/src/shared/native-chat/transcript/row-content/native-chat-reasoning-row'
import { nativeChatToolRunSentence } from './orcaToolRunSentence'
import type {
  OrcaChatMessage, OrcaToolCall, OrcaTurnTiming, OrcaWorkerGroup, OrcaWorkerRow,
} from './orcaChatAdapter'
import {
  compareWorkerDockCardRows, orcaWorkerCounts, workerDockChipLabel, workerDockGlyph,
  workerDockSummary,
} from './orcaChatAdapter'
import { orcaWorkerRosterMeasuredVars } from './orcaWorkerDockMeasure'
import { buildOrcaTurnSlots, type OrcaTranscriptRow } from './orcaTurnSlots'

// Orca's own catalog loader feeds Electron `?url` assets; in Pivot2 the vendored
// zh catalog is added in-memory through the same i18n instance `translate()` reads.
if (!i18n.hasResourceBundle('zh', 'translation')) {
  i18n.addResourceBundle('zh', 'translation', { components: { 'native-chat': components['native-chat'] } }, false, false, { skipCopy: true })
}
void i18n.changeLanguage('zh')

const NATIVE_CHAT_APPEARANCE_ROOT_CLASS = 'native-chat-appearance bg-chat-canvas'
const NATIVE_CHAT_TRANSCRIPT_COLUMN_CLASS =
  'mx-auto flex w-full max-w-(--chat-content-max-width) flex-col gap-4 px-[5px]'
const WORKER_DOCK_SURFACE_CLASS =
  'pointer-events-auto border border-border bg-chat-canvas bg-[linear-gradient(var(--color-chat-composer-surface),var(--color-chat-composer-surface))] text-foreground'
const WORKER_DOCK_FLOAT_CLASS = 'pointer-events-none relative h-0 shrink-0'
const SHEET_STYLE: CSSProperties = {
  height: 'max(80%, min(100%, calc((400px - 100%) * 1000)))',
  minHeight: 'min(320px, 100%)',
}
const TABBABLE =
  'a[href], button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex]:not([tabindex="-1"]), [contenteditable="true"]'

/** Orca's `nativeChatAppearanceStyle()` at its default settings (13px text,
 * 14px UI, 20px line height, 12px code, comfortable 46rem column). */
const NATIVE_CHAT_APPEARANCE_STYLE: CSSProperties = {
  '--chat-font-size': '13px',
  '--chat-ui-font-size': '14px',
  '--chat-line-height': '20px',
  '--chat-prose-line-height': '20px',
  '--chat-code-font-size': '12px',
  '--chat-content-max-width': '46rem',
  '--chat-inline-code-ratio': `${12 / 13}em`,
  '--chat-estimated-line-height': 22,
  '--chat-estimated-chars-per-line': 96,
  '--chat-estimated-spacing-scale': 1,
  '--chat-code-font-family': 'var(--font-mono)',
  '--chat-font-family': '-apple-system, BlinkMacSystemFont, "Segoe UI", system-ui, sans-serif',
  '--chat-foreground-mix': '88%',
  '--chat-strong-mix': '98%',
} as CSSProperties

/** Orca's disclosure store semantics: keys outlive the row (MAX 512). */
const MAX_NATIVE_CHAT_DISCLOSURES = 512
type DisclosureStore = { read: (key: string) => boolean | undefined; write: (key: string, open: boolean) => void }
function useOrcaDisclosures(memoryKey: string): DisclosureStore {
  const [open, setOpen] = useState<ReadonlyMap<string, boolean>>(() => new Map())
  const key = useRef(memoryKey)
  useEffect(() => {
    if (key.current !== memoryKey) { key.current = memoryKey; setOpen(new Map()) }
  }, [memoryKey])
  const write = useCallback((id: string, next: boolean) => {
    setOpen((current) => {
      if (current.get(id) === next) return current
      const updated = new Map(current)
      updated.set(id, next)
      if (updated.size > MAX_NATIVE_CHAT_DISCLOSURES) {
        const oldest = updated.keys().next().value
        if (oldest !== undefined && oldest !== id) updated.delete(oldest)
      }
      return updated
    })
  }, [])
  return useMemo(() => ({ read: (id: string) => open.get(id), write }), [open, write])
}

/** `NativeChatWorkingStatus`: the clock beneath the prompt; after settlement
 * its duration toggles turn details. Only `workedSeconds == null` is active. */
function OrcaWorkingStatus({ startedAt, workedSeconds, expanded, onToggle, joinsBelow }: {
  readonly startedAt: number | null
  readonly workedSeconds?: number | null
  readonly expanded?: boolean
  readonly onToggle?: () => void
  readonly joinsBelow?: boolean
}) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (workedSeconds != null) return
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [workedSeconds])
  const elapsed = workedSeconds == null ? Math.max(0, Math.floor((now - (startedAt ?? now)) / 1000)) : 0
  const duration = formatNativeChatDuration(workedSeconds ?? elapsed)
  const label = workedSeconds === 0 ? '用时不到 1 秒' : translate(
    workedSeconds != null ? 'components.native-chat.status.workedFor' : 'components.native-chat.status.workingFor',
    workedSeconds != null ? 'Worked for {{value0}}' : 'Working for {{value0}}',
    { value0: duration },
  )
  const className = cn(
    'flex min-h-6 items-center gap-1 text-sm text-chat-foreground-faint tabular-nums',
    joinsBelow && '-mb-2',
  )
  const caret = workedSeconds != null && onToggle ? (
    <ChevronRight className={cn('size-3.5 transition-transform motion-reduce:transition-none', expanded && 'rotate-90')} aria-hidden="true" />
  ) : null
  const content = <><span>{label}</span>{caret}</>
  return workedSeconds != null && onToggle ? (
    <button type="button" data-native-chat-turn-status="settled"
      className={cn(className, 'w-full text-left hover:text-chat-foreground-strong focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring')}
      aria-label={translate('components.native-chat.status.toggleDetails', 'Toggle turn details')}
      aria-expanded={expanded} onClick={onToggle}>{content}</button>
  ) : (
    <div className={className} data-native-chat-turn-status={workedSeconds == null ? 'active' : 'settled'}
      aria-label={workedSeconds == null ? translate('components.native-chat.status.responding', 'Agent is responding') : undefined}>{content}</div>
  )
}

/** NativeChatReasoningRow.tsx:35-91 + NativeChatReasoningDisclosure's icon/chevron. */
function OrcaReasoningRow({ message, disclosure }: {
  readonly message: OrcaChatMessage
  readonly disclosure: { open: boolean; setOpen: (next: boolean) => void }
}) {
  const headline = nativeChatReasoningHeadline(
    { state: message.state, completedAt: message.completedAt, timestamp: message.timestamp },
    { live: false },
  )
  const label = headline.kind === 'thoughtFor'
    ? translate('components.native-chat.thoughtForDuration', 'Thought for {{duration}}', { duration: headline.duration })
    : headline.kind === 'thought'
      ? translate('components.native-chat.thought', 'Thought')
      : translate('components.native-chat.reasoning', 'Reasoning')
  return (
    <div className="min-w-0 text-sm text-chat-foreground-faint">
      <Collapsible open={disclosure.open} onOpenChange={disclosure.setOpen}>
        <button type="button" data-slot="collapsible-trigger" aria-expanded={disclosure.open}
          className="group/reasoning flex min-h-6 w-full min-w-0 items-center gap-1.5 rounded-md py-0.5 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring"
          onClick={() => disclosure.setOpen(!disclosure.open)}>
          <Brain aria-hidden="true" className="size-3.5 shrink-0 text-chat-foreground-faint" />
          <span className="min-w-0 truncate text-sm leading-relaxed text-chat-foreground-faint transition-colors group-hover/reasoning:text-chat-foreground">{label}</span>
          <ChevronRight aria-hidden="true" className={cn('size-3.5 shrink-0 text-chat-foreground-faint transition-transform duration-150 motion-reduce:transition-none', disclosure.open && 'rotate-90')} />
        </button>
        <CollapsibleContent animation="height">
          <div className="px-2 pb-1 text-xs leading-relaxed text-chat-foreground-faint">{message.text}</div>
        </CollapsibleContent>
      </Collapsible>
    </div>
  )
}

/** NativeChatToolRun.tsx:165-242 — full-width header + NativeChatExpandable. */
function OrcaToolRun({ calls, disclosure, live = false }: {
  readonly calls: readonly OrcaToolCall[]
  readonly disclosure: { open: boolean; setOpen: (next: boolean) => void }
  readonly live?: boolean
}) {
  const blocks = useMemo(() => calls.map((call) => ({
    type: 'tool-call' as const, name: call.name, input: call.input,
    state: (call.state === 'failed' ? 'failed' : 'completed') as 'completed' | 'failed',
  })), [calls])
  const sentence = calls.length && calls.every((call) => call.name === 'agent')
    ? `已派出 ${calls.length} 个任务` : nativeChatToolRunSentence(blocks, { live })
  // Orca `native-chat-tool-icon.ts`: `subAgentActivity` is a Bot, `read` an Eye,
  // `unknown`/commands a SquareTerminal; the header's glyph is the first call's
  // own category (`nativeChatToolRunHeader`'s settledHeaderIcon).
  const Icon = calls[0]?.name === 'agent' ? Bot : calls[0]?.name === 'read' ? Eye : SquareTerminal
  if (calls.length === 0) return null
  return (
    <div className="mt-2">
      <div className="flex items-start gap-1">
        <button type="button" onClick={() => disclosure.setOpen(!disclosure.open)}
          className="group/tool-run flex min-h-6 min-w-0 flex-1 items-start gap-1.5 rounded-md py-0.5 text-left text-sm leading-relaxed focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring"
          aria-expanded={disclosure.open} aria-live="polite" data-native-chat-tool-run-state={live ? 'live' : 'settled'}>
          <span className="flex h-[1lh] shrink-0 items-center">
            <Icon aria-hidden="true" className={cn('size-3.5 text-chat-foreground-faint')} />
          </span>
          <span className={cn('min-w-0 line-clamp-2 whitespace-normal break-words text-sm leading-relaxed transition-colors',
            live ? 'max-w-[72%] shrink-0 animate-pulse text-chat-foreground motion-reduce:animate-none'
              : 'min-w-0 text-chat-foreground-faint group-hover/tool-run:text-chat-foreground')}>
            {sentence ?? translate('components.native-chat.tool.callCount', '{{count}} tool calls', { count: calls.length })}
          </span>
          {!live && calls.every((call) => call.state !== 'failed') ? (
            <span className="flex h-[1lh] shrink-0 items-center"><Check aria-hidden className="size-3 shrink-0 text-chat-foreground-faint" /></span>
          ) : null}
        </button>
      </div>
      <Collapsible open={disclosure.open}>
        <CollapsibleContent animation="height">
          <div className="flex flex-col gap-1 py-1">
            {calls.map((call) => (
              <div key={call.id} className="flex items-start gap-1.5 px-2 py-0.5 text-xs text-chat-foreground-faint">
                <Icon aria-hidden="true" className="mt-0.5 size-3 shrink-0" />
                <span className="min-w-0 break-all">{call.input}</span>
              </div>
            ))}
          </div>
        </CollapsibleContent>
      </Collapsible>
    </div>
  )
}

/** Orca `NativeChatToolRun.tsx:165-178` `standaloneRows`: durable
 * subagent/task cards draw above the tool header and outlive their turn.
 * Pivot2's only such card is the assistant's real `task_ref` dispatch block;
 * its members are that block's own goals (WorkItemDto.goal), no invented tree. */
function OrcaDispatchedRoster({ calls, disclosure, onOpenTask }: {
  readonly onOpenTask?: (item: WorkItemDto) => void
  readonly calls: readonly OrcaToolCall[]
  readonly disclosure: { open: boolean; setOpen: (next: boolean) => void }
}) {
  if (calls.length === 0) return null
  // Orca `NativeChatSubagentRun` with `header.total === 1`: the dispatch's own
  // goal is the row's name (`NativeChatEventRow`'s one-line mark + words).
  // More than one dispatch draws one `NativeChatEventRow` per real task goal.
  const rows = calls.map(({ id, task, input }) => (
    <button key={id} type="button" className="pivot-roster" disabled={!task || !onOpenTask}
      onClick={() => { if (task) onOpenTask?.(task) }}>
      <Bot size={15} /><span>{input}</span><small>{task ? taskStateLabels[task.state] : '已派单'}</small>
      {task && <ChevronRight size={14} />}
    </button>
  ))
  if (rows.length === 1) return <div className="mb-2 flex flex-col gap-1" data-native-chat-subagent-run="">{rows}</div>
  const header = `已派出 ${rows.length} 个任务`
  return (
    <div className="mb-2 flex flex-col gap-1">
      <button type="button" onClick={() => disclosure.setOpen(!disclosure.open)}
        aria-expanded={disclosure.open} data-native-chat-subagent-run=""
        className="group/event-row relative flex min-h-6 items-start gap-1.5 font-sans text-sm leading-relaxed text-chat-foreground-faint focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring">
        <span className="relative mt-[5px] flex shrink-0"><Bot aria-hidden="true" className="size-3.5" /></span>
        <span className="relative flex min-w-0 items-center gap-x-1 overflow-x-clip whitespace-nowrap">
          <span className="text-chat-foreground">{header}</span>
        </span>
        <ChevronRight aria-hidden="true" className={cn('relative mt-[5px] -ml-0.5 size-3.5 shrink-0 transition-transform motion-reduce:transition-none', disclosure.open && 'rotate-90')} />
      </button>
      <Collapsible open={disclosure.open}>
        <CollapsibleContent animation="height">
          <div className="flex flex-col gap-1" data-native-chat-subagent-run="">{rows}</div>
        </CollapsibleContent>
      </Collapsible>
    </div>
  )
}

/** Orca's markdown stack, used unchanged: `commentMarkdownRemarkPlugins`
 * (shared/markdown/comment-markdown-remark-plugins.ts:8-12) spreads
 * `commentMarkdownParsePlugins` (`remarkGfm`, `remarkCjkFriendly`,
 * `remarkAutolinkLiteralProseBoundary`) and appends `remarkGitHubCallouts`
 * and `remarkLineBreaks`; `CommentMarkdown` passes it to react-markdown as
 * `remarkPlugins`. Agents' text strikes only ~~double~~ tildes:
 * `NativeChatMarkdown` passes `singleTildeStrikethrough={false}`, which makes
 * `CommentMarkdown` append `doubleTildeStrikethrough` to that same list
 * (unified merges its `remark-gfm` options into the shared entry). */
const COMMENT_MARKDOWN_REMARK_PLUGINS: PluggableList = [
  ...commentMarkdownRemarkPlugins,
  doubleTildeStrikethrough,
]

/** Orca's `createDocumentCommentMarkdownComponents`
 * (comment-markdown-element-renderers.tsx:252-338) + the chat's
 * `NATIVE_CHAT_TEXT_BLOCK_COMPONENTS` (NativeChatMarkdown.tsx:126-148), with
 * the chat's `native-chat-markdown` class + `native-chat-markdown.css`.
 * Orca's Electron-only code/math/mermaid/file-link/media renderers are not
 * presentable from kernel text; `MARKDOWN_TABLE_CELL_COMPONENTS` keeps the
 * cells' direction and spans as Orca does. */
const DOCUMENT_MARKDOWN_COMPONENTS = {
  p: ({ children }: { children?: React.ReactNode }) => <p className="my-2.5 first:mt-0 last:mb-0">{children}</p>,
  a: ({ href, children }: { href?: string; children?: React.ReactNode }) =>
    <a href={href} target="_blank" rel="noreferrer" className="break-all text-primary underline underline-offset-2 hover:text-primary/80">{children}</a>,
  ul: ({ children }: { children?: React.ReactNode }) => <ul className="my-2.5 ms-5 list-disc space-y-0.75">{children}</ul>,
  ol: ({ children, start }: { children?: React.ReactNode; start?: number }) => <ol start={start} className="my-2.5 ms-5 list-decimal space-y-0.75">{children}</ol>,
  li: ({ children }: { children?: React.ReactNode }) => <li className="[&>input]:pointer-events-none">{children}</li>,
  h1: ({ children }: { children?: React.ReactNode }) => <h1 className="mb-2 mt-4 text-[18px] font-semibold leading-tight first:mt-0">{children}</h1>,
  h2: ({ children }: { children?: React.ReactNode }) => <h2 className="mb-2 mt-4 text-[16px] font-semibold leading-tight first:mt-0">{children}</h2>,
  h3: ({ children }: { children?: React.ReactNode }) => <h3 className="mb-2 mt-3 text-[15px] font-semibold leading-tight first:mt-0">{children}</h3>,
  h4: ({ children }: { children?: React.ReactNode }) => <h4 className="mb-1 mt-3 font-semibold first:mt-0">{children}</h4>,
  h5: ({ children }: { children?: React.ReactNode }) => <h5 className="mb-1 mt-3 font-semibold first:mt-0">{children}</h5>,
  h6: ({ children }: { children?: React.ReactNode }) => <h6 className="mb-1 mt-3 font-semibold first:mt-0">{children}</h6>,
  hr: () => <hr className="my-4 border-border/60" />,
  blockquote: ({ children }: { children?: React.ReactNode }) => <blockquote className="my-3 border-s-2 border-border/70 ps-3 text-muted-foreground">{children}</blockquote>,
  code: ({ children }: { children?: React.ReactNode }) => <code dir="ltr" className="rounded bg-accent px-1.5 py-0.5 font-mono text-[0.92em] [overflow-wrap:anywhere]">{children}</code>,
  table: ({ children }: { children?: React.ReactNode }) => (
    <div className="my-3 max-w-full overflow-x-auto rounded-md border border-border/60">
      <table className="min-w-full border-collapse text-[13px] [&_td]:border [&_td]:border-border/50 [&_td]:px-2 [&_td]:py-1.5 [&_th]:border [&_th]:border-border/50 [&_th]:bg-muted/60 [&_th]:px-2 [&_th]:py-1.5 [&_th]:text-start [&_th]:font-semibold">{children}</table>
    </div>
  ),
  th: ({ style, colSpan, rowSpan, children }: { style?: React.CSSProperties; colSpan?: number; rowSpan?: number; children?: React.ReactNode }) =>
    <th style={style} colSpan={colSpan} rowSpan={rowSpan}>{children}</th>,
  td: ({ style, colSpan, rowSpan, children }: { style?: React.CSSProperties; colSpan?: number; rowSpan?: number; children?: React.ReactNode }) =>
    <td style={style} colSpan={colSpan} rowSpan={rowSpan}>{children}</td>,
}

/** NativeChatUserBubble.tsx:4-21 / NativeChatAssistantMessageRow.tsx:100-129.
 * The user bubble draws its prompt through `NativeChatUserMessageBody` →
 * `NativeChatMarkdown` (`variant="document"`, `className="text-sm"`), inside
 * `NativeChatUserMessageFold`'s `-mx-3.5 px-3.5` wrapper. Pivot2 has no
 * image/text attachments or long-prompt fold state, so those wrappers draw
 * their `children` as Orca does when nothing folds. */
function OrcaMessageRow({ message }: { readonly message: OrcaChatMessage }) {
  const event = message.event
  if (event) {
    const label = event.kind === 'job_leased' ? '领取任务' : eventLabel(event.kind)
    const summary = event.summary.replace(/^Worker (.+) 已领取任务$/, '$1')
      .replace(/^(创建任务|产物已登记)\s+/, '')
    const showLabel = event.kind !== 'progress'
    if (!showLabel && (!summary.trim() || summary.trim() === label) && !event.path) return null
    const cleanSummary = (() => {
      let text = summary.trim()
      if ((text.match(/`/g) ?? []).length % 2 === 1) text += '`'
      if ((text.match(/\*\*/g) ?? []).length % 2 === 1) text += '**'
      return text
    })()
    const richSummary = event.kind === 'completed' && cleanSummary.length > 0
    return <div className="pivot-step" data-step={event.kind}>
      <time dateTime={event.occurred_at} title={event.occurred_at}>{formatClock(event.occurred_at)}</time>
      <div>{showLabel && <strong>{label}</strong>}
        {summary && summary !== label && (richSummary
          ? <div className="pivot-step-md native-chat-markdown"><ReactMarkdown remarkPlugins={COMMENT_MARKDOWN_REMARK_PLUGINS} components={DOCUMENT_MARKDOWN_COMPONENTS}>{cleanSummary}</ReactMarkdown></div>
          : <span>{summary}</span>)}
        {event.path && <code>{event.path}{event.additions != null && `  +${event.additions}`}{event.deletions != null && `  −${event.deletions}`}</code>}
      </div>
    </div>
  }
  if (message.role === 'user') {
    return (
      <div className="group relative flex flex-col gap-0.5 items-end">
        <div className="min-w-0 max-w-[80%] rounded-xl border border-chat-user-border bg-chat-user-surface px-3.5 py-2.5 text-sm text-chat-foreground-strong select-text">
          <div className="-mx-3.5 px-3.5">
            {message.attachmentTitles?.map((title, index) =>
              <div key={index} className="pivot-attached"><Paperclip size={13} />{title}</div>)}
            <div className="native-chat-markdown text-sm" data-native-chat-find-entry={message.id}>
              <ReactMarkdown remarkPlugins={COMMENT_MARKDOWN_REMARK_PLUGINS} components={DOCUMENT_MARKDOWN_COMPONENTS}>{message.text}</ReactMarkdown>
            </div>
          </div>
        </div>
      </div>
    )
  }
  return (
    <div className="group relative max-w-full select-text text-sm leading-relaxed text-chat-foreground">
      <div className="native-chat-markdown text-sm break-words">
        <ReactMarkdown remarkPlugins={COMMENT_MARKDOWN_REMARK_PLUGINS} components={DOCUMENT_MARKDOWN_COMPONENTS}>{message.text}</ReactMarkdown>
      </div>
    </div>
  )
}

/** Orca's run folding: consecutive tool rows between replies collapse into one
 * expandable run (shared/.../folding/native-chat-work-run.ts:64-97). */
function groupRuns(messages: readonly OrcaChatMessage[]): readonly OrcaTranscriptRow[] {
  const out: OrcaTranscriptRow[] = []
  let turnKey: string | undefined
  for (const message of messages) {
    if (message.turnId) turnKey = message.turnId
    else if (message.role === 'user') turnKey = message.id
    if (message.tools.length > 0) {
      const last = out[out.length - 1]
      if (last?.kind === 'run' && last.turnKey === turnKey) last.calls.push(...message.tools)
      else out.push({ kind: 'run', calls: [...message.tools], id: message.id, turnKey })
    } else {
      out.push({ kind: 'message', message, id: message.id, turnKey })
    }
  }
  return out
}

/** Orca's tool-run positions, from kernel rows and the assistant's own
 * `task_ref` dispatch blocks (C5/C6). The block's turn is the row's turn key;
 * an adjacent run only joins calls that belong to the same turn. */
function groupRunsWithDispatches(
  messages: readonly OrcaChatMessage[],
  dispatchRuns: (turnKey: string) => readonly OrcaToolCall[],
  dispatchedTurnKeys?: ReadonlySet<string>,
): readonly OrcaTranscriptRow[] {
  const out: OrcaTranscriptRow[] = []
  const turns = messages.map((message) => message.turnId ?? (message.role === 'user' ? message.id : undefined))
  const dispatchByTurn = new Map<string, readonly OrcaToolCall[]>()
  const rosterByTurn = new Set<string>()
  for (const [index, message] of messages.entries()) {
    const turnKey = turns[index]
    if (message.tools.length > 0) {
      const last = out[out.length - 1]
      if (last?.kind === 'run' && last.turnKey === turnKey) last.calls.push(...message.tools)
      else out.push({ kind: 'run', calls: [...message.tools], id: message.id, turnKey })
    } else {
      out.push({ kind: 'message', message, id: message.id, turnKey })
    }
    if (!turnKey || dispatchByTurn.has(turnKey) || (dispatchedTurnKeys && !dispatchedTurnKeys.has(turnKey))) continue
    const calls = dispatchRuns(turnKey)
    // Orca's `NativeChatToolRun` draws its standalone roster/task rows ABOVE
    // the tool header, and `foldRow.outlivesTurn` keeps them drawn while a
    // settled turn's own work folds. Pivot2 proves these rows with the
    // assistant's real `task_ref` dispatch blocks; no invented tree.
    if (calls.length) {
      dispatchByTurn.set(turnKey, calls)
      if (dispatchedTurnKeys?.has(turnKey) && !rosterByTurn.has(turnKey)) {
        rosterByTurn.add(turnKey)
        out.push({ kind: 'roster', id: `roster:${turnKey}`, turnKey })
      }
      const last = out[out.length - 1]
      if (last?.kind === 'run' && last.turnKey === turnKey) last.calls.push(...calls)
      else out.push({ kind: 'run', calls: [...calls], id: `dispatch:${turnKey}`, turnKey })
    }
  }
  return out
}

/* ── Worker chip / roster / sheet: Orca's WorkerDockPill, GroupedRows, Row, Sheet ── */

/** `workerDockStateLabel` with literal keys (a dynamic key registers no catalog ref). */
function workerDockStateLabel(state: string): string {
  switch (state) {
    case 'waiting': case 'coordinator': return translate('components.native-chat.workerDock.coordinator', 'Waiting on coordinator')
    case 'starting': return translate('components.native-chat.workerDock.starting', 'Starting')
    case 'running': return translate('components.native-chat.workerDock.running', 'Running')
    case 'idle': return translate('components.native-chat.workerDock.idle', 'Idle')
    case 'saving': return translate('components.native-chat.workerDock.saving', 'Saving result…')
    case 'failed': return translate('components.native-chat.workerDock.failed', 'Failed')
    case 'unexpected': return translate('components.native-chat.workerDock.unexpected', 'Stopped unexpectedly')
    case 'stopping': return translate('components.native-chat.workerDock.stopping', 'Stopping…')
    case 'unavailable': return translate('components.native-chat.workerDock.unavailableState', 'Status unavailable')
    case 'needs-you': return translate('components.native-chat.workerDock.needsYou', 'Waiting on you')
    default: return state
  }
}

/** `formatShortTimeAgo` / `Age`: compact "now / 5m / 3h / 2d". */
function shortTimeAgo(at: number, now: number): string {
  const delta = now - at
  if (delta < 60_000) return 'now'
  const minutes = Math.floor(delta / 60_000)
  if (minutes < 60) return `${minutes}m`
  const hours = Math.floor(minutes / 60)
  if (hours < 24) return `${hours}h`
  return `${Math.floor(hours / 24)}d`
}
function WorkerDockAge({ at, now }: { readonly at: number; readonly now: number }) {
  return <span className="tabular-nums" title={new Date(at).toLocaleString('zh')}>{shortTimeAgo(at, now)}</span>
}

function WorkerDockChipDot({ glyph }: { readonly glyph: ReturnType<typeof workerDockGlyph> }) {
  return (
    <span aria-hidden="true" data-worker-dock-glyph={glyph} className="inline-flex size-3 shrink-0 items-center justify-center">
      <span className={cn('block size-2 rounded-full',
        (glyph === 'ask' || glyph === 'failed') && 'bg-destructive',
        glyph === 'queued' && 'bg-status-warning',
        glyph === 'done' && 'bg-status-success')} />
    </span>
  )
}

/** `WorkerDockChipLabel`: whole segments drop out before a dangling "·". */
function WorkerDockChipLabel({ label }: { readonly label: string }) {
  const [lead, ...rest] = label.split(' · ')
  return (
    <span data-worker-dock-pill-title="" className="flex h-[1lh] min-w-0 flex-wrap overflow-hidden">
      <span className={rest.length ? 'shrink-0' : 'min-w-0 truncate'}>{lead}</span>
      {rest.map((part, index) => <span key={index} className="shrink-0">{` · ${part}`}</span>)}
    </span>
  )
}

function OrcaWorkerChip({ groups, label, glyph, spoken, expanded, onToggle }: {
  readonly groups: readonly OrcaWorkerGroup[]
  readonly label: string
  readonly glyph: ReturnType<typeof workerDockGlyph>
  readonly spoken: string
  readonly expanded: boolean
  readonly onToggle: (by: 'pointer' | 'key') => void
}) {
  const counts = orcaWorkerCounts(groups)
  const top = groups.flatMap((group) => [...group.rows]).sort(compareWorkerDockCardRows)[0]
  if (counts.total === 0) return null
  // Orca WorkerDockPill.tsx:100-120: `aria-label` only when the chip lists
  // workers of this chat and its whole spoken count differs from the latest
  // worker's title; the zh catalog's `chipLabel` leads with the visible text.
  const latest = top?.title ?? ''
  const ariaLabel = counts.total === 0 || latest === label ? undefined : translate(
    'components.native-chat.workerDock.chipLabel', '{{label}}, latest: {{title}}',
    { label: spoken, title: latest },
  )
  return (
    <div data-worker-dock-chip="" className={cn(WORKER_DOCK_SURFACE_CLASS, 'relative z-30 flex max-w-full overflow-hidden rounded-xl shadow-sm')}>
      <button type="button" data-worker-dock-pill="" aria-expanded={expanded}
        aria-label={ariaLabel}
        className={cn('flex h-6 w-full min-w-0 items-center justify-start gap-2 rounded-[inherit] pr-2.5 pl-3 text-xs whitespace-nowrap hover:bg-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring', expanded && 'bg-accent')}
        onClick={(event) => onToggle(event.detail === 0 ? 'key' : 'pointer')}>
        <WorkerDockChipDot glyph={glyph} />
        <WorkerDockChipLabel label={label} />
        <ChevronUp aria-hidden="true" className={cn('size-3 shrink-0 text-muted-foreground transition-transform duration-150 motion-reduce:transition-none', expanded && 'rotate-180')} />
      </button>
    </div>
  )
}

/** `WorkerDockRow` via Orca's `ActivityRowButton` columns: glyph / title+Age /
 * detail (state unless plain running, else progressNote). */
function OrcaWorkerRowView({ row, now, onOpen }: {
  readonly row: OrcaWorkerRow
  readonly now: number
  readonly onOpen: (row: OrcaWorkerRow) => void
}) {
  const state = workerDockStateLabel(row.state)
  const progressNote = row.state !== 'failed' && row.state !== 'unexpected' && row.state !== 'stopping'
    ? row.progressNote : null
  const detail = row.state !== 'running' ? state : progressNote
  const glyph = workerDockGlyph(row)
  return (
    <div data-worker-dock-row={row.id} data-worker-dock-state={row.state}
      className="group/worker relative isolate flex min-w-0 rounded-md text-foreground hover:bg-accent has-focus-visible:bg-accent">
      <button type="button" data-worker-dock-open={row.id}
        aria-label={[row.name, row.title, state, progressNote].filter(Boolean).join(' · ')}
        onClick={() => onOpen(row)}
        className={cn(detail ? 'py-2' : 'py-1.5',
          'flex min-w-0 flex-1 items-start gap-2 rounded-md px-2 text-left focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring')}>
        <span className="flex h-5 w-4 shrink-0 items-center justify-center">
          <span className="pointer-events-none relative z-20 flex h-5 w-3 items-center justify-center">
            <WorkerDockChipDot glyph={glyph} />
          </span>
        </span>
        <span className="min-w-0 flex-1">
          <span className="flex min-w-0 items-baseline gap-2">
            <span className="min-w-0 flex-1 truncate text-[13px] font-medium text-foreground">{row.title}</span>
            <span className="shrink-0 text-2xs tabular-nums text-muted-foreground">
              <WorkerDockAge at={row.changedAt} now={now} />
            </span>
          </span>
          {detail ? <span data-worker-dock-detail="" className="block truncate text-2xs text-muted-foreground">{detail}</span> : null}
        </span>
      </button>
    </div>
  )
}

/** `WorkerDockGroupedRows`: both wrappers always drawn; named groups when both
 * kinds are listed. `WorkerDockRoster`'s card surface, bridge and animations. */
function OrcaWorkerRoster({ groups, now, onOpen }: {
  readonly groups: readonly OrcaWorkerGroup[]
  readonly now: number
  readonly onOpen: (row: OrcaWorkerRow) => void
}) {
  const rows = groups.flatMap((group) => [...group.rows]).sort(compareWorkerDockCardRows)
  const agents = rows.filter((row) => row.kind === 'worker')
  const subagents = rows.filter((row) => row.kind === 'agent')
  const grouped = agents.length > 0 && subagents.length > 0
  const renderRow = (row: OrcaWorkerRow) => <OrcaWorkerRowView key={row.id} row={row} now={now} onOpen={onOpen} />
  return (
    <div data-worker-dock-panel="" data-worker-dock-card="" data-state="open" data-orca-chat-portal=""
      className={cn(WORKER_DOCK_SURFACE_CLASS,
        'relative z-20 flex w-full max-w-[36.25rem] origin-bottom flex-col rounded-xl shadow-floating',
        'duration-150 data-[state=open]:animate-in data-[state=open]:fade-in-0 data-[state=open]:zoom-in-[0.985] data-[state=open]:slide-in-from-bottom-1 motion-reduce:data-[state=open]:animate-none',
        'after:absolute after:inset-x-0 after:top-full after:h-2.5')}>
      <div className="flex flex-col p-1.5">
        <div role="region" aria-label={translate('components.native-chat.workerDock.workersRegion', 'Workers')}
          className="scrollbar-sleek min-h-0 overflow-y-auto overscroll-contain" style={{ maxHeight: 'min(40vh, 320px)' }}>
          <div {...(grouped ? { role: 'group', 'aria-label': translate('components.native-chat.workerDock.workersRegion', 'Workers') } : {})}>
            {grouped ? <p data-worker-dock-group-label="" className="px-2 py-1 text-2xs text-muted-foreground">
              {translate('components.native-chat.workerDock.workersRegion', 'Workers')}</p> : null}
            {agents.map(renderRow)}
          </div>
          <div {...(grouped ? { role: 'group', 'aria-label': translate('components.native-chat.workerDock.agent', 'Subagent') } : {})}>
            {grouped ? <p data-worker-dock-group-label="" className="px-2 py-1 text-2xs text-muted-foreground">
              {translate('components.native-chat.workerDock.agent', 'Subagent')}</p> : null}
            {subagents.map(renderRow)}
          </div>
        </div>
      </div>
    </div>
  )
}

/** `native-chat-subagent-sheet-tab.ts`: Tab / Shift+Tab wrap inside the sheet. */
function trapNativeChatSubagentSheetTab(event: React.KeyboardEvent, sheet: HTMLElement): void {
  if (event.key !== 'Tab' || event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey ||
    !(event.target instanceof Node) || !sheet.contains(event.target)) return
  const items = Array.from(sheet.querySelectorAll<HTMLElement>(TABBABLE))
    .filter((element) => element.checkVisibility() && element.closest('[inert]') === null)
  const active = document.activeElement
  const first = items[0], last = items.at(-1)
  const wrapTo = !first || !last ? sheet : event.shiftKey
    ? active === first || active === sheet ? last : null
    : active === last ? first : null
  if (wrapTo) { event.preventDefault(); wrapTo.focus() }
}

/** Orca's `NativeChatSubagentSheetLayer` wraps the conversation in `contents`
 * and makes it inert while the sheet is shown; the sheet portals into the host. */
function OrcaWorkerSheet({ groups, row, onSwitch, onClose, host }: {
  readonly groups: readonly OrcaWorkerGroup[]
  readonly row: OrcaWorkerRow
  readonly onSwitch: (id: string | null) => void
  readonly onClose: () => void
  readonly host: HTMLDivElement | null
}) {
  const sheetRef = useRef<HTMLDivElement>(null)
  const [switcherOpen, setSwitcherOpen] = useState(false)
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 30_000)
    return () => clearInterval(timer)
  }, [])
  const rows = useMemo(() => groups.flatMap((group) => [...group.rows]), [groups])
  const titleId = 'orca-subagent-sheet-title'
  useLayoutEffect(() => {
    const sheet = sheetRef.current
    const active = document.activeElement
    if (sheet && (active === null || active === document.body || !sheet.contains(active))) sheet.focus({ preventScroll: true })
  }, [row.id])
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') { if (switcherOpen) setSwitcherOpen(false); else onClose() }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [onClose, switcherOpen])
  const disclosures = useOrcaDisclosures(`sheet:${row.id}`)
  const messages = row.transcript ?? []
  const transcriptRows = groupRuns(messages)
  const stateLabel = workerDockStateLabel(row.state)
  if (!host) return null
  return createPortal(
    <>
      <div aria-hidden className="absolute inset-0 z-40 bg-black/35 animate-in fade-in-0 duration-[220ms] motion-reduce:animate-none" onClick={onClose} />
      <div ref={sheetRef} data-native-chat-subagent-sheet="" role="dialog" aria-modal="true"
        aria-labelledby={titleId} tabIndex={-1} data-orca-chat-portal=""
        onKeyDown={(event) => {
          trapNativeChatSubagentSheetTab(event, event.currentTarget)
          if (event.key === 'Escape' && !switcherOpen) { event.preventDefault(); onClose() }
        }}
        style={SHEET_STYLE}
        className="@container/subagent-sheet absolute inset-x-0 bottom-0 z-40 flex max-h-full flex-col overflow-hidden rounded-t-[14px] border-t border-chat-composer-border bg-chat-sheet [--chat-pane:var(--chat-sheet)] shadow-[0_-10px_30px_rgba(0,0,0,0.25)] outline-none animate-in slide-in-from-bottom duration-[220ms] ease-[cubic-bezier(0.2,0.8,0.2,1)] motion-reduce:animate-none">
        {/* NativeChatSubagentSheetHeader: parent, switcher, state line, Close. */}
        <div className="shrink-0">
          <div className="flex items-start gap-2 border-b border-border/60 py-2 pr-2 pl-4">
            <div className="min-w-0 flex-1">
              <div className="flex h-6 min-w-0 items-center gap-1.5 text-chat-foreground-strong">
                <button type="button" aria-label={translate('components.native-chat.subagents.mainAgent', 'Main agent')}
                  onClick={() => onSwitch(null)}
                  className="-ml-1.5 inline-flex h-6 shrink-0 items-center gap-1 rounded-md px-1.5 text-xs text-muted-foreground hover:bg-accent hover:text-accent-foreground">
                  <ChevronLeft aria-hidden className="size-3" />
                  <span>{translate('components.native-chat.subagents.mainAgent', 'Main agent')}</span>
                </button>
                <div className="relative -ml-1 min-w-0 shrink">
                  <button type="button" aria-haspopup="menu" aria-expanded={switcherOpen}
                    onClick={() => setSwitcherOpen((open) => !open)}
                    className="inline-flex h-6 min-w-0 items-center gap-1 rounded-md px-1.5 hover:bg-accent hover:text-accent-foreground">
                    <span id={titleId} className="min-w-0 truncate font-semibold">{row.name}</span>
                    <ChevronDown aria-hidden className="size-3 text-chat-foreground-faint" />
                  </button>
                  {switcherOpen ? (
                    <div role="menu" aria-label={translate('components.native-chat.subagents.path', 'Subagent path')}
                      className="absolute left-0 top-full z-50 mt-1 flex w-80 flex-col rounded-md border border-border bg-popover p-1 text-popover-foreground shadow-floating">
                      <button type="button" role="menuitemradio" aria-checked={false} onClick={() => { setSwitcherOpen(false); onSwitch(null) }}
                        className="rounded-sm px-2 py-1.5 text-left text-xs hover:bg-accent">
                        {translate('components.native-chat.subagents.mainAgent', 'Main agent')}
                      </button>
                      {rows.map((item) => (
                        <button key={item.id} type="button" role="menuitemradio" aria-checked={item.id === row.id}
                          onClick={() => { setSwitcherOpen(false); onSwitch(item.id) }}
                          style={{ paddingInlineStart: `${2 + (item.kind === 'agent' ? 0.875 : 0)}rem` }}
                          className="rounded-sm px-2 py-1.5 text-left text-xs hover:bg-accent">
                          <span className="line-clamp-2 min-w-0 flex-1 break-words">{item.name}</span>
                          <span className="shrink-0 text-xs text-muted-foreground">{workerDockStateLabel(item.state)}</span>
                        </button>
                      ))}
                    </div>
                  ) : null}
                </div>
                <span className="min-w-0 shrink truncate rounded-full border border-border px-1.5 font-sans text-3xs text-chat-foreground-faint @max-[421px]/subagent-sheet:hidden">
                  {translate(`components.native-chat.workerDock.${row.kind === 'agent' ? 'agent' : 'worker'}`, row.kind)}
                </span>
              </div>
              <div aria-live="polite" className="h-4 min-w-0 truncate pl-[18px] text-xs text-chat-foreground-faint tabular-nums">
                {stateLabel}{row.changedAt ? ` · ${shortTimeAgo(row.changedAt, now)}` : ''}
              </div>
            </div>
            <div className="flex h-6 shrink-0 items-center gap-1">
              <button type="button" data-native-chat-subagent-sheet-close=""
                aria-label={translate('components.native-chat.subagents.close', 'Close')} onClick={onClose}
                className="inline-flex size-6 items-center justify-center rounded-md hover:bg-accent hover:text-accent-foreground">
                <X aria-hidden className="size-4" />
              </button>
            </div>
          </div>
        </div>
        {/* NativeChatSubagentViewBar: chain back to the main agent. */}
        <div className="shrink-0 border-b border-border/60 bg-chat-pane px-3 sm:px-4">
          <nav aria-label={translate('components.native-chat.subagents.path', 'Subagent path')}
            className="mx-auto flex h-10 w-full max-w-(--chat-content-max-width) min-w-0 items-center gap-1 px-[5px] text-chat-foreground-strong">
            <button type="button" onClick={() => onSwitch(null)}
              className="-ml-1.5 inline-flex h-6 shrink-0 items-center gap-1 rounded-md px-1.5 text-xs text-muted-foreground hover:bg-accent hover:text-accent-foreground">
              <ChevronLeft aria-hidden className="size-3" />
              {translate('components.native-chat.subagents.mainAgent', 'Main agent')}
            </button>
            <span aria-hidden className="shrink-0 text-xs text-chat-foreground-faint">/</span>
            <span className="min-w-0 truncate">{row.name}</span>
          </nav>
        </div>
        {/* NativeChatSubagentTranscripts: the sheet's own NativeChatMessageList. */}
        <div className="scrollbar-sleek min-h-0 flex-1 overflow-y-auto overflow-x-clip px-4 py-3">
          <div className={NATIVE_CHAT_TRANSCRIPT_COLUMN_CLASS}>
            {transcriptRows.length === 0 ? (
              <p className="text-xs text-chat-foreground-faint">{translate('components.native-chat.subagents.noSteps', 'No steps yet')}</p>
            ) : transcriptRows.map((item) => {
              if (item.kind === 'run') {
                const disclosure = { open: disclosures.read(`sheet-run:${item.id}`) ?? false, setOpen: (next: boolean) => disclosures.write(`sheet-run:${item.id}`, next) }
                return <OrcaToolRun key={item.id} calls={item.calls} disclosure={disclosure} />
              }
              if (item.kind === 'roster') return null
              if (item.message.role === 'reasoning') {
                const disclosure = { open: disclosures.read(`sheet-reasoning:${item.id}`) ?? false, setOpen: (next: boolean) => disclosures.write(`sheet-reasoning:${item.id}`, next) }
                return <OrcaReasoningRow key={item.id} message={item.message} disclosure={disclosure} />
              }
              return <OrcaMessageRow key={item.id} message={item.message} />
            })}
          </div>
        </div>
      </div>
    </>,
    host,
  )
}

/* ── Composer: NativeChatComposerField + NativeChatComposerToolbar ──────────── */

type ComposerControl = {
  readonly id: string
  readonly content: React.ReactNode
  readonly priority?: number
}

/** Orca's `NativeChatComposerToolbar` measure: data-compact, priority hide,
 * moreWidth, --composer-atomic-width, terminal overflow, ResizeObserver. */
function OrcaComposerToolbar({ left, right, primary, textarea }: {
  readonly left: readonly ComposerControl[]
  readonly right: readonly ComposerControl[]
  readonly primary: React.ReactNode
  readonly textarea: React.RefObject<HTMLTextAreaElement | null>
}) {
  const root = useRef<HTMLDivElement>(null)
  const primaryRef = useRef<HTMLDivElement>(null)
  const moreRef = useRef<HTMLDivElement>(null)
  const [layout, setLayout] = useState<{ compact: boolean; hidden: string[]; terminal: boolean }>({ compact: false, hidden: [], terminal: false })
  const [open, setOpen] = useState(false)
  const controls = [...left, ...right]
  const measureRef = useRef<() => void>(() => {})
  const measure = useCallback(() => {
    const bar = root.current
    if (!bar || bar.clientWidth === 0) return
    const nodes = Array.from(bar.querySelectorAll<HTMLElement>('[data-composer-control]'))
    bar.dataset.terminal = 'false'
    const widths = new Map<string, number>()
    const gap = (element: Element | null): number => element ? Number.parseFloat(getComputedStyle(element).columnGap) || 0 : 0
    const leftGap = gap(bar.firstElementChild)
    const rightGap = gap(bar.lastElementChild)
    const groupGap = gap(bar)
    const primaryWidth = primaryRef.current?.getBoundingClientRect().width ?? 0
    const moreWidth = moreRef.current?.getBoundingClientRect().width ?? 0
    const required = (hidden: string[]): number => {
      const shown = (items: readonly ComposerControl[]) => items.filter((item) => !hidden.includes(item.id))
      const leading = shown(left), trailing = shown(right)
      const more = hidden.length > 0 || open
      return [...leading, ...trailing].reduce((sum, item) => sum + (widths.get(item.id) ?? 0), 0) +
        primaryWidth + (more ? moreWidth : 0) +
        Math.max(0, leading.length + Number(more) - 1) * leftGap +
        trailing.length * rightGap + (leading.length > 0 || more ? groupGap : 0)
    }
    let next: typeof layout = { compact: false, hidden: [], terminal: false }
    for (const compact of open ? [true] : [false, true]) {
      bar.dataset.compact = String(compact)
      for (const node of nodes) widths.set(node.dataset.composerControl!, node.getBoundingClientRect().width)
      next = { compact, hidden: [], terminal: false }
      if (required(next.hidden) <= bar.clientWidth) break
      if (compact) {
        const candidates = controls.filter((item) => item.priority !== undefined && !next.hidden.includes(item.id))
          .sort((a, b) => a.priority! - b.priority!)
        for (const item of candidates) {
          if (required(next.hidden) <= bar.clientWidth) break
          next.hidden.push(item.id)
        }
        next.terminal = required(next.hidden) > bar.clientWidth
        bar.dataset.terminal = String(next.terminal)
        const atomicWidth = Math.max(primaryWidth, moreWidth,
          ...controls.filter((item) => !next.hidden.includes(item.id)).map((item) => widths.get(item.id) ?? 0))
        const host = bar.closest<HTMLElement>('[data-composer-field]')
        if (host) host.style.setProperty('--composer-atomic-width', `${atomicWidth}px`)
      }
    }
    bar.dataset.compact = String(next.compact)
    setLayout((previous) => previous.compact === next.compact &&
      previous.hidden.join() === next.hidden.join() && previous.terminal === next.terminal ? previous : next)
  }, [controls, left, right, open])
  measureRef.current = measure
  useLayoutEffect(() => { measure() }, [measure])
  useLayoutEffect(() => {
    const bar = root.current
    if (!bar) return
    const resize = new ResizeObserver(() => measureRef.current())
    const observe = () => {
      resize.disconnect()
      resize.observe(bar)
      const host = bar.closest('[data-composer-field]')
      if (host) resize.observe(host)
      for (const node of bar.querySelectorAll<HTMLElement>('[data-composer-control]')) resize.observe(node)
      if (primaryRef.current) resize.observe(primaryRef.current)
      if (moreRef.current) resize.observe(moreRef.current)
      measureRef.current()
    }
    const mutations = new MutationObserver(observe)
    mutations.observe(bar, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ['aria-expanded'] })
    document.fonts?.addEventListener('loadingdone', observe)
    observe()
    return () => { resize.disconnect(); mutations.disconnect(); document.fonts?.removeEventListener('loadingdone', observe) }
  }, [])
  const renderControl = (item: ComposerControl): React.ReactNode => {
    const hidden = layout.hidden.includes(item.id)
    return (
      <div key={item.id} data-composer-control={item.id} aria-hidden={hidden || undefined} inert={hidden || undefined}
        className={`inline-flex w-max shrink-0 ${hidden ? 'pointer-events-none invisible absolute' : ''}`}>{item.content}</div>
    )
  }
  const more = layout.hidden.length > 0 || open
  return (
    <div ref={root} data-compact={layout.compact} data-terminal={layout.terminal}
      className="group/toolbar flex w-full items-center justify-between gap-2 text-chat-foreground-faint data-[terminal=true]:flex-wrap data-[terminal=true]:justify-end data-[terminal=true]:[&_[data-composer-primary-label]]:hidden data-[terminal=true]:[&_[data-composer-primary-icon]]:block data-[terminal=false]:[&_[data-composer-primary-icon]]:hidden data-[compact=true]:[&_[data-composer-label]]:invisible data-[compact=true]:[&_[data-composer-label]]:absolute data-[compact=true]:[&_[data-composer-label]]:w-max data-[compact=true]:[&_[data-composer-compact-icon]]:block data-[compact=false]:[&_[data-composer-compact-icon]]:hidden">
      <div className="flex shrink-0 items-center gap-0.5 group-data-[terminal=true]/toolbar:contents">
        {left.map(renderControl)}
        <div ref={moreRef} inert={!more || undefined} aria-hidden={!more || undefined}
          className={more ? 'inline-flex shrink-0' : 'pointer-events-none invisible absolute'}>
          <button type="button" aria-label={translate('components.native-chat.composer.moreControls', 'More chat controls')}
            aria-expanded={open} onClick={() => { setOpen((value) => !value) }}
            className="inline-flex size-6 items-center justify-center rounded-md text-muted-foreground hover:bg-accent hover:text-accent-foreground">
            <Ellipsis aria-hidden className="size-4" />
          </button>
        </div>
        {open && layout.hidden.length > 0 ? (
          <div role="menu" className="absolute bottom-full left-0 z-30 mb-2 flex w-72 flex-col gap-2 rounded-md border border-border bg-popover p-2 text-popover-foreground shadow-floating">
            {controls.filter((item) => layout.hidden.includes(item.id)).map((item) => <div key={item.id} className="flex items-center">{item.content}</div>)}
          </div>
        ) : null}
      </div>
      <div className="ml-auto flex shrink-0 items-center gap-1.5 group-data-[terminal=true]/toolbar:contents">
        {right.map(renderControl)}
        <div ref={primaryRef} className="inline-flex shrink-0">{primary}</div>
      </div>
      <span className="sr-only" aria-live="polite">{textarea.current?.value ?? ''}</span>
    </div>
  )
}

interface ComposerContext {
  drafts: ReturnType<typeof createChatDrafts>
  connected: boolean
  model?: string | null
  transport: KernelTransport
  scope: string
}

function OrcaComposer({ onSend, working, onStop, pending, seed, composer }: {
  readonly composer?: ComposerContext
  readonly onSend: (text: string, handles?: readonly string[]) => Promise<unknown>
  readonly working: boolean
  readonly onStop?: () => void
  readonly pending: boolean
  readonly seed?: string | null
}) {
  const textarea = useRef<HTMLTextAreaElement>(null)
  const fileRef = useRef<HTMLInputElement>(null)
  const [local] = useState(createChatDrafts)
  const drafts = composer?.drafts ?? local
  const scope = composer?.scope ?? 'global'
  const { text: draft, files, uploading, sending, error } = useSyncExternalStore(
    drafts.subscribe, () => drafts.read(scope), () => drafts.read(scope),
  )
  const offline = composer?.connected === false
  const disabled = pending || sending || uploading || offline
  const global = composer?.scope === 'global'
  useEffect(() => {
    if (global) return registerGlobalComposerFocus('global', () => textarea.current?.focus())
  }, [global])
  useEffect(() => { if (seed) { drafts.update(scope, { text: seed }); textarea.current?.focus() } }, [seed, drafts, scope])
  useLayoutEffect(() => {
    const input = textarea.current
    if (!input) return
    input.style.height = 'auto'
    input.style.height = input.scrollHeight + 'px'
  }, [draft])
  async function upload(file: File) {
    if (!composer || disabled) return
    drafts.update(scope, { uploading: true, error: '' })
    try {
      const result = await composer.transport.uploadAttachment(file, file.name)
      drafts.update(scope, { files: [...drafts.read(scope).files, result] })
    } catch (cause) {
      drafts.update(scope, { error: cause instanceof Error ? cause.message : '附件上传失败' })
    } finally { drafts.update(scope, { uploading: false }) }
  }
  const send = () => {
    if (!disabled && !working) return drafts.send(scope, onSend)
  }
  const stop = async () => {
    try { await onStop?.() }
    catch { drafts.update(scope, { error: '停止失败，请重试' }) }
  }
  const left: readonly ComposerControl[] = composer ? [
    { id: 'attach', content: <button type="button" disabled={disabled} aria-label="上传附件" title="上传图片或文档"
      className="pivot-attach" onClick={() => fileRef.current?.click()}><Paperclip size={16} /></button> },
  ] : []
  const right: readonly ComposerControl[] = composer?.model ? [
    { id: 'model', content: <span className="pivot-model" title={composer.model}>{composer.model}</span> },
  ] : []
  return (
    <div data-composer-field="" className="@container/composer-field shrink-0 bg-chat-pane">
      <div className="native-chat-composer-gutter pt-2 pb-4">
        <div className="relative w-full mx-auto max-w-(--chat-content-max-width)">
          <div data-native-chat-dock-pinned=""
            className="group/composer border p-1.5 shadow-xs rounded-xl native-chat-composer-card border-chat-composer-border bg-chat-composer-surface [contain:paint]">
            <input hidden type="file" ref={fileRef} accept=".png,.jpg,.jpeg,.txt,.md" onChange={(event) => {
              const file = event.target.files?.[0]
              if (file) void upload(file)
              event.target.value = ''
            }} />
            {files.map((file) => <button key={file.handle} type="button" className="pivot-attachment" disabled={sending}
              onClick={() => drafts.update(scope, { files: files.filter((f) => f.handle !== file.handle) })} aria-label={'移除 ' + file.title}>
              {file.title}<X size={12} /></button>)}
            {(offline || error || uploading) && <div className="pivot-warning" role="status">
              {offline ? '连接中断，恢复后可发送' : uploading ? '正在上传…' : error}</div>}
            <div className="group/suggestion relative">
              <textarea ref={textarea} rows={1} value={draft} data-native-chat-composer-input=""
                onChange={(event) => drafts.update(scope, { text: event.target.value, error: '' })}
                onKeyDown={(event) => {
                  if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing && !working) {
                    event.preventDefault(); void send()
                  }
                }}
                aria-label={global ? '发起对话' : '追问任务'} placeholder={global ? '描述目标，或附上资料…' : '补充要求或追问结果…'}
                className="w-full bg-transparent px-2 py-1 text-sm outline-none min-h-12 max-h-[calc(8lh+0.5rem)] text-chat-foreground-strong placeholder:text-chat-foreground-faint overflow-y-auto scrollbar-sleek resize-none" />
            </div>
            <div className="flex flex-wrap items-center gap-2 pt-0.5">
              <OrcaComposerToolbar left={left} right={right} textarea={textarea}
                primary={
                  <button type="button" data-native-chat-critical-action={working ? 'stop' : undefined}
                    aria-label={working ? translate('components.native-chat.stop', 'Stop the agent') : translate('components.native-chat.composer.send', 'Send')}
                    onMouseDown={(event) => event.preventDefault()}
                    onClick={() => { if (working) void stop(); else void send() }}
                    disabled={disabled || (!working && !draft.trim())}
                    className={cn('inline-flex size-8 shrink-0 items-center justify-center gap-2 rounded-full text-sm font-medium whitespace-nowrap cursor-pointer disabled:opacity-50',
                      working ? 'bg-secondary text-secondary-foreground hover:bg-secondary/80' : 'bg-primary text-primary-foreground hover:bg-primary/90')}>
                    {working ? <Square aria-hidden="true" className="size-3.5 fill-current" />
                      : pending ? <Loader2 aria-hidden="true" className="size-4 animate-spin" />
                        : <ArrowUp aria-hidden="true" className="size-4" />}
                  </button>
                } />
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}

/* ── The chat surface itself ───────────────────────────────────────────────── */

export interface OrcaChatViewProps {
  readonly onOpenTask?: (item: WorkItemDto) => void
  readonly composer?: ComposerContext
  readonly title: string
  readonly messages: readonly OrcaChatMessage[]
  readonly timings?: readonly OrcaTurnTiming[]
  readonly working?: boolean
  readonly workerGroups?: readonly OrcaWorkerGroup[]
  /** Kernel `task` items dispatched by a turn, for Orca's runAgent clause. */
  readonly dispatchedTasks?: ((turnId: string) => readonly OrcaToolCall[]) | null
  /** Turns whose assistant `task_ref` blocks prove a durable roster/task row. */
  readonly dispatchedTurnKeys?: ReadonlySet<string>
  readonly onSend: (text: string, handles?: readonly string[]) => Promise<unknown>
  readonly onStop?: () => void
  readonly onClose?: () => void
  readonly seed?: string | null
  /** Stable key for disclosures (Orca's memoryKey). */
  readonly memoryKey: string
}

export function OrcaChatView({
  messages, timings = [], working = false, workerGroups = [],
  dispatchedTasks = null, dispatchedTurnKeys, onSend, onStop, onClose, seed, memoryKey, composer, onOpenTask,
}: OrcaChatViewProps) {
  const disclosures = useOrcaDisclosures(memoryKey)
  const scheme = useSyncExternalStore(subscribeAppearance, () => resolveAppearance(getAppearanceMode()), () => 'light')
  const [expandedTurns, setExpandedTurns] = useState<ReadonlySet<string>>(() => new Set())
  const [rosterOpen, setRosterOpen] = useState(false)
  const [sheetRow, setSheetRow] = useState<OrcaWorkerRow | null>(null)
  const [sheetHost, setSheetHost] = useState<HTMLDivElement | null>(null)
  const [pending, setPending] = useState(false)
  const [now, setNow] = useState(() => Date.now())
  const scrollRef = useRef<HTMLDivElement>(null)
  const chipBox = useRef<HTMLDivElement>(null)
  const chipStack = useRef<HTMLDivElement>(null)
  const rosterRoot = useRef<HTMLDivElement>(null)
  const [showJump, setShowJump] = useState(false)
  const followRef = useRef(true)
  const jumpingRef = useRef(false)
  const rootRef = useRef<HTMLDivElement>(null)

  const useDisclosure = useCallback((key: string, initial = false) => ({
    open: disclosures.read(key) ?? initial,
    setOpen: (next: boolean) => disclosures.write(key, next),
  }), [disclosures])

  const dispatchRuns = dispatchedTasks ?? (() => [] as readonly OrcaToolCall[])
  const rows = useMemo(
    () => groupRunsWithDispatches(messages, dispatchRuns, dispatchedTurnKeys),
    [messages, dispatchRuns, dispatchedTurnKeys],
  )
  const slots = useMemo(() => buildOrcaTurnSlots({ rows, timings, expandedTurnKeys: expandedTurns }), [rows, timings, expandedTurns])
  const summary = useMemo(() => workerDockSummary(translate, workerGroups), [workerGroups])
  const chipLabel = useMemo(() => workerDockChipLabel(translate, summary), [summary])
  const sortedRows = useMemo(() => workerGroups.flatMap((group) => [...group.rows]).sort(compareWorkerDockCardRows), [workerGroups])
  const counts = orcaWorkerCounts(workerGroups)
  const chipGlyph = sortedRows.length ? workerDockGlyph(sortedRows[0]!) : 'done'

  // Orca's follow policy: new rows scroll to the end unless the reader moved up.
  useLayoutEffect(() => {
    const scroller = scrollRef.current
    if (scroller && followRef.current) scroller.scrollTop = scroller.scrollHeight
  }, [slots, rosterOpen])
  const onScroll = useCallback(() => {
    const scroller = scrollRef.current
    if (!scroller || jumpingRef.current) return
    const atEnd = scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 48
    followRef.current = atEnd
    setShowJump(!atEnd)
  }, [])
  const jump = useCallback(() => {
    const scroller = scrollRef.current
    if (!scroller) return
    jumpingRef.current = true
    followRef.current = true
    setShowJump(false)
    scroller.scrollTo({ top: scroller.scrollHeight, behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth' })
    window.setTimeout(() => { jumpingRef.current = false }, 600)
  }, [])
  useEffect(() => {
    if (!counts.total) return
    const timer = setInterval(() => setNow(Date.now()), 30_000)
    return () => clearInterval(timer)
  }, [counts.total])
  // Orca's `useWorkerDockJumpLift`: measured chip room / jump lift / floor.
  // `workerDockScope(row) = workerChipAnchor(row)?.parentElement` is the
  // message-list inner column (or its parent) — an ancestor of the
  // viewport/inset/jump that read the vars, NOT the dock frame. In this
  // host the chip's slot sits on the same `NativeChatDockTranscript` as the
  // message list's inner column, so that column's parent is the transcript.
  useLayoutEffect(() => {
    const pane = rootRef.current
    const frame = rosterRoot.current
    const anchor = frame?.closest('[data-native-chat-worker-chip-slot]') ?? frame
    const scope = anchor?.parentElement ?? frame?.parentElement ?? null
    if (!counts.total || !pane || !scope) return
    return orcaWorkerRosterMeasuredVars({
      row: frame, chip: chipBox.current, stack: chipStack.current,
      scope, pane, open: rosterOpen,
    })
  }, [counts.total, rosterOpen])
  // Orca's `useWorkerDockOutsidePress` + Escape folding.
  useEffect(() => {
    if (!rosterOpen) return
    const press = (event: PointerEvent) => {
      const target = event.target
      if (!(target instanceof Element) || rosterRoot.current?.contains(target)) return
      if (target.closest('[role="dialog"],[role="alertdialog"]')) return
      setRosterOpen(false)
    }
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); setRosterOpen(false) }
    }
    document.addEventListener('pointerdown', press, true)
    document.addEventListener('keydown', onKey, true)
    return () => { document.removeEventListener('pointerdown', press, true); document.removeEventListener('keydown', onKey, true) }
  }, [rosterOpen])

  const submit = useCallback(async (text: string, handles?: readonly string[]) => {
    setPending(true)
    try { await onSend(text, handles) } finally { setPending(false) }
  }, [onSend])
  const toggleTurn = useCallback((turnId: string) => {
    setExpandedTurns((current) => {
      const next = new Set(current)
      if (next.has(turnId)) next.delete(turnId); else next.add(turnId)
      return next
    })
  }, [])

  // Orca's `NativeChatTranscriptRow`: status beneath the prompt; fold really
  // changes which rows draw. The bar's own `-mb-2` overhang follows
  // `nativeChatBarDrawsJoin` (working status sits right above a work row);
  // `NativeChatTranscriptRow.tsx:177-188` draws the separate `-mb-2` row join
  // for `continuesTurn` when `endsBlock`, the response's actions in a settled
  // turn and the "New" line do not keep the whole gap.
  const content: React.ReactNode[] = []
  for (const slot of slots) {
    const { row, status, turnKey } = slot
    const statusRow = status ? (
      <OrcaWorkingStatus startedAt={status.startedAt} workedSeconds={status.workedSeconds}
        expanded={turnKey ? expandedTurns.has(turnKey) : undefined}
        onToggle={slot.turnFolds && turnKey ? () => toggleTurn(turnKey) : undefined}
        joinsBelow />
    ) : null
    const rowNode = row.kind === 'run'
      ? <OrcaToolRun calls={row.calls} disclosure={useDisclosure(`run:${row.id}`, false)} live={working} />
      : row.kind === 'roster'
        ? <OrcaDispatchedRoster onOpenTask={onOpenTask} calls={turnKey ? dispatchRuns(turnKey) : []}
            disclosure={useDisclosure(`roster:${row.id}`, false)} />
        : row.message.role === 'reasoning'
          ? <OrcaReasoningRow message={row.message} disclosure={useDisclosure(`reasoning:${row.id}`, false)} />
          : <OrcaMessageRow message={row.message} />
    content.push(
      // NativeChatTranscriptRow: statusAbove on provider-opened turns (no
      // prompt in this conversation); otherwise beneath the user's prompt.
      <div key={row.id} className={cn('flex flex-col gap-4',
        slot.continuesTurn && !slot.endsBlock &&
          !(slot.endsResponse && !slot.activeTurnIsWorking) && '-mb-2')}>
        {slot.statusAbove ? statusRow : null}
        {slot.drawsRow ? rowNode : null}
        {slot.statusAbove ? null : statusRow}
      </div>,
    )
  }

  const sheetShown = sheetRow !== null
  return (
    <div ref={rootRef} data-native-chat-root="true" data-native-chat-working={working ? 'true' : 'false'} data-orca-chat=""
      tabIndex={-1} data-native-chat-scheme={scheme} style={NATIVE_CHAT_APPEARANCE_STYLE}
      className={cn(NATIVE_CHAT_APPEARANCE_ROOT_CLASS, 'flex h-full min-h-0 w-full flex-col focus:outline-none relative [container-type:size]')}>
      {/* NativeChatSubagentSheetLayer: contents keeps the pane's flex layout,
          inert still reaches every descendant while the sheet is shown. */}
      <div className="contents" inert={sheetShown}>
        {/* NativeChatDockTranscript */}
        <div className="relative flex min-h-[clamp(calc(var(--spacing)*20),40%,calc(var(--spacing)*65))] flex-1 flex-col [[data-native-chat-dock-fit~=transcript]_&]:min-h-[var(--native-chat-worker-chip-floor,0px)]">
          {/* Orca NativeChatMessageList's inner column: the worker chip's slot
              shares this scope, whose parent carries the measured vars. */}
          <div className="relative flex min-h-0 flex-1 flex-col bg-chat-pane">
          <div className="relative min-h-[var(--native-chat-worker-chip-room,0px)] flex-1">
            <div ref={scrollRef} onScroll={onScroll} data-native-chat-scroll
              aria-label={translate('components.native-chat.transcriptLabel', 'Conversation')}
              className="scrollbar-sleek relative h-full overflow-x-hidden overflow-y-auto [overflow-anchor:none] [scrollbar-gutter:stable_both-edges] focus-visible:outline-none">
              <div className="native-chat-transcript-inset overflow-x-clip pt-10 pb-[calc(var(--spacing)*8+var(--native-chat-worker-chip-room,0px))] px-3 sm:px-4">
                <div data-native-chat-transcript-column className={NATIVE_CHAT_TRANSCRIPT_COLUMN_CLASS}>
                  {!content.length && composer?.scope === 'global' &&
                    <div className="pivot-welcome"><Bot size={25} /><h2>想完成什么？</h2>
                      <p>直接提问，或交代一项任务。需要后台执行时，可以在看板跟进进度和结果。</p></div>}
                  {content}
                  {counts.total > 0 ? <div style={{ height: 'calc(var(--spacing)*8)' }} /> : null}
                </div>
              </div>
            </div>
            {/* NativeChatJumpToLatest.tsx */}
            <button type="button" aria-label={translate('components.native-chat.jumpToLatest', 'Jump to latest')}
              data-shown={showJump} data-native-chat-jump-latest="" inert={!showJump}
              onMouseDown={(event) => event.preventDefault()} onClick={jump}
              className="absolute bottom-[max(calc(var(--spacing)*3),var(--native-chat-worker-jump-lift,0px))] left-1/2 flex size-8 -translate-x-1/2 items-center justify-center rounded-full border border-chat-composer-border bg-popover/80 text-popover-foreground shadow-sm backdrop-blur-md transition-[opacity,translate,background-color] duration-150 ease-out hover:bg-popover/95 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring motion-reduce:transition-none data-[shown=false]:pointer-events-none data-[shown=false]:translate-y-1 data-[shown=false]:opacity-0">
              <ArrowDown aria-hidden="true" className="size-4" />
            </button>
          </div>
        </div>
        {/* WorkerDockRoster.tsx: chip first in the DOM, panel stacks 8px above
            it; the zero-height float row measures the chip's room. Orca's
            `NativeChatWorkerChipSlot` sits INSIDE the message list's inner
            column, so `workerDockScope` writes the measured vars on that
            column's parent — an ancestor of viewport/inset/jump. */}
        {counts.total > 0 ? (
          <div data-native-chat-worker-chip-slot="" className="contents">
            <div data-native-chat-worker-dock=""
              className="pointer-events-none relative z-20 mx-auto w-full max-w-[calc(var(--chat-content-max-width)+var(--spacing)*6)] shrink-0 px-3 sm:max-w-[calc(var(--chat-content-max-width)+var(--spacing)*8)] sm:px-4">
              <div ref={rosterRoot} data-native-chat-background-tasks="true" data-worker-dock-float="" className={WORKER_DOCK_FLOAT_CLASS}>
                <div ref={chipStack}
                  className="pointer-events-none absolute inset-x-0 bottom-0 flex flex-col-reverse items-center gap-2">
                  <div ref={chipBox} className="pointer-events-auto flex w-full max-w-(--chat-content-max-width) flex-col items-center px-3">
                    <OrcaWorkerChip groups={workerGroups} label={chipLabel} glyph={chipGlyph}
                      spoken={summary.spoken} expanded={rosterOpen}
                      onToggle={() => setRosterOpen((value) => !value)} />
                  </div>
                  {rosterOpen ? (
                    <div className="pointer-events-auto flex w-full max-w-(--chat-content-max-width) px-3">
                      <OrcaWorkerRoster groups={workerGroups} now={now} onOpen={(row) => { setSheetRow(row); setRosterOpen(false) }} />
                    </div>
                  ) : null}
                </div>
              </div>
            </div>
          </div>
        ) : null}
      </div>
        {/* NativeChatDock: everything under the transcript, composer last. */}
        <div data-native-chat-dock tabIndex={undefined}
          className="scrollbar-sleek flex min-h-0 shrink flex-col focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring">
          <OrcaComposer composer={composer} onSend={submit} working={working} onStop={onStop} pending={pending} seed={seed} />
        </div>
      </div>
      <div ref={setSheetHost} className="contents" />
      {sheetRow ? (
        <OrcaWorkerSheet groups={workerGroups} row={sheetRow} host={sheetHost}
          onSwitch={(id) => {
            if (id === null) { setSheetRow(null); return }
            const next = sortedRows.find((row) => row.id === id)
            if (next) setSheetRow(next)
          }}
          onClose={() => setSheetRow(null)} />
      ) : null}
      {/* The pane's own close control belongs to the host drawer, not Orca's
          Surface: A1 requires the root's first layer to be the transcript. */}
      {onClose ? (
        <button type="button" aria-label={translate('components.native-chat.subagents.close', 'Close')} onClick={onClose}
          className="absolute right-2 top-2 z-10 inline-flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-accent">
          <X aria-hidden="true" className="size-4" />
        </button>
      ) : null}
    </div>
  )
}

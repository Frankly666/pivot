/* P0 dialog-orca · Orca transcript rows, copied class-for-class from Orca HEAD 29a39828.
 *
 * - NativeChatSurface.tsx:16-69 / appearance/native-chat-appearance-style.ts:29-40 (root + column)
 * - NativeChatDock.tsx:6-76 / NativeChatStructuredSession.tsx:244-401 (transcript / dock split)
 * - NativeChatTranscriptViewport.tsx:21-78 (scroller + jump to latest)
 * - NativeChatWorkingStatus.tsx:48-168 (worked-for clock + caret)
 * - NativeChatReasoningRow.tsx:35-91 (brain / headline / disclosure)
 * - NativeChatToolRun.tsx:90-242 (run header + expandable)
 * - NativeChatUserBubble.tsx:4-21 (user bubble)
 * - messages/disclosure/native-chat-disclosure-store.ts, ui/collapsible.tsx (height animation)
 * - tools/tasks/dock/WorkerDockPill.tsx / WorkerDockRow.tsx (worker chip + roster)
 * - subagents/NativeChatSubagentSheet.tsx (sheet)
 *
 * Content is supplied only by orcaChatAdapter.ts from Pivot2 kernel events.
 */
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import {
  ArrowDown, ArrowUp, Brain, Check, ChevronRight, ChevronUp, Eye, Loader2,
  Mic, Plus, Shield, Square, SquareTerminal, X,
} from 'lucide-react'
import { Collapsible, CollapsibleContent } from '@/components/ui/collapsible'
import { cn } from '@/lib/class-names'
import { translate, i18n } from '@/i18n/orca-i18n-pivot'
import zhCatalog from '@/i18n/locales/zh.json'
import { formatNativeChatDuration } from '../../vendor/orca/src/shared/native-chat/transcript/turns/native-chat-duration'
import { nativeChatReasoningHeadline } from '../../vendor/orca/src/shared/native-chat/transcript/row-content/native-chat-reasoning-row'
import { nativeChatToolRunSentence } from './orcaToolRunSentence'
import type {
  OrcaChatMessage, OrcaToolCall, OrcaTurnTiming, OrcaWorkerGroup, OrcaWorkerRow,
} from './orcaChatAdapter'
import { orcaWorkerCounts } from './orcaChatAdapter'

// Orca's own catalog loader feeds Electron `?url` assets; in Pivot2 the vendored
// zh catalog is added in-memory through the same i18n instance `translate()` reads.
if (!i18n.hasResourceBundle('zh', 'translation')) {
  i18n.addResourceBundle('zh', 'translation', zhCatalog, false, false, { skipCopy: true })
}
void i18n.changeLanguage('zh')

const NATIVE_CHAT_APPEARANCE_ROOT_CLASS = 'native-chat-appearance bg-chat-canvas'
const NATIVE_CHAT_TRANSCRIPT_COLUMN_CLASS =
  'mx-auto flex w-full max-w-(--chat-content-max-width) flex-col gap-4 px-[5px]'

/** Orca's disclosure store semantics: keys outlive the row (MAX 512), group opens one at a time. */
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

/** NativeChatWorkingStatus.tsx:99-137 — the clock beneath the prompt; after settlement its duration toggles. */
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
  const label = translate(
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
    <div className={className} data-native-chat-turn-status="active"
      aria-label={translate('components.native-chat.status.responding', 'Agent is responding')}>{content}</div>
  )
}

/** NativeChatReasoningRow.tsx:35-91 + NativeChatReasoningDisclosure's icon/chevron. */
function OrcaReasoningRow({ message, elapsed, turnIsWorking, disclosure }: {
  readonly message: OrcaChatMessage
  readonly elapsed: number | null
  readonly turnIsWorking: boolean
  readonly disclosure: { open: boolean; setOpen: (next: boolean) => void }
}) {
  const headline = nativeChatReasoningHeadline(
    { state: message.state, completedAt: elapsed != null ? message.timestamp + elapsed * 1000 : undefined, timestamp: message.timestamp },
    { live: turnIsWorking },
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
  const sentence = calls.length > 0 ? nativeChatToolRunSentence(blocks, { live }) : null
  const Icon = calls[0]?.name === 'read' ? Eye : SquareTerminal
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

/** NativeChatUserBubble.tsx:4-21 / NativeChatAssistantMessageRow.tsx:100-129. */
function OrcaMessageRow({ message }: { readonly message: OrcaChatMessage }) {
  if (message.role === 'user') {
    return (
      <div className="group relative flex flex-col gap-0.5 items-end">
        <div className="min-w-0 max-w-[80%] rounded-xl border border-chat-user-border bg-chat-user-surface px-3.5 py-2.5 text-sm text-chat-foreground-strong select-text">
          {message.text}
        </div>
      </div>
    )
  }
  return (
    <div className="group relative flex min-w-0 flex-col text-sm text-chat-foreground-strong">
      <div className="native-chat-markdown text-sm whitespace-pre-wrap break-words">{message.text}</div>
    </div>
  )
}

/** Orca's run folding: consecutive tool rows between replies collapse into one expandable run.
 * (shared/native-chat/transcript/folding/native-chat-work-run.ts:64-97). */
function groupRuns(messages: readonly OrcaChatMessage[]): readonly (
  | { readonly kind: 'message'; readonly message: OrcaChatMessage }
  | { readonly kind: 'run'; readonly calls: readonly OrcaToolCall[]; readonly id: string }
)[] {
  const out: ({ kind: 'message'; message: OrcaChatMessage } | { kind: 'run'; calls: OrcaToolCall[]; id: string })[] = []
  for (const message of messages) {
    if (message.tools.length > 0) {
      const last = out[out.length - 1]
      if (last?.kind === 'run') last.calls.push(...message.tools)
      else out.push({ kind: 'run', calls: [...message.tools], id: message.id })
    } else {
      out.push({ kind: 'message', message })
    }
  }
  return out
}

/* ── Worker chip / roster / sheet: Orca's WorkerDockPill, GroupedRows, Row, Sheet ── */

function OrcaWorkerChip({ groups, expanded, onToggle }: {
  readonly groups: readonly OrcaWorkerGroup[]
  readonly expanded: boolean
  readonly onToggle: () => void
}) {
  const { total, running } = orcaWorkerCounts(groups)
  if (total === 0) return null
  const label = translate('components.native-chat.workerDock.runningCount', '{{count}} running', { count: running })
  return (
    <div data-worker-dock-chip="" className="relative flex justify-center pb-2">
      <div className="flex h-6 items-center rounded-full border border-chat-composer-border bg-chat-composer-surface shadow-sm">
        <button type="button" data-worker-dock-pill="" aria-expanded={expanded}
          className={cn('flex h-6 w-full min-w-0 items-center justify-start gap-2 rounded-[inherit] pr-2.5 pl-3 text-xs whitespace-nowrap hover:bg-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring', expanded && 'bg-accent')}
          onClick={onToggle}>
          <span aria-hidden="true" className={cn('size-1.5 shrink-0 rounded-full', running > 0 ? 'bg-emerald-500' : 'bg-muted-foreground')} />
          <span className="truncate">{label}</span>
          <ChevronUp aria-hidden="true" className={cn('size-3 shrink-0 text-muted-foreground transition-transform duration-150 motion-reduce:transition-none', expanded && 'rotate-180')} />
        </button>
      </div>
    </div>
  )
}

function OrcaWorkerRoster({ groups, onOpen }: {
  readonly groups: readonly OrcaWorkerGroup[]
  readonly onOpen: (row: OrcaWorkerRow) => void
}) {
  return (
    <div data-worker-dock-panel="" data-state="open" data-orca-chat-portal=""
      className="relative z-20 flex w-full max-w-[36.25rem] origin-bottom flex-col rounded-xl border border-border bg-popover shadow-floating duration-150 animate-in fade-in-0 zoom-in-[0.985] slide-in-from-bottom-1 motion-reduce:animate-none">
      <div className="flex flex-col p-1.5">
        <div className="scrollbar-sleek min-h-0 overflow-y-auto overscroll-contain" style={{ maxHeight: 'min(40vh, 320px)' }}>
          {groups.map((group) => (
            <div key={group.label} role="group" aria-label={translate('components.native-chat.workerDock.workersRegion', 'Workers')} className="flex flex-col">
              <p className="px-2 py-1 text-2xs text-muted-foreground">{group.label}</p>
              {group.rows.map((row) => (
                <div key={row.id} data-worker-dock-row={row.id} data-worker-dock-state={row.state}
                  className="group/worker relative isolate flex min-w-0 rounded-md text-foreground hover:bg-accent has-focus-visible:bg-accent">
                  <button type="button" data-worker-dock-open={row.id}
                    aria-label={row.name}
                    onClick={() => onOpen(row)}
                    className="flex min-w-0 flex-1 items-center gap-2 rounded-md py-1.5 px-2 text-left text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring">
                    <span aria-hidden="true" className="pointer-events-none relative z-20 flex h-5 w-3 items-center justify-center">
                      <span className={cn('size-1.5 rounded-full', row.state === 'running' ? 'bg-emerald-500' : row.state === 'failed' ? 'bg-destructive' : 'bg-muted-foreground')} />
                    </span>
                    <span className="min-w-0 flex-1">
                      <span className="block truncate">{row.title}</span>
                      {row.progressNote ? (
                        <span data-worker-dock-detail="" className="block truncate text-2xs text-muted-foreground">{row.progressNote}</span>
                      ) : null}
                    </span>
                    <span className="shrink-0 text-2xs text-muted-foreground">{translate(`components.native-chat.workerDock.${row.state}`, row.state)}</span>
                  </button>
                </div>
              ))}
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}

/** NativeChatSubagentSheet.tsx:10-14,95-126 — slid up over the conversation, scrim, inert parent. */
function OrcaWorkerSheet({ title, lines, onClose }: { readonly title: string; readonly lines: readonly string[]; readonly onClose: () => void }) {
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') onClose() }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [onClose])
  return (
    <>
      <div aria-hidden className="absolute inset-0 z-40 bg-black/35 animate-in fade-in-0 duration-[220ms] motion-reduce:animate-none" onClick={onClose} />
      <div role="dialog" aria-modal="true" aria-label={title} tabIndex={-1} data-orca-chat-portal=""
        style={{ height: 'max(80%, min(100%, calc((400px - 100%) * 1000)))', minHeight: 'min(320px, 100%)' }}
        className="@container/subagent-sheet absolute inset-x-0 bottom-0 z-40 flex max-h-full flex-col overflow-hidden rounded-t-[14px] border-t border-chat-composer-border bg-chat-sheet [--chat-pane:var(--chat-sheet)] shadow-[0_-10px_30px_rgba(0,0,0,0.25)] outline-none animate-in slide-in-from-bottom duration-[220ms] ease-[cubic-bezier(0.2,0.8,0.2,1)] motion-reduce:animate-none">
        <div className="flex h-12 shrink-0 items-center gap-2 border-b border-border px-4">
          <span className="min-w-0 flex-1 truncate text-sm font-medium text-chat-foreground-strong">{title}</span>
          <button type="button" aria-label={translate('components.native-chat.subagents.close', 'Close')} onClick={onClose}
            className="inline-flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-accent">
            <X aria-hidden="true" className="size-4" />
          </button>
        </div>
        <div className="scrollbar-sleek min-h-0 flex-1 overflow-y-auto px-4 py-3">
          <div className="mx-auto flex w-full max-w-(--chat-content-max-width) flex-col gap-2">
            {lines.map((line, index) => <p key={index} className="text-sm text-chat-foreground whitespace-pre-wrap break-words">{line}</p>)}
          </div>
        </div>
      </div>
    </>
  )
}

/* ── Composer: NativeChatComposerField.tsx:227-412 + ComposerActions.tsx:186-369 ── */

function OrcaComposer({ onSend, working, onStop, pending, seed }: {
  readonly onSend: (text: string) => Promise<unknown>
  readonly working: boolean
  readonly onStop?: () => void
  readonly pending: boolean
  readonly seed?: string | null
}) {
  const [draft, setDraft] = useState('')
  const textarea = useRef<HTMLTextAreaElement>(null)
  useEffect(() => { if (seed) { setDraft(seed); textarea.current?.focus() } }, [seed])
  const send = useCallback(async () => {
    const text = draft.trim()
    if (!text || pending) return
    // Orca clears submitted composer content only after structured transport acceptance.
    await onSend(text)
    setDraft('')
  }, [draft, onSend, pending])
  return (
    <div data-composer-field="" className="@container/composer-field shrink-0 bg-chat-pane">
      <div className="native-chat-composer-gutter pt-2 pb-4">
        <div className="relative w-full mx-auto max-w-(--chat-content-max-width)">
          <div data-native-chat-dock-pinned=""
            className="group/composer border p-1.5 shadow-xs rounded-xl native-chat-composer-card border-chat-composer-border bg-chat-composer-surface [contain:paint]">
            <div className="group/suggestion relative">
              <textarea ref={textarea} rows={1} value={draft}
                onChange={(event) => setDraft(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
                    event.preventDefault(); void send()
                  }
                }}
                placeholder={translate('components.native-chat.composer.placeholder', 'Ask anything, @ to mention files, / for commands')}
                className="w-full bg-transparent px-2 py-1 text-sm outline-none min-h-12 max-h-[calc(8lh+0.5rem)] text-chat-foreground-strong placeholder:text-chat-foreground-faint overflow-y-auto scrollbar-sleek resize-none" />
            </div>
            <div className="flex flex-wrap items-center gap-2 pt-0.5">
              <div className="flex min-w-0 flex-1 items-center gap-1">
                <button type="button" aria-label={translate('components.native-chat.composer.attach', 'Attach')}
                  className="inline-flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-accent" disabled>
                  <Plus aria-hidden="true" className="size-4" />
                </button>
                <button type="button" aria-label={translate('components.native-chat.composer.noPty', 'Permissions')}
                  className="inline-flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-accent" disabled>
                  <Shield aria-hidden="true" className="size-4" />
                </button>
              </div>
              <div className="flex shrink-0 items-center gap-1">
                <span className="rounded-md px-2 py-1 text-xs text-muted-foreground">{translate('components.native-chat.workerDock.agent', 'Agent')}</span>
                <button type="button" aria-label={translate('components.native-chat.composer.startDictation', 'Start dictation')}
                  className="inline-flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-accent" disabled>
                  <Mic aria-hidden="true" className="size-4" />
                </button>
                <button type="button" data-native-chat-critical-action={working ? 'stop' : undefined}
                  aria-label={working ? translate('components.native-chat.stop', 'Stop the agent') : translate('components.native-chat.composer.send', 'Send')}
                  onClick={() => { if (working) onStop?.(); else void send() }}
                  disabled={pending || (!working && !draft.trim())}
                  className={cn('inline-flex size-7 items-center justify-center rounded-lg',
                    working ? 'bg-secondary text-secondary-foreground' : 'bg-primary text-primary-foreground disabled:opacity-50')}>
                  {working ? <Square aria-hidden="true" className="size-3.5 fill-current" />
                    : pending ? <Loader2 aria-hidden="true" className="size-4 animate-spin" />
                      : <ArrowUp aria-hidden="true" className="size-4" />}
                </button>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}

/* ── The chat surface itself ───────────────────────────────────────────────── */

export interface OrcaChatViewProps {
  readonly title: string
  readonly messages: readonly OrcaChatMessage[]
  readonly timings?: readonly OrcaTurnTiming[]
  readonly working?: boolean
  readonly workerGroups?: readonly OrcaWorkerGroup[]
  readonly workerDetail?: (row: OrcaWorkerRow) => readonly string[]
  readonly onSend: (text: string) => Promise<unknown>
  readonly onStop?: () => void
  readonly onClose?: () => void
  readonly seed?: string | null
  /** Stable key for disclosures (Orca's memoryKey). */
  readonly memoryKey: string
}

export function OrcaChatView({
  title, messages, timings = [], working = false, workerGroups = [], workerDetail,
  onSend, onStop, onClose, seed, memoryKey,
}: OrcaChatViewProps) {
  const disclosures = useOrcaDisclosures(memoryKey)
  const [expandedTurns, setExpandedTurns] = useState<ReadonlySet<string>>(() => new Set())
  const [rosterOpen, setRosterOpen] = useState(false)
  const [sheetRow, setSheetRow] = useState<OrcaWorkerRow | null>(null)
  const [pending, setPending] = useState(false)
  const scrollRef = useRef<HTMLDivElement>(null)
  const [showJump, setShowJump] = useState(false)
  const followRef = useRef(true)
  const jumpingRef = useRef(false)

  const useDisclosure = (key: string, initial = false) => ({
    open: disclosures.read(key) ?? initial,
    setOpen: (next: boolean) => disclosures.write(key, next),
  })

  const rows = useMemo(() => groupRuns(messages), [messages])
  const timingsByTurn = useMemo(() => new Map(timings.map((timing) => [timing.turnId, timing])), [timings])

  // Orca's follow policy: new rows scroll to the end unless the reader has moved up.
  useLayoutEffect(() => {
    const scroller = scrollRef.current
    if (scroller && followRef.current) scroller.scrollTop = scroller.scrollHeight
  }, [rows, expandedTurns, rosterOpen])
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
    // Orca's JumpToLatest hides on press; scrolling back to the end is smooth,
    // so hide the button for the whole flight instead of on the first scroll.
    jumpingRef.current = true
    followRef.current = true
    setShowJump(false)
    scroller.scrollTo({ top: scroller.scrollHeight, behavior: 'smooth' })
    const finish = () => { jumpingRef.current = false }
    window.setTimeout(finish, 600)
  }, [])

  const submit = useCallback(async (text: string) => {
    setPending(true)
    try { await onSend(text) } finally { setPending(false) }
  }, [onSend])

  const toggleTurn = useCallback((turnId: string) => {
    setExpandedTurns((current) => {
      const next = new Set(current)
      if (next.has(turnId)) next.delete(turnId); else next.add(turnId)
      return next
    })
  }, [])

  // C3: user bubble → working status → run rows → assistant reply, in kernel order.
  let lastTurn: string | null = null
  const content: React.ReactNode[] = []
  for (const row of rows) {
    if (row.kind !== 'message') {
      const disclosure = useDisclosure(`run:${row.id}`, false)
      content.push(<OrcaToolRun key={`run:${row.id}`} calls={row.calls} disclosure={disclosure} live={working} />)
      continue
    }
    const message = row.message
    const turnId = message.turnId
    // Orca renders the working-status row beneath that turn's prompt (C3:
    // user bubble → 已工作/工作了 duration → reasoning → runs → reply).
    const startsTurn = Boolean(turnId && turnId !== lastTurn)
    if (startsTurn) lastTurn = turnId
    if (message.role === 'reasoning') {
      const disclosure = useDisclosure(`reasoning:${message.id}`, false)
      content.push(<OrcaReasoningRow key={message.id} message={message} elapsed={null} turnIsWorking={working} disclosure={disclosure} />)
    } else {
      content.push(<OrcaMessageRow key={message.id} message={message} />)
    }
    if (startsTurn && turnId) {
      const timing = timingsByTurn.get(turnId)
      const workedSeconds = timing?.endedAt != null && timing.startedAt
        ? Math.max(0, (timing.endedAt - timing.startedAt) / 1000) : null
      content.push(
        <OrcaWorkingStatus key={`status:${turnId}`}
          startedAt={timing?.startedAt ?? null} workedSeconds={workedSeconds}
          expanded={expandedTurns.has(turnId)} onToggle={() => toggleTurn(turnId)} joinsBelow />,
      )
    }
  }

  const counts = orcaWorkerCounts(workerGroups)
  return (
    <div data-native-chat-root="true" data-native-chat-working={working ? 'true' : 'false'} data-orca-chat=""
      tabIndex={-1} data-native-chat-scheme="light"
      className={cn(NATIVE_CHAT_APPEARANCE_ROOT_CLASS, 'flex h-full min-h-0 w-full flex-col focus:outline-none relative [container-type:size]')}>
      <header className="flex h-12 shrink-0 items-center gap-2 border-b border-border bg-background px-4 text-sm">
        <span className="min-w-0 flex-1 truncate font-medium text-foreground">{title}</span>
        {onClose ? (
          <button type="button" aria-label={translate('components.native-chat.subagents.close', 'Close')} onClick={onClose}
            className="inline-flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-accent">
            <X aria-hidden="true" className="size-4" />
          </button>
        ) : null}
      </header>
      {/* NativeChatDockTranscript */}
      <div className="relative flex min-h-[clamp(calc(var(--spacing)*20),40%,calc(var(--spacing)*65))] flex-1 flex-col [[data-native-chat-dock-fit~=transcript]_&]:min-h-[var(--native-chat-worker-chip-floor,0px)]">
        <div className="relative min-h-[var(--native-chat-worker-chip-room,0px)] flex-1">
          <div ref={scrollRef} onScroll={onScroll} data-native-chat-scroll
            aria-label={translate('components.native-chat.transcriptLabel', 'Conversation')}
            className="scrollbar-sleek relative h-full overflow-x-hidden overflow-y-auto [overflow-anchor:none] [scrollbar-gutter:stable_both-edges] focus-visible:outline-none">
            <div className="native-chat-transcript-inset overflow-x-clip pt-10 pb-[calc(var(--spacing)*8+var(--native-chat-worker-chip-room,0px))] px-3 sm:px-4">
              <div data-native-chat-transcript-column className={NATIVE_CHAT_TRANSCRIPT_COLUMN_CLASS}>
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
        {/* WorkerDockRoster.tsx:265-290 — chip first in the DOM, panel stacks 8px
            above it in a flex-col-reverse column; both stay inside the chat pane. */}
        {counts.total > 0 ? (
          <div data-worker-dock-roster="" className="pointer-events-none absolute inset-x-0 bottom-0 z-20 flex flex-col items-center">
            <div className="pointer-events-none absolute inset-x-0 bottom-0 flex flex-col-reverse items-center gap-2">
              <div className="pointer-events-auto flex w-full max-w-(--chat-content-max-width) flex-col items-center px-3">
                <OrcaWorkerChip groups={workerGroups} expanded={rosterOpen} onToggle={() => setRosterOpen((open) => !open)} />
              </div>
              {rosterOpen ? (
                <div className="pointer-events-auto flex w-full max-w-(--chat-content-max-width) px-3">
                  <OrcaWorkerRoster groups={workerGroups} onOpen={(row) => { setSheetRow(row); setRosterOpen(false) }} />
                </div>
              ) : null}
            </div>
          </div>
        ) : null}
      </div>
      {/* NativeChatDock: everything under the transcript, composer last. */}
      <div data-native-chat-dock tabIndex={undefined}
        className="scrollbar-sleek flex min-h-0 shrink flex-col focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring">
        <OrcaComposer onSend={submit} working={working} onStop={onStop} pending={pending} seed={seed} />
      </div>
      {sheetRow ? (
        <OrcaWorkerSheet title={sheetRow.title}
          lines={workerDetail ? workerDetail(sheetRow) : [sheetRow.name, sheetRow.title]}
          onClose={() => setSheetRow(null)} />
      ) : null}
    </div>
  )
}

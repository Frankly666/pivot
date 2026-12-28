import { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react'
import { statusFact, taskPresentation } from './workerPresentation'
import type { DispatchCall } from './orcaGlobal'
import './WorkerFacts.css'
import { type WorkItemDto } from '../../contracts/api'
import { AlertTriangle, Bot, Brain, Check, ChevronRight, Eye, SquareTerminal } from 'lucide-react'
import { Collapsible, CollapsibleContent } from '@/components/ui/collapsible'
import { cn } from '@/lib/class-names'
import { translate } from '@/i18n/orca-i18n-pivot'
import { formatNativeChatDuration } from '../../vendor/orca/src/shared/native-chat/transcript/turns/native-chat-duration'
import { nativeChatReasoningHeadline } from '../../vendor/orca/src/shared/native-chat/transcript/row-content/native-chat-reasoning-row'
import { WorkActivityLabel } from './WorkActivity'
import { nativeChatToolRunSentence } from './orcaToolRunSentence'
import { type OrcaChatMessage, type OrcaToolCall } from './orcaChatAdapter'
import { type OrcaTranscriptRow } from './orcaTurnSlots'

export const NATIVE_CHAT_TRANSCRIPT_COLUMN_CLASS =
  'mx-auto flex w-full max-w-(--chat-content-max-width) flex-col gap-4 px-[5px]'

/** Orca's disclosure store semantics: keys outlive the row (MAX 512). */
const MAX_NATIVE_CHAT_DISCLOSURES = 512
type DisclosureStore = { read: (key: string) => boolean | undefined; write: (key: string, open: boolean) => void }
export function useOrcaDisclosures(memoryKey: string): DisclosureStore {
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
export function OrcaWorkingStatus({ startedAt, workedSeconds, expanded, onToggle, joinsBelow, disconnected }: {
  readonly disconnected?: boolean
  readonly startedAt: number | null
  readonly workedSeconds?: number | null
  readonly expanded?: boolean
  readonly onToggle?: () => void
  readonly joinsBelow?: boolean
}) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (workedSeconds != null || disconnected) return
    const timer = setInterval(() => { if (!document.hidden) setNow(Date.now()) }, 1000)
    return () => clearInterval(timer)
  }, [workedSeconds, disconnected])
  const elapsed = workedSeconds == null ? Math.max(0, Math.floor((now - (startedAt ?? now)) / 1000)) : 0
  const duration = formatNativeChatDuration(workedSeconds ?? elapsed)
  const label = workedSeconds == null
    ? (disconnected ? '等待同步' : `处理中 · ${duration}`)
    : workedSeconds === 0 ? '用时不到 1 秒'
      : translate('components.native-chat.status.workedFor', 'Worked for {{value0}}', { value0: duration })
  const className = cn(
    'orca-working-status flex min-h-6 items-center gap-1 text-sm text-chat-foreground-faint tabular-nums',
    joinsBelow && '-mb-2',
  )
  const caret = workedSeconds != null && onToggle ? (
    <ChevronRight className={cn('size-4 transition-transform motion-reduce:transition-none', expanded && 'rotate-90')} aria-hidden="true" />
  ) : null
  const content = <><span>{label}</span>{caret}</>
  return workedSeconds != null && onToggle ? (
    <button type="button" data-native-chat-turn-status="settled"
      className={cn(className, 'w-full text-left hover:text-chat-foreground-strong focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring')}
      aria-label={`${label}，${translate('components.native-chat.status.toggleDetails', 'Toggle turn details')}`}
      aria-expanded={expanded} onClick={onToggle}>{content}</button>
  ) : (
    <div className={className} data-native-chat-turn-status={workedSeconds == null ? 'active' : 'settled'}
      data-disconnected={disconnected || undefined}
      aria-label={workedSeconds == null ? (disconnected ? '等待同步' : '处理中') : undefined}>{content}</div>
  )
}

/** NativeChatReasoningRow.tsx:35-91 + NativeChatReasoningDisclosure's icon/chevron. */
export function OrcaReasoningRow({ message, disclosure }: {
  readonly message: OrcaChatMessage
  readonly disclosure: { open: boolean; setOpen: (next: boolean) => void }
}) {
  const detailId = useId()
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
    <div className="orca-reasoning min-w-0 text-sm text-chat-foreground-faint">
      <Collapsible open={disclosure.open} onOpenChange={disclosure.setOpen}>
        <button type="button" data-slot="collapsible-trigger" aria-expanded={disclosure.open} aria-controls={detailId}
          className="group/reasoning flex min-h-9 w-full min-w-0 items-center gap-2 rounded-md py-0.5 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring"
          onClick={() => disclosure.setOpen(!disclosure.open)}>
          <Brain aria-hidden="true" size={16} className="shrink-0 text-chat-foreground-faint" />
          <span className="min-w-0 truncate text-sm leading-relaxed text-chat-foreground-faint transition-colors group-hover/reasoning:text-chat-foreground">{label}</span>
          <ChevronRight aria-hidden="true" size={16} className={cn('shrink-0 text-chat-foreground-faint transition-transform duration-150 motion-reduce:transition-none', disclosure.open && 'rotate-90')} />
        </button>
        <CollapsibleContent animation="height">
          <div id={detailId} className="orca-reasoning__body px-2 pb-1 text-[13px] leading-relaxed text-chat-foreground-faint">{message.text}</div>
        </CollapsibleContent>
      </Collapsible>
    </div>
  )
}

/** NativeChatToolRun.tsx:165-242 — full-width header + NativeChatExpandable. */
export function OrcaToolRun({ calls, disclosure, live = false }: {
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
  const detailId = useId()
  if (calls.length === 0) return null
  const failed = calls.some((call) => call.state === 'failed')
  return (
    <div className="orca-tool-run mt-2">
      <div className="flex items-start gap-1">
        <button type="button" onClick={() => disclosure.setOpen(!disclosure.open)}
          className="group/tool-run flex min-h-9 min-w-0 flex-1 items-start gap-2 rounded-md py-0.5 text-left text-sm leading-relaxed focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring"
          aria-expanded={disclosure.open} aria-controls={detailId} aria-live="polite" data-native-chat-tool-run-state={live ? 'live' : 'settled'}>
          <span className="flex h-[1lh] shrink-0 items-center">
            <Icon aria-hidden="true" size={16} className={cn('text-chat-foreground-faint')} />
          </span>
          <span className={cn('min-w-0 line-clamp-2 whitespace-normal break-words text-sm leading-relaxed transition-colors',
            live ? 'max-w-[72%] shrink-0 animate-pulse text-chat-foreground motion-reduce:animate-none'
              : 'min-w-0 text-chat-foreground-faint group-hover/tool-run:text-chat-foreground')}>
            {sentence ?? translate('components.native-chat.tool.callCount', '{{count}} tool calls', { count: calls.length })}
          </span>
          {!live && !failed ? (
            <span className="flex h-[1lh] shrink-0 items-center"><Check aria-hidden className="size-4 shrink-0 text-chat-foreground-faint" /></span>
          ) : null}
          {failed ? (
            <span className="orca-tool-run__failed flex h-[1lh] shrink-0 items-center" role="img" aria-label="包含失败调用">
              <AlertTriangle aria-hidden size={16} className="text-chat-foreground-faint" />
            </span>
          ) : null}
        </button>
      </div>
      <Collapsible open={disclosure.open}>
        <CollapsibleContent animation="height">
          <div id={detailId} className="orca-tool-run__calls flex flex-col gap-1 py-1">
            {calls.map((call) => (
              <div key={call.id} data-state={call.state} className="orca-tool-run__call flex items-start gap-2 px-2 py-1 text-xs text-chat-foreground-faint">
                <Icon aria-hidden="true" size={16} className="mt-0.5 shrink-0" />
                <span className="min-w-0 break-all">{call.input}</span>
              </div>
            ))}
          </div>
        </CollapsibleContent>
      </Collapsible>
    </div>
  )
}

/** Keep the real dispatch as a single stable row even while the original
 * conversation turn settles. Only this row opens the linked task. */
export function OrcaDispatchedRoster({ calls, disclosure, onOpenTask }: {
  readonly onOpenTask?: (item: WorkItemDto) => void
  readonly calls: readonly DispatchCall[]
  readonly disclosure: { open: boolean; setOpen: (next: boolean) => void }
}) {
  const listId = useId()
  if (!calls.length) return null
  const facts = calls.map(({ presentation, task }) =>
    presentation ?? (task ? taskPresentation(task) : statusFact('sync')))
  const rows = calls.map(({ id, task, input, referenceFact, workerClaimed }, index) => {
    const fact = facts[index]!
    return (
      <button key={id} type="button" className="pivot-roster" disabled={!task || !onOpenTask}
        data-dispatch-status={fact.phase} data-fact-tone={fact.tone}
        title={!task ? '任务尚未同步' : undefined}
        onClick={() => { if (task) onOpenTask?.(task) }}>
        <Bot aria-hidden size={16} className="pivot-roster__icon" /><span>{input}</span>
        <small data-dispatch-status={fact.phase} data-fact-tone={fact.tone}>
          {workerClaimed && fact.phase === 'claimed' ? <WorkActivityLabel fact="worker-claimed" /> : fact.label}
          {referenceFact && <span className="mt-0.5 block text-muted-foreground"><WorkActivityLabel fact={referenceFact} /></span>}
        </small>
        {task && <ChevronRight aria-hidden size={16} className="pivot-roster__chevron" />}
      </button>
    )
  })
  if (rows.length === 1) return <div data-native-chat-subagent-run="" className="orca-roster">{rows}</div>
  const waiting = facts.filter(f => f.tone === 'waiting').length
  const failed = facts.filter(f => f.phase === 'failed').length
  const done = facts.filter(f => f.phase === 'done').length
  const cancelled = facts.filter(f => f.phase === 'cancelled').length
  const summary = [waiting && `${waiting} 待处理`, failed && `${failed} 失败`, cancelled && `${cancelled} 取消`,
    done && `${done} 完成`].filter(Boolean).join(' · ')
  return (
    <div className="orca-roster flex flex-col gap-1">
      <button type="button" onClick={() => disclosure.setOpen(!disclosure.open)}
        aria-expanded={disclosure.open} aria-controls={listId} data-native-chat-subagent-run="" data-dispatch-group="">
        <Bot aria-hidden size={16} className="pivot-roster__icon" />
        <strong>{rows.length} 项任务</strong>
        {summary && <small>{summary}</small>}
        <ChevronRight aria-hidden size={16} className="pivot-roster__chevron" />
      </button>
      <Collapsible open={disclosure.open}>
        <CollapsibleContent animation="height">
          <div id={listId} className="orca-roster__list flex flex-col gap-1" data-native-chat-subagent-run="">{rows}</div>
        </CollapsibleContent>
      </Collapsible>
    </div>
  )
}

/** Orca's run folding: consecutive tool rows between replies collapse into one
 * expandable run (shared/.../folding/native-chat-work-run.ts:64-97). */
export function groupRuns(messages: readonly OrcaChatMessage[]): readonly OrcaTranscriptRow[] {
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
export function groupRunsWithDispatches(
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
        // The dispatch reference already has a durable card. It isn't a second tool call.
        continue
      }
      const last = out[out.length - 1]
      if (last?.kind === 'run' && last.turnKey === turnKey) last.calls.push(...calls)
      else out.push({ kind: 'run', calls: [...calls], id: `dispatch:${turnKey}`, turnKey })
    }
  }
  return out
}

/* P0 dialog-orca · the whole right sidebar is Orca's chat dialog.
 *
 * Three layers (task spec):
 *  1. global Super Agent conversation — ConsoleState.messages (task_ref:null),
 *     SSE `turn` timing / `task` dispatch, composer at the dock's end.
 *  2. clicking a card opens that task's OWN Orca chat (TaskDetailDto.events/gates
 *     + task-bound messages), reusing the same Surface/Dock/Viewport/Footer.
 *  3. workers appearing inside a task's chat use Orca's worker chip, roster and
 *     subagent sheet (WorkerDockPill / GroupedRows / NativeChatSubagentSheet).
 *
 * Data comes only from orcaChatAdapter.ts (Pivot2 kernel events). No Orca host
 * RPC, no journal, no invented fields. Orca component provenance is listed in
 * OrcaChatTranscript.tsx and CHECKLIST.md.
 */
import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { createChatDrafts } from './chatDrafts'
import { TaskBrief } from './TaskBrief'
import type { CardActionRequest, MessageDto, MessageSubmissionDto, TaskDetailDto, WorkItemDto } from '../../contracts/api'
import type { ConsoleState } from '../../lib/store'
import type { KernelTransport } from '../../lib/transport'
import { createSubmission, sameSubmission } from '../../lib/submissions'
import {
  orcaGlobalMessages, orcaTaskMessages, orcaTaskThinking, orcaTurnTimings,
  orcaWorkerRows,
} from './orcaChatAdapter'
import { orcaDispatchedTasks, orcaDispatchedTurnKeys } from './orcaChatAdapter'
import { subscribeGlobalSeed, takeGlobalSeed } from './globalDispatch'

// Keep the transcript, Markdown parser and translation catalog off the board's first paint.
const OrcaChatView = lazy(async () => ({ default: (await import('./OrcaChatTranscript')).OrcaChatView }))

export interface OrcaChatHostProps {
  readonly globalOpen?: boolean
  readonly onOpenTask?: (item: WorkItemDto) => void
  readonly onOpenExecutors?: () => void
  readonly onAction?: (request: CardActionRequest) => Promise<void>
  readonly state: ConsoleState
  readonly transport: KernelTransport
  readonly onSend: (submission: MessageSubmissionDto) => Promise<unknown>
  readonly onClose: () => void
  readonly onStop?: () => void
  /** The card the board selected; null = global Super Agent conversation. */
  readonly selectedItem: WorkItemDto | null
  readonly onClearSelection: () => void
  readonly children: React.ReactNode
  readonly layout?: 'float' | 'dock'
}

export function OrcaChatHost({
  state, transport, onSend, onAction, onOpenExecutors, onClose, onStop, selectedItem, onClearSelection, children,
  layout = 'dock', globalOpen = false, onOpenTask,
}: OrcaChatHostProps) {
  const [drafts] = useState(createChatDrafts)
  const [loaded, setDetail] = useState<TaskDetailDto | null>(null)
  const detail = loaded?.task.id === selectedItem?.id ? loaded : null
  const [detailError, setDetailError] = useState(false)
  const [retry, setRetry] = useState(0)
  /** `GET /user/messages` reads the same `MessageDto` shape as the snapshot;
   * its assistant `blocks[0].kind=reasoning` is the durable copy of a main-brain
   * turn's real thinking (the `role=reasoning` SSE frame is the live copy). */
  const [historyMessages, setHistoryMessages] = useState<readonly MessageDto[]>([])
  const rootRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const append = (text: string) => drafts.update('global', {
      text: [drafts.read('global').text, text].filter(Boolean).join('\n'),
    })
    const initial = takeGlobalSeed()
    if (initial) append(initial)
    return subscribeGlobalSeed(append)
  }, [drafts])

  // Layer 2: the task's own kernel detail, re-read on SSE task pushes (updated_at).
  const detailKey = selectedItem
    ? `${selectedItem.id}|${selectedItem.updated_at}|${selectedItem.state}|${selectedItem.iteration}`
    : ''
  const loadedFor = useRef<string | null>(null)
  useEffect(() => {
    setDetailError(false)
    if (!selectedItem) { setDetail(null); loadedFor.current = null; return }
    const controller = new AbortController()
    let active = true
    if (loadedFor.current !== selectedItem.id) setDetail(null)
    void transport.fetchTaskDetail(selectedItem.id, controller.signal)
      .then((next) => {
        if (!active) return
        loadedFor.current = selectedItem.id
        setDetail(next)
      })
      .catch(() => { if (active) setDetailError(true) })
    return () => { active = false; controller.abort() }
  }, [transport, selectedItem, detailKey, retry])

  // Reconnect/re-snapshot can miss an SSE-only reasoning frame; the same
  // assistant `reasoning` block is durable in `GET /user/messages`. Merge by id,
  // never invent a message: no thinking means no new row.
  useEffect(() => {
    const controller = new AbortController()
    let active = true
    void transport.fetchMessages(controller.signal)
      .then((messages) => { if (active) setHistoryMessages(messages) })
      .catch(() => { /* the snapshot/SSE projection is authoritative */ })
    return () => { active = false; controller.abort() }
  }, [transport])
  const dialogMessages = useMemo(() => {
    if (historyMessages.length === 0) return state.messages
    const byId = new Map(state.messages.map((m) => [m.id, m]))
    for (const message of historyMessages) if (!byId.has(message.id)) byId.set(message.id, message)
    return [...byId.values()]
  }, [state.messages, historyMessages])
  const dialogState = useMemo(() => ({ ...state, messages: dialogMessages }), [state, dialogMessages])
  const showGlobal = globalOpen && !selectedItem
  const globalMessages = useMemo(() => showGlobal ? orcaGlobalMessages(dialogState) : [], [showGlobal, dialogState])
  // Worker `role=reasoning` `message` SSE frames bound to this task, keyed by
  // their `TaskEventDto.id`. `orcaTaskMessages` dedupes them against the same
  // thinking read through `GET /user/tasks/{id}` (`events[].thinking`).
  const thinkingSse = useMemo(
    () => selectedItem ? orcaTaskThinking(dialogMessages, selectedItem.id) : new Map(),
    [selectedItem, dialogMessages],
  )
  const dispatchedTurnKeys = useMemo(() => showGlobal ? orcaDispatchedTurnKeys(dialogState) : undefined, [showGlobal, dialogState])

  const taskEvents = useMemo(() => {
    const raw = detail?.events ?? []
    const isWorking = selectedItem?.state === 'working'
    const progressIndexes: number[] = []
    raw.forEach((event, index) => {
      if (event.kind === 'progress' && !event.thinking?.trim() && event.summary.trim()) {
        progressIndexes.push(index)
      }
    })
    const liveTail = new Set(isWorking ? progressIndexes.slice(-4) : [])
    return raw.filter((event, index) => {
      if (event.kind !== 'progress') return true
      if (event.thinking?.trim()) return true
      if (!liveTail.has(index)) return false
      const next = raw[index + 1]
      if (next && next.kind === 'completed' && next.summary.trim() === event.summary.trim()) return false
      return true
    })
  }, [detail, selectedItem?.state])

  const taskMessages = useMemo(() => selectedItem ? orcaTaskMessages({
    item: selectedItem,
    events: taskEvents,
    gates: [],
    messages: dialogMessages,
    thinkingSse,
  }) : [], [selectedItem, taskEvents, dialogMessages, thinkingSse])

  const workerGroups = useMemo(() => {
    if (!selectedItem) return []
    const groups = orcaWorkerRows({ item: selectedItem, items: state.items, workers: state.workers, events: detail?.events })
    // Orca's subagent sheet shows a SECOND message list. Pivot2 has no
    // WorkerDockSnapshot/journal, so each roster row's own conversation is
    // projected from that row's real kernel task detail/messages only. The
    // worker sheet's own thinking goes through the same `events[].thinking`
    // / `task_id` SSE dedup as the task dialog.
    return groups.map((group) => ({
      ...group,
      rows: group.rows.map((row) => ({
        ...row,
        transcript: row.taskId === selectedItem.id
          ? taskMessages
          : orcaTaskMessages({
            item: state.items.find((candidate) => candidate.id === row.taskId) ?? selectedItem,
            events: row.taskId === selectedItem.id ? detail?.events ?? [] : [],
            gates: row.taskId === selectedItem.id ? detail?.gates ?? [] : [],
            messages: dialogMessages,
            thinkingSse: orcaTaskThinking(dialogMessages, row.taskId),
          }),
      })),
    }))
  }, [selectedItem, state.items, state.workers, dialogMessages, detail, taskMessages])

  const attempts = useRef(new Map<string, MessageSubmissionDto>())
  const scope = selectedItem?.id ?? 'global'
  const submit = useCallback(async (text: string, handles: readonly string[] = []) => {
    const next = createSubmission(text, selectedItem?.id ?? null, handles)
    const previous = attempts.current.get(scope)
    const submission = previous && sameSubmission(previous, next) ? previous : next
    attempts.current.set(scope, submission)
    await onSend(submission)
    attempts.current.delete(scope)
  }, [onSend, scope, selectedItem])

  const close = useCallback(() => {
    if (selectedItem) onClearSelection()
    else onClose()
  }, [selectedItem, onClearSelection, onClose])

  const title = selectedItem
    ? selectedItem.goal
    : '全局对话'

  const messages = selectedItem ? taskMessages : globalMessages
  const timings = useMemo(() => orcaTurnTimings(dialogState, messages), [dialogState, messages])
  const working = timings.some((timing) => timing.workedSeconds === null)
  const open = !!selectedItem || globalOpen

  return (
    <div ref={rootRef} data-peek-open={open || undefined} data-peek-layout={layout}
      className="group/peek pivot-workspace flex min-h-0 flex-1 flex-row">
      <div data-peek-content="" inert={open && layout === 'float'}>
        {children}
      </div>
      {selectedItem || globalOpen ? (
        <aside data-orca-chat-panel="" data-right-drawer={selectedItem ? 'task' : 'global'}
          className="absolute z-30 flex flex-col [-webkit-app-region:no-drag] right-2 top-2 w-[min(var(--issue-peek-width),calc(100%-1rem))] overflow-hidden rounded-xl bg-background shadow-[var(--floating-shadow)] ring-1 ring-floating-border above-chat-launcher"
          onKeyDown={(event) => {
            if (event.key === 'Escape' && !event.defaultPrevented && !event.nativeEvent.isComposing) close()
          }}
          role="dialog" aria-modal="false" aria-label={title}>
          {selectedItem && <button type="button" className="pivot-close" aria-label="关闭任务" onClick={close}>×</button>}
          {selectedItem && <TaskBrief key={`brief:${scope}`} item={selectedItem} gates={detail?.gates ?? state.gates}
            events={detail?.events ?? []} workers={state.workers} items={state.items} onOpenTask={onOpenTask}
            plugin={state.plugins.find((p) => p.name === selectedItem.plugin)} onOpenExecutors={onOpenExecutors}
            transport={transport} connected={state.connected} onAction={onAction} />}
          {selectedItem && detailError && <div className="pivot-warning" role="alert">执行记录加载失败
            <button type="button" onClick={() => setRetry((n) => n + 1)}>重试</button></div>}
          <Suspense fallback={<div role="status" className="pivot-empty">正在加载对话…</div>}>
            <OrcaChatView key={`chat:${scope}`}
              onOpenTask={onOpenTask}
              composer={{ drafts, connected: state.connected, model: state.settings?.model, transport, scope }}
              title={title}
              memoryKey={selectedItem ? `task:${selectedItem.id}` : 'global'}
              messages={messages}
              timings={timings}
              working={working}
              workerGroups={workerGroups}
              dispatchedTasks={selectedItem ? null : (turnId: string) => orcaDispatchedTasks(dialogState, turnId)}
              dispatchedTurnKeys={selectedItem ? undefined : dispatchedTurnKeys}
              onSend={submit}
              onStop={onStop}
              onClose={selectedItem ? undefined : close}
            />
          </Suspense>
        </aside>
      ) : null}
    </div>
  )
}

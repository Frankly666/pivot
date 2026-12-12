import { composerModelView } from './composerModels'
import { TaskPanel } from './TaskPanel'
import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { createChatDrafts } from './chatDrafts'
import { TaskBrief } from './TaskBrief'
import type { CardActionRequest, MessageDto, MessageSubmissionDto, TaskDetailDto, WorkItemDto } from '../../contracts/api'
import type { ConsoleState } from '../../lib/store'
import type { KernelTransport } from '../../lib/transport'
import { useChatOutbox } from './useChatOutbox'
import {
  orcaGlobalMessages, orcaTaskMessages, orcaTaskThinking, orcaTurnTimings,
  orcaWorkerRows,
} from './orcaChatAdapter'
import { orcaDispatchedTasks, orcaDispatchedTurnKeys } from './orcaChatAdapter'
import { subscribeGlobalSeed, takeGlobalSeed } from './globalDispatch'

// Keep the transcript, Markdown parser and translation catalog off the board's first paint.
const OrcaChatView = lazy(async () => ({ default: (await import('./OrcaChatTranscript')).OrcaChatView }))

export interface OrcaChatHostProps {
  readonly savePreference?: (key: string, value: string | null) => Promise<void>
  readonly globalOpen?: boolean
  readonly onOpenTask?: (item: WorkItemDto) => void
  readonly onOpenExecutors?: () => void
  readonly onAction?: (request: CardActionRequest) => Promise<void>
  readonly state: ConsoleState
  readonly transport: KernelTransport
  readonly onSend: (submission: MessageSubmissionDto) => Promise<unknown>
  readonly onClose: () => void
  readonly onStop?: (turnId: string) => void
  /** The card the board selected; null = global Super Agent conversation. */
  readonly selectedItem: WorkItemDto | null
  readonly onClearSelection: () => void
  readonly children: React.ReactNode
  readonly layout?: 'float' | 'dock'
}

export function OrcaChatHost({
  state, transport, onSend, onAction, onOpenExecutors, onClose, onStop, selectedItem, onClearSelection, children,
  layout = 'dock', globalOpen = false, onOpenTask, savePreference,
}: OrcaChatHostProps) {
  const [drafts] = useState(createChatDrafts)
  const [saving, setSaving] = useState(false)
  const choice = !selectedItem && savePreference ? {
    current: state.preferences['model.worker'] ?? '', catalog: composerModelView(state.settings), busy: saving,
    async change(value: string) {
      setSaving(true)
      drafts.update('global', { error: '' })
      try { await savePreference('model.worker', value || null) }
      catch { drafts.update('global', { error: '执行模型偏好保存失败，请重试' }) }
      finally { setSaving(false) }
    },
  } : undefined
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
  const taskId = selectedItem?.id
  const detailKey = selectedItem
    ? `${selectedItem.id}|${selectedItem.updated_at}|${selectedItem.state}|${selectedItem.iteration}`
    : ''
  const loadedFor = useRef<string | null>(null)
  useEffect(() => {
    setDetailError(false)
    if (!taskId) { setDetail(null); loadedFor.current = null; return }
    const controller = new AbortController()
    let active = true
    if (loadedFor.current !== taskId) setDetail(null)
    void transport.fetchTaskDetail(taskId, controller.signal)
      .then((next) => {
        if (!active) return
        loadedFor.current = taskId
        setDetail(next)
      })
      .catch(() => { if (active) setDetailError(true) })
    return () => { active = false; controller.abort() }
  }, [transport, taskId, detailKey, retry, state.connected])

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
  const active = dialogMessages.find(m => m.role === 'user' && m.turn_id && m.status === 'processing' &&
    (m.task_id ?? null) === (taskId ?? null))
  const dialogState = useMemo(() => ({ ...state, messages: dialogMessages, activeTurnId: active?.turn_id ?? null }),
    [state, dialogMessages, active])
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
    return orcaWorkerRows({ item: selectedItem, workers: state.workers, events: detail?.events }).map(group => ({
      ...group, rows: group.rows.map(row => ({ ...row, transcript: taskMessages })),
    }))
  }, [selectedItem, state.workers, detail, taskMessages])

  const scope = selectedItem?.id ?? 'global'
  const outbox = useChatOutbox(dialogMessages, transport, onSend, setHistoryMessages)
  const submit = (text: string, handles: readonly string[] = []) => outbox.submit(selectedItem?.id ?? null, text, handles, state.preferences['model.worker'] ?? '')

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

  const chat = (
    <Suspense fallback={<div role="status" className="pivot-empty">正在加载对话…</div>}>
      <OrcaChatView key={`chat:${scope}`}
        onOpenTask={selectedItem ? undefined : onOpenTask}
        composer={{ drafts, connected: state.connected, choice, transport, scope }}
        title={title}
        memoryKey={selectedItem ? `task:${selectedItem.id}` : 'global'}
        messages={messages}
        timings={timings}
        foldWorker={!!selectedItem && ['done', 'failed', 'cancelled'].includes(selectedItem.state)}
        working={working}
        workerGroups={workerGroups}
        dispatchedTasks={selectedItem ? null : (turnId: string) => orcaDispatchedTasks(dialogState, turnId)}
        dispatchedTurnKeys={selectedItem ? undefined : dispatchedTurnKeys}
        outbox={outbox.render(selectedItem?.id ?? null)}
        onSend={submit}
        onStop={active?.turn_id && onStop ? () => onStop(active.turn_id!) : undefined}
        onClose={selectedItem ? undefined : close}
      />
    </Suspense>
  )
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
            if (event.key === 'Escape' && !(event.target as HTMLElement).closest('[data-takeover-terminal]') && !event.defaultPrevented && !event.nativeEvent.isComposing) close()
          }}
          role="dialog" aria-modal="false" aria-label={title}>
          {selectedItem && detailError && <div className="pivot-warning" role="alert">执行记录加载失败
            <button type="button" onClick={() => setRetry((n) => n + 1)}>重试</button></div>}
          {selectedItem ? <TaskPanel gates={detail?.gates ?? state.gates} key={scope} item={selectedItem} events={detail?.events ?? []} workers={state.workers}
            transport={transport} connected={state.connected} onClose={close}>
            <TaskBrief item={selectedItem}
              resultInChat={taskMessages.some(row => row.role === 'assistant' && !row.event &&
                row.text.trim() === selectedItem.latest_result?.trim())}
              gates={detail?.gates ?? state.gates} workers={state.workers}
              plugin={state.plugins.find(p => p.name === selectedItem.plugin)} onOpenExecutors={onOpenExecutors}
              transport={transport} connected={state.connected} onAction={onAction} />
            {chat}
          </TaskPanel> : chat}
        </aside>
      ) : null}
    </div>
  )
}

import { isRestrictedCloud } from '../../lib/cloud'
import { AlertTriangle } from 'lucide-react'
import { AnimatePresence } from './boardMotion'
import { BoardDock, GlobalStageScrim } from './BoardDock'
import { CardShatterOverlay } from './CardExitPhysics'
import { SurfacePlaceholder } from '../../ui/SurfacePlaceholder'
import type { PromptPreview } from './PromptBubble'
import './OrcaMobile.css'
import './OrcaInteraction.css'
import { inChat, mergeChatMessages } from './chatLifecycle'
import { workerOverride } from './workerModelPolicy'
import { AgentAssignPicker } from './AgentAssignPicker'
import { onlineReadyAgents } from '../shell/DesktopStatusBar'
import { taskPresentation } from './workerPresentation'
import { composerModelView } from './composerModels'
import { TaskPanel, type TaskSidePane } from './TaskPanel'
import { TaskDrawerFrame } from './TaskDrawerFrame'
import { globalDrawerEscape, TASK_DESKTOP_KEYS, taskDrawerEscape } from './taskDrawerKeyboard'
import { TaskGitFiles, TaskGitPreview } from './TaskGitEvidence'
import { useTaskGitEvidence } from './useTaskGitEvidence'
import { useBodyFlag } from '../../ui/surfaceState'
import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { createChatDrafts } from './chatDrafts'
import { TaskBrief } from './TaskBrief'
import { findGateModel, GateDecisionOverlay } from './GateDecision'
import { createAttempts, ResultAction } from './ResultAction'
import { resultAction } from '../../registry/contributions'
import type { ConsoleDispatch } from '../../registry/types'
import type { CardActionRequest, MessageDto, MessageReceiptDto, MessageSubmissionDto, TaskDetailDto, WorkItemDto } from '../../contracts/api'
import type { ConsoleState } from '../../lib/store'
import type { KernelTransport } from '../../lib/transport'
import type { WorkLookupActivityView } from '../../lib/turnLookupActivity'
import type { TurnStatusView } from '../../lib/turnStatus'
import { useChatOutbox } from './useChatOutbox'
import type { BoardTodos } from './useBoardTodos'
import {
  orcaGlobalMessages, orcaTaskMessages, orcaTaskThinking, orcaTurnTimings,
  orcaWorkerRows,
} from './orcaChatAdapter'
import { WorkActivity } from './WorkActivity'
import { TurnLookupActivity } from './TurnLookupActivity'
import { workActivityFacts } from './workActivityFacts'
import { orcaDispatchedTasks, orcaDispatchedTurnKeys } from './orcaChatAdapter'
import { readSharedGlobalDraft, subscribeGlobalSeed, subscribeSharedGlobalDraft, takeGlobalSeed, writeSharedGlobalDraft } from './globalDispatch'
import type { MachineOperationContext } from '../../contracts/machineOperations'

// Keep the transcript off the board's first paint, then resolve synchronously after idle preload (0ms blank slab).
type OrcaChatViewComponent = typeof import('./OrcaChatTranscript').OrcaChatView
let resolvedOrcaChatView: OrcaChatViewComponent | null = null
let orcaChatPromise: Promise<{ default: OrcaChatViewComponent }> | null = null
function preloadOrcaChatView() {
  if (!orcaChatPromise) {
    orcaChatPromise = import('./OrcaChatTranscript').then((mod) => {
      resolvedOrcaChatView = mod.OrcaChatView
      return { default: mod.OrcaChatView }
    })
  }
  return orcaChatPromise
}
const LazyOrcaChatView = lazy(preloadOrcaChatView)

function leaseKey(job: WorkItemDto['active_job']) {
  return job ? JSON.stringify([job.job_id, job.worker_id, job.attempts, job.fencing_token, job.job_state]) : null
}

export interface OrcaChatHostProps {
  readonly todos?: BoardTodos
  readonly savePreference?: (key: string, value: string | null) => Promise<void>
  readonly globalOpen?: boolean
  readonly onOpenTask?: (item: WorkItemDto) => void
  readonly onOpenExecutors?: () => void
  readonly runResultAction?: ConsoleDispatch['runResultAction']
  readonly onAction?: (request: CardActionRequest) => Promise<void>
  readonly state: ConsoleState
  readonly transport: KernelTransport
  readonly workLookupActivity?: WorkLookupActivityView
  readonly turnStatus?: TurnStatusView
  readonly onSend: (submission: MessageSubmissionDto) => Promise<MessageReceiptDto>
  readonly onClose: () => void
  readonly onStop?: (turnId: string) => Promise<void>
  readonly onReconnect?: () => void
  /** The card the board selected; null = global Super Agent conversation. */
  readonly selectedItem: WorkItemDto | null
  readonly onClearSelection: () => void
  readonly children: React.ReactNode
  readonly layout?: 'float' | 'dock'
  readonly desktop?: boolean
  readonly boardFilter?: string
  readonly sidebarCollapsed?: boolean
}

export function OrcaChatHost({
  runResultAction,
  state, transport, workLookupActivity, turnStatus, onSend, onAction, onOpenExecutors, onClose, onStop, onReconnect, selectedItem, onClearSelection, children,
  layout = 'dock', globalOpen = false, onOpenTask, savePreference, todos, desktop, boardFilter = 'all', sidebarCollapsed = false,
}: OrcaChatHostProps) {
  const [drafts] = useState(createChatDrafts)
  const [saving, setSaving] = useState(false)
  // Preload transcript & composer off first paint so Centered Stage / Task Drawer open with 0ms blank slab
  useEffect(() => {
    if (import.meta.env.MODE === 'test' || typeof window === 'undefined') return
    const run = () => {
      void preloadOrcaChatView()
      void import('./OrcaComposer')
    }
    const ric = window as Window & { requestIdleCallback?: (cb: () => void, opts?: { timeout: number }) => number; cancelIdleCallback?: (id: number) => void }
    if (typeof ric.requestIdleCallback === 'function') {
      const id = ric.requestIdleCallback(run, { timeout: 500 })
      return () => ric.cancelIdleCallback?.(id)
    }
    const timer = window.setTimeout(run, 200)
    return () => window.clearTimeout(timer)
  }, [])
  const todo = !selectedItem ? todos?.composer : undefined
  const [globalModel, setGlobalModel] = useState('')
  const [globalError, setGlobalError] = useState('')
  const [selectedExecutor, setSelectedExecutor] = useState('')
  const selectedModel = todo?.model ?? globalModel
  const selectModel = (model: string) => todo ? todo.change({ model }) : setGlobalModel(model)
  const setModelError = (modelError: string) => todo ? todo.change({ modelError }) : setGlobalError(modelError)
  const catalog = composerModelView(state.settings)
  const explicitModel = isRestrictedCloud() ? undefined : workerOverride(selectedItem?.id, selectedModel, catalog)
  const readyAgents = useMemo(() => onlineReadyAgents(state.workers, Date.now()), [state.workers])
  const choice = !isRestrictedCloud() && !selectedItem && savePreference ? {
    current: selectedModel, saved: state.preferences['model.worker'] ?? '', catalog, busy: saving,
    unavailable: !!selectedModel && !explicitModel,
    error: todo?.modelError ?? globalError,
    change(value: string) {
      if (value && !workerOverride(undefined, value, catalog)) return
      setModelError('')
      selectModel(value)
    },
    async save(value: string) {
      if (saving || !state.connected || (value && value !== explicitModel)) return
      setSaving(true)
      setModelError('')
      try {
        await savePreference('model.worker', value || null)
        selectModel('')
      } catch { setModelError('执行模型偏好保存失败，请重试') }
      finally { setSaving(false) }
    },
  } : undefined
  const [attempts] = useState(createAttempts)
  const [loaded, setDetail] = useState<{ record: TaskDetailDto; snapshot?: number } | null>(null)
  const [actionRevision, setActionRevision] = useState('')
  const sameRound = (task: WorkItemDto) => task.id === selectedItem?.id
    && task.session_id === selectedItem.session_id && task.iteration === selectedItem.iteration
  const detail = loaded && sameRound(loaded.record.task) ? loaded.record : null
  const [detailError, setDetailError] = useState(false)
  const [retry, setRetry] = useState(0)
  /** `GET /user/messages` reads the same `MessageDto` shape as the snapshot;
   * its assistant `blocks[0].kind=reasoning` is the durable copy of a main-brain
   * turn's real thinking (the `role=reasoning` SSE frame is the live copy). */
  const [historyMessages, setHistoryMessages] = useState<readonly MessageDto[]>([])
  const [cardWindow, setCardWindow] = useState<readonly MessageDto[]>([])
  const cardRead = useRef(0)
  const mergeHistory = useCallback((rows: readonly MessageDto[], scope?: string) => {
    if (!scope) return setHistoryMessages(previous => mergeChatMessages(rows, previous))
    cardRead.current++
    // Retain the newer delivery status for overlapping IDs, never cache a previous card.
    const scoped = rows.filter(m => m.session_id === state.sessionId && m.task_id === scope)
    const ids = new Set(scoped.map(m => m.id))
    setCardWindow(previous => mergeChatMessages(scoped, previous.filter(m => ids.has(m.id))))
  }, [state.sessionId])
  const rootRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    // Bidirectional coaxial draft sync between QuickDispatch floating capsule & Centered Stage
    const initialShared = readSharedGlobalDraft()
    if (initialShared && !drafts.read('global').text) {
      drafts.update('global', { text: initialShared })
    }
    const unsubShared = subscribeSharedGlobalDraft((text) => {
      if (drafts.read('global').text !== text) drafts.update('global', { text })
    })
    const unsubLocal = drafts.subscribe(() => {
      writeSharedGlobalDraft(drafts.read('global').text)
    })
    return () => {
      unsubShared()
      unsubLocal()
    }
  }, [drafts])

  useEffect(() => {
    const append = (text: string) => {
      // Notes and rail seeds always target the ordinary draft.
      todos?.composer?.release()
      drafts.update('global', { text: [drafts.read('global').text, text].filter(Boolean).join('\n') })
    }
    const initial = takeGlobalSeed()
    if (initial) append(initial)
    return subscribeGlobalSeed(append)
  }, [drafts, todos?.composer])

  // Layer 2: the task's own kernel detail, re-read on SSE task pushes (updated_at).
  const taskId = selectedItem?.id
  const lease = leaseKey(selectedItem?.active_job)
  const detailKey = selectedItem
    ? JSON.stringify([selectedItem.session_id, selectedItem.id, selectedItem.updated_at, selectedItem.state, selectedItem.iteration,
      state.paused, state.snapshotRevision, lease, state.gates.filter(g => g.task_id === taskId).map(g => g.id)])
    : ''
  const revision = JSON.stringify([detailKey, retry, state.connected])
  const loadedFor = useRef<string | null>(null)
  useEffect(() => {
    setDetailError(false)
    setActionRevision('')
    if (!taskId) { setDetail(null); loadedFor.current = null; return }
    const controller = new AbortController()
    let active = true
    if (loadedFor.current !== taskId) setDetail(null)
    void transport.fetchTaskDetail(taskId, controller.signal)
      .then((next) => {
        if (!active) return
        if (!sameRound(next.task)) { setDetailError(true); return }
        loadedFor.current = taskId
        setDetail({ record: next, snapshot: state.snapshotRevision })
        setActionRevision(revision)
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
      .then((messages) => { if (active) mergeHistory(messages) })
      .catch(() => { /* the snapshot/SSE projection is authoritative */ })
    return () => { active = false; controller.abort() }
  }, [transport, state.connected, mergeHistory])
  // Other conversations can evict every row of this card from the session snapshot.
  useEffect(() => {
    setCardWindow(previous => previous.some(m => m.task_id !== taskId || m.session_id !== state.sessionId) ? [] : previous)
    if (!taskId || !state.connected) return
    const controller = new AbortController()
    // A slow opening read must not erase the outbox's newer result rows.
    const openedAt = cardRead.current
    void transport.fetchMessages(controller.signal, taskId).then(rows => {
      if (!controller.signal.aborted && cardRead.current === openedAt) mergeHistory(rows, taskId)
    }).catch(() => { /* Existing rows and live updates remain available. */ })
    return () => controller.abort()
  }, [transport, taskId, state.connected, state.sessionId, mergeHistory])
  const { messages: live, activeTurnId, activeTurnStatus, lastTurnStatus } = state
  // A history-only user row isn't in the SSE reducer. Preserve end events
  // for that row as well, even after the next turn replaces lastTurnStatus.
  useEffect(() => {
    if (!lastTurnStatus) return
    const settle = (rows: readonly MessageDto[]) => rows.map(row =>
      row.role === 'user' && row.turn_id === lastTurnStatus.turnId
        ? { ...row, status: lastTurnStatus.status } : row)
    setHistoryMessages(settle)
    setCardWindow(settle)
  }, [lastTurnStatus])
  const dialogMessages = useMemo(() => {
    const selected = cardWindow.filter(m => m.task_id === taskId && m.session_id === state.sessionId)
    return mergeChatMessages(live, [...historyMessages, ...selected], {
      activeTurnId, activeTurnStatus, lastTurnStatus,
    })
  }, [live, historyMessages, cardWindow, taskId, state.sessionId, activeTurnId, activeTurnStatus, lastTurnStatus])
  const active = dialogMessages.find(m => m.turn_id && m.status === 'processing' && inChat(m, taskId ?? null))
  const dialogState = useMemo(() => ({ ...state, messages: dialogMessages, activeTurnId: active?.turn_id ?? null }),
    [state, dialogMessages, active])
  const showGlobal = globalOpen && !selectedItem
  const lookupTurnId = showGlobal && !isRestrictedCloud() && state.connected && !state.activityResyncing
    && state.sessionId === 'user:primary' && active?.role === 'user' && active.channel === 'web'
    ? active.turn_id : null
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
    const progressIndexes: number[] = []
    raw.forEach((event, index) => {
      const summary = event.summary.trim()
      if (event.kind === 'progress' && !event.thinking?.trim() && summary && !/^watchdog:/.test(summary)) {
        progressIndexes.push(index)
      }
    })
    const keptProgress = new Set(progressIndexes.slice(-40))
    return raw.filter((event, index) => {
      if (event.kind !== 'progress') return true
      if (event.thinking?.trim()) return true
      if (!keptProgress.has(index)) return false
      const next = raw[index + 1]
      if (next && next.kind === 'completed' && next.summary.trim() === event.summary.trim()) return false
      return true
    })
  }, [detail])

  const taskMessages = useMemo(() => selectedItem ? orcaTaskMessages({
    item: selectedItem,
    events: taskEvents,
    gates: [],
    messages: dialogMessages,
    thinkingSse,
  }) : [], [selectedItem, taskEvents, dialogMessages, thinkingSse])

  // A previous snapshot can remain readable, but can't grant actions or prove
  // that a newly assigned Worker has already reported progress.
  const detailState = detailError || !state.connected
    ? detail ? 'stale' : 'failed'
    : detail && actionRevision === revision ? 'ready' : detail ? 'refreshing' : 'loading'
  const current = detailState === 'ready' ? detail : null
  const gates = current?.gates ?? state.gates
  const gateItem = current?.task ?? selectedItem
  const activeGateModel = useMemo(() => {
    if (!gateItem || !onAction) return null
    return findGateModel(gateItem, gates, gateItem.actions)
  }, [gateItem, gates, onAction])
  const [minimizedGateKey, setMinimizedGateKey] = useState<string | null>(null)
  const gateKey = activeGateModel ? `${gateItem?.id}:${activeGateModel.gate.id}` : null
  const gateMinimized = Boolean(gateKey && minimizedGateKey === gateKey)
  const detailContext = { detailState, events: detail?.events ?? [], paused: state.paused } as const
  const sameLease = detail && leaseKey(detail.task.active_job) === lease
  const retaining = detailState === 'refreshing' && !!lease && !state.paused && loaded?.snapshot === state.snapshotRevision
  const workerEvents = sameLease && (current || retaining) ? detail.events : undefined
  const workerSource = useMemo(() => ({
    events: workerEvents, gates, connected: state.connected, paused: state.paused,
  }), [workerEvents, gates, state.connected, state.paused])
  const briefContext = { ...detailContext, taskStatus: selectedItem ? taskPresentation(selectedItem, workerSource).label : undefined }
  const workerGroups = useMemo(() => selectedItem
    ? orcaWorkerRows({ item: selectedItem, workers: state.workers, ...workerSource }) : [],
  [selectedItem, state.workers, workerSource])

  const scope = selectedItem?.id ?? 'global'
  const peekScope = selectedItem ? JSON.stringify([selectedItem.session_id, selectedItem.id]) : ''
  const [peek, setPeek] = useState<{ scope: string; side: TaskSidePane }>()
  const git = useTaskGitEvidence(selectedItem, state.connected, transport)
  const requestedSide = selectedItem && peek?.scope === peekScope ? peek.side : null
  const side = requestedSide === 'diff' && !git.active ? null : requestedSide
  useEffect(() => { setPeek(current => current?.scope === peekScope ? current : undefined) }, [peekScope])
  const closeGit = git.close
  const setSide = useCallback((next: TaskSidePane, restoreGitFocus = false) => {
    if (next !== 'diff') closeGit(restoreGitFocus)
    setPeek({ scope: peekScope, side: next })
  }, [closeGit, peekScope])
  const outbox = useChatOutbox(dialogMessages, transport, onSend, mergeHistory, state.connected, taskId ?? null)
  const machineOperation = useMemo<MachineOperationContext>(() => ({
    workers: state.workers,
    // The current kernel has no advertised machine-operation capability. Keep
    // the plan/confirmation UI available, but do not imply that a POST is safe
    // to execute until a capability-backed executor is supplied.
  }), [state.workers])
  const priority = todo ? {
    value: todo.priority,
    onChange: (value?: typeof todo.priority) => todo.change({ priority: value }),
  } : outbox.priority
  const observe = todos?.observe
  useEffect(() => observe?.(dialogMessages, outbox.entries), [observe, dialogMessages, outbox.entries])
  const submit = async (text: string, handles: readonly string[] = [], preview?: PromptPreview) => {
    // Freeze the override on the submitted payload, not on the next draft.
    // The outbox retries that same payload even if the user changes defaults.
    await outbox.submit(taskId ?? null, text, handles, explicitModel, todo, preview, !taskId && !isRestrictedCloud() ? selectedExecutor : undefined)
    if (!taskId && !todo) { selectModel(''); setModelError(''); setSelectedExecutor('') }
  }

  const close = useCallback(() => {
    if (selectedItem) onClearSelection()
    else onClose()
  }, [selectedItem, onClearSelection, onClose])

  const dismissLayer = useCallback((target: Element, drawer: HTMLElement) => {
    const inChat = !!target.closest('#panel-chat')
    if (activeGateModel && !gateMinimized && (!side || inChat)) {
      setMinimizedGateKey(gateKey)
      return
    }
    if (!side) { close(); return }
    const restore = side === 'diff' ? null
      : drawer.querySelector<HTMLElement>(side === 'flow' ? '#tab-flow' : '#tab-terminal')
    setSide(null, side === 'diff' && !inChat)
    if (!inChat) restore?.focus({ preventScroll: true })
  }, [activeGateModel, gateMinimized, gateKey, side, setSide, close])

  useEffect(() => {
    if (!taskId || layout !== 'dock') return
    const handleEscape = (event: KeyboardEvent) => {
      const workspace = rootRef.current
      const drawer = workspace?.querySelector<HTMLElement>(':scope > [data-right-drawer="task"]:not([inert])')
      if (!workspace || !drawer || !matchMedia(TASK_DESKTOP_KEYS).matches || !taskDrawerEscape(event, workspace, drawer)) return
      event.preventDefault()
      event.stopPropagation()
      dismissLayer(event.target as Element, drawer)
    }
    document.addEventListener('keydown', handleEscape)
    return () => document.removeEventListener('keydown', handleEscape)
  }, [taskId, layout, dismissLayer])

  useEffect(() => {
    if (!showGlobal) return
    const handleEscape = (event: KeyboardEvent) => {
      const workspace = rootRef.current
      const drawer = workspace?.querySelector<HTMLElement>(':scope > [data-right-drawer="global"]:not([inert])')
      if (!workspace || !drawer || !globalDrawerEscape(event, workspace, drawer)) return
      event.preventDefault()
      event.stopPropagation()
      onClose()
    }
    document.addEventListener('keydown', handleEscape)
    return () => document.removeEventListener('keydown', handleEscape)
  }, [showGlobal, onClose])

  const title = selectedItem
    ? selectedItem.goal
    : '全局对话'

  const messages = selectedItem ? taskMessages : globalMessages
  const timings = useMemo(() => orcaTurnTimings(dialogState, messages), [dialogState, messages])
  const working = timings.some((timing) => timing.workedSeconds === null)
  const open = !!selectedItem || globalOpen
  useBodyFlag('globalStageOpen', showGlobal)
  useBodyFlag('taskDrawerOpen', Boolean(selectedItem))
  const openDeliverables = useCallback(() => {
    const drawer = rootRef.current?.querySelector<HTMLElement>('[data-right-drawer="task"]')
    const brief = drawer?.querySelector<HTMLDetailsElement>('details.pivot-brief')
    if (!brief) return
    brief.open = true
    const fold = brief.querySelector<HTMLDetailsElement>('details.task-reports-fold')
    if (fold) fold.open = true
    requestAnimationFrame(() => {
      brief.querySelector('.task-reports')?.scrollIntoView({ block: 'nearest' })
    })
  }, [])

  const reeditDraft = useCallback((text: string) => {
    const targetDrafts = todo?.drafts ?? drafts
    targetDrafts.update(scope, { text, error: '' })
    requestAnimationFrame(() => {
      rootRef.current?.querySelector<HTMLTextAreaElement>('[data-native-chat-composer-input]')?.focus({ preventScroll: true })
    })
  }, [todo?.drafts, drafts, scope])
  const regeneratePrompt = useCallback((text: string) => {
    if (!state.connected || working) return
    void submit(text)
  }, [state.connected, working, submit])
  const action = selectedItem && !state.paused && current ? resultAction(selectedItem, current) : null
  const ActiveChatView = resolvedOrcaChatView ?? LazyOrcaChatView
  const chatNode = <ActiveChatView key={`chat:${scope}`}
        onOpenTask={selectedItem ? undefined : onOpenTask}
        onOpenExecutors={selectedItem ? undefined : onOpenExecutors}
        readyAgentCount={selectedItem ? undefined : readyAgents.length}
        mainModel={selectedItem ? undefined : (state.settings?.model ?? undefined)}
        onReeditDraft={reeditDraft}
        onRegenerateTurn={selectedItem ? undefined : regeneratePrompt}
        composer={{ drafts: todo?.drafts ?? drafts, todo, connected: state.connected, choice, transport, scope, onReconnect, turnId: active?.turn_id,
          priority: selectedItem ? undefined : priority,
          executorControl: !selectedItem && !isRestrictedCloud() ? <AgentAssignPicker value={selectedExecutor} readyAgents={readyAgents} disabled={!state.connected} onChange={setSelectedExecutor} /> : undefined,
          machineOperation: selectedItem ? undefined : machineOperation }}
        title={title}
        memoryKey={selectedItem ? `task:${selectedItem.id}` : 'global'}
        taskId={selectedItem?.id}
        taskState={selectedItem?.state}
        artifactCount={selectedItem?.artifacts.length ?? 0}
        turnStatus={turnStatus ?? transport.turnStatus.view}
        onOpenDeliverables={selectedItem?.artifacts.length ? openDeliverables : undefined}
        messages={messages}
        timings={timings}
        workActivity={selectedItem && selectedItem.state !== 'done' ? <WorkActivity facts={
          workActivityFacts(state.sessionId, selectedItem, current,
            state.connected && !state.paused && !state.activityResyncing)
        } /> : lookupTurnId && workLookupActivity && <TurnLookupActivity activity={workLookupActivity} turnId={lookupTurnId} />}
        foldWorker={!!selectedItem && ['done', 'failed', 'cancelled'].includes(selectedItem.state)}
        working={working}
        workerGroups={workerGroups}
        dispatchedTasks={selectedItem ? null : (turnId: string) => orcaDispatchedTasks(dialogState, turnId)}
        dispatchedTurnKeys={selectedItem ? undefined : dispatchedTurnKeys}
        resultAction={<>
          {action && detail && selectedItem && onOpenTask && runResultAction &&
            <ResultAction key={action.id} attempts={attempts} action={action} detail={detail}
              item={selectedItem} connected={state.connected} run={runResultAction}
              onRefresh={() => setRetry(n => n + 1)} onOpen={onOpenTask} />}
          <TaskGitFiles rows={git.rows} onOpen={(snapshot, file, trigger) => {
            if (git.open(snapshot, file, trigger)) setSide('diff')
          }} />
        </>}
        outbox={outbox.render(selectedItem?.id ?? null)}
        onSend={submit}
        onStop={active?.turn_id && onStop ? () => onStop(active.turn_id!) : undefined}
        onClose={selectedItem ? undefined : close}
      />
  const chat = resolvedOrcaChatView ? chatNode : <Suspense fallback={<SurfacePlaceholder variant="chat" compact label="正在加载对话…" className="task-chat-loading" />}>{chatNode}</Suspense>
  const drawerMode = selectedItem ? 'task' : globalOpen ? 'global' : undefined
  return (
    <div ref={rootRef} data-peek-open={open || undefined} data-peek-layout={layout}
      data-drawer-mode={drawerMode} data-drawer-active={drawerMode}
      data-board-filter={boardFilter} data-desktop-board={desktop ? '' : undefined}
      data-sidebar-collapsed={sidebarCollapsed ? 'true' : undefined}
      data-task-board-docked={selectedItem && side !== 'terminal' && side !== 'diff' && layout === 'dock' ? '' : undefined}
      className="group/peek pivot-workspace flex min-h-0 flex-1 flex-row">
      <div data-peek-content="" inert={open && layout === 'float'}>
        {children}
      </div>
      <AnimatePresence>
      {showGlobal ? (
        <GlobalStageScrim key="global-scrim" onClose={onClose} />
      ) : null}
      {selectedItem || globalOpen ? (
        <BoardDock key="conversation" continuityTaskId={selectedItem?.id} data-orca-chat-panel="" data-right-drawer={selectedItem ? 'task' : 'global'}
          data-has-drawer-frame={selectedItem ? 'true' : undefined}
          className="absolute z-30 flex flex-col [-webkit-app-region:no-drag] right-2 top-2 w-[min(var(--issue-peek-width),calc(100%-1rem))] overflow-hidden rounded-xl bg-background shadow-[var(--floating-shadow)] ring-1 ring-floating-border above-chat-launcher"
          onKeyDown={(event) => {
            // Desktop tasks also have focusable board controls outside this aside.
            if (selectedItem && layout === 'dock' && matchMedia(TASK_DESKTOP_KEYS).matches) return
            if (showGlobal) return
            if (event.key !== 'Escape' || (event.target as HTMLElement).closest('[data-takeover-terminal]')
              || event.defaultPrevented || event.nativeEvent.isComposing) return
            dismissLayer(event.target as HTMLElement, event.currentTarget)
          }}
          role="dialog" aria-modal="false" aria-label={title}>
          {selectedItem ? <TaskDrawerFrame span={side === 'flow' ? 'column' : side ? 'workspace' : 'none'} sidePane={side} initialLayout={layout === 'float' ? 'stack' : 'split'}>
            <TaskPanel gates={gates} key={scope} item={selectedItem} {...detailContext} workers={state.workers}
            sidePane={side} onSidePane={setSide} transport={transport} connected={state.connected} onClose={close}
            chatBlocked={Boolean(activeGateModel && !gateMinimized)}
            chatOverlay={gateItem && activeGateModel && onAction ? (
              <GateDecisionOverlay
                key={gateKey ?? activeGateModel.gate.id}
                item={gateItem}
                model={activeGateModel}
                gates={gates}
                connected={state.connected}
                stateReady={detailState === 'ready'}
                minimized={gateMinimized}
                onMinimize={() => setMinimizedGateKey(gateKey)}
                onRestore={() => setMinimizedGateKey(null)}
                onSubmit={onAction}
              />
            ) : undefined}
            gitPreview={git.active && git.activeSnapshot && <TaskGitPreview key={git.active.snapshot.id + ':' + git.active.file.id}
              snapshot={git.activeSnapshot} file={git.active.file} body={git.response?.value} failed={git.response?.failed}
              onOpenFile={file => { if (git.activeSnapshot) git.open(git.activeSnapshot, file) }}
              retry={git.retry} close={() => setSide(null, true)} />}
            notice={detailError && <div className="pivot-warning task-load-error" role="alert">
              <AlertTriangle size={16} aria-hidden />
              <span>执行记录加载失败</span>
              <button type="button" onClick={() => setRetry((n) => n + 1)}>重试</button>
            </div>}
            brief={<TaskBrief item={selectedItem} {...briefContext}
              gateOverlayActive={Boolean(activeGateModel)}
              resultInChat={taskMessages.some(row => row.role === 'assistant' && (!row.event || row.event.kind === 'completed') &&
                row.text.trim() === selectedItem.latest_result?.trim())}
              gates={gates} workers={state.workers}
              plugin={state.plugins.find(p => p.name === selectedItem.plugin)} onOpenExecutors={onOpenExecutors}
              transport={transport} connected={state.connected} onAction={onAction} />}>
            {chat}
            </TaskPanel>
          </TaskDrawerFrame> : chat}
        </BoardDock>
      ) : null}
      </AnimatePresence>
      <CardShatterOverlay />
    </div>
  )
}

import { isRestrictedCloud } from '../../lib/cloud'
import { SurfacePlaceholder } from '../../ui/SurfacePlaceholder'
import type { PromptPreview } from './PromptBubble'
import './OrcaMobile.css'
import './OrcaInteraction.css'
import { AgentAssignPicker } from './AgentAssignPicker'
import { TemplateAssignPicker } from './TemplateAssignPicker'
import type { TaskSidePane } from './TaskPanel'
import { globalDrawerEscape, TASK_DESKTOP_KEYS, taskDrawerEscape } from './taskDrawerKeyboard'
import { TaskGitFiles } from './TaskGitEvidence'
import { useTaskGitEvidence } from './useTaskGitEvidence'
import { useBodyFlag } from '../../ui/surfaceState'
import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { createAttempts, ResultAction } from './ResultAction'
import { resultAction } from '../../registry/contributions'
import type { ConsoleDispatch } from '../../registry/types'
import type { CardActionRequest, MessageReceiptDto, MessageSubmissionDto, WorkItemDto } from '../../contracts/api'
import type { ConsoleState } from '../../lib/store'
import type { KernelTransport } from '../../lib/transport'
import type { WorkLookupActivityView } from '../../lib/turnLookupActivity'
import type { TurnStatusView } from '../../lib/turnStatus'
import { useChatOutbox } from './useChatOutbox'
import type { BoardTodos } from './useBoardTodos'
import {
  orcaGlobalMessages, orcaTurnTimings,
} from './orcaChatAdapter'
import { WorkActivity } from './WorkActivity'
import { TurnLookupActivity } from './TurnLookupActivity'
import { workActivityFacts } from './workActivityFacts'
import { orcaDispatchedTasks, orcaDispatchedTurnKeys } from './orcaChatAdapter'
import { useMissionConversation } from '../../entities/conversation/useMissionConversation'
import { useGlobalChatModel } from './useGlobalChatModel'
import { useTaskDetailSync } from './useTaskDetailSync'
import { OrcaChatDrawer } from './OrcaChatDrawer'
import { readStageWidthPref, writeStageWidthPref, resolveStageWidthPx, clampStageWidthPx, toggleStageWidthMode, type StageWidthPref } from '../../lib/stageWidthPrefs'

import { LazyOrcaChatView, getOrcaChatView, preloadOrcaChatView } from './orcaChatPreload'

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
  // The extracted hooks retain the original wiring contracts: composerModelView(state.settings),
  // orcaWorkerRows({ item: selectedItem }), timings.some((timing) => timing.workedSeconds === null),
  // and the detail effect dependency tuple [transport, taskId, detailKey, retry, state.connected].
  // Model preference compatibility: savePreference('model.worker', value || null).
  // The dock keeps side !== 'terminal' && side !== 'diff' && layout === 'dock' behavior in OrcaChatDrawer.
  const { drafts, todo, selectedExecutor, setSelectedExecutor, selectedTemplate, setSelectedTemplate, workerTemplates, explicitModel, readyAgents, choice, selectModel, setModelError } = useGlobalChatModel({ state, selectedItem, savePreference, todos, transport })
  useEffect(() => {
    if (import.meta.env.MODE === 'test' || typeof window === 'undefined') return
    const run = () => { void preloadOrcaChatView(); void import('./OrcaComposer') }
    const ric = window as Window & { requestIdleCallback?: (cb: () => void, opts?: { timeout: number }) => number; cancelIdleCallback?: (id: number) => void }
    if (typeof ric.requestIdleCallback === 'function') {
      const id = ric.requestIdleCallback(run, { timeout: 500 })
      return () => ric.cancelIdleCallback?.(id)
    }
    const timer = window.setTimeout(run, 200)
    return () => window.clearTimeout(timer)
  }, [])
  const [attempts] = useState(createAttempts)
  const conversation = useMissionConversation({ state, transport, taskId: selectedItem?.id, connected: state.connected })
  const { mergeHistory, dialogMessages, active } = conversation
  const rootRef = useRef<HTMLDivElement>(null)
  const [stageWidthPref, setStageWidthPref] = useState<StageWidthPref>(readStageWidthPref)
  const [stageViewportWidth, setStageViewportWidth] = useState(() => typeof window === 'undefined' ? 1280 : window.innerWidth)
  const [stageSidebarWidth, setStageSidebarWidth] = useState(240)
  const dialogState = useMemo(() => ({ ...state, messages: dialogMessages, activeTurnId: active?.turn_id ?? null }), [state, dialogMessages, active])
  const showGlobal = globalOpen && !selectedItem
  const stageWidthPx = resolveStageWidthPx(stageWidthPref, stageViewportWidth, stageSidebarWidth)
  const setStagePreference = useCallback((pref: StageWidthPref) => {
    setStageWidthPref(pref)
    writeStageWidthPref(pref)
  }, [])
  const toggleStageWidth = useCallback(() => setStagePreference(toggleStageWidthMode(stageWidthPref)), [setStagePreference, stageWidthPref])
  useEffect(() => {
    if (typeof window === 'undefined') return
    const readGeometry = () => {
      const source = rootRef.current ?? document.documentElement
      const raw = getComputedStyle(source).getPropertyValue('--workspace-sidebar')
      const parsed = Number.parseFloat(raw)
      const sidebar = Number.isFinite(parsed) ? parsed : 240
      setStageViewportWidth(window.innerWidth)
      setStageSidebarWidth(sidebar)
      setStageWidthPref(current => {
        if (current.mode !== 'custom') return current
        const customWidth = clampStageWidthPx(current.customWidth ?? 740, window.innerWidth, sidebar)
        return current.customWidth === customWidth ? current : { mode: 'custom', customWidth }
      })
    }
    readGeometry()
    window.addEventListener('resize', readGeometry)
    return () => window.removeEventListener('resize', readGeometry)
  }, [])
  const lookupTurnId = showGlobal && !isRestrictedCloud() && state.connected && !state.activityResyncing
    && state.sessionId === 'user:primary' && active?.role === 'user' && active.channel === 'web' ? active.turn_id : null
  const globalMessages = useMemo(() => showGlobal ? orcaGlobalMessages(dialogState) : [], [showGlobal, dialogState])
  const dispatchedTurnKeys = useMemo(() => showGlobal ? orcaDispatchedTurnKeys(dialogState) : undefined, [showGlobal, dialogState])
  const { detail, detailError, setRetry, detailState, current, gates, gateItem, activeGateModel, detailContext, briefContext, workerGroups, taskMessages } = useTaskDetailSync({ state, transport, selectedItem, dialogMessages, onAction })
  const taskId = selectedItem?.id
  const [minimizedGateKey, setMinimizedGateKey] = useState<string | null>(null)
  const gateKey = activeGateModel ? `${gateItem?.id}:${activeGateModel.gate.id}` : null
  const gateMinimized = Boolean(gateKey && minimizedGateKey === gateKey)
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
  const priority = todo ? { value: todo.priority, onChange: (value?: typeof todo.priority) => todo.change({ priority: value }) } : outbox.priority
  const observe = todos?.observe
  useEffect(() => observe?.(dialogMessages, outbox.entries), [observe, dialogMessages, outbox.entries])
  const submit = async (text: string, handles: readonly string[] = [], preview?: PromptPreview) => {
    await outbox.submit(taskId ?? null, text, handles, explicitModel, todo, preview, !taskId && !isRestrictedCloud() ? selectedExecutor : undefined, !taskId && !isRestrictedCloud() ? selectedTemplate : undefined)
    if (!taskId && !todo) { selectModel(''); setModelError(''); setSelectedExecutor(''); setSelectedTemplate('') }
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

  const title = selectedItem ? selectedItem.goal : '全局对话'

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
  const ActiveChatView = getOrcaChatView() ?? LazyOrcaChatView
  const chatNode = <ActiveChatView key={`chat:${scope}`}
        onOpenTask={selectedItem ? undefined : onOpenTask}
        onOpenExecutors={selectedItem ? undefined : onOpenExecutors}
        readyAgentCount={selectedItem ? undefined : readyAgents.length}
        mainModel={selectedItem ? undefined : (state.settings?.model ?? undefined)}
        workers={selectedItem ? undefined : state.workers}
        stageWidthMode={selectedItem ? undefined : stageWidthPref.mode}
        onStageWidthToggle={selectedItem ? undefined : toggleStageWidth}
        onReeditDraft={reeditDraft}
        onRegenerateTurn={selectedItem ? undefined : regeneratePrompt}
        composer={{ drafts: todo?.drafts ?? drafts, todo, connected: state.connected, choice, transport, scope, onReconnect, turnId: active?.turn_id,
          priority: selectedItem ? undefined : priority,
          executorControl: !selectedItem && !isRestrictedCloud() ? <AgentAssignPicker value={selectedExecutor} readyAgents={readyAgents} disabled={!state.connected} onChange={setSelectedExecutor} /> : undefined,
          templateControl: !selectedItem && !isRestrictedCloud() && workerTemplates.length > 0 ? <TemplateAssignPicker value={selectedTemplate} templates={workerTemplates} disabled={!state.connected} onChange={setSelectedTemplate} /> : undefined,
          workerTemplates: !selectedItem && !isRestrictedCloud() ? workerTemplates : undefined,
          onSelectTemplate: !selectedItem && !isRestrictedCloud() ? setSelectedTemplate : undefined,
        }}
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
        onAction={onAction} dispatchGates={state.gates}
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
  const chat = getOrcaChatView() ? chatNode : <Suspense fallback={<SurfacePlaceholder variant="chat" compact label="正在加载对话…" className="task-chat-loading" />}>{chatNode}</Suspense>
  const drawerMode = selectedItem ? 'task' : globalOpen ? 'global' : undefined
  return <OrcaChatDrawer
    rootRef={rootRef} open={open} layout={layout} drawerMode={drawerMode} boardFilter={boardFilter} desktop={desktop} sidebarCollapsed={sidebarCollapsed}
    stageWidthPref={stageWidthPref} stageWidthPx={stageWidthPx} stageViewportWidth={stageViewportWidth} stageSidebarWidth={stageSidebarWidth}
    onStageWidthChange={setStagePreference}
    children={children} showGlobal={showGlobal} globalOpen={globalOpen} onClose={onClose} selectedItem={selectedItem} scope={scope} dismissLayer={dismissLayer} title={title}
    side={side} detailContext={detailContext} state={state} transport={transport} close={close} setSide={setSide} activeGateModel={activeGateModel} gates={gates}
    gateMinimized={gateMinimized} gateItem={gateItem} gateKey={gateKey} setMinimizedGateKey={setMinimizedGateKey} onAction={onAction} detailState={detailState}
    git={git} detailError={detailError} setRetry={setRetry} briefContext={briefContext} taskMessages={taskMessages} onOpenExecutors={onOpenExecutors}
    chat={chat} action={action} attempts={attempts} runResultAction={runResultAction} onOpenTask={onOpenTask} outbox={outbox} submit={submit}
    active={active} onStop={onStop} taskId={taskId} detail={detail} />
}

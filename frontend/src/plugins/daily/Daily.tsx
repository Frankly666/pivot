import { requestUuid } from '../../lib/ids'
import { tabState } from '../../lib/prefs'
import { EarlierRows, useHistoryWindow } from '../../ui/HistoryWindow'
import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react'
import { ArrowDown, PanelLeft, SlidersHorizontal, SquarePen } from 'lucide-react'
import { SuperAgentMark } from '../../ui/PivotBrandMarks'
import { EMPTY_TICKS, OverlayScrollbar } from '../../ui/OverlayScrollbar'
import { KernelTransport, TransportError } from '../../lib/transport'
import type { MessageDto } from '../../contracts/api'
import type { DailyLiveStatus, DailyMode, Thread, ThreadMetaPatch } from '../../contracts/daily'
import { pushStatusToast, pushUndoToast } from '../../ui/CraftToast'
import type { ScreenProps } from '../../registry/types'
import { isRestrictedCloud } from '../../lib/cloud'
import { getAppearanceMode, resolveAppearance, subscribeAppearance } from '../../lib/appearance'
import { PluginPage, PluginState, StatusDot } from '../shared/PluginPage'
import { OrcaComposer } from '../../features/mission/OrcaComposer'
import { ModelPicker } from '../../features/mission/ModelPicker'
import { OrcaMessageRow } from '../../features/mission/OrcaMessageRow'
import { useOrcaDisclosures } from '../../features/mission/OrcaRows'
import { PromptBubble, type PromptPreview } from '../../features/mission/PromptBubble'
import { createChatDrafts } from '../../features/mission/chatDrafts'
import { extractAttachments } from '../../ui/attachmentPreview'
import { composerModelView } from '../../features/mission/composerModels'
import { DAILY_MODE_META, DailyModePicker } from './DailyModePicker'
import { DailyLiveActivity, DailyStarterChips } from './DailyConfigCards'
import { DailyTurnView, groupDailyTurns } from './DailyTurnView'
import { DailyHistorySidebar } from './DailyHistorySidebar'
import { DailyTurnNav } from './DailyTurnNav'
import { useDailyFollowScroll } from './useDailyFollowScroll'
import {
  abandonDailyPending,
  clearConfirmedPending,
  dailyPendingThreadPrefix,
  listDailyPending,
  removeDailyPending,
  verifyDailyPending,
  writeDailyPending,
  type DailyPendingRecord,
} from './pendingSends'
import './daily.css'

const api = new KernelTransport()
const drafts = createChatDrafts('pivot.daily.draft.')
const threadKey = 'pivot.daily.current'
const modeKeyPrefix = 'pivot.daily.mode.'
const queues = new Map<string,Promise<unknown>>()
const retries = new Map<string,{ signature: string; id: string; reconcile: boolean }>()

function readThreadMode(threadId: string): DailyMode {
  const saved = tabState.getItem(modeKeyPrefix + threadId)
  if (saved === 'codex' || saved === 'plan' || saved === 'agent' || saved === 'chat') return saved
  return isRestrictedCloud() ? 'chat' : 'codex'
}

interface Pending {
  thread: string
  client: string
  text: string
  preview?: PromptPreview
  accepted?: boolean
}

type ReconcileResult = 'found' | 'absent' | 'unavailable'

function definiteClientError(error: unknown) {
  return error instanceof TransportError && error.status >= 400 && error.status < 500 && error.status !== 408
}

function conflictError(error: unknown) {
  return error instanceof TransportError && error.status === 409
}

function retryKey(thread: string, signature: string) {
  return `${thread}\u0000${signature}`
}

function flightKey(thread: string, client: string) {
  return `${thread}\u0000${client}`
}

/** Persist one marker per send before POST. Only an exact user echo in this
 * thread retires it, even when it beats the HTTP response. */
function useDailyOutbox(id: string) {
  const [pending, setPending] = useState<Pending[]>([])
  const [markersByThread, setMarkersByThread] = useState<Record<string, DailyPendingRecord[]>>(
    () => ({ [id]: listDailyPending(id) }),
  )
  const inFlight = useRef(new Set<string>())
  const refreshThreadMarkers = useCallback((thread: string) => {
    setMarkersByThread(list => ({ ...list, [thread]: listDailyPending(thread) }))
  }, [])
  const refreshMarkers = useCallback(() => refreshThreadMarkers(id), [id, refreshThreadMarkers])
  useEffect(() => { refreshMarkers() }, [id, refreshMarkers])
  const markAccepted = useCallback((client: string) => {
    setPending(list => list.map(p => p.thread === id && p.client === client ? { ...p, accepted: true } : p))
  }, [id])
  const confirm = useCallback((messages: MessageDto[]) => {
    const users = new Set(messages.filter(row => row.role === 'user' && row.client_message_id).map(row => row.client_message_id))
    if (users.size) {
      for (const user of users) inFlight.current.delete(flightKey(id, user))
      clearConfirmedPending(id, messages)
      setPending(list => list.length ? list.filter(p => p.thread !== id || !users.has(p.client)) : list)
    }
    refreshThreadMarkers(id)
  }, [id, refreshThreadMarkers])
  const reconcile = useCallback(async (client: string): Promise<ReconcileResult> => {
    try {
      const messages = await api.conversation(id)
      return messages.some(row => row.role === 'user' && row.client_message_id === client) ? 'found' : 'absent'
    } catch {
      return 'unavailable'
    }
  }, [id])
  const settle = useCallback((client: string) => {
    removeDailyPending(id, client)
    if (inFlight.current.has(flightKey(id, client))) markAccepted(client)
    refreshThreadMarkers(id)
  }, [id, markAccepted, refreshThreadMarkers])
  const dropPending = useCallback((client: string) => {
    setPending(list => list.filter(p => !(p.thread === id && p.client === client)))
    refreshThreadMarkers(id)
  }, [id, refreshThreadMarkers])

  async function handleFailure(error: unknown, client: string, signature: string) {
    const key = retryKey(id, signature)
    const flight = flightKey(id, client)
    if (conflictError(error)) {
      const result = await reconcile(client)
      if (result === 'found') {
        removeDailyPending(id, client)
        dropPending(client)
        throw new Error('该消息标识已用于其他内容（409 冲突）；已核对原回执，未自动用新标识重发。')
      }
      if (result === 'absent') removeDailyPending(id, client)
      dropPending(client)
      throw error
    }
    if (definiteClientError(error)) {
      removeDailyPending(id, client)
      retries.set(key, { signature, id: client, reconcile: false })
      dropPending(client)
      throw error
    }
    const result = await reconcile(client)
    if (result === 'found') {
      settle(client)
      return
    }
    if (!inFlight.current.has(flight)) return
    retries.set(key, { signature, id: client, reconcile: true })
    dropPending(client)
    throw error
  }

  function send(text: string, handles: readonly string[] = [], preview?: PromptPreview, mode?: DailyMode, model?: string | null, replaceFromMessageId?: string) {
    const activeMode = mode && mode !== 'chat' ? mode : undefined
    const signature = JSON.stringify([text, handles, activeMode ?? null, model ?? null, replaceFromMessageId ?? null])
    const key = retryKey(id, signature)
    const retry = retries.get(key)
    const reuse = retry?.signature === signature
    const reconcileFirst = reuse && !!retry?.reconcile
    const client = reuse ? retry.id : requestUuid()
    const at = Date.now()
    const marker = writeDailyPending(id, client, at)
    if (!marker.ok) return Promise.reject(new Error(marker.error))
    retries.delete(key)
    const flight = flightKey(id, client)
    inFlight.current.add(flight)
    setPending(list => [...list, { thread: id, client, text, preview: reuse ? { titles: preview?.titles ?? [], attachments: preview?.attachments } : preview }])
    refreshThreadMarkers(id)
    const request = async () => {
      try {
        if (reconcileFirst && await reconcile(client) === 'found') {
          settle(client)
          return
        }
        const verified = verifyDailyPending(id, client, at)
        if (!verified.ok) {
          if (retry && !retries.has(key)) retries.set(key, retry)
          dropPending(client)
          throw new Error(verified.error)
        }
        try {
          await api.ask(id, { client_message_id: client, text, attachments: handles.map(handle => ({ handle })), ...(activeMode ? { mode: activeMode } : {}), ...(model ? { model } : {}), ...(replaceFromMessageId ? { replace_from_message_id: replaceFromMessageId } : {}) })
          if (inFlight.current.has(flight)) markAccepted(client)
        } catch (error) {
          if (!inFlight.current.has(flight)) return
          await handleFailure(error, client, signature)
        }
      } finally { inFlight.current.delete(flight) }
    }
    const current = (queues.get(id) ?? Promise.resolve()).then(request,request)
    queues.set(id,current)
    const clear = () => { if (queues.get(id) === current) queues.delete(id) }
    current.then(clear,clear)
    return current
  }
  const visible = pending.filter(p => p.thread === id)
  const activeClients = new Set(visible.map(p => p.client))
  const markers = markersByThread[id] ?? []
  const recovered = markers.filter(m => !activeClients.has(m.client))
  return { pending: visible, recovered, send, confirm, refreshMarkers }
}

const compact = '(max-width: 767px)'
function watchWidth(notify: () => void) {
  const media = window.matchMedia(compact)
  media.addEventListener('change', notify)
  return () => media.removeEventListener('change', notify)
}

export default function Daily({ dispatch, mission, view }: Partial<ScreenProps> = {}) {
  const mobile = useSyncExternalStore(watchWidth, () => window.matchMedia(compact).matches, () => false)
  const historyRef = useRef<HTMLDivElement>(null)
  const history = useRef<HTMLDialogElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const [drawer, setDrawer] = useState(false)
  const [id, choose] = useState(() => tabState.getItem(threadKey) || requestUuid())
  const handledConfigRev = useRef(0)
  const restricted = isRestrictedCloud()
  const configRequest = !restricted ? mission?.dailyConfigRequest : undefined
  useEffect(() => {
    if (!configRequest || configRequest.revision === handledConfigRev.current) return
    handledConfigRev.current = configRequest.revision
    tabState.setItem(modeKeyPrefix + configRequest.threadId, configRequest.mode ?? 'codex')
    choose(configRequest.threadId)
  }, [configRequest])
  const outbox = useDailyOutbox(id)
  const [expanded,toggle] = useState(() => tabState.getItem('pivot.daily.fold') !== '1')
  const [threads,list] = useState<Thread[]>([])
  const [threadsReady,setThreadsReady] = useState(false)
  const [error,setError] = useState(false)
  const [rev,change] = useState(0)
  const reload = useCallback(() => change(v => v+1),[])

  useEffect(() => {
    if (!mobile) setDrawer(false)
  }, [mobile])
  function closeHistory() {
    history.current?.close()
    setDrawer(false)
    trigger.current?.focus({ preventScroll: true })
  }
  function selectThread(thread: string) {
    choose(thread)
    if (mobile) closeHistory()
  }
  function toggleHistory() {
    if (mobile) {
      history.current?.showModal()
      setDrawer(true)
    } else {
      tabState.setItem('pivot.daily.fold', expanded ? '1' : '0')
      toggle(!expanded)
    }
  }

  useEffect(() => {
    tabState.setItem(threadKey,id)
    const abort = new AbortController()
    let timedOut = false
    const timeout = window.setTimeout(() => {
      timedOut = true
      abort.abort('timeout')
    }, 15_000)
    void api.threads(abort.signal).then(rows => {
      list(rows); setError(false); setThreadsReady(true)
    }).catch(() => { if (!abort.signal.aborted || timedOut) setError(true) })
      .finally(() => window.clearTimeout(timeout))
    return () => { window.clearTimeout(timeout); abort.abort() }
  },[id,rev])
  const selected = threads.find(t => t.id === id)
  const title = selected?.title
  const fallbackActive = (listRows: readonly Thread[], removedId: string) => {
    const next = listRows.find(t => t.id !== removedId && !t.archived)
    choose(next ? next.id : requestUuid())
  }
  const updateThreadMeta = useCallback(async (threadId: string, patch: ThreadMetaPatch) => {
    const prevRows = threads
    const nextRows = prevRows.map(t => {
      if (t.id !== threadId) return t
      const archived = patch.archived !== undefined ? patch.archived : t.archived
      const pinned = patch.archived === true ? false : patch.pinned !== undefined ? patch.pinned : t.pinned
      return {
        ...t,
        ...(patch.title !== undefined && patch.title?.trim() ? { title: patch.title.trim() } : {}),
        ...(archived !== undefined ? { archived } : {}),
        ...(pinned !== undefined ? { pinned } : {}),
      }
    })
    list(nextRows)
    if (patch.archived === true && threadId === id) fallbackActive(nextRows, threadId)
    try {
      const saved = await api.updateDailyThread(threadId, patch)
      list(rows => rows.map(t => t.id === threadId ? saved : t))
      if (patch.archived === true) {
        pushUndoToast({
          text: '已归档对话',
          restoredText: '已取消归档',
          onUndo: () => { void updateThreadMeta(threadId, { archived: false }) },
        })
      } else if (patch.archived === false) {
        pushStatusToast('已取消归档', 'ok', 2200)
      }
    } catch (cause) {
      list(prevRows)
      pushStatusToast(cause instanceof Error ? cause.message : '操作失败，请重试', 'danger', 3200)
    }
  }, [threads, id])
  const deleteThread = useCallback(async (threadId: string) => {
    const prevRows = threads
    list(rows => rows.filter(t => t.id !== threadId))
    if (threadId === id) fallbackActive(prevRows, threadId)
    try {
      await api.deleteDailyThread(threadId)
      pushStatusToast('已删除对话', 'neutral', 2400)
    } catch (cause) {
      list(prevRows)
      pushStatusToast(cause instanceof Error ? cause.message : '删除失败，请重试', 'danger', 3200)
    }
  }, [threads, id])
  const sidebarProps = {
    threads,
    activeId: id,
    threadsReady,
    error,
    onReload: reload,
    onSelect: selectThread,
    onNew: () => selectThread(requestUuid()),
    canManage: !restricted,
    onUpdateThread: !restricted ? ((tid: string, patch: ThreadMetaPatch) => { void updateThreadMeta(tid, patch) }) : undefined,
    onDeleteThread: !restricted ? ((tid: string) => { void deleteThread(tid) }) : undefined,
  }
  return <PluginPage split className={!mobile && !expanded ? 'daily daily--folded' : 'daily'} aria-label="对话">
    {mobile ? <dialog className="daily-drawer" ref={history} aria-label="历史对话"
      onCancel={event => { event.preventDefault(); closeHistory() }}
      onClick={event => { if (event.target === event.currentTarget) closeHistory() }}>
      <DailyHistorySidebar {...sidebarProps} onClose={closeHistory} />
    </dialog> : expanded && <div className="daily-history-host"><DailyHistorySidebar {...sidebarProps} scrollRef={historyRef} /><OverlayScrollbar scrollRef={historyRef} groupSelector=".daily-history__group" /></div>}
    <section className="daily-main" aria-label="当前对话">
      <header>
        <button type="button" className="p2p-btn p2p-btn--ghost p2p-btn--icon daily-toggle" aria-label="切换历史对话" ref={trigger} aria-expanded={mobile ? drawer : expanded}
          aria-haspopup={mobile ? 'dialog' : undefined} onClick={toggleHistory}><PanelLeft size={16} aria-hidden /></button>
        <strong title={title || '新对话'}>{title || '新对话'}</strong>
        {!restricted && mission?.onOpenDailyConfig && <>
          <span className="daily-header__spacer" aria-hidden />
          <button type="button" className="p2p-btn p2p-btn--ghost daily-header__quick"
            onClick={() => mission.onOpenDailyConfig?.(undefined, 'codex')}>
            <SlidersHorizontal size={14} aria-hidden />一键配置
          </button>
        </>}
        {(mobile || !expanded) && <button type="button" className="p2p-btn p2p-btn--ghost p2p-btn--icon daily-toggle" aria-label="新建对话" onClick={() => choose(requestUuid())}><SquarePen size={16} aria-hidden /></button>}
      </header>
      <Conversation key={id} id={id} reload={reload} dispatch={dispatch} settings={view?.settings}
        autoConfig={configRequest && configRequest.threadId === id ? configRequest : undefined} {...outbox}/>
    </section>
  </PluginPage>
}

function Conversation({ id, reload, dispatch, settings, autoConfig, pending, recovered, send, confirm, refreshMarkers }: {
  id: string
  reload: () => void
  dispatch?: ScreenProps['dispatch']
  settings?: ScreenProps['view']['settings']
  autoConfig?: { readonly threadId: string; readonly seed: string; readonly mode?: DailyMode; readonly revision: number }
} & ReturnType<typeof useDailyOutbox>) {
  const cloud = isRestrictedCloud()
  const [mode, setMode] = useState<DailyMode>(() => cloud ? 'chat' : readThreadMode(id))
  const catalog = composerModelView(settings)
  const modelIds = catalog.models.map(item => item.id)
  const defaultModel = settings?.model ?? null
  const [conversationModel, setConversationModel] = useState<string | null>(null)
  const restoredModelTurn = useRef<string | null | undefined>(undefined)
  const modelSelectionDirty = useRef(false)
  const [proposalBusy, setProposalBusy] = useState<Record<string, boolean>>({})
  const [proposalError, setProposalError] = useState<Record<string, string>>({})
  const sentAutoRev = useRef(0)
  const updateMode = useCallback((next: DailyMode) => {
    setMode(next)
    tabState.setItem(modeKeyPrefix + id, next)
  }, [id])
  const effectiveMode: DailyMode = cloud ? 'chat' : mode
  const modeMeta = DAILY_MODE_META[effectiveMode]
  const scheme = useSyncExternalStore(subscribeAppearance, () => resolveAppearance(getAppearanceMode()), () => 'light')
  const disclosures = useOrcaDisclosures(id)
  const [rows,update] = useState<MessageDto[]>([])
  const [partial,delta] = useState({turn:'',text:''})
  const [liveStatus, setLiveStatus] = useState<DailyLiveStatus | null>(null)
  const [offline,disconnect] = useState(false)
  const [ready,setReady] = useState(false)
  const [revision,refresh] = useState(0)
  const resync = useRef<() => void>(() => {})
  const waiting = pending.some(p => p.accepted)
  const active = rows.find(m => m.role==='user' && ['processing','pending'].includes(m.status))
  const stream = active?.turn_id === partial.turn ? partial.text : ''
  const showStream = Boolean(stream && !rows.some(m => m.role === 'assistant' && m.turn_id === partial.turn))
  const activeStatus = active?.turn_id && liveStatus?.turn_id === active.turn_id ? liveStatus : null
  const activeStartedAt = active ? Date.parse(active.created_at) : null
  const hasTranscript = rows.length > 0 || pending.length > 0 || recovered.length > 0
  const empty = ready && !offline && !hasTranscript
  const position = 'pivot.daily.scroll.' + id
  const initialRestoreStart = (() => {
    const start = Number(tabState.getItem(position + '.start') ?? -1)
    return Number.isSafeInteger(start) && start >= 0 ? start : undefined
  })()
  const [readingHint, setReadingHint] = useState(() => !!tabState.getItem(position))
  const history = useHistoryWindow(rows, { scope: id, id: message => message.id, follow: !readingHint, restoreStart: initialRestoreStart })
  const activeStatusKey = activeStatus ? `${activeStatus.phase}:${activeStatus.steps?.length ?? 0}:${activeStatus.thinking?.length ?? 0}` : ''
  const { scrollerRef, columnRef, reading, rememberPosition, onScroll, jumpToLatest } = useDailyFollowScroll({
    id, ready, hasTranscript, historyStart: history.start, stream, activeStatusKey,
    rowCount: rows.length, pendingCount: pending.length, recoveredCount: recovered.length, rows,
  })
  useEffect(() => { setReadingHint(reading) }, [reading])
  useEffect(() => {
    if (cloud) { setConversationModel(null); return }
    const latest = [...rows].reverse().find(message => message.role === 'user')
    const latestTurn = latest?.turn_id ?? null
    const block = latest?.blocks.find(item => item.kind === 'model' && typeof item.id === 'string')
    const restored = block?.override === true && typeof block.id === 'string' && modelIds.includes(block.id)
      ? block.id : null
    if (modelSelectionDirty.current && restoredModelTurn.current === latestTurn) return
    if (restoredModelTurn.current === latestTurn && conversationModel === restored) return
    setConversationModel(restored)
    restoredModelTurn.current = latestTurn
    modelSelectionDirty.current = false
  }, [cloud, rows, modelIds.join('\\u0000'), conversationModel])
  const shownTurns = useMemo(() => groupDailyTurns(history.shown), [history.shown])
  const [abandonKeys, setAbandonKeys] = useState<readonly string[] | null>(null)
  useEffect(() => {
    let alive = true
    let sequence = 0
    const inFlight = new Set<AbortController>()
    const sync = async () => {
      const seq = ++sequence
      const abort = new AbortController()
      let timedOut = false
      inFlight.add(abort)
      const timeout = window.setTimeout(() => { timedOut = true; abort.abort('timeout') }, 15_000)
      try {
        const messages = await api.conversation(id,abort.signal)
        if (!alive || seq !== sequence) return
        confirm(messages); update(messages); setReady(true); disconnect(false)
        setLiveStatus(current => {
          if (!current) return null
          return messages.some(m => m.role === 'user' && m.turn_id === current.turn_id && ['processing', 'pending'].includes(m.status))
            ? current : null
        })
        if (messages.length) reload()
      } catch { if (alive && seq === sequence && (!abort.signal.aborted || timedOut)) disconnect(true) }
      finally { window.clearTimeout(timeout); inFlight.delete(abort) }
    }
    resync.current = sync
    void sync()
    const close = api.followDaily(id, sync, (turn,text) => delta({turn,text}), () => disconnect(true), status => setLiveStatus(status))
    return () => { alive=false; for (const controller of inFlight) controller.abort(); inFlight.clear(); close() }
  }, [id, revision, reload, confirm])
  useEffect(() => {
    if (!active && !waiting && !recovered.length) return
    const timer = window.setInterval(() => resync.current(), 5000)
    return () => window.clearInterval(timer)
  }, [active?.turn_id, waiting, recovered.length])
  useEffect(() => {
    const prefix = dailyPendingThreadPrefix(id)
    if (!prefix) return
    const onStorage = (event: StorageEvent) => {
      if (event.key !== null && !event.key.startsWith(prefix)) return
      refreshMarkers()
      resync.current()
    }
    window.addEventListener('storage', onStorage)
    return () => window.removeEventListener('storage', onStorage)
  }, [id, refreshMarkers])
  useEffect(() => {
    if (!autoConfig || !ready || offline || cloud || hasTranscript) return
    if (sentAutoRev.current === autoConfig.revision) return
    sentAutoRev.current = autoConfig.revision
    const targetMode = autoConfig.mode ?? 'codex'
    tabState.setItem(modeKeyPrefix + id, targetMode)
    setMode(targetMode)
    void send(autoConfig.seed, [], { titles: [] }, targetMode, conversationModel).finally(() => resync.current())
  }, [autoConfig, ready, offline, cloud, hasTranscript, id, send, conversationModel])
  const actOnProposal = async (proposalId: string, action: 'apply' | 'dismiss') => {
    setProposalBusy(prev => ({ ...prev, [proposalId]: true }))
    setProposalError(prev => ({ ...prev, [proposalId]: '' }))
    try {
      const result = action === 'apply' ? await api.applyDailyProposal(id, proposalId) : await api.dismissDailyProposal(id, proposalId)
      if (action === 'apply' && result.action === 'setup_local_worker') {
        const workers = await api.fetchWorkers().catch(() => null)
        if (workers) dispatch?.observeWorkers?.(workers)
      } else if (action === 'apply' && (result.action === 'set_main_model' || result.action === 'set_runtime_paused')) {
        void dispatch?.refreshModels?.().catch(() => undefined)
      }
      await resync.current()
    } catch (cause) {
      setProposalError(prev => ({ ...prev, [proposalId]: cause instanceof Error ? cause.message : '操作失败，请重试' }))
      await resync.current()
    } finally {
      setProposalBusy(prev => ({ ...prev, [proposalId]: false }))
    }
  }
  const reconcileProposal = async (proposalId: string, outcome: 'confirmed_applied' | 'confirmed_not_applied') => {
    setProposalBusy(prev => ({ ...prev, [proposalId]: true }))
    setProposalError(prev => ({ ...prev, [proposalId]: '' }))
    try {
      await api.reconcileDailyProposal(id, proposalId, outcome)
      await resync.current()
    } catch (cause) {
      setProposalError(prev => ({ ...prev, [proposalId]: cause instanceof Error ? cause.message : '核对操作失败，请重试' }))
      await resync.current()
    } finally {
      setProposalBusy(prev => ({ ...prev, [proposalId]: false }))
    }
  }
  const retry = () => refresh(n => n+1)
  const abandonTargets = abandonKeys === null
    ? null
    : abandonKeys.filter(key => recovered.some(record => record.key === key))
  const abandonCount = abandonTargets?.length ?? 0
  const confirmingAbandon = abandonKeys !== null && abandonCount > 0
  useEffect(() => {
    if (abandonKeys !== null && abandonCount === 0) setAbandonKeys(null)
  }, [abandonKeys, abandonCount])
  const editMessage = async (target: MessageDto, nextText: string, keptHandles: readonly string[]) => {
    const keptAttachments = extractAttachments(target, id).filter(item => keptHandles.includes(item.handle))
    const preview: PromptPreview = { titles: keptAttachments.map(item => item.title), attachments: keptAttachments }
    if (!cloud) {
      update(prev => {
        const idx = prev.findIndex(m => m.id === target.id)
        return idx >= 0 ? prev.slice(0, idx) : prev
      })
      delta({ turn: '', text: '' })
      setLiveStatus(null)
    }
    try {
      await send(
        nextText,
        cloud ? [] : keptHandles,
        preview,
        effectiveMode,
        conversationModel,
        cloud ? undefined : target.id,
      )
    } finally {
      resync.current()
    }
  }
  const confirmAbandon = () => {
    if (abandonTargets?.length) abandonDailyPending(id, abandonTargets)
    setAbandonKeys(null)
    refreshMarkers()
  }
  return <div className="daily-chat native-chat-appearance" data-orca-chat="" data-native-chat-root="true"
    data-native-chat-scheme={scheme} data-empty={empty} data-offline={offline || undefined}>
    {offline && <PluginState variant="offline" compact={hasTranscript} className="daily-offline"
      title="对话连接已断开"
      description={hasTranscript ? '消息可能尚未同步，请重新连接后核对。' : '消息可能尚未同步，请检查连接后重新连接。'}
      onRetry={retry} retryLabel="重新连接" />}
    {!ready && !offline && <PluginState variant="loading" compact title="读取对话中…" />}
    {empty ? <div className="daily-welcome-wrap">
      <PluginState variant="empty" className="daily-welcome" icon={SuperAgentMark as unknown as typeof PanelLeft}
        title={cloud ? '想聊点什么？' : modeMeta.welcomeTitle}
        description={cloud ? '提问后会保存在历史对话中。仅用于问答，不会创建任务或读取工作内容。' : modeMeta.welcomeDesc} />
      {!cloud && <DailyStarterChips mode={effectiveMode} disabled={offline || !ready}
        onPick={text => { void send(text, [], { titles: [] }, effectiveMode).finally(() => resync.current()) }} />}
    </div> :
      hasTranscript && <div className="daily-scroll-host"><div className="daily-scroll" ref={scrollerRef} data-reading-history={reading || undefined} onScroll={onScroll}>
        <div className="daily-column" ref={columnRef} data-native-chat-transcript-column="">
          {recovered.length > 0 && <div className="daily-recovery p2p-notice p2p-notice--wait" role="group" aria-label="待核对发送" data-pending-recovery={recovered.length}>
            <div className="daily-recovery__main">
              <StatusDot tone="wait" role="status">有 {recovered.length} 条发送待核对</StatusDot>
              <div className="daily-recovery__actions">
                <button type="button" className="p2p-btn p2p-btn--ghost" onClick={() => resync.current()}>重新核对</button>
                {!confirmingAbandon && <button type="button" className="p2p-btn p2p-btn--ghost" data-abandon-pending onClick={() => setAbandonKeys(recovered.map(record => record.key))}>放弃本地跟踪</button>}
              </div>
            </div>
            {confirmingAbandon
              ? <div className="daily-recovery__confirm" role="group" aria-label="确认放弃本地跟踪">
                  <span data-abandon-confirm>确认放弃当前线程的 {abandonCount} 条本地待核对标记？只删除本机标记，不代表服务端未受理，也不会自动重发；其他线程、其他条目和损坏标记不受影响。</span>
                  <div className="daily-recovery__actions">
                    <button type="button" className="p2p-btn p2p-btn--ghost" data-confirm-abandon onClick={confirmAbandon}>确认放弃本地跟踪</button>
                    <button type="button" className="p2p-btn p2p-btn--ghost" data-cancel-abandon onClick={() => setAbandonKeys(null)}>取消</button>
                  </div>
                </div>
              : <p className="daily-recovery__warning" data-abandon-warning>放弃本地跟踪只清理本机待核对标记，不代表服务端未受理，也不会自动重发。</p>}
          </div>}
          <EarlierRows history={history} noun="消息" onOlder={() =>
            rememberPosition(scrollerRef.current?.scrollTop ?? 0, history.start - history.count)} />
          {shownTurns.map((turn, idx) => (
              <DailyTurnView
                key={turn.id}
                turn={turn}
                threadId={id}
                cloud={cloud}
                isLatest={idx === shownTurns.length - 1 && !active && !pending.length}
                hasFollowingTurns={idx < shownTurns.length - 1}
                disclosures={disclosures}
                proposalBusy={proposalBusy}
                proposalError={proposalError}
                onApplyProposal={pid => void actOnProposal(pid, 'apply')}
                onDismissProposal={pid => void actOnProposal(pid, 'dismiss')}
                onReconcileProposal={(pid, outcome) => void reconcileProposal(pid, outcome)}
                onEditMessage={editMessage}
                onRetry={!cloud ? (text => { void send(text, [], { titles: [] }, effectiveMode, conversationModel).finally(() => resync.current()) }) : undefined}
              />
            ))}
          {active && (active.status === 'processing' || active.status === 'pending') && (
            <DailyLiveActivity status={activeStatus} startedAt={activeStartedAt} hasStreamText={!!stream} offline={offline} />
          )}
          {showStream && <OrcaMessageRow hideCopy message={{id:partial.turn,role:'assistant',turnId:partial.turn,
            text:stream,timestamp:0,tools:[]}} streaming />}
          {pending.map(p => <article key={p.client} data-role="user" data-outbox-state={p.accepted ? 'accepted' : 'sending'}>
            <PromptBubble {...p.preview} body={p.text}>
              <StatusDot role="status" tone={p.accepted ? 'wait' : 'accent'} className="delivery">{p.accepted ? '已接收，等待同步' : '发送中'}</StatusDot>
            </PromptBubble>
          </article>)}
        </div>
      </div><DailyTurnNav turns={shownTurns} scrollRef={scrollerRef} columnRef={columnRef} /><OverlayScrollbar scrollRef={scrollerRef} ticks={EMPTY_TICKS} /></div>}
    <div className="daily-dock">
      <div className="daily-dock__inner">
        {reading && !empty && (
          <button type="button" className="daily-latest" aria-label="回到最新消息" title="回到最新消息"
            onClick={() => jumpToLatest(history.reset)}>
            <ArrowDown size={15} strokeWidth={1.8} aria-hidden />
          </button>
        )}
        <OrcaComposer composer={{
          drafts,connected:!offline && ready,transport:api,scope:id,daily:id,turnId:active?.turn_id,
          modeControl: cloud ? undefined : <DailyModePicker value={effectiveMode} onChange={updateMode} disabled={offline} />,
          conversationModelControl: cloud ? undefined : <ModelPicker value={conversationModel} models={modelIds} defaultModel={defaultModel} catalogNotice={catalog.notice} onChange={value => { modelSelectionDirty.current = true; setConversationModel(value) }} disabled={offline} />,
          modePlaceholder: cloud ? undefined : modeMeta.placeholder,
          modeAriaLabel: cloud ? undefined : (effectiveMode === 'codex' ? '输入任务、命令或配置需求' : effectiveMode === 'chat' ? '输入问题' : effectiveMode === 'plan' ? '输入配置规划需求' : '输入配置指令'),
        }}
          working={!!active} onStop={async () => { if (active?.turn_id) await api.stopDaily(id,active.turn_id); resync.current() }}
          onSend={async (text,handles,preview) => {
            try { await send(text,handles,preview,effectiveMode,conversationModel) } finally { resync.current() }
          }}/>
        {cloud && <small>仅用于问答，不会创建任务或读取工作内容</small>}
      </div>
    </div>
  </div>
}

import { requestUuid } from '../../lib/ids'
import { tabState } from '../../lib/prefs'
import { EarlierRows, useHistoryWindow } from '../../ui/HistoryWindow'
import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react'
import { ArrowDown, PanelLeft, Search, SlidersHorizontal, SquarePen, X } from 'lucide-react'
import { SuperAgentMark } from '../../ui/PivotBrandMarks'
import { EMPTY_TICKS, OverlayScrollbar, type ScrollRailTick } from '../../ui/OverlayScrollbar'
import { OverflowText } from '../../ui/overflowCraft'
import { KernelTransport, TransportError } from '../../lib/transport'
import type { MessageDto } from '../../contracts/api'
import type { DailyLiveStatus, DailyMode, Thread } from '../../contracts/daily'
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
import { composerModelView } from '../../features/mission/composerModels'
import { DAILY_MODE_META, DailyModePicker } from './DailyModePicker'
import { DailyLiveActivity, DailyStarterChips } from './DailyConfigCards'
import { DailyTurnView, groupDailyThreads, groupDailyTurns } from './DailyTurnView'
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

  function send(text: string, handles: readonly string[] = [], preview?: PromptPreview, mode?: DailyMode, model?: string | null) {
    const activeMode = mode && mode !== 'chat' ? mode : undefined
    const signature = JSON.stringify([text, handles, activeMode ?? null, model ?? null])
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
    setPending(list => [...list, { thread: id, client, text, preview: reuse ? { titles: preview?.titles ?? [] } : preview }])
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
          await api.ask(id, { client_message_id: client, text, attachments: handles.map(handle => ({ handle })), ...(activeMode ? { mode: activeMode } : {}), ...(model ? { model } : {}) })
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

const THREAD_BATCH = 32
const compact = '(max-width: 767px)'
function watchWidth(notify: () => void) {
  const media = window.matchMedia(compact)
  media.addEventListener('change', notify)
  return () => media.removeEventListener('change', notify)
}

export default function Daily({ dispatch, mission, view }: Partial<ScreenProps> = {}) {
  const mobile = useSyncExternalStore(watchWidth, () => window.matchMedia(compact).matches, () => false)
  const historyRef = useRef<HTMLElement>(null)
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
  const [threadCount, setThreadCount] = useState(THREAD_BATCH)
  const [threadQuery, setThreadQuery] = useState('')
  const selected = threads.find(t => t.id === id)
  const title = selected?.title
  const normalizedQuery = threadQuery.trim().toLowerCase()
  const filteredThreads = normalizedQuery
    ? threads.filter(t => t.title.toLowerCase().includes(normalizedQuery))
    : threads
  const shownThreads = filteredThreads.slice(0, threadCount)
  if (!normalizedQuery && selected && !shownThreads.includes(selected)) shownThreads.push(selected)
  const hiddenThreads = filteredThreads.length - shownThreads.length
  const threadList = <>
    <button type="button" className="p2p-btn daily-new" onClick={() => selectThread(requestUuid())}><SquarePen size={15} aria-hidden /><span>新建对话</span></button>
    {threads.length >= 6 && (
      <label className="daily-search" aria-label="搜索历史对话">
        <Search size={13} aria-hidden />
        <input type="text" value={threadQuery} onChange={event => setThreadQuery(event.target.value)} placeholder="搜索对话…" />
        {threadQuery && (
          <button type="button" className="daily-search__clear" aria-label="清除搜索" onClick={() => setThreadQuery('')}>
            <X size={12} aria-hidden />
          </button>
        )}
      </label>
    )}
    <h2>历史对话</h2>
    {error && <PluginState variant="error" compact title="历史对话读取失败"
      description="请检查连接后重试。" onRetry={reload} retryLabel="重试" />}
    {!error && !threadsReady && <PluginState variant="loading" compact title="正在读取历史对话…" />}
    {!error && threadsReady && !threads.length && <PluginState variant="empty" compact title="还没有历史对话"
      description="开始提问后，对话会保存在这里。" />}
    {!error && threadsReady && threads.length > 0 && !filteredThreads.length && (
      <PluginState variant="empty" presentation="text" className="daily-history__empty" title="未找到匹配的对话" />
    )}
    {!error && threadsReady && groupDailyThreads(shownThreads).map(group => (
      <div key={group.label} className="daily-history__group" data-group-label={group.label} role="group" aria-label={group.label}>
        <h3>{group.label}</h3>
        {group.items.map(t => (
          <button type="button" className="daily-thread" key={t.id} aria-current={t.id===id ? 'page' : undefined}
            onClick={() => selectThread(t.id)}><OverflowText text={t.title} groupId="daily-threads" /></button>
        ))}
      </div>
    ))}
    {!error && threadsReady && hiddenThreads > 0 && <button type="button" className="p2p-btn p2p-btn--ghost daily-more" data-older-threads
      onClick={() => setThreadCount(count => count + THREAD_BATCH)}>查看更多对话（还有 {hiddenThreads} 条）</button>}
  </>
  return <PluginPage split className="daily" aria-label="对话">
    {mobile ? <dialog className="daily-drawer" ref={history} aria-label="历史对话"
      onCancel={event => { event.preventDefault(); closeHistory() }}
      onClick={event => { if (event.target === event.currentTarget) closeHistory() }}>
      <aside className="daily-history">
        <button type="button" className="p2p-btn p2p-btn--ghost p2p-btn--icon daily-dismiss" aria-label="关闭历史对话" onClick={closeHistory}><X size={16} aria-hidden /></button>
        <div>{threadList}</div>
      </aside>
    </dialog> : expanded && <div className="daily-history-host"><aside ref={historyRef} className="daily-history" aria-label="历史对话">{threadList}</aside><OverlayScrollbar scrollRef={historyRef} groupSelector=".daily-history__group" /></div>}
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
  const turnTicks = useMemo<readonly ScrollRailTick[]>(() => {
    if (shownTurns.length < 2) return EMPTY_TICKS
    return shownTurns.flatMap((turn) => {
      if (!turn.user) return []
      const label = turn.user.text.replace(/\s+/g, ' ').trim().slice(0, 48) || '提问'
      const preview = turn.assistant?.text?.replace(/\s+/g, ' ').trim().slice(0, 96)
      const esc = typeof CSS !== 'undefined' && typeof CSS.escape === 'function' ? CSS.escape(turn.id) : turn.id
      return [{
        id: turn.id,
        getElement: () => columnRef.current?.querySelector<HTMLElement>(`[data-daily-turn="${esc}"]`) ?? null,
        kind: 'turn' as const,
        label,
        preview,
        onJump: () => {
          const el = columnRef.current?.querySelector<HTMLElement>(`[data-daily-turn="${esc}"]`)
          el?.scrollIntoView({ behavior: 'smooth', block: 'start' })
        },
      }]
    })
  }, [columnRef, shownTurns])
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
                cloud={cloud}
                isLatest={idx === shownTurns.length - 1 && !active && !pending.length}
                disclosures={disclosures}
                proposalBusy={proposalBusy}
                proposalError={proposalError}
                onApplyProposal={pid => void actOnProposal(pid, 'apply')}
                onDismissProposal={pid => void actOnProposal(pid, 'dismiss')}
                onReconcileProposal={(pid, outcome) => void reconcileProposal(pid, outcome)}
                onReedit={text => drafts.update(id, { text })}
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
      </div><OverlayScrollbar scrollRef={scrollerRef} ticks={turnTicks} /></div>}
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

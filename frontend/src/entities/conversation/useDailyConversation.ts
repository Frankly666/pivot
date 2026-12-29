import { useCallback, useEffect, useReducer, useRef, useState } from 'react'
import type { MessageDto } from '../../contracts/api'
import type { DailyLiveStatus, DailyMode } from '../../contracts/daily'
import type { ScreenProps } from '../../registry/types'
import type { KernelTransport, TransportError } from '../../lib/transport'
import { requestUuid } from '../../lib/ids'
import { isRestrictedCloud } from '../../lib/cloud'
import { tabState } from '../../lib/prefs'
import { extractAttachments } from '../../ui/attachmentPreview'
import type { PromptPreview } from '../../features/mission/PromptBubble'
import {
  abandonDailyPending, clearConfirmedPending, dailyPendingThreadPrefix, listDailyPending,
  removeDailyPending, verifyDailyPending, writeDailyPending, type DailyPendingRecord,
} from '../../plugins/daily/pendingSends'
import { createSerialScopeQueue, useBackoffReconcile } from './conversationQueue'
import { conversationReducer } from './conversationReducer'
import { DAILY_MODE_KEY, readThreadMode } from './useDailyThreads'
import type { ConversationSessionState } from './conversationTypes'

export interface DailyPending {
  readonly thread: string
  readonly client: string
  readonly text: string
  readonly preview?: PromptPreview
  readonly accepted?: boolean
}

type ReconcileResult = 'found' | 'absent' | 'unavailable'

function definiteClientError(error: unknown) {
  return error instanceof Error && 'status' in error && (error as TransportError).status >= 400
    && (error as TransportError).status < 500 && (error as TransportError).status !== 408
}

function conflictError(error: unknown) {
  return error instanceof Error && 'status' in error && (error as TransportError).status === 409
}

function retryKey(thread: string, signature: string) { return `${thread}\u0000${signature}` }
function flightKey(thread: string, client: string) { return `${thread}\u0000${client}` }

export function useDailyOutbox(id: string, transport: KernelTransport) {
  const [pending, setPending] = useState<DailyPending[]>([])
  const [markersByThread, setMarkersByThread] = useState<Record<string, DailyPendingRecord[]>>(() => ({ [id]: listDailyPending(id) }))
  const inFlight = useRef(new Set<string>())
  const queue = useRef(createSerialScopeQueue())
  const retries = useRef(new Map<string, { signature: string; id: string; reconcile: boolean }>())
  const refreshThreadMarkers = useCallback((thread: string) => setMarkersByThread(value => ({ ...value, [thread]: listDailyPending(thread) })), [])
  const refreshMarkers = useCallback(() => refreshThreadMarkers(id), [id, refreshThreadMarkers])
  useEffect(() => { refreshMarkers() }, [id, refreshMarkers])
  const markAccepted = useCallback((client: string) => {
    setPending(list => list.map(item => item.thread === id && item.client === client ? { ...item, accepted: true } : item))
  }, [id])
  const confirm = useCallback((messages: readonly MessageDto[]) => {
    const users = new Set(messages.filter(row => row.role === 'user' && row.client_message_id).map(row => row.client_message_id))
    if (users.size) {
      for (const client of users) inFlight.current.delete(flightKey(id, client))
      clearConfirmedPending(id, messages)
      setPending(list => list.filter(item => item.thread !== id || !users.has(item.client)))
    }
    refreshThreadMarkers(id)
  }, [id, refreshThreadMarkers])
  const reconcile = useCallback(async (client: string): Promise<ReconcileResult> => {
    try {
      const messages = await transport.conversation(id)
      return messages.some(row => row.role === 'user' && row.client_message_id === client) ? 'found' : 'absent'
    } catch { return 'unavailable' }
  }, [id, transport])
  const settle = useCallback((client: string) => {
    removeDailyPending(id, client)
    if (inFlight.current.has(flightKey(id, client))) markAccepted(client)
    refreshThreadMarkers(id)
  }, [id, markAccepted, refreshThreadMarkers])
  const dropPending = useCallback((client: string) => {
    setPending(list => list.filter(item => !(item.thread === id && item.client === client)))
    refreshThreadMarkers(id)
  }, [id, refreshThreadMarkers])
  const handleFailure = useCallback(async (error: unknown, client: string, signature: string) => {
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
      retries.current.set(key, { signature, id: client, reconcile: false })
      dropPending(client)
      throw error
    }
    const result = await reconcile(client)
    if (result === 'found') { settle(client); return }
    if (!inFlight.current.has(flight)) return
    retries.current.set(key, { signature, id: client, reconcile: true })
    dropPending(client)
    throw error
  }, [dropPending, id, reconcile, settle])
  const send = useCallback((text: string, handles: readonly string[] = [], preview?: PromptPreview, mode?: DailyMode,
    model?: string | null, replaceFromMessageId?: string) => {
    const activeMode = mode && mode !== 'chat' ? mode : undefined
    const signature = JSON.stringify([text, handles, activeMode ?? null, model ?? null, replaceFromMessageId ?? null])
    const key = retryKey(id, signature)
    const retry = retries.current.get(key)
    const reuse = retry?.signature === signature
    const reconcileFirst = reuse && !!retry?.reconcile
    const client = reuse ? retry.id : requestUuid()
    const at = Date.now()
    const marker = writeDailyPending(id, client, at)
    if (!marker.ok) return Promise.reject(new Error(marker.error))
    retries.current.delete(key)
    const flight = flightKey(id, client)
    inFlight.current.add(flight)
    setPending(list => [...list, { thread: id, client, text, preview: reuse ? { titles: preview?.titles ?? [], attachments: preview?.attachments } : preview }])
    refreshThreadMarkers(id)
    return queue.current.enqueue(id, async () => {
      try {
        if (reconcileFirst && await reconcile(client) === 'found') { settle(client); return }
        const verified = verifyDailyPending(id, client, at)
        if (!verified.ok) {
          if (retry && !retries.current.has(key)) retries.current.set(key, retry)
          dropPending(client)
          throw new Error(verified.error)
        }
        try {
          await transport.ask(id, { client_message_id: client, text, attachments: handles.map(handle => ({ handle })),
            ...(activeMode ? { mode: activeMode } : {}), ...(model ? { model } : {}),
            ...(replaceFromMessageId ? { replace_from_message_id: replaceFromMessageId } : {}) })
          if (inFlight.current.has(flight)) markAccepted(client)
        } catch (error) {
          if (inFlight.current.has(flight)) await handleFailure(error, client, signature)
        }
      } finally { inFlight.current.delete(flight) }
    }, client)
  }, [dropPending, handleFailure, id, markAccepted, reconcile, refreshThreadMarkers, settle, transport])
  const visible = pending.filter(item => item.thread === id)
  const activeClients = new Set(visible.map(item => item.client))
  return {
    pending: visible,
    recovered: (markersByThread[id] ?? []).filter(marker => !activeClients.has(marker.client)),
    send,
    confirm,
    refreshMarkers,
  }
}

export interface DailyConversationOptions {
  readonly id: string
  readonly transport: KernelTransport
  readonly reload: () => void
  readonly dispatch?: ScreenProps['dispatch']
  readonly settings?: ScreenProps['view']['settings']
  readonly autoConfig?: { readonly threadId: string; readonly seed: string; readonly mode?: DailyMode; readonly revision: number }
}

export function useDailyConversation({ id, transport, reload, dispatch, settings, autoConfig }: DailyConversationOptions) {
  const cloud = isRestrictedCloud()
  const { pending, recovered, send, confirm, refreshMarkers } = useDailyOutbox(id, transport)
  const [mode, setMode] = useState<DailyMode>(() => cloud ? 'chat' : readThreadMode(id))
  const effectiveMode: DailyMode = cloud ? 'chat' : mode
  const initialSession: ConversationSessionState = {
    scope: { kind: 'daily', threadId: id }, messages: [], outbox: [], stream: null, liveStatus: null, offline: false,
    activeTurnId: null, activeTurnStatus: null, lastTurnStatus: null,
  }
  const [engine, reduce] = useReducer(conversationReducer, initialSession)
  const rows = engine.messages
  const [liveStatus, setLiveStatus] = useState<DailyLiveStatus | null>(null)
  const [offline, disconnect] = useState(false)
  const [ready, setReady] = useState(false)
  const [revision, refresh] = useState(0)
  const resync = useRef<() => Promise<void>>(async () => {})
  const sentAutoRev = useRef(0)
  const [proposalBusy, setProposalBusy] = useState<Record<string, boolean>>({})
  const [proposalError, setProposalError] = useState<Record<string, string>>({})
  const [conversationModel, setConversationModel] = useState<string | null>(null)
  const [abandonKeys, setAbandonKeys] = useState<readonly string[] | null>(null)
  const active = rows.find(row => row.role === 'user' && ['processing', 'pending'].includes(row.status))
  const waiting = pending.some(item => item.accepted)
  const stream = active?.turn_id === engine.stream?.turnId ? engine.stream?.text ?? '' : ''
  const activeStatus = active?.turn_id && liveStatus?.turn_id === active.turn_id ? liveStatus : null
  const hasTranscript = rows.length > 0 || pending.length > 0 || recovered.length > 0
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
        const messages = await transport.conversation(id, abort.signal)
        if (!alive || seq !== sequence) return
        confirm(messages)
        reduce({ type: 'RESET', state: { messages } })
        setReady(true)
        disconnect(false)
        setLiveStatus(current => current && messages.some(row => row.role === 'user' && row.turn_id === current.turn_id
          && ['processing', 'pending'].includes(row.status)) ? current : null)
        if (messages.length) reload()
      } catch {
        if (alive && seq === sequence && (!abort.signal.aborted || timedOut)) disconnect(true)
      } finally {
        window.clearTimeout(timeout)
        inFlight.delete(abort)
      }
    }
    resync.current = sync
    void sync()
    const close = transport.followDaily(
      id,
      () => { void sync() },
      (turn, text) => reduce({ type: 'STREAM_DELTA', turnId: turn, text }),
      () => disconnect(true),
      status => setLiveStatus(status),
    )
    return () => {
      alive = false
      for (const controller of inFlight) controller.abort()
      inFlight.clear()
      close()
    }
  }, [confirm, id, reload, revision, transport])
  useBackoffReconcile(Boolean(active || waiting || recovered.length), signal => {
    if (!signal.aborted) return resync.current()
  }, 5000, 5000, id)
  useEffect(() => {
    const prefix = dailyPendingThreadPrefix(id)
    if (!prefix) return
    const onStorage = (event: StorageEvent) => {
      if (event.key !== null && !event.key.startsWith(prefix)) return
      refreshMarkers()
      void resync.current()
    }
    window.addEventListener('storage', onStorage)
    return () => window.removeEventListener('storage', onStorage)
  }, [id, refreshMarkers])
  useEffect(() => {
    if (!autoConfig || !ready || offline || cloud || hasTranscript || sentAutoRev.current === autoConfig.revision) return
    sentAutoRev.current = autoConfig.revision
    const targetMode = autoConfig.mode ?? 'codex'
    tabState.setItem(DAILY_MODE_KEY + id, targetMode)
    setMode(targetMode)
    void send(autoConfig.seed, [], { titles: [] }, targetMode, conversationModel).finally(() => resync.current())
  }, [autoConfig, cloud, conversationModel, hasTranscript, id, offline, ready, send])
  const actOnProposal = useCallback(async (proposalId: string, action: 'apply' | 'dismiss') => {
    setProposalBusy(value => ({ ...value, [proposalId]: true }))
    try {
      const result = action === 'apply' ? await transport.applyDailyProposal(id, proposalId) : await transport.dismissDailyProposal(id, proposalId)
      if (action === 'apply' && result.action === 'setup_local_worker') {
        const workers = await transport.fetchWorkers().catch(() => null)
        if (workers) dispatch?.observeWorkers?.(workers)
      } else if (action === 'apply' && (result.action === 'set_main_model' || result.action === 'set_runtime_paused')) {
        void dispatch?.refreshModels?.().catch(() => undefined)
      }
      await resync.current()
    } catch (error) {
      setProposalError(value => ({ ...value, [proposalId]: error instanceof Error ? error.message : '操作失败，请重试' }))
      await resync.current()
    } finally { setProposalBusy(value => ({ ...value, [proposalId]: false })) }
  }, [dispatch, id, transport])
  const reconcileProposal = useCallback(async (proposalId: string, outcome: 'confirmed_applied' | 'confirmed_not_applied') => {
    setProposalBusy(value => ({ ...value, [proposalId]: true }))
    try { await transport.reconcileDailyProposal(id, proposalId, outcome); await resync.current() }
    catch (error) { setProposalError(value => ({ ...value, [proposalId]: error instanceof Error ? error.message : '核对操作失败，请重试' })); await resync.current() }
    finally { setProposalBusy(value => ({ ...value, [proposalId]: false })) }
  }, [id, transport])
  const editMessage = useCallback(async (target: MessageDto, nextText: string, keptHandles: readonly string[]) => {
    const kept = extractAttachments(target, id).filter(item => keptHandles.includes(item.handle))
    if (!cloud) {
      const index = rows.findIndex(row => row.id === target.id)
      if (index >= 0) reduce({ type: 'RESET', state: { messages: rows.slice(0, index) } })
      reduce({ type: 'STREAM_DELTA', turnId: '', text: '' })
      setLiveStatus(null)
    }
    try { await send(nextText, cloud ? [] : keptHandles, { titles: kept.map(item => item.title), attachments: kept }, effectiveMode, conversationModel, cloud ? undefined : target.id) }
    finally { void resync.current() }
  }, [cloud, conversationModel, effectiveMode, id, rows, send])
  const abandonTargets = abandonKeys?.filter(key => recovered.some(record => record.key === key)) ?? null
  return {
    cloud, pending, recovered, send, refreshMarkers, rows, active, stream, activeStatus, liveStatus, offline, ready,
    hasTranscript, mode, setMode, conversationModel, setConversationModel, proposalBusy, proposalError,
    actOnProposal, reconcileProposal, editMessage, resync, refresh: () => refresh(value => value + 1),
    abandonTargets, abandonCount: abandonTargets?.length ?? 0, confirmingAbandon: Boolean(abandonKeys && abandonTargets?.length),
    setAbandonKeys, confirmAbandon: () => { if (abandonTargets?.length) abandonDailyPending(id, abandonTargets); setAbandonKeys(null); refreshMarkers() },
    retry: () => refresh(value => value + 1),
    effectiveMode,
    modelCatalog: settings,
  }
}

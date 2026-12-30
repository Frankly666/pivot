/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-lib__store.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:927 (data-act="wb-save")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
/** Pure 6-SSE-event reducer store (02 §3.8, 03 §6.2). */

import type { GateDto, MessageDto, PluginCatalogDto, SettingsDto, SseEventKind, WorkItemDto, WorkerNodeDto } from '../contracts/api'

import { deliveryRank, unsettled } from './messageDelivery'

export interface ConsoleState {
  /** Snapshot scope; never derive ownership from the first visible card. */
  readonly sessionId?: string
  readonly snapshotRevision?: number
  /** Before the first successful snapshot only; later attempts keep the last known board. */
  readonly initialSnapshot?: 'loading' | 'failed'
  /** The stream requested a fresh snapshot; old activity is not current. */
  readonly activityResyncing?: boolean
  readonly connected: boolean
  readonly paused: boolean
  readonly activeTurnId: string | null
  readonly activeTurnStatus: 'pending' | 'processing' | null
  readonly dispatchedTurnId: string | null
  readonly lastTurnStatus: { turnId: string; status: MessageDto['status'] } | null
  readonly messages: readonly MessageDto[]
  readonly items: readonly WorkItemDto[]
  readonly gates: readonly GateDto[]
  readonly preferences: Readonly<Record<string, string>>
  readonly workers: readonly WorkerNodeDto[]
  readonly plugins: readonly PluginCatalogDto[]
  readonly settings: SettingsDto | null
  readonly error: string | null
}

export const INITIAL_STATE: ConsoleState = {
  connected: false,
  initialSnapshot: 'loading',
  paused: false,
  activeTurnId: null,
  activeTurnStatus: null,
  dispatchedTurnId: null,
  lastTurnStatus: null,
  messages: [],
  items: [],
  gates: [],
  preferences: {},
  workers: [],
  plugins: [],
  settings: null,
  error: null,
}

export type StoreAction =
  | { type: 'snapshot'; snapshot: Omit<ConsoleState, 'snapshotRevision' | 'initialSnapshot' | 'connected' | 'activeTurnId' | 'activeTurnStatus' | 'dispatchedTurnId' | 'lastTurnStatus' | 'settings' | 'error'> & { active_turn?: { turn_id: string; status: 'pending' | 'processing' } | null }; settings?: SettingsDto }
  | { type: 'workers'; workers: readonly WorkerNodeDto[] }
  | { type: 'plugins'; plugins: readonly PluginCatalogDto[] }
  | { type: 'notice'; error: string }
  | { type: 'configuration'; configuration: SettingsDto }
  | { type: 'preferences'; preferences: Readonly<Record<string, string>> }
  | { type: 'disconnect'; error?: string }
  | { type: 'activity-resync' }
  | { type: 'sse'; kind: SseEventKind; payload: Record<string, unknown> }

/** A `role=reasoning` `message` frame is the kernel's real provider thinking
 * (`turn_id` for a main-brain turn, `task_id` + event `id` for a worker frame),
 * not a stored message. Keeping it in `state.messages` lets the same snapshot /
 * SSE projection feed the dialog; the adapter dedupes it against the assistant's
 * `blocks[0].kind=reasoning` and `TaskEventDto.thinking` so nothing draws twice.
 */
/**
 * SA-62 W0 rework / W-B01: the SSE replay `?after=0` replays OLD task snapshots
 * (live example: `tsk_9d453faa9edf46` state=working at cursors 1/2, while
 * `/user/snapshot` and `/user/tasks/{id}` say failed at a LATER `updated_at`).
 * An SSE `task` upsert is therefore only an authoritative update when it is at
 * least as fresh as the row we already hold. `updated_at` is the kernel's own
 * monotonic stamp for a task row; equal stamps keep the newest payload.
 */
function upsertTask(list: readonly WorkItemDto[], task: WorkItemDto): readonly WorkItemDto[] {
  const idx = list.findIndex((x) => x.id === task.id)
  if (idx === -1) return [task, ...list]
  const current = new Date(list[idx].updated_at).getTime()
  const incoming = new Date(task.updated_at).getTime()
  if (Number.isFinite(current) && Number.isFinite(incoming) && incoming < current) return list
  const next = [...list]
  next[idx] = task
  return next
}

function upsertById<T extends { readonly id: string }>(list: readonly T[], item: T): readonly T[] {
  const idx = list.findIndex((x) => x.id === item.id)
  if (idx === -1) return [item, ...list]
  const next = [...list]
  next[idx] = item
  return next
}

export function reduceConsoleState(state: ConsoleState, action: StoreAction): ConsoleState {
  if (action.type === 'activity-resync') return { ...state, activityResyncing: true }
  if (action.type === 'disconnect') {
    return { ...state, connected: false, initialSnapshot: state.initialSnapshot ? 'failed' : undefined,
      error: action.error ?? null }
  }
  if (action.type === 'workers') return { ...state, workers: action.workers }
  if (action.type === 'plugins') return { ...state, plugins: action.plugins }
  if (action.type === 'notice') return { ...state, error: action.error }
  if (action.type === 'configuration') {
    return { ...state, settings: action.configuration, error: null }
  }
  if (action.type === 'preferences') return { ...state, preferences: action.preferences }
  if (action.type === 'snapshot') {
    const { active_turn, ...snapshot } = action.snapshot
    const prior = new Map(state.messages.filter(m => m.role === 'user').map(m => [m.id, m]))
    const messages = snapshot.messages.map(m => {
      const old = m.role === 'user' && prior.get(m.id)
      return old && old.session_id === m.session_id && deliveryRank(old) > deliveryRank(m) ? old : m
    })
    const activeTurn = active_turn && !messages.some(m => m.role === 'user' &&
      m.turn_id === active_turn.turn_id && !unsettled(m.status)) ? active_turn : null
    return {
      ...state,
      ...snapshot,
      messages,
      sessionId: snapshot.sessionId,
      snapshotRevision: (state.snapshotRevision ?? 0) + 1,
      initialSnapshot: undefined,
      activityResyncing: false,
      activeTurnId: activeTurn?.turn_id ?? null,
      activeTurnStatus: activeTurn?.status ?? null,
      dispatchedTurnId: null,
      lastTurnStatus: null,
      settings: action.settings ?? state.settings,
      connected: true,
      error: null,
    }
  }
  const { kind, payload } = action
  if (kind === 'heartbeat') return { ...state, connected: true, error: null }
  if (kind === 'runtime') return typeof payload.paused === 'boolean' ? { ...state, paused: payload.paused } : state
  if (kind === 'turn') {
    const phase = String(payload.phase ?? '')
    const turnId = String(payload.turn_id ?? '')
    if (phase === 'start' && (state.lastTurnStatus?.turnId === turnId ||
      state.messages.some(m => m.role === 'user' && m.turn_id === turnId && !unsettled(m.status)))) return state
    const setDelivery = (status: MessageDto['status']) => state.messages.map(m =>
      m.role === 'user' && m.turn_id === turnId && unsettled(m.status) ? { ...m, status } : m)
    if (phase === 'start') return { ...state, messages: setDelivery('processing'), activeTurnId: turnId, activeTurnStatus: 'processing', dispatchedTurnId: null }
    const status = String(payload.status ?? '')
    const lastTurnStatus: ConsoleState['lastTurnStatus'] = status === 'done' || status === 'failed' || status === 'aborted' ? { turnId, status } : null
    const messages = lastTurnStatus ? setDelivery(lastTurnStatus.status) : state.messages
    const dispatched = Array.isArray(payload.task_ids) && payload.task_ids.length > 0 ? turnId : null
    if (state.activeTurnId === turnId) return { ...state, messages, activeTurnId: null, activeTurnStatus: null, dispatchedTurnId: dispatched, lastTurnStatus }
    return lastTurnStatus ? { ...state, messages, lastTurnStatus } : state
  }
  if (kind === 'message' && payload.message) {
    const msg = payload.message as MessageDto
    // `role=reasoning` frames carry real provider thinking and a `turn_id`
    // (main brain) or a `task_id` (worker). No thinking text means upstream
    // gave none, so the frame never becomes a row or a placeholder.
    if (msg.role === 'reasoning' && (typeof msg.text !== 'string' || !msg.text.trim()) &&
      !(msg.blocks ?? []).some((block) => block.kind === 'reasoning')) return state
    const idx = state.messages.findIndex((m) => m.id === msg.id)
    if (msg.role === 'user' && unsettled(msg.status) && (
      state.lastTurnStatus?.turnId === msg.turn_id ||
      (idx >= 0 && deliveryRank(state.messages[idx]) > deliveryRank(msg)))) return state
    const messages = idx === -1 ? [...state.messages, msg] : state.messages.map((m, i) => (i === idx ? msg : m))
    return { ...state, messages }
  }
  if (kind === 'task' && payload.task) {
    return { ...state, items: upsertTask(state.items, payload.task as WorkItemDto) }
  }
  if (kind === 'gate' && payload.gate) {
    const g = payload.gate as GateDto
    const gates = g.state === 'open' ? upsertById(state.gates, g) : state.gates.filter((x) => x.id !== g.id)
    return { ...state, gates }
  }
  return state
}

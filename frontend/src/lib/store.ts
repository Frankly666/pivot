/** Pure 6-SSE-event reducer store (02 §3.8, 03 §6.2). */

import type { GateDto, MessageDto, PluginCatalogDto, SettingsDto, SseEventKind, WorkItemDto, WorkerNodeDto } from '../contracts/api'

export interface ConsoleState {
  readonly connected: boolean
  readonly paused: boolean
  readonly activeTurnId: string | null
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
  paused: false,
  activeTurnId: null,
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
  | { type: 'snapshot'; snapshot: Omit<ConsoleState, 'connected' | 'activeTurnId' | 'settings' | 'error'>; settings?: SettingsDto }
  | { type: 'disconnect'; error?: string }
  | { type: 'sse'; kind: SseEventKind; payload: Record<string, unknown> }

function upsertById<T extends { readonly id: string }>(list: readonly T[], item: T): readonly T[] {
  const idx = list.findIndex((x) => x.id === item.id)
  if (idx === -1) return [item, ...list]
  const next = [...list]
  next[idx] = item
  return next
}

export function reduceConsoleState(state: ConsoleState, action: StoreAction): ConsoleState {
  if (action.type === 'disconnect') {
    return { ...state, connected: false, error: action.error ?? null }
  }
  if (action.type === 'snapshot') {
    return {
      ...state,
      ...action.snapshot,
      settings: action.settings ?? state.settings,
      connected: true,
      error: null,
    }
  }
  const { kind, payload } = action
  if (kind === 'heartbeat') return { ...state, connected: true, error: null }
  if (kind === 'runtime') return { ...state, paused: Boolean(payload.paused) }
  if (kind === 'turn') {
    const phase = String(payload.phase ?? '')
    return { ...state, activeTurnId: phase === 'start' ? String(payload.turn_id ?? '') : null }
  }
  if (kind === 'message' && payload.message) {
    const msg = payload.message as MessageDto
    const idx = state.messages.findIndex((m) => m.id === msg.id)
    const messages = idx === -1 ? [...state.messages, msg] : state.messages.map((m, i) => (i === idx ? msg : m))
    return { ...state, messages }
  }
  if (kind === 'task' && payload.task) {
    return { ...state, items: upsertById(state.items, payload.task as WorkItemDto) }
  }
  if (kind === 'gate' && payload.gate) {
    const g = payload.gate as GateDto
    const gates = g.state === 'open' ? upsertById(state.gates, g) : state.gates.filter((x) => x.id !== g.id)
    return { ...state, gates }
  }
  return state
}

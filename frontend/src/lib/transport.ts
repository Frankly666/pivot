/** Sole network boundary in frontend/src (F1 enforced by check_shape.py). */

import type { DecisionChoice, SettingsDto, SnapshotDto, WorkItemDto } from '../contracts/api'

declare const __PIVOT_API_BASE__: string | undefined

export function resolveApiBase(): string {
  const envBase = (import.meta.env?.VITE_PIVOT_API_BASE as string | undefined) || ''
  if (envBase) return envBase.replace(/\/$/, '')
  if (typeof __PIVOT_API_BASE__ !== 'undefined' && __PIVOT_API_BASE__) return __PIVOT_API_BASE__
  return '/api/v1'
}

export interface StreamHandlers {
  readonly onMessage: (msg: Record<string, unknown>) => void
  readonly onWorkItem: (item: WorkItemDto) => void
  readonly onGate: (gate: Record<string, unknown>) => void
  readonly onTurn: (turn: Record<string, unknown>) => void
  readonly onRuntime: (rt: Record<string, unknown>) => void
  readonly onHeartbeat: () => void
  readonly onDisconnect: () => void
}

export class KernelTransport {
  readonly base: string
  constructor(base = resolveApiBase()) {
    this.base = base
  }

  private async req<T>(path: string, init?: RequestInit): Promise<T> {
    const res = await fetch(`${this.base}${path}`, {
      headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) },
      ...init,
    })
    if (!res.ok) throw new Error(`HTTP ${res.status}`)
    return (await res.json()) as T
  }

  fetchSnapshot(): Promise<SnapshotDto> {
    return this.req<SnapshotDto>('/user/snapshot')
  }

  fetchSettings(): Promise<SettingsDto> {
    return this.req<SettingsDto>('/user/settings')
  }

  sendMessage(clientMessageId: string, text: string, taskRef?: string): Promise<{ message_id: string }> {
    return this.req('/user/messages', {
      method: 'POST',
      body: JSON.stringify({ client_message_id: clientMessageId, text, task_ref: taskRef ?? null }),
    })
  }

  resolveGate(gateId: string, decisionId: string, decision: DecisionChoice, text?: string): Promise<unknown> {
    return this.req(`/user/gates/${gateId}/resolve`, {
      method: 'POST',
      body: JSON.stringify({ decision_id: decisionId, decision, text: text ?? null }),
    })
  }

  cancelWorkItem(id: string, commandId: string): Promise<unknown> {
    return this.req(`/user/tasks/${id}/cancel`, { method: 'POST', headers: { 'X-Command-Id': commandId } })
  }

  setPaused(paused: boolean, commandId: string): Promise<SettingsDto> {
    return this.req<SettingsDto>('/user/settings', {
      method: 'PUT',
      headers: { 'X-Command-Id': commandId },
      body: JSON.stringify({ paused }),
    })
  }

  saveUiSetting(key: string, value: unknown): Promise<SettingsDto> {
    return this.req<SettingsDto>('/user/settings', {
      method: 'PUT',
      body: JSON.stringify({ ui_schema: { [key]: value } }),
    })
  }

  savePreference(key: string, value: string | null): Promise<Record<string, string>> {
    return this.req('/user/preferences', { method: 'PUT', body: JSON.stringify({ [key]: value }) })
  }

  toggleWorker(id: string, paused: boolean): Promise<unknown> {
    return this.req(`/user/workers/${id}/${paused ? 'pause' : 'resume'}`, { method: 'POST' })
  }

  openStream(handlers: StreamHandlers): () => void {
    const es = new EventSource(`${this.base}/user/stream?after=0`)
    es.addEventListener('message', (e) => handlers.onMessage(JSON.parse((e as MessageEvent).data)))
    es.addEventListener('task', (e) => {
      const payload = JSON.parse((e as MessageEvent).data)
      if (payload.task) handlers.onWorkItem(payload.task)
    })
    es.addEventListener('gate', (e) => handlers.onGate(JSON.parse((e as MessageEvent).data)))
    es.addEventListener('turn', (e) => handlers.onTurn(JSON.parse((e as MessageEvent).data)))
    es.addEventListener('runtime', (e) => handlers.onRuntime(JSON.parse((e as MessageEvent).data)))
    es.addEventListener('heartbeat', () => handlers.onHeartbeat())
    es.onerror = () => {
      es.close()
      handlers.onDisconnect()
    }
    return () => es.close()
  }
}

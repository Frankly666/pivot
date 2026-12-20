/** Ephemeral per-turn live status (connecting / thinking / tool steps / responding).
 * Stored outside the replay buffer and ConsoleState so rapid updates never re-render the board. */

export type TurnStepKind = 'search' | 'read' | 'find' | 'command' | 'plan' | 'dispatch' | 'think'
export type TurnStepStatus = 'running' | 'done' | 'error'
export type TurnLivePhase = 'connecting' | 'thinking' | 'tool_running' | 'responding' | 'retrying' | 'done'

export interface TurnStatusStep {
  readonly id: string
  readonly tool: string
  readonly kind: TurnStepKind
  readonly label: string
  readonly status: TurnStepStatus
  readonly duration_ms?: number
}

export interface TurnLiveStatus {
  readonly turnId: string
  readonly taskId: string | null
  readonly phase: TurnLivePhase
  readonly label: string
  readonly steps: readonly TurnStatusStep[]
  readonly thinking?: string
  readonly thinkingDurationMs?: number
  readonly startedAt: number
  readonly updatedAt: number
  readonly endedAt?: number
}

export interface TurnStatusView {
  readonly get: (turnId: string | null | undefined) => TurnLiveStatus | null
  readonly getActiveForTask: (taskId: string | null | undefined) => TurnLiveStatus | null
  readonly subscribe: (notify: () => void) => () => void
}

const MAX_ENTRIES = 64
const VALID_PHASES = new Set<string>(['connecting', 'thinking', 'tool_running', 'responding', 'retrying', 'done'])
const VALID_KINDS = new Set<string>(['search', 'read', 'find', 'command', 'plan', 'dispatch', 'think'])
const VALID_STATUSES = new Set<string>(['running', 'done', 'error'])

function parseStep(raw: unknown): TurnStatusStep | null {
  if (!raw || typeof raw !== 'object') return null
  const item = raw as Record<string, unknown>
  if (typeof item.id !== 'string' || typeof item.label !== 'string' || !item.label.trim()) return null
  const kind = typeof item.kind === 'string' && VALID_KINDS.has(item.kind) ? item.kind as TurnStepKind : 'command'
  const status = typeof item.status === 'string' && VALID_STATUSES.has(item.status) ? item.status as TurnStepStatus : 'running'
  const duration = typeof item.duration_ms === 'number' && Number.isFinite(item.duration_ms) && item.duration_ms >= 0
    ? Math.round(item.duration_ms) : undefined
  return {
    id: item.id,
    tool: typeof item.tool === 'string' ? item.tool : '',
    kind,
    label: item.label.slice(0, 160),
    status,
    duration_ms: duration,
  }
}

export class TurnStatusState {
  private readonly entries = new Map<string, TurnLiveStatus>()
  private readonly listeners = new Set<() => void>()

  readonly view: TurnStatusView = {
    get: (turnId) => (turnId ? this.entries.get(turnId) ?? null : null),
    getActiveForTask: (taskId) => {
      if (!taskId) return null
      let latest: TurnLiveStatus | null = null
      for (const item of this.entries.values()) {
        if (item.taskId === taskId && item.phase !== 'done') {
          if (!latest || item.updatedAt >= latest.updatedAt) latest = item
        }
      }
      return latest
    },
    subscribe: (notify) => {
      this.listeners.add(notify)
      return () => { this.listeners.delete(notify) }
    },
  }

  private notify() {
    this.listeners.forEach(listener => listener())
  }

  receive(raw: unknown): boolean {
    if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return false
    const data = raw as Record<string, unknown>
    const turnId = data.turn_id
    const phase = data.phase
    const label = data.label
    if (typeof turnId !== 'string' || !turnId || typeof phase !== 'string' || !VALID_PHASES.has(phase)
      || typeof label !== 'string' || !label.trim()) return false
    const now = Date.now()
    const prev = this.entries.get(turnId)
    const steps = Array.isArray(data.steps)
      ? data.steps.map(parseStep).filter((s): s is TurnStatusStep => s !== null).slice(0, 40)
      : prev?.steps ?? []
    const taskId = typeof data.task_id === 'string' && data.task_id ? data.task_id : prev?.taskId ?? null
    const thinking = typeof data.thinking === 'string' && data.thinking.trim()
      ? data.thinking.slice(-280) : prev?.thinking
    const thinkingDurationMs = typeof data.thinking_duration_ms === 'number' && Number.isFinite(data.thinking_duration_ms)
      ? data.thinking_duration_ms : prev?.thinkingDurationMs
    this.entries.set(turnId, {
      turnId,
      taskId,
      phase: phase as TurnLivePhase,
      label: label.slice(0, 120),
      steps,
      thinking,
      thinkingDurationMs,
      startedAt: prev?.startedAt ?? now,
      updatedAt: now,
    })
    while (this.entries.size > MAX_ENTRIES) {
      const oldest = this.entries.keys().next().value
      if (oldest === undefined) break
      this.entries.delete(oldest)
    }
    this.notify()
    return true
  }

  finish(turnId: unknown): void {
    if (typeof turnId !== 'string' || !turnId) return
    const prev = this.entries.get(turnId)
    if (!prev || prev.phase === 'done') return
    const now = Date.now()
    this.entries.set(turnId, {
      ...prev,
      phase: 'done',
      endedAt: now,
      updatedAt: now,
      steps: prev.steps.map(step => step.status === 'running' ? { ...step, status: 'done' } : step),
    })
    this.notify()
  }

  clear(): void {
    let changed = false
    for (const [id, entry] of this.entries) {
      if (entry.phase !== 'done') {
        this.entries.delete(id)
        changed = true
      }
    }
    if (changed) this.notify()
  }
}

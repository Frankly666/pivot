/** Ephemeral facts from the existing authenticated Work SSE connection only. */
const TURN = /^trn_[a-f0-9]{16}$/
const ACTIVITY = /^[a-f0-9]{32}$/
const MAX_OPEN = 64
const MAX_RETIRED = 128
export const WORK_LOOKUP_HINT_TTL_MS = 8_000

export interface WorkLookupActivityView {
  readonly has: (turnId: string | null) => boolean
  readonly subscribe: (turnId: string, notify: () => void) => () => void
}

type OpenLookup = { turnId: string; expires: number; timer: ReturnType<typeof setTimeout> }

export class TurnLookupActivityState {
  private readonly open = new Map<string, OpenLookup>()
  private readonly ended = new Set<string>()
  private readonly retired = new Set<string>()
  private readonly listeners = new Set<() => void>()

  constructor(
    private readonly ttlMs = WORK_LOOKUP_HINT_TTL_MS,
    private readonly now = () => performance.now(),
  ) {}

  /** Narrow view of this stream; unmount retires the observed turn's old hint. */
  readonly view: WorkLookupActivityView = {
    has: (turnId) => this.has(turnId),
    subscribe: (turnId, notify) => {
      this.listeners.add(notify)
      return () => {
        this.listeners.delete(notify)
        this.dismiss(turnId)
      }
    },
  }

  has(turnId: string | null): boolean {
    if (turnId === null) return false
    const now = this.now()
    return [...this.open.values()].some(item => item.turnId === turnId && now < item.expires)
  }

  private notify() {
    this.listeners.forEach(listener => listener())
  }

  private remember(list: Set<string>, key: string) {
    list.add(key)
    if (list.size > MAX_RETIRED) {
      const oldest = list.values().next().value
      if (oldest !== undefined) list.delete(oldest)
    }
  }

  private remove(id: string): boolean {
    const item = this.open.get(id)
    if (!item) return false
    clearTimeout(item.timer)
    this.open.delete(id)
    this.remember(this.retired, id)
    return true
  }

  /** Rejected/unknown frames do not create an activity or mutate the SSE cursor. */
  receive(raw: unknown): boolean {
    if (raw === null || typeof raw !== 'object' || Array.isArray(raw)) return false
    const { kind, phase, turn_id, activity_id, channel, session_id } = raw as Record<string, unknown>
    if (kind !== 'lookup' || channel !== 'web' || session_id !== 'user:primary'
      || typeof turn_id !== 'string' || !TURN.test(turn_id)
      || typeof activity_id !== 'string' || !ACTIVITY.test(activity_id)) return false
    if (phase === 'begin') {
      if (!this.ended.has(turn_id) && !this.retired.has(activity_id)
        && !this.open.has(activity_id) && this.open.size < MAX_OPEN) {
        const expires = this.now() + this.ttlMs
        const timer = setTimeout(() => {
          // Losing proof or reaching its visibility limit is not completion.
          if (this.remove(activity_id)) this.notify()
        }, this.ttlMs)
        this.open.set(activity_id, { turnId: turn_id, expires, timer })
        this.notify()
      }
    } else if (phase === 'done' || phase === 'failed') {
      if (this.open.get(activity_id)?.turnId === turn_id && this.remove(activity_id)) this.notify()
    } else {
      return false
    }
    return true
  }

  /** A new actual claim of this turn or a closing view retires active old IDs. */
  dismiss(turnId: unknown) {
    let changed = false
    for (const [id, item] of this.open) {
      if (item.turnId === turnId) changed = this.remove(id) || changed
    }
    if (changed) this.notify()
  }

  finish(turnId: unknown) {
    if (typeof turnId !== 'string' || !TURN.test(turnId)) return
    this.remember(this.ended, turnId)
    this.dismiss(turnId)
  }

  clear() {
    this.ended.clear()
    this.retired.clear()
    if (!this.open.size) return
    for (const item of this.open.values()) clearTimeout(item.timer)
    this.open.clear()
    this.notify()
  }
}

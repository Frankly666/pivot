/** Ephemeral facts from the existing authenticated Work SSE connection only. */
const TURN = /^trn_[a-f0-9]{16}$/
const ACTIVITY = /^[a-f0-9]{32}$/
const MAX_OPEN = 64

export class TurnLookupActivityState {
  private readonly open = new Map<string, string>()
  private readonly ended = new Set<string>()
  private readonly listeners = new Set<() => void>()

  readonly subscribe = (listener: () => void) => {
    this.listeners.add(listener)
    return () => { this.listeners.delete(listener) }
  }

  has(turnId: string | null): boolean {
    return turnId !== null && [...this.open.values()].includes(turnId)
  }

  private notify() {
    this.listeners.forEach(listener => listener())
  }

  /** Rejected/unknown frames do not create an activity or mutate the SSE cursor. */
  receive(raw: unknown): boolean {
    if (raw === null || typeof raw !== 'object' || Array.isArray(raw)) return false
    const { kind, phase, turn_id, activity_id, channel, session_id } = raw as Record<string, unknown>
    if (kind !== 'lookup' || channel !== 'web' || session_id !== 'user:primary'
      || typeof turn_id !== 'string' || !TURN.test(turn_id)
      || typeof activity_id !== 'string' || !ACTIVITY.test(activity_id)) return false
    if (phase === 'begin') {
      if (!this.ended.has(turn_id) && !this.open.has(activity_id) && this.open.size < MAX_OPEN) {
        this.open.set(activity_id, turn_id)
        this.notify()
      }
    } else if (phase === 'done' || phase === 'failed') {
      if (this.open.get(activity_id) === turn_id) {
        this.open.delete(activity_id)
        this.notify()
      }
    } else {
      return false
    }
    return true
  }

  finish(turnId: unknown) {
    if (typeof turnId !== 'string' || !TURN.test(turnId)) return
    this.ended.add(turnId)
    if (this.ended.size > MAX_OPEN) {
      const oldest = this.ended.values().next().value
      if (oldest !== undefined) this.ended.delete(oldest)
    }
    let changed = false
    for (const [id, turn] of this.open) {
      if (turn === turnId) changed = this.open.delete(id) || changed
    }
    if (changed) this.notify()
  }

  clear() {
    this.ended.clear()
    if (!this.open.size) return
    this.open.clear()
    this.notify()
  }
}

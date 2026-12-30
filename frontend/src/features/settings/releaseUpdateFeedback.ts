export { acceptReleaseView, FINDING, offlineRelease, parseReleaseView, railUpdateEntry, reserveReleaseReload, updateFeedback, updateToken, updating } from './releaseUpdateCopy'
export type { Confirmation, Operation, Phase, RailUpdateEntry, ReleaseUi, View } from './releaseUpdateCopy'
import { acceptReleaseView, offlineRelease } from './releaseUpdateCopy'
import type { Confirmation, ReleaseUi, View } from './releaseUpdateCopy'

export type ReleaseTimer = ReturnType<typeof setTimeout>
export type ReleaseTimers = { set: (fire: () => void, delay: number) => ReleaseTimer; clear: (timer: ReleaseTimer) => void }
const systemTimers: ReleaseTimers = { set: (fire, delay) => setTimeout(fire, delay), clear: timer => clearTimeout(timer) }
const READ_TIMEOUT = 4_000
const ACTION_TIMEOUT = 7_000
const PROOF_TTL = 12_000

function releaseRequestFence() {
  let generation = 0, reading: number | null = null, pending: number | null = null
  return {
    read: () => { if (pending !== null || reading !== null) return null; reading = ++generation; return reading },
    action: () => { if (pending !== null) return null; reading = null; pending = ++generation; return pending },
    current: (ticket: number) => ticket === generation,
    finishRead: (ticket: number) => { if (reading !== ticket) return false; reading = null; return true },
    finish: (ticket: number) => { if (pending !== ticket) return false; pending = null; return true },
    invalidate: () => { ++generation; reading = null; pending = null },
  }
}

export async function boundedReleaseRequest<T>(request: (signal: AbortSignal) => Promise<T>, limit: number, timers: ReleaseTimers = systemTimers): Promise<T> {
  const controller = new AbortController()
  let timer: ReleaseTimer | undefined
  const expired = new Promise<never>((_, reject) => { timer = timers.set(() => { controller.abort(); reject(new Error('release request timed out')) }, limit) })
  try { return await Promise.race([Promise.resolve().then(() => request(controller.signal)), expired]) }
  finally { if (timer !== undefined) timers.clear(timer) }
}

type PageSnapshot = ReleaseUi & { checking: boolean; notice: string; confirmationOwner: string | null }
const initialPage: PageSnapshot = {
  view: null, available: false, confirmation: null, checking: false, notice: '', confirmationOwner: null,
}

export function createReleasePage(readStatus: (signal: AbortSignal) => Promise<View>,
                                  timers: ReleaseTimers = systemTimers, now = () => performance.now(), wallNow = Date.now) {
  const fence = releaseRequestFence()
  const listeners = new Set<() => void>()
  let state = initialPage
  let proofUntil = 0
  let expiry: ReleaseTimer | undefined

  function publish(value: PageSnapshot) {
    state = value
    listeners.forEach(listener => listener())
  }

  function loseProof(changes: Partial<PageSnapshot> = {}) {
    if (expiry !== undefined) timers.clear(expiry)
    expiry = undefined
    proofUntil = 0
    if (state.available || state.confirmation || Object.keys(changes).length) {
      publish({ ...state, ...offlineRelease(state), confirmationOwner: null, ...changes })
    }
  }

  function expireProof() {
    if (state.available && now() >= proofUntil) loseProof()
  }

  function adopt(next: View, owner?: string, nonce?: Confirmation) {
    const result = acceptReleaseView(state, next, nonce)
    if (!result.available) { loseProof({ checking: false }); return }
    if (expiry !== undefined) timers.clear(expiry)
    proofUntil = now() + PROOF_TTL
    expiry = timers.set(expireProof, PROOF_TTL)
    publish({ ...state, ...result, checking: false, notice: '',
      confirmationOwner: result.confirmation ? (nonce ? owner ?? null : state.confirmationOwner) : null })
  }

  async function read(): Promise<boolean | null> {
    expireProof()
    const ticket = fence.read()
    if (ticket === null) return null
    try {
      const next = await boundedReleaseRequest(readStatus, READ_TIMEOUT, timers)
      if (!fence.finishRead(ticket)) return null
      adopt(next)
      return true
    } catch {
      if (!fence.finishRead(ticket)) return null
      loseProof()
      return false
    }
  }

  return {
    read,
    snapshot: () => state,
    initial: () => initialPage,
    subscribe(listener: () => void) {
      listeners.add(listener)
      return () => { listeners.delete(listener) }
    },
    expireProof,
    confirmation(owner: string, wallTime = wallNow()) {
      expireProof()
      const confirmation = state.confirmationOwner === owner ? state.confirmation : null
      return confirmation && state.available && !state.checking && Date.parse(confirmation.until) > wallTime
        ? confirmation : null
    },
    close(owner: string) {
      if (state.confirmationOwner === owner) publish({ ...state, confirmation: null, confirmationOwner: null })
    },
    async action(request: (signal: AbortSignal) => Promise<View>, failure: string, owner: string,
                 confirmationFrom?: (next: View) => Confirmation | undefined, expectedConfirmation?: string) {
      expireProof()
      const saved = state.confirmation
      if (expectedConfirmation !== undefined && (!state.available || state.confirmationOwner !== owner
          || !saved || saved.nonce !== expectedConfirmation || Date.parse(saved.until) <= wallNow())) {
        void read()
        return
      }
      const ticket = fence.action()
      if (ticket === null) return
      loseProof({ checking: true, notice: '' })
      try {
        const next = await boundedReleaseRequest(request, ACTION_TIMEOUT, timers)
        if (fence.current(ticket)) {
          const nonce = confirmationFrom?.(next)
          if (fence.finish(ticket)) adopt(next, owner, nonce)
        }
      } catch {
        if (fence.finish(ticket)) {
          loseProof({ checking: false, notice: failure })
          // A mutation may already have reached the server. Do not resend it.
          void read()
        }
      }
    },
  }
}

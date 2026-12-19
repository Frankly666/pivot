import {
  updating, type ReleaseTimer, type ReleaseTimers, type View,
} from './releaseUpdateFeedback'

export const RELEASE_ACTIVE_MS = 1_400
export const RELEASE_IDLE_MS = 7_000
export const RELEASE_MAX_BACKOFF_MS = 60_000

const systemTimers: ReleaseTimers = {
  set: (fire, delay) => setTimeout(fire, delay),
  clear: timer => clearTimeout(timer),
}

export interface PollableReleasePage {
  read(): Promise<boolean | null>
  expireProof(): void
  snapshot(): { readonly view: View | null }
  subscribe(listener: () => void): () => void
}

export interface ReleaseSchedulerOptions {
  readonly timers?: ReleaseTimers
  readonly visible?: () => boolean
  readonly subscribeVisibility?: (listener: () => void) => () => void
}

function defaultVisible() {
  return typeof document === 'undefined' || document.visibilityState !== 'hidden'
}

function defaultSubscribeVisibility(listener: () => void) {
  if (typeof document === 'undefined') return () => undefined
  document.addEventListener('visibilitychange', listener)
  return () => document.removeEventListener('visibilitychange', listener)
}

export function releaseOperationActive(view: View | null | undefined) {
  const phase = view?.operation?.phase
  return phase !== undefined && (updating(phase) || phase === 'uncertain')
}

export function releaseRetryDelay(base: number, failures: number) {
  return failures > 0 ? Math.min(RELEASE_MAX_BACKOFF_MS, base * 2 ** failures) : base
}

/**
 * One read-only GET loop per release page, shared by every mounted update entry.
 * Foreground dialogs/operations poll fast, idle pages poll slowly, hidden tabs
 * pause, and failures back off exponentially up to one minute.
 */
export function createReleaseScheduler(page: PollableReleasePage, options: ReleaseSchedulerOptions = {}) {
  const timers = options.timers ?? systemTimers
  const visible = options.visible ?? defaultVisible
  const subscribeVisibility = options.subscribeVisibility ?? defaultSubscribeVisibility
  const dialogs = new Set<string>()
  let consumers = 0
  let started = false
  let session = 0
  let ticket = 0
  let timer: ReleaseTimer | undefined
  let reading: Promise<void> | null = null
  let failures = 0
  let lastActive = false
  let unsubscribeVisibility: (() => void) | undefined
  let unsubscribePage: (() => void) | undefined

  const active = () => dialogs.size > 0 || releaseOperationActive(page.snapshot().view)

  function clearTimer() {
    if (timer === undefined) return
    timers.clear(timer)
    timer = undefined
  }

  function schedule() {
    clearTimer()
    if (!started || !visible()) return
    const current = ++ticket
    const delay = releaseRetryDelay(active() ? RELEASE_ACTIVE_MS : RELEASE_IDLE_MS, failures)
    timer = timers.set(() => {
      timer = undefined
      if (started && visible() && current === ticket) void runRead(session)
    }, delay)
  }

  function runRead(owner: number): Promise<void> {
    if (reading) return reading
    if (!started || !visible() || owner !== session) return Promise.resolve()
    const current = ticket
    const task = (async () => {
      let result: boolean | null = null
      try {
        result = await page.read()
      } catch {
        result = false
      }
      if (!started || owner !== session || current !== ticket || !visible()) return
      if (result === false) failures += 1
      else if (result === true) failures = 0
      lastActive = active()
      schedule()
    })()
    let tracked: Promise<void>
    tracked = task.finally(() => { if (reading === tracked) reading = null })
    reading = tracked
    return tracked
  }

  function reschedule() {
    const next = active()
    if (next === lastActive) return
    lastActive = next
    if (started && !reading && visible()) schedule()
  }

  async function resume() {
    const owner = session
    if (!started || !visible()) return
    ticket += 1
    clearTimer()
    const pending = reading
    if (pending) await pending
    if (!started || owner !== session || !visible()) return
    page.expireProof()
    await runRead(owner)
  }

  function onVisibility() {
    if (!started) return
    if (!visible()) {
      ticket += 1
      clearTimer()
      return
    }
    void resume()
  }

  function onPageChange() {
    if (started) reschedule()
  }

  function stop() {
    consumers = Math.max(0, consumers - 1)
    if (consumers > 0 || !started) return
    started = false
    session += 1
    ticket += 1
    reading = null
    clearTimer()
    unsubscribeVisibility?.()
    unsubscribeVisibility = undefined
    unsubscribePage?.()
    unsubscribePage = undefined
    dialogs.clear()
    failures = 0
    lastActive = false
  }

  function start() {
    consumers += 1
    if (!started) {
      started = true
      session += 1
      failures = 0
      lastActive = active()
      unsubscribeVisibility = subscribeVisibility(onVisibility)
      unsubscribePage = page.subscribe(onPageChange)
      if (visible()) void runRead(session)
    }
    return stop
  }

  function setDialog(owner: string, open: boolean) {
    const had = dialogs.has(owner)
    if (open) dialogs.add(owner)
    else dialogs.delete(owner)
    if (had === open) return
    reschedule()
  }

  return { start, setDialog, isActive: active }
}

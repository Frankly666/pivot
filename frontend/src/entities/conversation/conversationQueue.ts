import { useEffect, useRef } from 'react'

type QueueTask<T> = () => Promise<T> | T
type ReconcileTask = (signal: AbortSignal) => Promise<void> | void

export interface SerialScopeQueue {
  enqueue<T>(scope: string, task: QueueTask<T>, dedupeKey?: string): Promise<T>
  clear(scope?: string): void
  pending(scope?: string): number
}

export function createSerialScopeQueue(): SerialScopeQueue {
  const tails = new Map<string, Promise<unknown>>()
  const flights = new Map<string, Promise<unknown>>()
  const counts = new Map<string, number>()
  return {
    enqueue<T>(scope: string, task: QueueTask<T>, dedupeKey?: string): Promise<T> {
      const flightKey = dedupeKey ? `${scope}\u0000${dedupeKey}` : undefined
      const existing = flightKey ? flights.get(flightKey) as Promise<T> | undefined : undefined
      if (existing) return existing
      const previous = tails.get(scope) ?? Promise.resolve()
      const current = previous.then(task, task)
      tails.set(scope, current)
      counts.set(scope, (counts.get(scope) ?? 0) + 1)
      if (flightKey) flights.set(flightKey, current)
      const clean = () => {
        if (tails.get(scope) === current) tails.delete(scope)
        if (flightKey && flights.get(flightKey) === current) flights.delete(flightKey)
        const count = (counts.get(scope) ?? 1) - 1
        if (count > 0) counts.set(scope, count)
        else counts.delete(scope)
      }
      void current.then(clean, clean)
      return current
    },
    clear(scope) {
      if (scope) {
        tails.delete(scope)
        counts.delete(scope)
        for (const key of flights.keys()) if (key.startsWith(`${scope}\u0000`)) flights.delete(key)
        return
      }
      tails.clear()
      flights.clear()
      counts.clear()
    },
    pending: scope => scope ? counts.get(scope) ?? 0 : [...counts.values()].reduce((sum, count) => sum + count, 0),
  }
}

export function useBackoffReconcile(
  enabled: boolean,
  reconcile: ReconcileTask,
  intervalMs = 500,
  maxIntervalMs = 30000,
  key = '',
) {
  const reconcileRef = useRef(reconcile)
  reconcileRef.current = reconcile
  useEffect(() => {
    if (!enabled) return
    let active = true
    let delay = intervalMs
    let timer = 0
    const controller = new AbortController()
    const poll = async () => {
      await reconcileRef.current(controller.signal)
      if (!active) return
      timer = window.setTimeout(poll, delay)
      delay = Math.min(maxIntervalMs, delay * 2)
    }
    timer = window.setTimeout(poll, delay)
    return () => { active = false; controller.abort(); window.clearTimeout(timer) }
  }, [enabled, intervalMs, maxIntervalMs, key])
}

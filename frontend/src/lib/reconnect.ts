/** Reconnect backoff: 1s → 2s → 4s → 8s → 16s → capped at 30s, with jitter so tabs do not stampede. */

export const RECONNECT_BASE_MS = 1000
export const RECONNECT_MAX_MS = 30000
/** A hung stream (proxy kept the response open) is detected after this long without any event. */
export const STREAM_STALE_MS = 40000

export function reconnectDelay(attempt: number, random: () => number = Math.random): number {
  const safe = Math.max(0, Math.floor(attempt))
  const raw = Math.min(RECONNECT_MAX_MS, RECONNECT_BASE_MS * 2 ** safe)
  const jitter = 0.75 + random() * 0.5
  return Math.min(RECONNECT_MAX_MS, Math.round(raw * jitter))
}

/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-lib__reconnect.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:144 (data-act="set")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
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

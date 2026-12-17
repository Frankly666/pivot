/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-lib__ids.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:144 (data-act="set")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
/** Short idempotency ids for decisions (`dec_*`) and commands (`cmd_*`). */

/** randomUUID is unavailable on ordinary HTTP, but Web Crypto's CSPRNG is. */
export function requestUuid(): string {
  if (crypto.randomUUID) return crypto.randomUUID()
  const bytes = crypto.getRandomValues(new Uint8Array(16))
  bytes[6] = (bytes[6] & 15) | 64
  bytes[8] = (bytes[8] & 63) | 128
  const hex = Array.from(bytes, value => value.toString(16).padStart(2, '0')).join('')
  return [hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20)].join('-')
}

export function uid(prefix: string): string {
  const r = typeof crypto !== 'undefined' ? requestUuid().slice(0, 12) : Date.now().toString(36)
  return `${prefix}_${r}`
}

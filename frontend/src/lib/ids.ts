/** Short idempotency ids for decisions (`dec_*`) and commands (`cmd_*`). */

export function uid(prefix: string): string {
  const r = typeof crypto !== 'undefined' && crypto.randomUUID ? crypto.randomUUID().slice(0, 12) : `${Date.now().toString(36)}`
  return `${prefix}_${r}`
}

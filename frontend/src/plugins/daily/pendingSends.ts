import { isCloud } from '../../lib/cloud'

/** One localStorage key per send operation. Values never carry message content. */
export const DAILY_PENDING_PREFIX = 'pivot.daily.pending.v1'
const PENDING_VERSION = 1

export interface DailyPendingRecord {
  readonly thread: string
  readonly client: string
  readonly at: number
  readonly key: string
}

export type PendingWriteResult =
  | { readonly ok: true; readonly key: string }
  | { readonly ok: false; readonly error: string }

export type PendingVerifyResult =
  | { readonly ok: true }
  | { readonly ok: false; readonly error: string }

function localStore(): Storage | null {
  if (typeof window === 'undefined') return null
  let value: Storage | undefined
  try { value = window.localStorage } catch { return null }
  if (value) return value
  try { return typeof localStorage !== 'undefined' ? localStorage : null } catch { return null }
}

/** Same-origin, cloud/local scoped. Never derived from secrets or session data. */
export function dailyPendingScope(): string | null {
  if (typeof window === 'undefined') return null
  let origin: string | undefined
  try { origin = window.location?.origin } catch { return null }
  if (!origin || origin === 'null') return null
  return encodeURIComponent(`${origin}|${isCloud() ? 'cloud' : 'local'}`)
}

export function dailyPendingKey(scope: string, thread: string, client: string): string {
  return `${DAILY_PENDING_PREFIX}:${scope}:${thread}:${client}`
}

export function dailyPendingThreadPrefix(thread: string): string | null {
  const scope = dailyPendingScope()
  return scope === null ? null : `${DAILY_PENDING_PREFIX}:${scope}:${thread}:`
}

function storageKeys(storage: Storage): string[] {
  try {
    if (typeof storage.length === 'number' && typeof storage.key === 'function') {
      const keys: string[] = []
      for (let index = 0; index < storage.length; index++) {
        const key = storage.key(index)
        if (key !== null) keys.push(key)
      }
      return keys
    }
    return Object.keys(storage)
  } catch {
    return []
  }
}

/** Only `{v:1, at:<epochMs>}` is a valid marker; anything else stays untouched. */
function markerTime(raw: string | null): number | null {
  if (raw === null) return null
  try {
    const parsed: unknown = JSON.parse(raw)
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return null
    const record = parsed as Record<string, unknown>
    const keys = Object.keys(record)
    if (keys.length !== 2 || !keys.includes('v') || !keys.includes('at')) return null
    if (record.v !== PENDING_VERSION) return null
    if (typeof record.at !== 'number' || !Number.isFinite(record.at) || record.at < 0) return null
    return record.at
  } catch {
    return null
  }
}

function pendingMarkerValue(at: number): string {
  return JSON.stringify({ v: PENDING_VERSION, at })
}

export function listDailyPending(thread: string): DailyPendingRecord[] {
  const scope = dailyPendingScope()
  const storage = localStore()
  if (scope === null || !storage) return []
  const prefix = `${DAILY_PENDING_PREFIX}:${scope}:${thread}:`
  const records: DailyPendingRecord[] = []
  for (const key of storageKeys(storage)) {
    if (!key.startsWith(prefix)) continue
    const client = key.slice(prefix.length)
    if (!client || client.includes(':')) continue
    let raw: string | null
    try { raw = storage.getItem(key) } catch { continue }
    const at = markerTime(raw)
    if (at === null) continue
    records.push({ thread, client, at, key })
  }
  return records.sort((left, right) => left.at - right.at || left.key.localeCompare(right.key))
}

/** Must succeed and read back before a POST is attempted. */
export function writeDailyPending(thread: string, client: string, at = Date.now()): PendingWriteResult {
  const scope = dailyPendingScope()
  if (scope === null) return { ok: false, error: '无法确定当前工作台范围，未发送消息。' }
  const storage = localStore()
  if (!storage) return { ok: false, error: '浏览器本地存储不可用，未发送消息。' }
  const key = dailyPendingKey(scope, thread, client)
  const value = pendingMarkerValue(at)
  try {
    storage.setItem(key, value)
  } catch {
    return { ok: false, error: '浏览器本地存储不可用或空间已满，未发送消息。' }
  }
  try {
    if (storage.getItem(key) !== value) {
      try { storage.removeItem(key) } catch { /* keep the unverified marker isolated */ }
      return { ok: false, error: '待核对标记未能确认写入，未发送消息。' }
    }
  } catch {
    try { storage.removeItem(key) } catch { /* storage remains unavailable */ }
    return { ok: false, error: '浏览器本地存储读取失败，未发送消息。' }
  }
  return { ok: true, key }
}

/** Read-only check that this send's original marker still exists, is readable
 * and is byte-for-byte identical to what was written. Any doubt fails closed. */
export function verifyDailyPending(thread: string, client: string, at: number): PendingVerifyResult {
  const scope = dailyPendingScope()
  if (scope === null) return { ok: false, error: '无法确定当前工作台范围，未发送消息。' }
  const storage = localStore()
  if (!storage) return { ok: false, error: '浏览器本地存储不可用，未发送消息。' }
  const expected = pendingMarkerValue(at)
  if (markerTime(expected) === null) {
    return { ok: false, error: '待核对标记无效，未发送消息。' }
  }
  let raw: string | null
  try {
    raw = storage.getItem(dailyPendingKey(scope, thread, client))
  } catch {
    return { ok: false, error: '浏览器本地存储读取失败，未发送消息。' }
  }
  if (raw === null) {
    return { ok: false, error: '待核对标记已不存在（可能已在其他标签页放弃），未发送消息。' }
  }
  if (raw !== expected) {
    return { ok: false, error: '待核对标记已变化或损坏，未发送消息。' }
  }
  return { ok: true }
}

export function removeDailyPendingByKey(key: string): boolean {
  const storage = localStore()
  if (!storage) return false
  try {
    storage.removeItem(key)
    return true
  } catch {
    return false
  }
}

export function removeDailyPending(thread: string, client: string): boolean {
  const scope = dailyPendingScope()
  if (scope === null) return false
  return removeDailyPendingByKey(dailyPendingKey(scope, thread, client))
}

/** Delete only the confirmed, still-valid markers for this thread. Corrupt,
 * unlisted, and other-thread keys are left untouched. */
export function abandonDailyPending(thread: string, keys: readonly string[]): string[] {
  const target = new Set(keys)
  if (!target.size) return []
  const removed: string[] = []
  for (const record of listDailyPending(thread)) {
    if (!target.has(record.key)) continue
    if (removeDailyPendingByKey(record.key)) removed.push(record.key)
  }
  return removed
}

/** Retire only markers proven by an authorized GET's user echo. */
export function clearConfirmedPending(
  thread: string,
  messages: readonly { readonly role: string; readonly client_message_id: string }[],
): string[] {
  const confirmed = new Set(
    messages.filter(row => row.role === 'user' && row.client_message_id).map(row => row.client_message_id),
  )
  if (!confirmed.size) return []
  const removed: string[] = []
  for (const record of listDailyPending(thread)) {
    if (!confirmed.has(record.client)) continue
    if (removeDailyPendingByKey(record.key)) removed.push(record.client)
  }
  return removed
}

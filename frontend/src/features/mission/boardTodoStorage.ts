import { browserPreferences as local } from '../../lib/prefs'
import { createClientMessageId } from '../../lib/submissions'
import { todoRecord, type TodoRecord } from './boardTodoData'

const unavailable = '浏览器存储不可用，改动未保存'
const conflict = '待办已在其他页面更改，请核对后再编辑'
const limit = 100

/** One entry per note: saving a draft in one tab cannot replace the board in
 * another. Keep only the note and bounded correlation IDs, never the chat,
 * an upload handle or a submission packet. This is NOT account storage. */
export function todoStorage(sessionId?: string, base = import.meta.env.BASE_URL) {
  const prefix = 'pivot2:todo:v1:' + encodeURIComponent(JSON.stringify([base, sessionId])) + ':'
  const listeners = new Set<() => void>()
  let snapshot: { records: TodoRecord[]; error: string } = { records: [], error: '' }
  const publish = (records: TodoRecord[], error = '') => {
    snapshot = { records, error }
    listeners.forEach(listener => listener())
  }
  const fail = (reason: string) => { publish(snapshot.records, reason); return false }
  function load() {
    if (!sessionId || typeof window === 'undefined') return
    try {
      const keys = local.keys(prefix)
      const records: TodoRecord[] = []
      for (const key of keys.slice(0, limit)) {
        const raw = local.read(key)
        if (!raw) continue
        try {
          const parsed = todoRecord.safeParse(JSON.parse(raw))
          if (parsed.success && prefix + parsed.data.id === key) records.push(parsed.data)
        } catch { /* Keep malformed local data untouched and report below. */ }
      }
      publish(records, keys.length === records.length ? '' : '部分待办无法读取，已保留原始记录')
    } catch { fail(unavailable) }
  }
  const changed = (event: StorageEvent) => {
    if (event.key === null || event.key.startsWith(prefix)) load()
  }
  load()
  return {
    read: () => snapshot, fail,
    subscribe(listener: () => void) {
      if (!listeners.size) {
        window.addEventListener('storage', changed)
        load()
      }
      listeners.add(listener)
      return () => {
        listeners.delete(listener)
        if (!listeners.size) window.removeEventListener('storage', changed)
      }
    },
    /** Compare against the revision the editor actually opened. Never replace
     * a newer draft or recreate a row another tab has explicitly removed. */
    write(previous: TodoRecord | undefined, next: TodoRecord | undefined) {
      if (!sessionId || (!previous && !next)) return false
      const key = prefix + (previous ?? next)!.id
      try {
        if (!previous && local.keys(prefix).length >= limit) return fail('最多可保存 100 条待办，请先清理已交接记录')
        const raw = local.read(key)
        if (previous ? !raw || JSON.parse(raw).revision !== previous.revision : raw !== null) {
          load()
          return fail(conflict)
        }
        const records = snapshot.records.filter(row => prefix + row.id !== key)
        if (next) {
          const parsed = todoRecord.safeParse({ ...next, revision: createClientMessageId() })
          if (!parsed.success) return fail('请填写 1 至 4000 个字符，待办未保存')
          local.write(key, JSON.stringify(parsed.data))
          records.push(parsed.data)
        } else local.remove(key)
        publish(records)
        return true
      } catch { return fail(unavailable) }
    },
  }
}

import { useEffect, useRef, useState } from 'react'
import { browserPreferences } from '../lib/prefs'
import { TransportError, type NavigationOrder } from '../lib/transport'
import { getSharedTransport } from '../entities/conversation/conversationTransport'

const api = getSharedTransport()
const LOCAL_KEY = 'pivot2.navigation.v1'
export const PHONE_SLOTS = 2
export const DESKTOP_SLOTS = 4

/** Render only registered IDs. A temporarily absent plugin keeps its place on save. */
export function ordered<T extends { id: string }>(items: T[], saved: string[]) {
  const entries = new Map(items.map(item => [item.id, item]))
  return [...new Set([...saved, ...entries.keys()])].flatMap(id => entries.get(id) ?? [])
}

export function withHidden(saved: string[], visible: string[]) {
  if (!visible.length) return [] // explicitly restore defaults
  let next = 0
  const merged = saved.map(id => visible.includes(id) ? visible[next++]! : id)
  return [...merged, ...visible.slice(next)]
}

export function move<T>(items: T[], from: number, to: number) {
  if (from < 0 || from >= items.length || to < 0 || to >= items.length || from === to) return items
  const result = items.slice()
  result.splice(to, 0, ...result.splice(from, 1))
  return result
}

// Until these slots are moved, leave them out of the saved order. The desktop
// keeps Magpie in its footer; the phone keeps it before More. A previously
// saved full order (even from an older client) remains an explicit choice.
export const deviceSlot = (id: string) => id === 'magpie' || id === 'screen:schedules'

export function railOrder<T extends { id: string }>(entries: T[], saved: string[], mobile: boolean) {
  const spaces = ['work', 'chat', 'screen:plugins']
  const pair = mobile ? ['magpie', 'screen:schedules'] : ['screen:schedules', 'magpie']
  const defaults = ordered(entries, [...spaces, ...pair])
  const items = ordered(defaults, saved)
  if (saved.some(deviceSlot)) return items
  const shared = items.filter(item => !deviceSlot(item.id))
  shared.splice(shared.filter(item => spaces.includes(item.id)).length, 0, ...items.filter(item => deviceSlot(item.id)))
  return shared
}

export function moveSlot(saved: string[], ids: string[], from: number, to: number) {
  const next = move(ids, from, to)
  if (next === ids) return saved
  const explicit = saved.some(deviceSlot) || ids.some((id, i) => deviceSlot(id) && next[i] !== id)
  return withHidden(saved, explicit ? next : next.filter(id => !deviceSlot(id)))
}

function localOrder(): string[] {
  try {
    const values = JSON.parse(browserPreferences.read(LOCAL_KEY) || '[]')
    if (Array.isArray(values)) return [...new Set(values.filter((id): id is string => typeof id === 'string'))]
  } catch { /* private storage unavailable */ }
  return []
}

/** Owner layouts are server-only. An unpaired preview's local edits are never uploaded later. */
export function useNavigation(editing: boolean) {
  const [current, setCurrent] = useState<NavigationOrder>({ revision: 0, order: [] })
  const [mode, setMode] = useState<'loading' | 'local' | 'synced' | 'offline'>('loading')
  const [saving, setSaving] = useState(false)
  const [message, setMessage] = useState('')
  const unsavedLocal = useRef<string[] | null>(null)

  useEffect(() => {
    if (editing || saving) return
    let request: AbortController | undefined
    const refresh = async () => {
      if (document.hidden) return
      request?.abort()
      const controller = request = new AbortController()
      try {
        const value = await api.navigation(AbortSignal.any([controller.signal, AbortSignal.timeout(8000)]))
        if (controller.signal.aborted) return
        if (!Number.isInteger(value?.revision) || !Array.isArray(value?.order)) throw new Error()
        setCurrent(value)
        setMode('synced')
      } catch (error) {
        if (controller.signal.aborted) return
        if (error instanceof TransportError && [403, 404].includes(error.status)) {
          setCurrent({ revision: 0, order: unsavedLocal.current ?? localOrder() })
          setMode('local')
        } else {
          setMode('offline')
        }
      }
    }
    void refresh()
    const interval = window.setInterval(refresh, 20000)
    document.addEventListener('visibilitychange', refresh)
    window.addEventListener('focus', refresh)
    window.addEventListener('online', refresh)
    return () => {
      request?.abort()
      window.clearInterval(interval)
      document.removeEventListener('visibilitychange', refresh)
      window.removeEventListener('focus', refresh)
      window.removeEventListener('online', refresh)
    }
  }, [editing, saving])

  async function save(order: string[]) {
    if (saving || order.join() === current.order.join()) return
    if (mode === 'local') {
      setCurrent({ revision: 0, order })
      try {
        browserPreferences.write(LOCAL_KEY, JSON.stringify(order))
        unsavedLocal.current = null
        setMessage('仅保存到此浏览器，未同步到其他设备')
      } catch {
        unsavedLocal.current = order
        setMessage('浏览器无法保存，顺序仅本页有效')
      }
      return
    }
    if (mode !== 'synced') {
      setMessage('无法读取导航顺序，请联网后重试')
      return
    }
    setSaving(true)
    setMessage('')
    setCurrent({ ...current, order })
    try {
      setCurrent(await api.setNavigation({ revision: current.revision, order }))
    } catch (error) {
      setCurrent(current)
      setMessage(error instanceof TransportError && error.status === 409
        ? '其他设备已调整导航，请按最新顺序重试'
        : '未确认导航已同步，请重新查看')
    } finally {
      setSaving(false)
    }
  }
  useEffect(() => {
    if (!message) return
    const timer = window.setTimeout(() => setMessage(''), 3500)
    return () => window.clearTimeout(timer)
  }, [message])
  return { order: current.order, mode, save, message, saving }
}

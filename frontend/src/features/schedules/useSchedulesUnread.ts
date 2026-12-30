import { useEffect, useState } from 'react'
import { TransportError } from '../../lib/transport'
import { getSharedTransport } from '../../entities/conversation/conversationTransport'

// A signal carries no content. Always ask the owner endpoint for the unread
// watermark; having opened the schedule screen does not acknowledge anything.
const changed = new EventTarget()

export function refreshScheduleUnread() {
  changed.dispatchEvent(new Event('change'))
}

export function useSchedulesUnread(enabled: boolean): number {
  const [count, setCount] = useState(0)
  useEffect(() => {
    if (!enabled) return
    const api = getSharedTransport()
    let active: AbortController | undefined
    let denied = false
    const update = async () => {
      active?.abort()
      active = undefined
      if (document.hidden || !navigator.onLine || denied) return
      const req = new AbortController()
      active = req
      const timer = window.setTimeout(() => req.abort(), 12000)
      try {
        const { unread_count } = await api.scheduleUnread(req.signal)
        if (!req.signal.aborted) setCount(unread_count)
      } catch (error) {
        if (active !== req) return
        if (error instanceof TransportError && [401,403,404].includes(error.status)) {
          denied = true
          setCount(0)
        }
      } finally {
        clearTimeout(timer)
        if (active === req) active = undefined
      }
    }
    const wake = () => { denied = false; void update() }
    const interval = window.setInterval(update, 60000)
    document.addEventListener('visibilitychange', wake)
    window.addEventListener('online', wake)
    window.addEventListener('offline', update)
    changed.addEventListener('change', wake)
    void update()
    return () => {
      active?.abort()
      clearInterval(interval)
      document.removeEventListener('visibilitychange', wake)
      window.removeEventListener('online', wake)
      window.removeEventListener('offline', update)
      changed.removeEventListener('change', wake)
    }
  }, [enabled])
  return enabled ? count : 0
}

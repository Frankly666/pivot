/** Hook: one task's ledger events, read on open and re-read whenever the task's row stamp changes (SSE task push). */

import { useEffect, useRef, useState } from 'react'
import type { TaskEventDto } from '../../contracts/api'
import type { KernelTransport } from '../../lib/transport'

export type TimelineStatus = 'loading' | 'ready' | 'failed'

export function useTaskEvents(transport: KernelTransport, taskId: string, revision: string): {
  readonly events: readonly TaskEventDto[]
  readonly status: TimelineStatus
} {
  const [events, setEvents] = useState<readonly TaskEventDto[]>([])
  const [status, setStatus] = useState<TimelineStatus>('loading')
  // Which task the current events belong to. A refresh of the same task keeps the old steps on screen
  // (no flash on SSE pushes); switching to another task starts from its own loading state.
  const loadedFor = useRef<string | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    let active = true
    const sameTask = loadedFor.current === taskId
    if (!sameTask) {
      setEvents([])
      setStatus('loading')
    }
    void transport.fetchTaskDetail(taskId, controller.signal)
      .then((detail) => {
        if (!active) return
        loadedFor.current = taskId
        setEvents(detail.events)
        setStatus('ready')
      })
      .catch(() => {
        if (!active || controller.signal.aborted) return
        if (!sameTask) setEvents([])
        setStatus('failed')
      })
    return () => { active = false; controller.abort() }
  }, [transport, taskId, revision])

  return { events, status }
}

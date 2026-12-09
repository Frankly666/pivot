/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-features__mission__useTaskEvents.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:144 (data-act="set")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
/** Hook: one task's ledger events, read on open and re-read whenever the task's row stamp changes (SSE task push). */

import { useEffect, useRef, useState } from 'react'
import type { GateDto, TaskDetailDto, TaskEventDto } from '../../contracts/api'
import type { KernelTransport } from '../../lib/transport'

export type TimelineStatus = 'loading' | 'ready' | 'failed'

/** SA-62 W-A01/W-A13: the whole `TaskDetailDto` (events + gates + task) is read
 * through the sole `KernelTransport.fetchTaskDetail`; `revision` changes on SSE
 * task pushes for the open row (`selectedStamp` in MissionControlStage), which
 * re-runs this effect in place — no full page refresh. */
export function useTaskEvents(transport: KernelTransport, taskId: string, revision: string): {
  readonly events: readonly TaskEventDto[]
  readonly gates: readonly GateDto[]
  readonly detail: TaskDetailDto | null
  readonly status: TimelineStatus
} {
  const [events, setEvents] = useState<readonly TaskEventDto[]>([])
  const [gates, setGates] = useState<readonly GateDto[]>([])
  const [detail, setDetail] = useState<TaskDetailDto | null>(null)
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
      setGates([])
      setDetail(null)
      setStatus('loading')
    }
    void transport.fetchTaskDetail(taskId, controller.signal)
      .then((next) => {
        if (!active) return
        loadedFor.current = taskId
        setEvents(next.events)
        setGates(next.gates)
        setDetail(next)
        setStatus('ready')
      })
      .catch(() => {
        if (!active || controller.signal.aborted) return
        if (!sameTask) setEvents([])
        setStatus('failed')
      })
    return () => { active = false; controller.abort() }
  }, [transport, taskId, revision])

  return { events, gates, detail, status }
}

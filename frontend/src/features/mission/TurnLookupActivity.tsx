import { useCallback, useSyncExternalStore } from 'react'
import type { WorkLookupActivityView } from '../../lib/turnLookupActivity'

/** The Work dialogue host supplies only its active, root user turn. */
export function TurnLookupActivity({ activity, turnId }: {
  readonly activity: WorkLookupActivityView
  readonly turnId: string
}) {
  const subscribe = useCallback((notify: () => void) => activity.subscribe(turnId, notify), [activity, turnId])
  const running = useSyncExternalStore(subscribe, () => activity.has(turnId), () => false)
  return running ? <span role="status" className="text-xs text-muted-foreground" data-turn-activity="lookup">查询历史任务</span> : null
}

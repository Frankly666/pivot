import { useEffect, useSyncExternalStore } from 'react'
import type { KernelTransport } from '../../lib/transport'

/** The Work dialogue host supplies only its active, root user turn. */
export function TurnLookupActivity({ transport, turnId }: {
  readonly transport: KernelTransport
  readonly turnId: string | null
}) {
  const activity = transport.workLookupActivity
  const running = useSyncExternalStore(activity.subscribe, () => activity.has(turnId), () => false)
  useEffect(() => () => activity.dismiss(turnId), [activity, turnId])
  return running ? <span role="status" className="text-xs text-muted-foreground" data-turn-activity="lookup">查询历史任务</span> : null
}

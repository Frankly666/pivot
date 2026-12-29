import { formatNativeChatDuration } from './duration'

export type NativeChatReasoningHeadline =
  | { kind: 'reasoning' }
  | { kind: 'thought' }
  | { kind: 'thoughtFor'; duration: string }

type ReasoningMessage = {
  state?: 'completed'
  completedAt?: number
  timestamp: number | null
}

export function nativeChatReasoningHeadline(
  message: Pick<ReasoningMessage, 'state' | 'completedAt' | 'timestamp'>,
  { live }: { live: boolean },
): NativeChatReasoningHeadline {
  if (message.state === undefined || (live && message.state !== 'completed')) {
    return { kind: 'reasoning' }
  }
  if (message.state !== 'completed' || message.completedAt === undefined || message.timestamp === null) {
    return { kind: 'thought' }
  }
  return {
    kind: 'thoughtFor',
    duration: formatNativeChatDuration(Math.max(1, (message.completedAt - message.timestamp) / 1000)),
  }
}

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

export interface DailyRailIndicator {
  readonly running: boolean
  readonly unread: number
  readonly tone: 'done' | 'error'
  readonly latestThreadId: string | null
}

const EMPTY_INDICATOR: DailyRailIndicator = { running: false, unread: 0, tone: 'done', latestThreadId: null }
const MAX_SEEN_TURNS = 64

function parseDailyTurn(payload: Record<string, unknown>) {
  const raw = payload.daily_turn
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null
  const rec = raw as Record<string, unknown>
  const phase = rec.phase === 'start' || rec.phase === 'end' ? rec.phase : null
  const turnId = typeof rec.turn_id === 'string' && rec.turn_id.trim() ? rec.turn_id : null
  if (!phase || !turnId) return null
  return {
    phase,
    turnId,
    threadId: typeof rec.thread_id === 'string' && rec.thread_id.trim() ? rec.thread_id : null,
    status: typeof rec.status === 'string' ? rec.status : '',
  }
}

export function useDailyRailIndicator(viewingDaily: boolean) {
  const [indicator, setIndicator] = useState<DailyRailIndicator>(EMPTY_INDICATOR)
  const viewingRef = useRef(viewingDaily)
  const activeRef = useRef(new Set<string>())
  const seenRef = useRef(new Set<string>())

  useEffect(() => {
    viewingRef.current = viewingDaily
    if (!viewingDaily) return
    setIndicator(prev => prev.unread || prev.latestThreadId || prev.tone !== 'done'
      ? { ...prev, unread: 0, tone: 'done', latestThreadId: null }
      : prev)
  }, [viewingDaily])

  const handleRuntime = useCallback((payload: Record<string, unknown>) => {
    const event = parseDailyTurn(payload)
    if (!event) return
    if (event.phase === 'start') {
      activeRef.current.add(event.turnId)
      setIndicator(prev => prev.running ? prev : { ...prev, running: true })
      return
    }
    activeRef.current.delete(event.turnId)
    const running = activeRef.current.size > 0
    if (viewingRef.current || (event.status !== 'done' && event.status !== 'failed') || seenRef.current.has(event.turnId)) {
      setIndicator(prev => prev.running === running ? prev : { ...prev, running })
      return
    }
    seenRef.current.add(event.turnId)
    if (seenRef.current.size > MAX_SEEN_TURNS) {
      const oldest = seenRef.current.values().next().value
      if (oldest) seenRef.current.delete(oldest)
    }
    setIndicator(prev => ({
      running,
      unread: prev.unread + 1,
      tone: event.status === 'failed' ? 'error' : prev.unread > 0 && prev.tone === 'error' ? 'error' : 'done',
      latestThreadId: event.threadId ?? prev.latestThreadId,
    }))
  }, [])

  const clearUnread = useCallback(() => {
    setIndicator(prev => prev.unread || prev.latestThreadId || prev.tone !== 'done'
      ? { ...prev, unread: 0, tone: 'done', latestThreadId: null }
      : prev)
  }, [])

  return useMemo(() => ({ indicator, handleRuntime, clearUnread }), [indicator, handleRuntime, clearUnread])
}

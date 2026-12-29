import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { MessageDto } from '../../contracts/api'
import type { ConsoleState } from '../../lib/store'
import type { KernelTransport } from '../../lib/transport'
import { inConversationScope, mergeMonotonicMessages } from './conversationReducer'
import { createSerialScopeQueue } from './conversationQueue'

export interface MissionConversationOptions {
  readonly state: ConsoleState
  readonly transport: KernelTransport
  readonly taskId?: string
  readonly connected: boolean
}

export function useMissionConversation({ state, transport, taskId, connected }: MissionConversationOptions) {
  const [historyMessages, setHistoryMessages] = useState<readonly MessageDto[]>([])
  const [cardWindow, setCardWindow] = useState<readonly MessageDto[]>([])
  const cardRead = useRef(0)
  const reads = useRef(createSerialScopeQueue())
  const turns = useMemo(() => ({
    activeTurnId: state.activeTurnId,
    activeTurnStatus: state.activeTurnStatus,
    lastTurnStatus: state.lastTurnStatus,
  }), [state.activeTurnId, state.activeTurnStatus, state.lastTurnStatus])
  const mergeHistory = useCallback((rows: readonly MessageDto[], scope?: string) => {
    if (!scope) return setHistoryMessages(previous => mergeMonotonicMessages(rows, previous))
    cardRead.current++
    const scoped = rows.filter(row => row.session_id === state.sessionId && row.task_id === scope)
    const ids = new Set(scoped.map(row => row.id))
    setCardWindow(previous => mergeMonotonicMessages(scoped, previous.filter(row => ids.has(row.id))))
  }, [state.sessionId])

  const readHistory = useCallback(async (signal: AbortSignal, scope?: string) => {
    const rows = await transport.fetchMessages(signal, scope)
    if (!signal.aborted) mergeHistory(rows, scope)
  }, [transport, mergeHistory])

  useEffect(() => {
    const controller = new AbortController()
    void reads.current.enqueue('global', () => readHistory(controller.signal)).catch(() => undefined)
    return () => controller.abort()
  }, [connected, readHistory, reads])

  useEffect(() => {
    setCardWindow(previous => previous.some(row => row.task_id !== taskId || row.session_id !== state.sessionId) ? [] : previous)
    if (!taskId || !connected) return
    const openedAt = cardRead.current
    const controller = new AbortController()
    void reads.current.enqueue(`task:${taskId}`, async () => {
      const rows = await transport.fetchMessages(controller.signal, taskId)
      if (!controller.signal.aborted && cardRead.current === openedAt) mergeHistory(rows, taskId)
    }).catch(() => undefined)
    return () => controller.abort()
  }, [connected, mergeHistory, reads, state.sessionId, taskId, transport])

  useEffect(() => {
    if (!state.lastTurnStatus) return
    const settled = state.lastTurnStatus
    const apply = (rows: readonly MessageDto[]) => rows.map(row =>
      row.role === 'user' && row.turn_id === settled.turnId ? { ...row, status: settled.status } : row)
    setHistoryMessages(apply)
    setCardWindow(apply)
  }, [state.lastTurnStatus])

  const dialogMessages = useMemo(() => {
    const selected = cardWindow.filter(row => row.task_id === taskId && row.session_id === state.sessionId)
    return mergeMonotonicMessages(state.messages, [...historyMessages, ...selected], turns)
  }, [cardWindow, historyMessages, state.messages, taskId, state.sessionId, turns])

  return {
    historyMessages,
    cardWindow,
    mergeHistory,
    fetchMessages: readHistory,
    dialogMessages,
    active: dialogMessages.find(row => row.role === 'user' && row.turn_id && row.status === 'processing'
      && inConversationScope(row, taskId ? { kind: 'task', taskId } : { kind: 'global' })),
    lastTurnStatus: state.lastTurnStatus,
  }
}

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { ConsoleState } from '../../lib/store'
import type { KernelTransport } from '../../lib/transport'
import type { CardActionRequest, MessageDto, TaskDetailDto, WorkItemDto } from '../../contracts/api'
import { leaseKey } from '../../lib/taskLease'
import { findGateModel } from './GateDecision'
import { taskPresentation } from './workerPresentation'
import { orcaTaskMessages, orcaTaskThinking, orcaWorkerRows } from './orcaChatAdapter'

export function useTaskDetailSync({ state, transport, selectedItem, dialogMessages, onAction }: {
  readonly state: ConsoleState
  readonly transport: KernelTransport
  readonly selectedItem: WorkItemDto | null
  readonly dialogMessages: readonly MessageDto[]
  readonly onAction?: (request: CardActionRequest) => Promise<void>
}) {
  const [loaded, setDetail] = useState<{ record: TaskDetailDto; snapshot?: number } | null>(null)
  const [detailError, setDetailError] = useState(false)
  const [retry, setRetry] = useState(0)
  const [actionRevision, setActionRevision] = useState('')
  const taskId = selectedItem?.id
  const sameRound = useCallback((task: WorkItemDto) => task.id === selectedItem?.id && task.session_id === selectedItem?.session_id && task.iteration === selectedItem?.iteration,
    [selectedItem?.id, selectedItem?.session_id, selectedItem?.iteration])
  const detail = loaded && sameRound(loaded.record.task) ? loaded.record : null
  const lease = leaseKey(selectedItem?.active_job)
  const detailKey = selectedItem ? JSON.stringify([selectedItem.session_id, selectedItem.id, selectedItem.updated_at, selectedItem.state, selectedItem.iteration,
    state.paused, state.snapshotRevision, lease, state.gates.filter(g => g.task_id === taskId).map(g => g.id)]) : ''
  const revision = JSON.stringify([detailKey, retry, state.connected])
  const loadedFor = useRef<string | null>(null)
  useEffect(() => {
    setDetailError(false); setActionRevision('')
    if (!taskId) { setDetail(null); loadedFor.current = null; return }
    const controller = new AbortController()
    let active = true
    if (loadedFor.current !== taskId) setDetail(null)
    void transport.fetchTaskDetail(taskId, controller.signal).then(next => {
      if (!active) return
      if (!sameRound(next.task)) { setDetailError(true); return }
      loadedFor.current = taskId
      setDetail({ record: next, snapshot: state.snapshotRevision }); setActionRevision(revision)
    }).catch(() => { if (active) setDetailError(true) })
    return () => { active = false; controller.abort() }
  }, [transport, taskId, detailKey, retry, revision, state.connected, sameRound])
  const dialogThinking = useMemo(() => selectedItem ? orcaTaskThinking(dialogMessages, selectedItem.id) : new Map(), [selectedItem, dialogMessages])
  const taskEvents = useMemo(() => {
    const raw = detail?.events ?? []
    const progressIndexes = raw.flatMap((event, index) => event.kind === 'progress' && !event.thinking?.trim() && event.summary.trim() && !/^watchdog:/.test(event.summary) ? [index] : [])
    const kept = new Set(progressIndexes.slice(-40))
    return raw.filter((event, index) => {
      if (event.kind !== 'progress' || event.thinking?.trim() || !kept.has(index)) return event.kind !== 'progress' || Boolean(event.thinking?.trim())
      const next = raw[index + 1]
      return !(next?.kind === 'completed' && next.summary.trim() === event.summary.trim())
    })
  }, [detail])
  const taskMessages = useMemo(() => selectedItem ? orcaTaskMessages({ item: selectedItem, events: taskEvents, gates: [], messages: dialogMessages, thinkingSse: dialogThinking }) : [],
    [selectedItem, taskEvents, dialogMessages, dialogThinking])
  const detailState = detailError || !state.connected ? detail ? 'stale' : 'failed' : detail && actionRevision === revision ? 'ready' : detail ? 'refreshing' : 'loading'
  const current = detailState === 'ready' ? detail : null
  const gates = current?.gates ?? state.gates
  const gateItem = current?.task ?? selectedItem
  const activeGateModel = useMemo(() => !gateItem || !onAction ? null : findGateModel(gateItem, gates, gateItem.actions), [gateItem, gates, onAction])
  const detailContext = { detailState, events: detail?.events ?? [], paused: state.paused } as const
  const sameLease = detail && leaseKey(detail.task.active_job) === lease
  const retaining = detailState === 'refreshing' && !!lease && !state.paused && loaded?.snapshot === state.snapshotRevision
  const workerEvents = sameLease && (current || retaining) ? detail.events : undefined
  const workerSource = useMemo(() => ({ events: workerEvents, gates, connected: state.connected, paused: state.paused }), [workerEvents, gates, state.connected, state.paused])
  const briefContext = { ...detailContext, taskStatus: selectedItem ? taskPresentation(selectedItem, workerSource).label : undefined }
  const workerGroups = useMemo(() => selectedItem ? orcaWorkerRows({ item: selectedItem, workers: state.workers, ...workerSource }) : [],
    [selectedItem, state.workers, workerSource])
  return { loaded, detail, detailError, retry, setRetry, detailState, current, gates, gateItem, activeGateModel, detailContext, workerEvents, briefContext, workerGroups, taskMessages, taskEvents }
}

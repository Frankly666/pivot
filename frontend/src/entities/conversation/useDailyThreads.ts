import { useCallback, useEffect, useState } from 'react'
import type { KernelTransport } from '../../lib/transport'
import type { Thread, ThreadMetaPatch } from '../../contracts/daily'
import { requestUuid } from '../../lib/ids'
import { tabState } from '../../lib/prefs'
import { isRestrictedCloud } from '../../lib/cloud'
import { pushStatusToast, pushUndoToast } from '../../ui/CraftToast'

export const DAILY_THREAD_KEY = 'pivot.daily.current'
export const DAILY_MODE_KEY = 'pivot.daily.mode.'

export function readThreadMode(threadId: string) {
  const saved = tabState.getItem(DAILY_MODE_KEY + threadId)
  if (saved === 'codex' || saved === 'plan' || saved === 'agent' || saved === 'chat') return saved
  return isRestrictedCloud() ? 'chat' : 'codex'
}

export function useDailyThreads(transport: KernelTransport, id: string, selectId: (id: string) => void, mobile: boolean) {
  const [threads, setThreads] = useState<Thread[]>([])
  const [threadsReady, setThreadsReady] = useState(false)
  const [error, setError] = useState(false)
  const [revision, setRevision] = useState(0)
  const reload = useCallback(() => setRevision(value => value + 1), [])
  const restricted = isRestrictedCloud()
  useEffect(() => {
    tabState.setItem(DAILY_THREAD_KEY, id)
    const abort = new AbortController()
    let timedOut = false
    const timeout = window.setTimeout(() => { timedOut = true; abort.abort('timeout') }, 15000)
    void transport.threads(abort.signal).then(rows => {
      setThreads(rows)
      setError(false)
      setThreadsReady(true)
    }).catch(() => { if (!abort.signal.aborted || timedOut) setError(true) }).finally(() => window.clearTimeout(timeout))
    return () => { window.clearTimeout(timeout); abort.abort() }
  }, [id, revision, transport])
  const fallbackActive = useCallback((rows: readonly Thread[], removedId: string) => {
    const next = rows.find(thread => thread.id !== removedId && !thread.archived)
    selectId(next?.id ?? requestUuid())
  }, [selectId])
  const updateThreadMeta = useCallback(async (threadId: string, patch: ThreadMetaPatch) => {
    const previous = threads
    const next = previous.map(thread => thread.id !== threadId ? thread : {
      ...thread,
      ...(patch.title !== undefined && patch.title?.trim() ? { title: patch.title.trim() } : {}),
      ...(patch.archived !== undefined ? { archived: patch.archived } : {}),
      ...(patch.pinned !== undefined ? { pinned: patch.archived === true ? false : patch.pinned } : {}),
    })
    setThreads(next)
    if (patch.archived === true && threadId === id) fallbackActive(next, threadId)
    try {
      const saved = await transport.updateDailyThread(threadId, patch)
      setThreads(rows => rows.map(thread => thread.id === threadId ? saved : thread))
      if (patch.archived === true) pushUndoToast({ text: '已归档对话', restoredText: '已取消归档', onUndo: () => { void updateThreadMeta(threadId, { archived: false }) } })
      else if (patch.archived === false) pushStatusToast('已取消归档', 'ok', 2200)
    } catch (cause) {
      setThreads(previous)
      pushStatusToast(cause instanceof Error ? cause.message : '操作失败，请重试', 'danger', 3200)
    }
  }, [fallbackActive, id, threads, transport])
  const deleteThread = useCallback(async (threadId: string) => {
    const previous = threads
    setThreads(rows => rows.filter(thread => thread.id !== threadId))
    if (threadId === id) fallbackActive(previous, threadId)
    try {
      await transport.deleteDailyThread(threadId)
      pushStatusToast('已删除对话', 'neutral', 2400)
    } catch (cause) {
      setThreads(previous)
      pushStatusToast(cause instanceof Error ? cause.message : '删除失败，请重试', 'danger', 3200)
    }
  }, [fallbackActive, id, threads, transport])
  const selectThread = useCallback((threadId: string, close?: () => void) => {
    selectId(threadId)
    if (mobile) close?.()
  }, [mobile, selectId])
  return { threads, threadsReady, error, reload, restricted, updateThreadMeta, deleteThread, selectThread, title: threads.find(thread => thread.id === id)?.title }
}

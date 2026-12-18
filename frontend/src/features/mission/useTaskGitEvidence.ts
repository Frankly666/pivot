import { useEffect, useRef, useState } from 'react'
import type { WorkItemDto } from '../../contracts/api'
import { readGitFile, readGitListing, type GitFileBody, type GitFileEntry, type GitSnapshot } from '../../contracts/gitEvidence'
import { TransportError, type KernelTransport } from '../../lib/transport'

const noRows: readonly GitSnapshot[] = []
const denied = (cause: unknown) => cause instanceof TransportError && [401, 403, 404].includes(cause.status)
type Selection = { key: string; snapshot: GitSnapshot; file: GitFileEntry }
type Loaded = { selection: Selection; attempt: number; value?: GitFileBody; failed?: boolean }

// The server owns the lease/actor/capture checks. The UI only displays the
// response for the currently selected task, accepted event and exact file.
export function useTaskGitEvidence(item: WorkItemDto | null, connected: boolean, transport: KernelTransport) {
  const taskId = connected && item?.access === 'worktree' && item.session_id === 'user:primary' ? item.id : ''
  const repo = taskId ? item?.repo : null
  const lease = item?.active_job
  const key = taskId && repo ? JSON.stringify([taskId, repo, item?.session_id, item?.iteration,
    lease?.job_id, lease?.attempts, lease?.fencing_token]) : ''
  const version = key ? item?.updated_at : undefined
  const [listing, list] = useState<{ key: string; rows: readonly GitSnapshot[] }>()
  const [selection, choose] = useState<Selection>()
  const [loaded, reply] = useState<Loaded>()
  const [retry, setRetry] = useState(0)
  const lastTrigger = useRef<HTMLElement | null>(null)
  const reading = useRef(false)
  const rows = listing?.key === key ? listing.rows : noRows
  const activeSnapshot = selection?.key === key ? rows.find(row => row.id === selection.snapshot.id
    && row.sha256 === selection.snapshot.sha256 && row.job_id === selection.snapshot.job_id
    && row.attempt === selection.snapshot.attempt && row.fence === selection.snapshot.fence
    && row.files.some(file => file.id === selection.file.id && file.path === selection.file.path
      && file.status === selection.file.status)) : undefined
  const active = activeSnapshot ? selection : undefined

  useEffect(() => { reading.current = !!active }, [active])

  useEffect(() => {
    if (!key || !repo) { list(undefined); return }
    let request: AbortController | undefined
    function refresh() {
      if (document.hidden) return
      request?.abort()
      const controller = request = new AbortController()
      void transport.fetchTaskGitSnapshots(taskId, controller.signal)
        .then(raw => {
          const snapshot = readGitListing(raw, taskId, repo!)
          if (!controller.signal.aborted) list({ key, rows: snapshot })
        }).catch(() => {
          // Don't leave source or a working button behind after loss of ownership,
          // project opt-out, expiration, or a malformed/failed refresh.
          if (!controller.signal.aborted) list({ key, rows: noRows })
        })
    }
    refresh()
    window.addEventListener('focus', refresh)
    document.addEventListener('visibilitychange', refresh)
    // Recheck displayed source in a foreground tab, even without an SSE task transition.
    const interval = window.setInterval(() => { if (reading.current) refresh() }, 30000)
    return () => {
      request?.abort()
      window.clearInterval(interval)
      window.removeEventListener('focus', refresh)
      document.removeEventListener('visibilitychange', refresh)
    }
  }, [key, repo, taskId, transport, version])

  useEffect(() => {
    if (!selection || active) return
    choose(undefined)
    reply(undefined)
  }, [selection, active])

  useEffect(() => {
    if (!active) { reply(undefined); return }
    const controller = new AbortController()
    void transport.fetchTaskGitFile(taskId, active.snapshot.id, active.file.id, controller.signal)
      .then(data => {
        const value = readGitFile(data, active.file)
        if (!controller.signal.aborted) reply({ selection: active, attempt: retry, value })
      }).catch(cause => {
        if (controller.signal.aborted) return
        if (denied(cause)) {
          list(current => current?.key === key
            ? { key, rows: cause instanceof TransportError && cause.status === 404
              ? current.rows.filter(row => row.id !== active.snapshot.id) : noRows } : current)
          choose(undefined)
          reply(undefined)
        } else reply({ selection: active, attempt: retry, failed: true })
      })
    return () => controller.abort()
  }, [active, key, retry, taskId, transport])

  return {
    rows, active, activeSnapshot,
    response: loaded?.selection === active && loaded?.attempt === retry ? loaded : undefined,
    open(snapshot: GitSnapshot, file: GitFileEntry, trigger?: HTMLElement) {
      if (!key || !rows.includes(snapshot) || !snapshot.files.includes(file)) return false
      if (trigger) lastTrigger.current = trigger
      choose({ key, snapshot, file })
      return true
    },
    close(restore: boolean) {
      choose(undefined)
      reply(undefined)
      const trigger = lastTrigger.current
      lastTrigger.current = null
      // On a compact screen the conversation is hidden until the review closes.
      if (restore && trigger) requestAnimationFrame(() => {
        if (!lastTrigger.current && trigger.isConnected && trigger.getClientRects().length
          && (document.activeElement === document.body || document.activeElement === trigger)) {
          trigger.focus({ preventScroll: true })
        }
      })
    },
    retry: () => setRetry(n => n + 1),
  }
}

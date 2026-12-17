import type { TaskDetailDto, WorkItemDto } from '../../contracts/api'

export type TaskReferenceFact = 'task-created' | 'task-linked'
export type WorkActivityFact = 'worker-claimed' | 'receipt-received' | 'artifact-registered'

export function taskReferenceFact(
  session: string | undefined, sourceSession: string, turn: string, item: WorkItemDto | undefined,
): TaskReferenceFact {
  return session && sourceSession === session && item?.session_id === session && item.created_by_turn === turn
    ? 'task-created' : 'task-linked'
}

/** A current lease proves acceptance by a Worker, not an actual tool invocation. */
export function acceptedWorkerClaim(item: WorkItemDto, current: boolean): boolean {
  const job = item.active_job
  return current && item.state === 'working' && job?.job_state === 'leased' &&
    !!job.job_id && !!job.worker_id && job.attempts > 0 && !!job.started_at && Number.isFinite(Date.parse(job.started_at))
}

/** Project only the active card, never turn/card text or ad-hoc worker progress.
 * A refreshed detail cannot attach a prior attempt's events to a new attempt.
 * The current DTO omits an event-attempt link, so retry details are not projected. */
export function workActivityFacts(
  session: string | undefined, item: WorkItemDto, detail: TaskDetailDto | null, connected: boolean,
): readonly WorkActivityFact[] {
  if (!connected || !session || item.session_id !== session) return []
  const facts: WorkActivityFact[] = acceptedWorkerClaim(item, true) ? ['worker-claimed'] : []
  const job = item.active_job
  const latest = detail?.task
  const observed = latest?.active_job
  if (!job?.job_id || !job.worker_id || job.attempts !== 1 || !detail || !latest ||
      latest.id !== item.id || latest.session_id !== session || latest.iteration !== item.iteration ||
      latest.updated_at !== item.updated_at || latest.state !== item.state ||
      !observed || observed.job_id !== job.job_id || observed.attempts !== job.attempts ||
      observed.fencing_token !== job.fencing_token || observed.worker_id !== job.worker_id ||
      observed.job_state !== job.job_state) return facts

  const seen = new Set<string>()
  const mapped = new Set<WorkActivityFact>()
  for (const event of detail.events) {
    if (!event.id || seen.has(event.id)) continue
    seen.add(event.id)
    if (event.job_id !== job.job_id || event.actor !== job.worker_id) continue
    if (event.kind === 'artifact_registered' && typeof event.artifact_sha256 === 'string' &&
        /^[a-f0-9]{64}$/.test(event.artifact_sha256)) mapped.add('artifact-registered')
    if (event.kind === 'completed' && job.job_state === 'done') mapped.add('receipt-received')
  }
  return [...facts, ...mapped]
}

import type { WorkItemDto } from '../contracts/api'

type ActiveJob = NonNullable<WorkItemDto['active_job']>

/** Keep persistence-shaped fields at the transport/domain boundary. */
export function emptyTaskLineage(): Pick<WorkItemDto, 'parent_task_id' | 'after_task_id'> {
  return { parent_task_id: null, after_task_id: null }
}

export function gitEvidenceKey(item: WorkItemDto, taskId: string, repo: string): string {
  const job = item.active_job
  return JSON.stringify([taskId, repo, item.session_id, item.iteration,
    job?.job_id, job?.attempts, job?.fencing_token])
}

export function sameActiveJob(left: ActiveJob, right: ActiveJob): boolean {
  return left.job_id === right.job_id && left.attempts === right.attempts &&
    left.fencing_token === right.fencing_token && left.worker_id === right.worker_id &&
    left.job_state === right.job_state
}

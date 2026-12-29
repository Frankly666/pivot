import type { WorkItemDto } from '../contracts/api'

export function leaseKey(job: WorkItemDto['active_job']): string | null {
  return job ? JSON.stringify([job.job_id, job.worker_id, job.attempts, job.fencing_token, job.job_state]) : null
}

import type { GateDto, TaskEventDto, WorkItemDto } from '../../contracts/api'

export interface WorkerContext {
  readonly gates?: readonly GateDto[]
  readonly events?: readonly TaskEventDto[]
  readonly connected?: boolean
  readonly paused?: boolean
}

const phases = {
  sync: ['等待同步', 'plain'],
  paused: ['调度暂停', 'plain'],
  approval: ['待审批', 'waiting'],
  clarify: ['待回答', 'waiting'],
  review: ['待验收', 'waiting'],
  blocked: ['受阻', 'waiting'],
  waiting: ['待处理', 'waiting'],
  dependency: ['等待前序', 'plain'],
  planning: ['等待规划', 'plain'],
  queue: ['已排队', 'plain'],
  pending: ['待领取', 'plain'],
  retry: ['等待重试', 'plain'],
  claimed: ['已领取', 'plain'],
  progress: ['执行中', 'active'],
  coordinating: ['等待协调', 'plain'],
  recorded: ['领取记录', 'plain'],
  stepDone: ['步骤已完成', 'plain'],
  stepFailed: ['步骤失败', 'error'],
  done: ['已完成', 'done'],
  failed: ['任务失败', 'error'],
  cancelled: ['已取消', 'plain'],
} as const
export type TaskPhase = keyof typeof phases
export function isTaskPhase(value: string): value is TaskPhase {
  return Object.hasOwn(phases, value)
}
export function statusFact(phase: TaskPhase) {
  const [label, tone] = phases[phase]
  return { phase, label, tone }
}
export type TaskPresentation = ReturnType<typeof statusFact>

/** A lease can be retried under the same job id. Only a normal progress event
 * after the latest matching lease is evidence of work by this claimant. */
function hasProgress(job: NonNullable<WorkItemDto['active_job']>, events: readonly TaskEventDto[]) {
  let progressAt = 0
  // The API uses the first lease as started_at. A partial event window from
  // a previous attempt cannot prove progress by this attempt.
  if (job.attempts > 1 && events.filter(e => e.job_id === job.job_id && e.kind === 'job_leased').length < job.attempts) return false
  for (let i = events.length - 1; i >= 0; i--) {
    const event = events[i]!
    if (event.job_id !== job.job_id) continue
    if (event.kind === 'job_leased') {
      return event.actor === job.worker_id && progressAt >= Date.parse(event.occurred_at) && progressAt > 0
    }
    if (event.kind === 'progress' && !event.thinking && event.actor === job.worker_id && !progressAt) {
      progressAt = Date.parse(event.occurred_at)
    }
  }
  return false
}

/** The task, a turn and a particular job may finish independently. The read
 * model projects just one job (potentially historical), never the full queue.
 * No inference from free text, elapsed time, model choice or worker presence. */
export function taskPresentation(item: WorkItemDto, {
  gates = [], events = [], connected = true, paused = false,
}: WorkerContext = {}): TaskPresentation {
  if (item.state === 'done' || item.state === 'failed' || item.state === 'cancelled') return statusFact(item.state)
  if (!connected) return statusFact('sync')
  const own = gates.filter(g => g.task_id === item.id && g.session_id === item.session_id && g.state === 'open')
  for (const kind of ['approval', 'clarify', 'review'] as const) {
    if (own.some(g => g.kind === kind)) return statusFact(kind)
  }
  if (paused) return statusFact('paused')
  const job = item.active_job
  if (item.phase === 'dependency') return statusFact('dependency')
  if (job?.job_state === 'blocked' || item.state === 'waiting' && item.blocker) return statusFact('blocked')
  if (item.state === 'waiting') return statusFact('waiting')
  if (job?.job_state === 'pending') return statusFact(job.attempts > 0 ? 'retry' : 'pending')
  if (job?.job_state === 'leased') {
    if (item.state === 'queued') return statusFact('queue')
    if (!job.worker_id || !job.job_id || job.completed_at != null) return statusFact('sync')
    return statusFact(hasProgress(job, events) ? 'progress' : 'claimed')
  }
  // The demo and newer kernel projections may expose an explicit running job
  // state before a progress receipt arrives. The job state itself is the
  // authoritative live execution fact, so keep the card visibly active.
  if (job?.job_state === 'running' && job.worker_id && job.job_id && job.completed_at == null) {
    return statusFact('progress')
  }
  if (item.blocker) return statusFact('blocked')
  if (item.phase === 'planning') return statusFact('planning')
  return statusFact(item.state === 'queued' ? 'queue' : 'coordinating')
}

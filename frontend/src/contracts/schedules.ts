/** Owner calendar plans. Runs are notifications/checks, not dispatched work. */
export type Watch = 'waiting' | 'failed' | 'status'
export type ScheduleRule =
  | { type: 'once' | 'daily'; at: string }
  | { type: 'weekly'; at: string; weekdays: number[] }
  | { type: 'interval'; minutes: number }
export interface ScheduleDraft {
  title: string
  kind: 'reminder' | 'inspect'
  body: string
  timezone: string
  schedule: ScheduleRule
  end_at?: string | null
  task_id?: string | null
  repo?: string | null
  watch?: Watch | null
}
export interface ScheduleRun {
  id: string
  trigger: 'scheduled' | 'manual'
  status: 'reminded' | 'changed' | 'unchanged' | 'failed' | 'skipped'
  scheduled_at: string
  ran_at: string
  summary: string
  task_ids: string[]
  notified: boolean
}
export interface SchedulePlan {
  id: string
  version: number
  draft: ScheduleDraft
  state: 'active' | 'paused' | 'completed' | 'archived'
  next_run_at: string | null
  last_run: ScheduleRun | null
  unread_count: number
}
export type ScheduleAction = 'pause' | 'resume' | 'run' | 'skip' | 'archive' | 'read'

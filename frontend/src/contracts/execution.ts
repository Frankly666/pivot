import type { WorkItemDto } from './api'

/** One ledger event of a task (`GET /user/tasks/{id}`); `kind` is the raw ledger value. */
export interface TaskEventDto {
  /** Optional job-level projections. Legacy EventView omits these. */
  readonly gate_id?: string | null
  readonly step_id?: string | null
  readonly branch_id?: string | null
  readonly role_label?: string | null
  readonly template_slug?: string | null
  readonly template_name?: string | null
  readonly job_id?: string | null
  readonly equipment?: readonly { kind: 'skill' | 'tool' | 'mcp'; slug: string }[]
  readonly tool_args?: Readonly<Record<string, unknown>>
  readonly artifact_sha256?: string
  readonly id: string
  readonly kind: string
  readonly summary: string
  readonly actor: string
  readonly occurred_at: string
  /** Optional DiffStat fields from ledger events.detail; absent when producer did not supply them. */
  readonly path?: string | null
  readonly additions?: number | null
  readonly deletions?: number | null
  /** Real worker `type=thinking` text on a `kind == 'progress'` event
   * (`EventView.kind` stays the original event kind); null when this event
   * carries no thinking, so no placeholder row is drawn. */
  readonly thinking?: string | null
  /** Provider-reported span; null when upstream gave text but no duration. */
  readonly thinking_duration_ms?: number | null
  /** Historical coordination retry that preserved an already completed delivery. */
  readonly superseded?: boolean
}

/** One Job→Worker pairing behind a task; the only source for the takeover chooser. */
export interface WalkerDto {
  readonly workspace_path?: string | null
  readonly job_id: string
  readonly worker_id: string | null
  readonly worker_name: string | null
  readonly executor: string
  readonly state: string
  readonly iteration: number
  readonly access: WorkItemDto['access']
  readonly readonly_only: boolean
  readonly takeover_ready: boolean
  readonly reason?: string | null
  readonly resume_ready?: boolean
  readonly shell_ready?: boolean
  readonly role_label?: string | null
  readonly step_id?: string | null
  readonly parent_job_ids?: readonly string[]
  readonly goal_hint?: string | null
}

/** Short-lived bypass interactive session (same workspace, NOT a live -p attach). */
export interface TerminalSessionDto {
  readonly terminal_id: string
  readonly ws_url: string
  readonly expires_at: string
}

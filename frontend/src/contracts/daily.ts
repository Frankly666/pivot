export type DailyMode = 'codex' | 'chat' | 'plan' | 'agent'

export interface ToolRunItem {
  id: string
  kind: 'command' | 'read_file' | 'write_file' | 'list_files' | 'search' | 'tasks' | 'config'
  label: string
  ok: boolean
  duration_ms?: number
  command?: string
  cwd?: string
  exit_code?: number | null
  path?: string
  summary?: string
  output?: string
}

export interface ToolRunsBlock {
  kind: 'tool_runs'
  items: ToolRunItem[]
}

export interface TurnMetaBlock {
  kind: 'turn_meta'
  worked_seconds: number
}

export interface ConfigTraceBlock {
  kind: 'config_trace'
  items: { tool: string; label: string }[]
}

export interface DailyReasoningBlock {
  kind: 'reasoning'
  text: string
  duration_ms?: number | null
}

export interface DailyLiveStep {
  id: string
  tool: string
  label: string
  status: 'running' | 'done' | 'error'
  duration_ms?: number
}

export interface DailyLiveStatus {
  turn_id: string
  phase: 'connecting' | 'thinking' | 'tool_running' | 'tool_done' | 'responding'
  label: string
  mode?: DailyMode
  steps?: DailyLiveStep[]
  thinking?: string
  thinking_duration_ms?: number | null
}

export interface ConfigProposalChange {
  field: string
  before: string
  after: string
}

export interface ConfigProposalBlock {
  kind: 'config_proposal'
  id: string
  action: string
  title: string
  summary?: string
  changes: ConfigProposalChange[]
  sha256: string
  status: 'pending' | 'applying' | 'uncertain' | 'applied' | 'dismissed' | 'failed'
  result?: string
  error?: string
}

export interface Thread {
  id: string
  title: string
  updated_at: string
  pinned?: boolean
  archived?: boolean
}
export interface ThreadMetaPatch {
  title?: string | null
  pinned?: boolean
  archived?: boolean
}
export interface Question {
  client_message_id: string
  text: string
  attachments: { handle: string }[]
  mode?: DailyMode
  /** Local per-conversation override. Cloud requests strip this field. */
  model?: string | null
  replace_from_message_id?: string
}
export interface AgentProbe {
  installed: boolean | null
  adapter: boolean
  managed_setup?: boolean
  login_required?: boolean
}

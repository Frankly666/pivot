/** Minimal Multica core type stubs for SA-44 product mounts. */
export type IssueStatusCategory = 'unstarted' | 'started' | 'done' | 'closed'
export type IssueStatusIcon = 'dotted' | 'circle' | 'half' | 'three_quarters' | 'check' | 'slash' | 'cross'
export type BuiltInIssueStatus =
  | 'backlog' | 'todo' | 'in_progress' | 'in_review' | 'done' | 'blocked' | 'cancelled'
export type IssueStatus = BuiltInIssueStatus | string
export type IssuePriority = 'none' | 'urgent' | 'high' | 'medium' | 'low'
export type GitHubPullRequestState = 'open' | 'closed' | 'merged' | 'draft'

export interface TimelineEntry {
  id: string
  type: 'activity' | 'comment'
  actor_type: string
  actor_id: string
  created_at: string
  actor_name?: string
  actor_avatar_url?: string
  action?: string
  details?: Record<string, unknown>
  content?: string
  coalesced_count?: number
  parent_id?: string | null
  attachments?: readonly Attachment[]
  reactions?: readonly unknown[]
  revision?: number
  pinned_at?: string | null
  pinned_by_id?: string | null
  pinned_by_type?: string | null
  resolved_at?: string | null
  source_task_id?: string
  comment_type?: string
  snapshot_stale?: boolean
  snapshot_fetched_at?: string
}

export interface Attachment {
  id: string
  filename?: string
  url?: string
  content_type?: string
  size?: number
}

export interface AgentTask {
  id: string
  agent_id: string
  trigger_comment_id?: string | null
  completed_at?: string | null
  created_at: string
}

export interface IssuePullRequestSummary {
  id: string
  number: number
  title: string
  state: GitHubPullRequestState
  html_url: string
  additions?: number
  deletions?: number
  snapshot_stale?: boolean
}

export interface GitHubPullRequest extends IssuePullRequestSummary {
  checks?: readonly { name: string; conclusion?: string }[]
  // SA-58 demo PR fixtures (pull-request-list.tsx donor row/menu/tooltip).
  repo_owner?: string
  repo_name?: string
  author_login?: string
  changed_files?: number
  merged_at?: string
  closed_at?: string
  snapshot_fetched_at?: string
}

export function contentReferencesAttachment(_content: string, _attachmentId: string): boolean {
  return false
}

export const SQUAD_HANDOFF_ROUND_LIMIT = 3

// SA-57 extra stubs
export type PRAutoComplete = any

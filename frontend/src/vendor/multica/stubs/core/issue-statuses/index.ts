import type { BuiltInIssueStatus } from '../types'
const BUILTINS = new Set(['backlog','todo','in_progress','in_review','done','blocked','cancelled'])
export function isBuiltInIssueStatus(status: string): status is BuiltInIssueStatus {
  return BUILTINS.has(status)
}
export function useIssueStatuses() { return { data: [] as never[] } }

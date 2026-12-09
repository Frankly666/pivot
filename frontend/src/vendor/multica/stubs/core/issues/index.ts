import type { IssueStatusCategory } from '../types'
const BUILTIN: Record<string, IssueStatusCategory> = {
  backlog: 'unstarted', todo: 'unstarted', in_progress: 'started', in_review: 'started',
  done: 'done', blocked: 'closed', cancelled: 'closed',
}
export function statusCategoryOfKey(status: string): IssueStatusCategory {
  return BUILTIN[status] ?? 'unstarted'
}
export function formatDateOnly(iso: string): string {
  try { return new Date(iso).toLocaleDateString('zh-CN') } catch { return iso }
}

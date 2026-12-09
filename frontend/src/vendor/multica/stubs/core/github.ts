// @ts-nocheck — SA-58 demo/fixture stub for Multica github helpers.
// The donor PullRequestList (packages/views/issues/components/pull-request-list.tsx)
// asks `issuePullRequestsOptions(issueId)` for its PR rows; this stub returns
// the ACM-151 demo PRs so that donor row/menu/verdict JSX enters the live tree.

import type { GitHubPullRequest } from './types'

export type PullRequestVerdict = any
export function derivePullRequestVerdict(pr: any): any {
  if (!pr) return { kind: 'none' }
  if (pr.state === 'merged') return { kind: 'merged' }
  if (pr.state === 'closed') return { kind: 'closed' }
  const checks: readonly any[] = pr.checks ?? []
  const failed = checks.filter((c) => c.conclusion === 'failure' || c.conclusion === 'timed_out')
  if (failed.length > 0) return { kind: 'failed', problems: failed.map((c) => ({ name: c.name, conclusion: c.conclusion })) }
  if (checks.length > 0) return { kind: 'passed' }
  return { kind: 'pending' }
}

export function formatPullRequestDiffCount(n: number): string { return Number(n ?? 0).toLocaleString('zh-CN') }
export function shouldShowPullRequestStats(pr: any): boolean { return pr?.additions != null || pr?.deletions != null }
export function stripIssueKeyFromTitle(title: string, _identifier?: string): string { return String(title ?? '').replace(/^\s*[A-Z]+-\d+\s*/, '') }

const DEMO_PRS: GitHubPullRequest[] = [
  {
    id: 'pr-326', number: 326, title: '大文件 CSV 导出改为流式', state: 'open',
    html_url: 'https://github.com/acme/pivot/pull/326', additions: 96, deletions: 31,
    repo_owner: 'acme', repo_name: 'pivot', author_login: 'backend-agent',
    changed_files: 7, checks: [
      { name: '构建', conclusion: 'success' }, { name: '148 个测试', conclusion: 'success' }, { name: 'Lint', conclusion: 'success' },
    ],
  } as GitHubPullRequest,
  {
    id: 'pr-184', number: 184, title: '公开 API 限流', state: 'merged',
    html_url: 'https://github.com/acme/pivot/pull/184', additions: 214, deletions: 18,
    repo_owner: 'acme', repo_name: 'pivot', author_login: 'codex', changed_files: 12,
    merged_at: new Date(Date.now() - 3600_000).toISOString(),
  } as GitHubPullRequest,
  {
    id: 'pr-191', number: 191, title: 'Retry-After', state: 'closed',
    html_url: 'https://github.com/acme/pivot/pull/191', additions: 42, deletions: 3,
    repo_owner: 'acme', repo_name: 'pivot', author_login: 'nora', changed_files: 2,
    closed_at: new Date(Date.now() - 7200_000).toISOString(),
  } as GitHubPullRequest,
] as GitHubPullRequest[]

/** Workspace-wide PR summaries, keyed by issue, for pull-request-chips.tsx. */
export function issuePullRequestSummariesOptions(_wsId?: string) {
  return {
    queryKey: ['issuePullRequestSummariesOptions'],
    queryFn: () => ({
      global: DEMO_PRS, peek: DEMO_PRS, ...Object.fromEntries(
        // Every peek/issue id used by the SA-44 demo gets at least one PR.
        ['tsk_1', 'tsk_2', 'tsk_3', 'ACM-151'].map((id) => [id, DEMO_PRS]),
      ),
    }),
  }
}

/** Per-issue query used by PullRequestList; returns the donor's response shape. */
export function issuePullRequestsOptions(_issueId?: string) {
  return {
    queryKey: ['issuePullRequestsOptions', _issueId],
    queryFn: () => ({ pull_requests: DEMO_PRS, auto_complete: null }),
  }
}

export function useLinkIssuePullRequest(..._a: any[]) { return {} as any }
export function useSetIssuePRAutoComplete(..._a: any[]) { return {} as any }
export function useUnlinkIssuePullRequest(..._a: any[]) { return {} as any }

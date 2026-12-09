/** SA-58: remaining hero-blocks recipes (commit row + PR chip).
 *  PR rows are painted by donor pull-request-list.tsx via donor-mounts.tsx;
 *  the local hero PullRequestCard below is no longer the visible paint path. */
import { CircleCheck, GitMerge, GitPullRequest, GitPullRequestClosed, GitPullRequestDraft } from 'lucide-react'
import { cn } from '../components/cn'

export function PullRequestCard({
  number, title, added = 0, removed = 0, checks = [], state = 'open', htmlUrl,
}: {
  number: number; title: string; added?: number; removed?: number; checks?: readonly string[]; state?: string; htmlUrl?: string
}) {
  const StateIcon = state === 'merged' ? GitMerge : state === 'closed' ? GitPullRequestClosed : state === 'draft' ? GitPullRequestDraft : GitPullRequest
  const body = (
    <div className="mt-2.5 rounded-lg border border-border" data-mc="pull-request-card" data-pr-state={state} data-testid="pull-request-inline-summary">
      <div className="flex items-center gap-2 px-3 py-2 text-caption">
        <StateIcon className={cn('size-3.5 shrink-0', state === 'merged' ? 'text-pr-merged' : state === 'closed' ? 'text-pr-closed' : 'text-success')} />
        <span className="min-w-0 flex-1 truncate font-medium">#{number} {title}</span>
        <span className="text-success tabular-nums">+{added}</span>
        <span className="text-destructive tabular-nums">−{removed}</span>
      </div>
      {checks.length > 0 ? (
        <div className="flex items-center gap-3 border-t border-border px-3 py-1.5 text-micro text-muted-foreground">
          {checks.map((check) => (
            <span key={check} className="flex items-center gap-1" data-testid="pull-request-verdict">
              <CircleCheck className="size-3 text-success" />
              {check}
            </span>
          ))}
        </div>
      ) : null}
    </div>
  )
  if (!htmlUrl) return body
  return <a href={htmlUrl} target="_blank" rel="noreferrer noopener" className="block no-underline text-inherit">{body}</a>
}

export function CommitCard({ sha, title, added = 0, removed = 0, checks = [] }: {
  sha: string; title: string; added?: number; removed?: number; checks?: readonly string[]
}) {
  return (
    <div className="mt-2.5 rounded-lg border border-border" data-mc="commit-card" data-commit-sha={sha}>
      <div className="flex items-center gap-2 px-3 py-2 text-caption">
        <span className="font-mono text-micro text-muted-foreground">{sha.slice(0, 7)}</span>
        <span className="min-w-0 flex-1 truncate font-medium">{title}</span>
        <span className="text-success tabular-nums">+{added}</span>
        <span className="text-destructive tabular-nums">−{removed}</span>
      </div>
      {checks.length > 0 ? (
        <div className="flex items-center gap-3 border-t border-border px-3 py-1.5 text-micro text-muted-foreground">
          {checks.map((check) => (
            <span key={check} className="flex items-center gap-1"><CircleCheck className="size-3 text-success" />{check}</span>
          ))}
        </div>
      ) : null}
    </div>
  )
}

export function PullRequestChip({ number, title, state = 'open' }: { number: number; title: string; state?: string }) {
  const StateIcon = state === 'merged' ? GitMerge : state === 'closed' ? GitPullRequestClosed : state === 'draft' ? GitPullRequestDraft : GitPullRequest
  return (
    <span
      role="link"
      tabIndex={0}
      title={title}
      data-testid="issue-pull-request-chip"
      data-mc="pull-request-chip"
      className="inline-flex min-w-0 max-w-[140px] items-center gap-1 rounded-full bg-muted/60 px-1.5 py-0.5 text-micro text-muted-foreground tabular-nums"
    >
      <StateIcon aria-hidden className="size-3 shrink-0" />
      <span data-testid="issue-pull-request-number" className="shrink-0">#{number}</span>
    </span>
  )
}

/** Mountable PR / commit cards — class strings from Multica hero-blocks.tsx PullRequest
 * and pull-request-list.tsx inline summary / verdict pill. */
import { CircleCheck, GitPullRequest, GitMerge, GitPullRequestClosed, GitPullRequestDraft } from 'lucide-react'
import { cn } from '../components/cn'

export function PullRequestCard({
  number,
  title,
  added,
  removed,
  checks,
  state = 'open',
  htmlUrl,
}: {
  number: number
  title: string
  added: number
  removed: number
  checks: readonly string[]
  state?: string
  htmlUrl?: string
}) {
  const StateIcon = state === 'merged' ? GitMerge : state === 'closed' ? GitPullRequestClosed : state === 'draft' ? GitPullRequestDraft : GitPullRequest
  const body = (
    <div className="mt-2.5 rounded-lg border border-border" data-mc="pull-request-card" data-pr-state={state}>
      <div className="flex items-center gap-2 px-3 py-2 text-caption">
        <StateIcon className="size-3.5 shrink-0 text-success" />
        <span className="min-w-0 flex-1 truncate font-medium">#{number} {title}</span>
        <span className="text-success tabular-nums">+{added}</span>
        <span className="text-destructive tabular-nums">−{removed}</span>
      </div>
      {checks.length > 0 ? (
        <div className="flex items-center gap-3 border-t border-border px-3 py-1.5 text-micro text-muted-foreground">
          {checks.map((check) => (
            <span key={check} className="flex items-center gap-1">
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

export function CommitCard({
  sha, title, added, removed, checks,
}: {
  sha: string; title: string; added?: number; removed?: number; checks?: readonly string[]
}) {
  return (
    <div className="mt-2.5 rounded-lg border border-border" data-mc="commit-card">
      <div className="flex items-center gap-2 px-3 py-2 text-caption">
        <GitPullRequest className="size-3.5 shrink-0 text-success" />
        <span className="min-w-0 flex-1 truncate font-medium">{title}</span>
        <span className="text-micro text-muted-foreground tabular-nums">{sha}</span>
        {added != null ? <span className="text-success tabular-nums">+{added}</span> : null}
        {removed != null ? <span className="text-destructive tabular-nums">−{removed}</span> : null}
      </div>
      {checks?.length ? (
        <div className="flex items-center gap-3 border-t border-border px-3 py-1.5 text-micro text-muted-foreground">
          {checks.map((check) => (
            <span key={check} className="flex items-center gap-1">
              <CircleCheck className="size-3 text-success" />
              {check}
            </span>
          ))}
        </div>
      ) : null}
    </div>
  )
}

/** pull-request-chips.tsx chip shell — painted for unused-block verify. */
export function PullRequestChip({
  number, title, state = 'open',
}: { number: number; title: string; state?: string }) {
  const StateIcon = state === 'merged' ? GitMerge : GitPullRequest
  return (
    <span
      data-testid="pull-request-chip"
      data-mc="pull-request-chip"
      className={cn('inline-flex h-5 max-w-full items-center gap-1 rounded-md bg-muted px-1.5 text-micro font-medium')}
      title={title}
    >
      <StateIcon className="size-3 shrink-0 text-success" />
      <span className="truncate">#{number}</span>
    </span>
  )
}

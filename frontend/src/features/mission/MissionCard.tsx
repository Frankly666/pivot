import type { CardAction, GateDto, WorkItemDto } from '../../contracts/api'
import { gateLabel, STATE_LABELS } from '../../lib/labels'
import { SummaryMarkdown } from '../../lib/markdown'
import { CardActionBar } from '../../ui/CardActionBar'
import { actionContext, cardActions } from './cardActions'
import { ElapsedClock } from './ElapsedClock'
import type { CardDraftState } from './useCardDrafts'

function ago(iso: string, now: number): string {
  const minutes = Math.max(0, Math.round((now - new Date(iso).getTime()) / 60000))
  if (minutes < 1) return '刚刚'
  if (minutes < 60) return `${minutes} 分钟前`
  if (minutes < 1440) return `${Math.floor(minutes / 60)} 小时前`
  return `${Math.floor(minutes / 1440)} 天前`
}

function shortTitle(title: string): string {
  return title.length > 20 ? `${title.slice(0, 18)}…` : title
}

function formatSize(size: number | undefined): string | null {
  if (!size) return null
  if (size < 1024) return `${size} B`
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KiB`
  return `${(size / (1024 * 1024)).toFixed(1)} MiB`
}

export interface MissionCardProps {
  readonly item: WorkItemDto
  readonly gates: readonly GateDto[]
  readonly connected: boolean
  readonly draft: CardDraftState
  readonly onDraftChange: (text: string) => void
  readonly onRunAction: (action: CardAction, text?: string) => void
  readonly onOpenDetail: (item: WorkItemDto) => void
  /** Resolves link hrefs (transport owns URL building); falls back to the raw uri when absent. */
  readonly resolveHref?: (href: string) => string
}

export function MissionCard({ item, gates, connected, draft, onDraftChange, onRunAction, onOpenDetail, resolveHref }: MissionCardProps) {
  const gate = gates.find((candidate) => candidate.task_id === item.id && candidate.state === 'open')
  const actions = cardActions(item, gates)
  const commands = actions.filter((action) => action.kind === 'command')
  const decision = commands.some((action) => action.id.startsWith('gate:'))
  const quick = actions.find((action) => action.kind === 'followup')
  const running = item.state === 'queued' || item.state === 'working'
  const completed = item.state === 'done'
  // Terminal outcomes that are not "done": they get an explicit state badge so a cancelled or failed
  // task is never mistaken for a finished one.
  const outcome = item.state === 'failed' || item.state === 'cancelled' ? item.state : null
  const dotState = outcome ? 'archived' : completed ? 'done' : item.state === 'waiting' ? 'attention' : 'running'
  // Same wording as the detail badge, so one task never reads differently on its card and in its detail.
  const statusLabel = gateLabel(gate?.kind) ?? STATE_LABELS[item.state]
  const summary = gate?.kind === 'clarify'
    ? String(gate.payload.question ?? '')
    : gate?.kind === 'approval'
      ? item.blocker || item.next_action || ''
      : gate?.kind === 'review'
        ? item.latest_result || ''
        : item.state === 'waiting' || item.state === 'failed'
          ? item.blocker || item.next_action || item.latest_result || ''
          : running
            ? item.latest_result || item.next_action || '正在执行任务，等待最新结果'
            : item.latest_result || ''
  // Bottom meta line: who / which plugin acted, then when. The plugin id never sits next to the title.
  const metaText = item.state === 'working'
    ? `${item.plugin} · 执行中`
    : gate?.kind === 'approval' || gate?.kind === 'clarify'
      ? `${item.repo ?? item.plugin} · ${ago(item.updated_at, Date.now())}`
      : item.state === 'queued'
        ? `${item.plugin} · ${statusLabel}`
        : outcome
          ? `${item.plugin} · ${STATE_LABELS[outcome]} · ${ago(item.updated_at, Date.now())}`
          : `${item.plugin} · ${ago(item.updated_at, Date.now())}`
  const artifactLinks = actions.filter((action) => action.kind === 'link').slice(0, 1)
  const rest = item.artifacts.slice(1)

  return (
    <article
      className={`card ${decision ? 'card--decision' : 'card--quiet'} ${completed ? 'card--done' : ''}`}
      data-mission-card-id={item.id}
      data-mission-card-state={item.state}
      tabIndex={0}
      aria-label={`查看任务：${item.goal}`}
      onKeyDown={(event) => {
        if (event.key === 'Enter' && event.target === event.currentTarget) {
          event.preventDefault()
          onOpenDetail(item)
        }
      }}
      onClick={() => onOpenDetail(item)}
    >
      <h3 className="card__title">
        <span className="dot" data-state={dotState} aria-hidden="true" />
        <span className="card__goal" title={item.goal}>{item.goal}</span>
        {outcome ? <span className="card__state" data-outcome={outcome}>{STATE_LABELS[outcome]}</span> : null}
      </h3>
      {summary ? <p className="card__summary"><SummaryMarkdown text={summary} /></p> : null}

      <div className="card__meta">
        {artifactLinks.map((action) => {
          const artifact = item.artifacts.find((candidate) => `artifact:${candidate.sha256}` === action.id)
          const size = formatSize(artifact?.size)
          return (
            <a key={action.id} className="art-chip" title={size ? `${action.label} · ${size}` : action.label} href={resolveHref ? resolveHref(action.href ?? '') : action.href} target="_blank" rel="noopener noreferrer" onClick={(event) => event.stopPropagation()}>
              <span className="art-chip__name">{shortTitle(action.label)}</span>
              {size ? <span className="art-chip__size">{size}</span> : null}
            </a>
          )
        })}
        {rest.length > 0 ? <span className="art-chip art-chip--more" title={rest.map((artifact) => artifact.title).join('、')}>+{rest.length}</span> : null}
        {item.state === 'working' ? <span className="dot" data-state="running" aria-hidden="true" /> : null}
        <span className="card__meta-text">
          {metaText}
          {item.state === 'working' ? <> <ElapsedClock since={item.created_at} /></> : null}
        </span>
      </div>

      {commands.length > 0 ? (
        <div className={decision ? 'card__decision-wrap' : 'card__command-wrap'} onClick={(event) => event.stopPropagation()} onKeyDown={(event) => event.stopPropagation()}>
          {decision ? <span className="card__divider" /> : null}
          <CardActionBar
            actions={commands}
            context={actionContext(item, gates, commands[0])}
            disabled={!connected}
            pending={draft.pending}
            error={draft.error}
            hint={decision ? statusLabel : null}
            onRun={(action, text) => onRunAction(action, text)}
          />
        </div>
      ) : null}

      {quick ? (
        <div className="card__quick-wrap" onClick={(event) => event.stopPropagation()}>
          <CardActionBar
            actions={[quick]}
            context={actionContext(item, gates, quick)}
            disabled={!connected}
            pending={draft.pending}
            error={draft.error}
            inline
            draft={draft.draft}
            onDraftChange={onDraftChange}
            onRun={(action, text) => onRunAction(action, text)}
          />
        </div>
      ) : null}
    </article>
  )
}

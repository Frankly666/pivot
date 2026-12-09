// @ts-nocheck
/* Step3 cut2 · display-only port of the inline run block.
 *
 * Source: /workspace/multica/packages/views/issues/components/inline-comment-run.tsx
 *   - inline (default) presentation JSX: lines ~313–383
 *   - expanded step list (`expandedSteps`): lines ~248–260
 *   - step row (`InlineStep` summary row): lines ~504–536
 *
 * NOT ported on purpose: useTaskMessages / useQuery / useActorName, cancel /
 * retry / switch-queued-agent mutations, stop button, full-log button,
 * transcript, reply / output bodies, ActorAvatar, Tooltip wrappers. None of
 * them are fed by kernel data here, and the request-issuing controls stay
 * unrendered. All display data arrives through the `data` prop.
 */
import { useId, useState } from 'react'
import { AlertCircle, Brain, ChevronRight, MessageSquare, Terminal } from 'lucide-react'
import { cn } from '../../components/cn'
import { StatusIcon } from '../status-icon'

export type InlineCommentRunState = any
export function useInlineCommentRunState(..._args: any[]) { return {} as any }

/** One kernel ledger event, projected for display. */
export interface InlineCommentRunStep {
  readonly id: string
  readonly kind?: string
  readonly summary: string
  readonly actor?: string
  readonly occurred_at?: string
}

/** Everything the inline run row shows; supplied by the caller (no hooks here). */
export interface InlineCommentRunData {
  /** Worker name for this task. */
  readonly name: string
  /** Status key handed to StatusIcon (Multica built-in key or kernel state). */
  readonly statusKey: string
  /** Status wording shown next to the icon. */
  readonly statusText: string
  /** Most recent step summary (the collapsed row's `stepLabel`). */
  readonly latestStep?: string | null
  /** Step list shown when expanded. */
  readonly steps?: readonly InlineCommentRunStep[]
}

const VISIBLE_STEP_COUNT = 12

/** InlineStep's summary row (upstream ~527–536), display only: no details body,
 * no tool-argument tooltip, no live spinner. */
function InlineStepRow({ step }: { step: InlineCommentRunStep }) {
  const kind = step.kind ?? ''
  const error = /error|fail/i.test(kind)
  const Icon = /tool|call|command|exec|shell|run/i.test(kind) ? Terminal
    : /think|reason/i.test(kind) ? Brain
    : error ? AlertCircle
    : MessageSquare
  return (
    <div className="min-w-0 text-caption">
      <div className="flex cursor-default list-none items-center gap-2 rounded-xs py-1.5">
        <Icon aria-hidden className={cn('size-3.5 shrink-0', error ? 'text-destructive' : 'text-muted-foreground')} />
        <span className={cn('min-w-0 flex-1 truncate', error && 'text-destructive')}>{step.summary}</span>
        {step.actor ? (
          <span className="max-w-[40%] shrink-0 truncate text-micro text-muted-foreground">{step.actor}</span>
        ) : null}
      </div>
    </div>
  )
}

function InlineCommentRunView({ data, className }: { data: InlineCommentRunData; className?: string }) {
  const [expanded, setExpanded] = useState(false)
  const [visibleCount, setVisibleCount] = useState(VISIBLE_STEP_COUNT)
  const regionId = useId()
  const steps = data.steps ?? []
  const stepLabel = data.latestStep ?? null
  const activityLabel = expanded ? '收起步骤' : '查看步骤'

  const expandedSteps = expanded && (
    <div id={regionId} className="min-w-0 space-y-1 mt-2">
      {steps.length === 0 && <p className="text-caption text-muted-foreground">暂无步骤</p>}
      {steps.length > visibleCount && (
        <button type="button" className="py-1 text-caption text-muted-foreground hover:text-foreground"
          onClick={() => setVisibleCount((count) => count + VISIBLE_STEP_COUNT)}>
          显示更早的 {steps.length - visibleCount} 步
        </button>
      )}
      {steps.slice(-visibleCount).map((step) => <InlineStepRow key={step.id} step={step} />)}
    </div>
  )

  return (
    <section aria-label={`${data.name} 的执行过程`} className={cn('@container/run min-w-0 py-2', className)}>
      <div className="flex min-h-7 min-w-0 items-center gap-2" data-run-summary-row>
        <span className="max-w-[30%] shrink-0 truncate text-body font-medium">{data.name}</span>
        <span className="flex min-w-0 max-w-[50%] shrink-0 items-center gap-1.5 whitespace-nowrap text-label text-muted-foreground"
          role="status" data-run-status>
          <StatusIcon status={data.statusKey} className="h-4 w-4 shrink-0" />
          <span className="truncate">{data.statusText}</span>
        </span>
        <button type="button"
          className="ml-auto flex min-w-0 shrink-0 items-center gap-1.5 rounded-xs py-1 text-left text-label text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          aria-label={stepLabel ? `${activityLabel} · ${stepLabel}` : activityLabel}
          aria-expanded={expanded} aria-controls={expanded ? regionId : undefined}
          onClick={() => setExpanded(!expanded)}>
          <span>{activityLabel}</span>
          {stepLabel && <span className="text-faint-foreground @max-[32rem]/run:hidden">· {stepLabel}</span>}
          <ChevronRight aria-hidden className={cn('size-3.5 shrink-0', expanded && 'rotate-90')} />
        </button>
      </div>
      <div className="pl-8">
        {expandedSteps}
      </div>
    </section>
  )
}

/**
 * Without `data` this renders nothing — comment-card.tsx and
 * process-activity-block.tsx still call it with the upstream
 * `run` / `viewState` / `presentation` shape, and their display is unchanged.
 */
export function InlineCommentRun(props?: any) {
  const data: InlineCommentRunData | null | undefined = props?.data
  if (!data) return null
  return <InlineCommentRunView data={data} className={props?.className} />
}

export function PlacedInlineCommentRun(props?: any) {
  return <InlineCommentRun {...props} />
}

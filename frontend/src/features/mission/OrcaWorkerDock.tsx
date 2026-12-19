import { isTaskPhase, statusFact } from './workerPresentation'
import type { ResolvedAppearance } from '../../lib/appearance'
import { ChevronUp } from 'lucide-react'
import { cn } from '@/lib/class-names'
import { translate } from '@/i18n/orca-i18n-pivot'
import { type OrcaWorkerGroup, type OrcaWorkerRow, compareWorkerDockCardRows, orcaWorkerCounts, workerDockGlyph } from './orcaChatAdapter'

const WORKER_DOCK_SURFACE_CLASS =
  'pointer-events-auto border border-border bg-chat-canvas bg-[linear-gradient(var(--color-chat-composer-surface),var(--color-chat-composer-surface))] text-foreground'
/* ── Worker chip / roster / sheet: Orca's WorkerDockPill, GroupedRows, Row, Sheet ── */

/** `workerDockStateLabel` with literal keys (a dynamic key registers no catalog ref). */
export function workerDockStateLabel(state: string): string {
  if (isTaskPhase(state)) return statusFact(state).label
  switch (state) {
    case 'waiting': case 'coordinator': return translate('components.native-chat.workerDock.coordinator', 'Waiting on coordinator')
    case 'starting': return translate('components.native-chat.workerDock.starting', 'Starting')
    case 'running': return translate('components.native-chat.workerDock.running', 'Running')
    case 'idle': return translate('components.native-chat.workerDock.idle', 'Idle')
    case 'saving': return translate('components.native-chat.workerDock.saving', 'Saving result…')
    case 'failed': return translate('components.native-chat.workerDock.failed', 'Failed')
    case 'unexpected': return translate('components.native-chat.workerDock.unexpected', 'Stopped unexpectedly')
    case 'stopping': return translate('components.native-chat.workerDock.stopping', 'Stopping…')
    case 'unavailable': return translate('components.native-chat.workerDock.unavailableState', 'Status unavailable')
    case 'needs-you': return translate('components.native-chat.workerDock.needsYou', 'Waiting on you')
    default: return state
  }
}

/** `formatShortTimeAgo` / `Age`: compact "now / 5m / 3h / 2d". */
export function shortTimeAgo(at: number, now: number): string {
  const delta = now - at
  if (delta < 0) return ''
  if (delta < 60_000) return '刚刚'
  const minutes = Math.floor(delta / 60_000)
  if (minutes < 60) return `${minutes} 分钟前`
  const hours = Math.floor(minutes / 60)
  if (hours < 24) return `${hours} 小时前`
  return `${Math.floor(hours / 24)} 天前`
}
function WorkerDockAge({ at, age }: { readonly at: number; readonly age: string }) {
  if (!age) return null
  return <span className="tabular-nums" title={new Date(at).toLocaleString('zh')}>{age}</span>
}

function WorkerDockChipDot({ glyph }: { readonly glyph: ReturnType<typeof workerDockGlyph> }) {
  return (
    <span aria-hidden="true" data-worker-dock-glyph={glyph} className="inline-flex size-3 shrink-0 items-center justify-center">
      <span className={cn('block size-2 rounded-full',
        (glyph === 'ask' || glyph === 'failed') && 'bg-destructive',
        glyph === 'queued' && 'bg-status-warning',
        glyph === 'done' && 'bg-status-success')} />
    </span>
  )
}

/** `WorkerDockChipLabel`: whole segments drop out before a dangling "·". */
function WorkerDockChipLabel({ label }: { readonly label: string }) {
  const [lead, ...rest] = label.split(' · ')
  return (
    <span data-worker-dock-pill-title="" className="flex h-[1lh] min-w-0 flex-wrap overflow-hidden">
      <span className={rest.length ? 'shrink-0' : 'min-w-0 truncate'}>{lead}</span>
      {rest.map((part, index) => <span key={index} className="shrink-0">{` · ${part}`}</span>)}
    </span>
  )
}

export function OrcaWorkerChip({ groups, label, glyph, spoken, expanded, onToggle }: {
  readonly groups: readonly OrcaWorkerGroup[]
  readonly label: string
  readonly glyph: ReturnType<typeof workerDockGlyph>
  readonly spoken: string
  readonly expanded: boolean
  readonly onToggle: (by: 'pointer' | 'key') => void
}) {
  const counts = orcaWorkerCounts(groups)
  const top = groups.flatMap((group) => [...group.rows]).sort(compareWorkerDockCardRows)[0]
  if (counts.total === 0) return null
  // Orca WorkerDockPill.tsx:100-120: `aria-label` only when the chip lists
  // workers of this chat and its whole spoken count differs from the latest
  // worker's title; the zh catalog's `chipLabel` leads with the visible text.
  const latest = top?.title ?? ''
  const ariaLabel = counts.total === 0 || latest === label ? undefined : translate(
    'components.native-chat.workerDock.chipLabel', '{{label}}, latest: {{title}}',
    { label: label || spoken, title: latest },
  )
  return (
    <div data-worker-dock-chip="" className={cn(WORKER_DOCK_SURFACE_CLASS, 'relative z-30 flex max-w-full overflow-hidden rounded-xl shadow-sm')}>
      <button type="button" data-worker-dock-pill="" aria-expanded={expanded}
        aria-label={ariaLabel}
        className={cn('flex h-6 w-full min-w-0 items-center justify-start gap-2 rounded-[inherit] pr-2.5 pl-3 text-xs whitespace-nowrap hover:bg-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring', expanded && 'bg-accent')}
        onClick={(event) => onToggle(event.detail === 0 ? 'key' : 'pointer')}>
        <WorkerDockChipDot glyph={glyph} />
        <WorkerDockChipLabel label={label} />
        <ChevronUp aria-hidden="true" className={cn('size-3 shrink-0 text-muted-foreground transition-transform duration-150 motion-reduce:transition-none', expanded && 'rotate-180')} />
      </button>
    </div>
  )
}

/** `WorkerDockRow` via Orca's `ActivityRowButton` columns: glyph / title+Age /
 * detail (state unless plain running, else progressNote). */
function OrcaWorkerRowView({ row, now, onOpen }: {
  readonly row: OrcaWorkerRow
  readonly now: number
  readonly onOpen: (row: OrcaWorkerRow) => void
}) {
  const state = workerDockStateLabel(row.state)
  const progressNote = row.state !== 'failed' && row.state !== 'unexpected' && row.state !== 'stopping'
    ? row.progressNote : null
  const detail = row.state !== 'running' ? state : progressNote
  // Keep visible text in reading order, then announce any additional context.
  const age = row.changedAt ? shortTimeAgo(row.changedAt, now) : ''
  const context = row.state === 'running' ? state : progressNote
  const glyph = workerDockGlyph(row)
  return (
    <div data-worker-dock-row={row.id} data-worker-dock-state={row.state}
      className="group/worker relative isolate flex min-w-0 rounded-md text-foreground hover:bg-accent has-focus-visible:bg-accent">
      <button type="button" data-worker-dock-open={row.id}
        aria-label={[row.name, row.title, age, detail, context].filter(Boolean).join(' · ')}
        onClick={() => onOpen(row)}
        className={cn(detail ? 'py-2' : 'py-1.5',
          'flex min-w-0 flex-1 items-start gap-2 rounded-md px-2 text-left focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring')}>
        <span className="flex h-5 w-4 shrink-0 items-center justify-center">
          <span className="pointer-events-none relative z-20 flex h-5 w-3 items-center justify-center">
            <WorkerDockChipDot glyph={glyph} />
          </span>
        </span>
        <span className="min-w-0 flex-1">
          <span className="flex min-w-0 items-baseline gap-2">
            <span className="orca-worker-name">{row.name}</span>
            <span className="min-w-0 flex-1 truncate text-[13px] font-medium text-foreground">{row.title}</span>
            <span className="shrink-0 text-2xs tabular-nums text-muted-foreground">
              <WorkerDockAge at={row.changedAt} age={age} />
            </span>
          </span>
          {detail ? <span data-worker-dock-detail="" className="block truncate text-2xs text-muted-foreground">{detail}</span> : null}
        </span>
      </button>
    </div>
  )
}

/** `WorkerDockGroupedRows`: both wrappers always drawn; named groups when both
 * kinds are listed. `WorkerDockRoster`'s card surface, bridge and animations. */
export function OrcaWorkerRoster({ scheme, groups, now, onOpen }: {
  readonly scheme: ResolvedAppearance
  readonly groups: readonly OrcaWorkerGroup[]
  readonly now: number
  readonly onOpen: (row: OrcaWorkerRow) => void
}) {
  const rows = groups.flatMap((group) => [...group.rows]).sort(compareWorkerDockCardRows)
  const agents = rows.filter((row) => row.kind === 'worker')
  const subagents = rows.filter((row) => row.kind === 'agent')
  const grouped = agents.length > 0 && subagents.length > 0
  const renderRow = (row: OrcaWorkerRow) => <OrcaWorkerRowView key={row.id} row={row} now={now} onOpen={onOpen} />
  return (
    <div data-worker-dock-panel="" data-worker-dock-card="" data-state="open" data-orca-chat-portal="" data-native-chat-scheme={scheme}
      className={cn(WORKER_DOCK_SURFACE_CLASS,
        'native-chat-appearance relative z-20 flex w-full max-w-[36.25rem] origin-bottom flex-col rounded-xl shadow-floating',
        'duration-150 data-[state=open]:animate-in data-[state=open]:fade-in-0 data-[state=open]:zoom-in-[0.985] data-[state=open]:slide-in-from-bottom-1 motion-reduce:data-[state=open]:animate-none',
        'after:absolute after:inset-x-0 after:top-full after:h-2.5')}>
      <div className="flex flex-col p-1.5">
        <div role="region" aria-label={translate('components.native-chat.workerDock.workersRegion', 'Workers')}
          className="scrollbar-sleek min-h-0 overflow-y-auto overscroll-contain" style={{ maxHeight: 'var(--worker-list-max, min(40vh, 320px))' }}>
          <div {...(grouped ? { role: 'group', 'aria-label': translate('components.native-chat.workerDock.workersRegion', 'Workers') } : {})}>
            {grouped ? <p data-worker-dock-group-label="" className="px-2 py-1 text-2xs text-muted-foreground">
              {translate('components.native-chat.workerDock.workersRegion', 'Workers')}</p> : null}
            {agents.map(renderRow)}
          </div>
          <div {...(grouped ? { role: 'group', 'aria-label': translate('components.native-chat.workerDock.agent', 'Subagent') } : {})}>
            {grouped ? <p data-worker-dock-group-label="" className="px-2 py-1 text-2xs text-muted-foreground">
              {translate('components.native-chat.workerDock.agent', 'Subagent')}</p> : null}
            {subagents.map(renderRow)}
          </div>
        </div>
      </div>
    </div>
  )
}

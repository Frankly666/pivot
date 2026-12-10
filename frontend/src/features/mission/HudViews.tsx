/* HY4 · The four HUD views at the top of the right drawer's content.
 *
 * Structure borrowed from the reference workbench (main trunk / dispatch
 * branches / duration capsule / +N fold / top filter counts / folded process
 * summary / deliverables), rendered strictly with Multica donor components and
 * Multica tokens — no closed-source skin, no invented colors.
 *
 * Donor seams:
 *   Tabs / TabsList(variant="line") / TabsTrigger / TabsContent
 *     (packages/ui/components/ui/tabs.tsx → vendor/multica/product/tabs.tsx)
 *   TimelineHandoff (shims/workflows/timeline-handoff.tsx) — handed-to row
 *   Stepper vertical separator (packages/ui/components/ui/stepper.tsx:347-360)
 *   SubIssuesAgentWorkingChip's avatar stack +N (sub-issues-agent-working-chip.tsx:64-72)
 *   ProcessActivityBlock (vendor/multica/product/process-activity-block.tsx)
 *   DiffStatLabel (TaskTimeline.tsx) — existing DiffStat display
 *   SubTaskList / SubTaskRow (real WorkItemDto children)
 *   DeliverablesSection's FileRow (deliverables-section.tsx:112-160)
 */
import { useMemo, useState, type ReactNode } from 'react'
import { ChevronRight, Clock, FileText } from 'lucide-react'
import type { ArtifactDto, GateDto, MessageDto, TaskEventDto, WorkItemDto } from '../../contracts/api'
import { cn } from '../../vendor/multica/components/cn'
import { ActorAvatar } from '../../vendor/multica/components/actor-avatar'
import { StatusIcon } from '../../vendor/multica/product/status-icon'
import { TimelineHandoff } from '../../vendor/multica/product/shims/workflows/timeline-handoff'
import { Tabs, TabsList, TabsTrigger, TabsContent } from '../../vendor/multica/product/tabs'
import { useT } from '../../vendor/multica/product/shims/i18n'
import { useProcessFoldState, DonorProcessBlock } from '../../vendor/multica/product/donor-mounts'
import { SubTaskList } from './SubTaskList'
import { DiffStatLabel } from './TaskTimeline'
import { readDiffHint } from './timelineDiff'
import { messageTaskRef, taskEventToFeedEntry } from './activityFeedAdapter'
import { KernelTransport } from '../../lib/transport'
import {
  MAX_PARALLEL_BRANCHES, buildDispatches, buildTimelineNodes, buildTurns, clarifyGateFor,
  collectArtifacts, dispatchIdentity, formatDuration, hudFieldAvailability, matchesTimelineFilter,
  processSummary, timelineFilterCounts,
  type HudDispatch, type HudTimelineFilter, type HudTimelineNode,
} from './hudData'

export type HudTabValue = 'conversation' | 'timeline' | 'subtasks' | 'deliverables'
const HUD_TABS: readonly { readonly value: HudTabValue; readonly label: string }[] = [
  { value: 'conversation', label: '对话' },
  { value: 'timeline', label: '时间线' },
  { value: 'subtasks', label: '子任务' },
  { value: 'deliverables', label: '改动与产物' },
]

export interface HudViewsProps {
  readonly state: {
    readonly messages: readonly MessageDto[]
    readonly items: readonly WorkItemDto[]
    readonly gates: readonly GateDto[]
  }
  /** The open task (task peek), or null for the global Super Agent drawer. */
  readonly item?: WorkItemDto | null
  /** Real TaskDetailDto.events for the process fold; empty when unavailable. */
  readonly events?: readonly TaskEventDto[]
  readonly onSelectTask?: (child: WorkItemDto) => void
  /** The conversation column (existing MulticaActivityFeed, ONE bottom composer). */
  readonly conversation: ReactNode
  /** Optional real gate row from the existing feed; shown under 对话 only. */
  readonly gateAction?: ReactNode
  readonly now?: number
}

/* ── Filter counts (reference: 全部 11 · 互发 7 · 出错 0), Multica token chips ── */
function TimelineFilterBar({ value, onChange, counts }: {
  readonly value: HudTimelineFilter
  readonly onChange: (next: HudTimelineFilter) => void
  readonly counts: Readonly<Record<HudTimelineFilter, number>>
}) {
  const { t } = useT('issues')
  const filters: readonly { value: HudTimelineFilter; label: string }[] = [
    { value: 'all', label: t(($: any) => $.timeline.filter_all) },
    { value: 'handoffs', label: '派发互传' },
    { value: 'failed', label: '失败' },
  ]
  return (
    <div aria-label={t(($: any) => $.timeline.filter_label)} data-hud-timeline-filter className="flex flex-wrap items-center gap-2">
      {filters.map((filter) => {
        const active = value === filter.value
        return (
          <button key={filter.value} type="button" aria-pressed={active}
            onClick={() => onChange(filter.value)}
            className={cn(
              'inline-flex items-center gap-1 whitespace-nowrap rounded-md px-2 py-0.5 text-caption font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
              active ? 'bg-muted text-foreground' : 'text-muted-foreground hover:text-foreground',
            )}>
            <span>{filter.label}</span>
            <span className="text-micro tabular-nums text-muted-foreground">{counts[filter.value]}</span>
          </button>
        )
      })}
    </div>
  )
}

/* ── +N fold: SubIssuesAgentWorkingChip's rounded-full muted avatar stack ── */
function BranchFold({ dispatches }: { readonly dispatches: readonly HudDispatch[] }) {
  const [open, setOpen] = useState(false)
  const count = dispatches.length
  if (count === 0) return null
  return (
    <div className="ml-6 mt-1.5" data-hud-branch-fold={count}>
      <button type="button" aria-expanded={open}
        onClick={() => setOpen(!open)}
        className="inline-flex shrink-0 items-center gap-1.5 rounded-full bg-muted/60 px-2 py-0.5 text-micro font-medium tabular-nums text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
        <span className="flex shrink-0 items-center -space-x-1">
          {dispatches.slice(0, MAX_PARALLEL_BRANCHES).map((dispatch) => (
            <span key={dispatch.task.id} className="inline-flex rounded-full ring-2 ring-background">
              <ActorAvatar name={dispatchIdentity(dispatch.task)} actorType="agent" size="xs" />
            </span>
          ))}
        </span>
        <span>+{count}</span>
      </button>
      {open ? (
        <div className="mt-1.5 flex flex-col gap-1.5" data-hud-branch-fold-open>
          {dispatches.map((dispatch) => <DispatchBranch key={dispatch.task.id} dispatch={dispatch} />)}
        </div>
      ) : null}
    </div>
  )
}

/** TimelineHandoff's handed-to row + StatusIcon + duration capsule. */
function DispatchBranch({ dispatch }: { readonly dispatch: HudDispatch }) {
  const duration = formatDuration(dispatch.durationMs)
  return (
    <div className="min-w-0 rounded-md bg-muted/30 px-2 py-1.5" data-hud-dispatch={dispatch.task.id}>
      <div className="flex min-w-0 items-center gap-1.5 text-caption">
        <StatusIcon status={dispatch.task.state} className="h-4 w-4 shrink-0" />
        <span className="min-w-0 flex-1 truncate font-medium text-foreground">{dispatch.label}</span>
        {duration ? (
          <span className="inline-flex shrink-0 items-center gap-1 rounded-xs bg-muted px-1.5 py-0.5 text-micro tabular-nums text-muted-foreground" data-hud-duration={dispatch.durationMs}>
            <Clock aria-hidden="true" className="size-3" />{duration}
          </span>
        ) : null}
      </div>
      <TimelineHandoff details={{
        handoff_to_id: dispatchIdentity(dispatch.task),
        handoff_to_name: dispatchIdentity(dispatch.task),
        handoff_note: dispatch.task.goal,
        handoff_run: dispatch.startedAt ? 'true' : 'false',
      }} />
      <div className="ml-6 flex flex-wrap items-center gap-1.5 text-micro text-muted-foreground">
        <span data-hud-dispatch-status>{dispatch.status}</span>
        {dispatch.task.latest_result ? <span className="truncate">· {dispatch.task.latest_result}</span> : null}
      </div>
    </div>
  )
}

/** Own anchored branches of one turn, including the ones behind the +N fold. */
function dispatchesForTurn(node: HudTimelineNode, folded: Readonly<Record<string, readonly HudDispatch[]>>): readonly HudDispatch[] {
  return [...node.dispatches, ...(folded[node.turn.turnId] ?? [])]
}

/** Stepper's vertical separator/spine recipe (stepper.tsx:347-360 and
 *  process-activity-block.tsx's before:bg-surface-border spine). */
function TimelineTrunk({ nodes, filter, folded }: {
  readonly nodes: readonly HudTimelineNode[]
  readonly filter: HudTimelineFilter
  readonly folded: Readonly<Record<string, readonly HudDispatch[]>>
}) {
  return (
    <div className="relative flex flex-col gap-2.5 before:pointer-events-none before:absolute before:left-[7.5px] before:top-2.5 before:bottom-2.5 before:w-px before:bg-surface-border"
      data-hud-timeline-trunk>
      {nodes.map((node) => {
        const own = dispatchesForTurn(node, folded)
        const branches = own.filter((dispatch) => matchesTimelineFilter(dispatch, filter))
        const visible = branches.slice(0, MAX_PARALLEL_BRANCHES)
        const extraFolded = branches.slice(MAX_PARALLEL_BRANCHES)
        if (visible.length === 0 && extraFolded.length === 0 && filter !== 'all') return null
        return (
          <div key={node.turn.turnId} className="relative z-10 min-w-0" data-hud-turn={node.turn.turnId}>
            <div className="flex min-w-0 items-center gap-2 text-label text-muted-foreground">
              <span className="relative z-10 flex w-4 shrink-0 justify-center bg-background">
                <span className="size-2 rounded-full bg-brand" aria-hidden="true" />
              </span>
              <span className="min-w-0 flex-1 truncate font-medium text-foreground">
                {node.turn.messages[0]?.text ?? node.turn.turnId}
              </span>
              <time className="shrink-0 text-caption tabular-nums text-muted-foreground" dateTime={node.turn.createdAt}>
                {new Date(node.turn.createdAt).toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', hour12: false })}
              </time>
            </div>
            <div className="ml-6 mt-1.5 flex flex-col gap-1.5" data-hud-turn-branches>
              {visible.map((dispatch) => <DispatchBranch key={dispatch.task.id} dispatch={dispatch} />)}
              <BranchFold dispatches={extraFolded} />
            </div>
          </div>
        )
      })}
    </div>
  )
}

/** 对话内过程折叠摘要行：ProcessActivityBlock + existing DiffStat, with a
 *  one-line header like 「2 次编辑 · 1 条命令 +42 −2」 and no invented data. */
function ProcessFold({ events }: { readonly events: readonly TaskEventDto[] }) {
  const fold = useProcessFoldState()
  const [open, setOpen] = useState(false)
  const summary = useMemo(() => processSummary(events), [events])
  const rows = useMemo(() => (summary?.events ?? []).map(taskEventToFeedEntry), [summary])
  if (!summary) return null
  const hint = readDiffHint({ id: 'hud', kind: '', summary: '', actor: '', occurred_at: '', additions: summary.additions, deletions: summary.deletions })
  const groupId = 'hud-process-fold'
  return (
    <section className="min-w-0" aria-label="过程折叠摘要" data-hud-process-fold>
      <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}
        className="-mx-2 flex w-[calc(100%+1rem)] min-w-0 items-center gap-2 rounded-md px-2 py-1 text-left text-label text-muted-foreground transition-colors hover:bg-surface-hover hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
        <ChevronRight aria-hidden="true" className={cn('size-3 shrink-0 text-faint-foreground transition-transform duration-150 ease-[cubic-bezier(0.23,1,0.32,1)] motion-reduce:transition-none', open && 'rotate-90')} />
        <span className="min-w-0 flex-1 truncate" data-hud-process-summary>{summary.text}</span>
        {hint ? <DiffStatLabel hint={hint} /> : null}
      </button>
      {open ? (
        <div className="mt-1.5" data-hud-process-fold-open>
          <DonorProcessBlock events={rows} groupId={groupId} fold={fold} />
        </div>
      ) : null}
    </section>
  )
}

/** DeliverablesSection's FileRow recipe, fed by task artifacts only. */
function ArtifactRow({ artifact, task, href }: { readonly artifact: ArtifactDto; readonly task: WorkItemDto; readonly href: string }) {
  return (
    <div className="group relative flex items-center rounded-md transition-colors hover:bg-accent/50" data-hud-artifact={artifact.sha256}>
      <a className="flex min-w-0 flex-1 items-center gap-2 rounded-md px-2 py-2 text-left text-caption"
        href={href} target="_blank" rel="noopener noreferrer" title={artifact.title}>
        <FileText aria-hidden="true" className="size-3.5 shrink-0 text-muted-foreground" />
        <span className="min-w-0 truncate">{artifact.title}</span>
        <span className="ml-auto shrink-0 pl-2 text-micro tabular-nums text-muted-foreground">
          {artifact.size != null && artifact.size > 0 ? `${artifact.size} B` : null}
        </span>
      </a>
      {task.id ? <span className="sr-only">{task.goal}</span> : null}
    </div>
  )
}

function DeliverablesView({ rows, events }: {
  readonly rows: readonly { readonly task: WorkItemDto; readonly artifact: ArtifactDto }[]
  readonly events: readonly TaskEventDto[]
}) {
  const { t } = useT('issues')
  const transport = useMemo(() => new KernelTransport(), [])
  const diffs = events.filter((event) => event.additions != null || event.deletions != null)
  if (rows.length === 0 && diffs.length === 0) {
    return <p className="text-caption text-muted-foreground" data-hud-deliverables-empty>暂无产物与改动</p>
  }
  return (
    <div className="flex flex-col gap-2" data-hud-deliverables>
      {rows.length > 0 ? (
        <section aria-label="任务产物" data-hud-deliverables-files>
          <h3 className="mb-1 text-caption text-muted-foreground">{t(($: any) => $.deliverables.section_title)} · {rows.length}</h3>
          <div className="px-2">
            {rows.map(({ task, artifact }, index) => (
              <ArtifactRow key={`${artifact.sha256}-${index}`} artifact={artifact} task={task} href={transport.resolveHref(artifact.uri)} />
            ))}
          </div>
        </section>
      ) : null}
      {diffs.length > 0 ? (
        <section aria-label="改动" data-hud-deliverables-diffs>
          <h3 className="mb-1 text-caption text-muted-foreground">改动 · {diffs.length}</h3>
          <div className="flex flex-col gap-1 px-2">
            {diffs.map((event) => {
              const hint = readDiffHint(event)
              return (
                <div key={event.id} className="flex min-w-0 items-center gap-2 text-caption">
                  <span className="min-w-0 flex-1 truncate text-muted-foreground">{event.path ?? event.summary}</span>
                  {hint ? <DiffStatLabel hint={hint} /> : null}
                </div>
              )
            })}
          </div>
        </section>
      ) : null}
    </div>
  )
}

/** The four Multica line tabs at the top of the drawer content. */
export function HudViews({ state, item = null, events = [], onSelectTask, conversation, gateAction, now = Date.now() }: HudViewsProps) {
  const [tab, setTab] = useState<HudTabValue>('conversation')
  const [filter, setFilter] = useState<HudTimelineFilter>('all')
  const conversationMessages = useMemo(
    () => state.messages.filter((message) => (item ? messageTaskRef(message) === item.id : messageTaskRef(message) === null)),
    [state.messages, item],
  )
  const turns = useMemo(() => buildTurns(conversationMessages), [conversationMessages])
  const dispatches = useMemo(() => buildDispatches(state.items, item?.id ?? null, now), [state.items, item, now])
  const nodes = useMemo(() => buildTimelineNodes(turns, dispatches), [turns, dispatches])
  const counts = useMemo(() => timelineFilterCounts(nodes), [nodes])
  const folded = useMemo(() => {
    const map: Record<string, readonly HudDispatch[]> = {}
    for (const node of nodes) {
      const extra = dispatches.filter((dispatch) => dispatch.turnId === node.turn.turnId).slice(MAX_PARALLEL_BRANCHES)
      if (extra.length > 0) map[node.turn.turnId] = extra
    }
    return map
  }, [nodes, dispatches])
  // P0 read-model availability + the task-level clarify gate binding are read
  // when the kernel emits them; absent fields never produce invented displays.
  const availability = useMemo(() => hudFieldAvailability(state.items), [state.items])
  const clarify = useMemo(() => (item ? clarifyGateFor(item, state.gates) : null), [item, state.gates])
  const artifacts = useMemo(() => (item ? collectArtifacts(item, state.items) : []), [item, state.items])
  void [availability, clarify]
  return (
    <Tabs value={tab} onValueChange={(value) => setTab(value as HudTabValue)} className="flex min-h-0 flex-1 flex-col" data-hud-tabs>
      <div className="shrink-0 border-b border-border px-4" data-hud-tabs-bar>
        <TabsList variant="line" className="w-full">
          {HUD_TABS.map((entry) => (
            <TabsTrigger key={entry.value} value={entry.value}>{entry.label}</TabsTrigger>
          ))}
        </TabsList>
      </div>
      <TabsContent value="conversation" className="flex min-h-0 flex-1 flex-col" data-hud-tab="conversation">
        {events.length > 0 || gateAction ? (
          <div className="shrink-0 px-4 py-2" data-hud-conversation-header>
            <ProcessFold events={events} />
            {gateAction ?? null}
          </div>
        ) : null}
        {conversation}
      </TabsContent>
      <TabsContent value="timeline" className="min-h-0 overflow-y-auto px-4 py-3" data-hud-tab="timeline">
        <TimelineFilterBar value={filter} onChange={setFilter} counts={counts} />
        <div className="mt-3">
          {turns.length === 0 ? (
            <p className="text-caption text-muted-foreground" data-hud-timeline-empty>暂无对话回合</p>
          ) : (
            <TimelineTrunk nodes={nodes} filter={filter} folded={folded} />
          )}
        </div>
        {dispatches.length === 0 ? (
          <p className="mt-3 text-caption text-muted-foreground" data-hud-dispatch-unavailable>
            派发分支需要内核的 created_by_turn 字段；当前响应里没有可挂靠的派发数据。
          </p>
        ) : null}
      </TabsContent>
      <TabsContent value="subtasks" className="min-h-0 overflow-y-auto px-4 py-3" data-hud-tab="subtasks">
        {item && onSelectTask ? <SubTaskList parent={item} tasks={state.items} onSelect={onSelectTask} /> : null}
        {item && onSelectTask && state.items.some((task) => task.parent_task_id === item.id) ? null : (
          <p className="text-caption text-muted-foreground" data-hud-subtasks-empty>暂无子任务</p>
        )}
      </TabsContent>
      <TabsContent value="deliverables" className="min-h-0 overflow-y-auto px-4 py-3" data-hud-tab="deliverables">
        <DeliverablesView rows={artifacts} events={events} />
      </TabsContent>
    </Tabs>
  )
}

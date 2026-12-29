import { useMemo } from 'react'
import { ChevronRight, ListChecks } from 'lucide-react'
import type { CardActionRequest, GateDto, WorkItemDto } from '../../contracts/api'
import type { PromptPreview } from './PromptBubble'
import type { TurnStatusView } from '../../lib/turnStatus'
import type { OrcaChatMessage, OrcaToolCall } from './orcaChatAdapter'
import type { OrcaTurnSlot } from './orcaTurnSlots'
import type { ComposerContext } from './OrcaComposer'
import { EarlierRows, useHistoryWindow } from '../../ui/HistoryWindow'
import { cn } from '../../shared/orca/classNames'
import { OrcaMessageRow, chatEventLabel } from './OrcaMessageRow'
import { LiveTurnStatus, TaskProcessDisclosure } from './TurnActivityLine'
import { OrcaWorkingStatus, OrcaReasoningRow, OrcaToolRun } from './OrcaRows'
import { OrcaDispatchedRoster } from './InlineDispatchCard'

export interface OrcaTranscriptRowsProps {
  readonly items: readonly { id: string; kind: 'row' | 'activity' | 'notes'; slot?: OrcaTurnSlot; group?: OrcaChatMessage[]; count?: number }[]
  readonly taskState?: WorkItemDto['state']
  readonly turnStatus?: TurnStatusView
  readonly taskId?: string
  readonly composer?: ComposerContext
  readonly working: boolean
  readonly onOpenTask?: (item: WorkItemDto) => void
  readonly onAction?: (request: CardActionRequest) => Promise<void>
  readonly dispatchGates?: readonly GateDto[]
  readonly onSend: (text: string, handles?: readonly string[], preview?: PromptPreview) => Promise<unknown>
  readonly onReeditDraft?: (text: string) => void
  readonly onRegenerateTurn?: (text: string) => void
  readonly dispatchedTasks: (turnId: string) => readonly OrcaToolCall[]
  readonly useDisclosure: (key: string, initial?: boolean) => { open: boolean; setOpen: (value: boolean) => void }
  readonly readDisclosure: (key: string) => boolean | undefined
  readonly writeDisclosure: (key: string, open: boolean) => void
  readonly expandedTurns: ReadonlySet<string>
  readonly toggleTurn: (turnId: string) => void
  readonly latestAssistantId: string | null
  readonly initialMsgIds: ReadonlySet<string>
  readonly conclusionIds: ReadonlySet<string>
  readonly artifactCount: number
  readonly onOpenDeliverables?: () => void
  readonly timings: readonly { turnId: string; workedSeconds: number | null }[]
}

export function OrcaTranscriptRows({ items, taskState, turnStatus, taskId, composer, working, onOpenTask, onAction, dispatchGates = [],
  onSend, onReeditDraft, onRegenerateTurn, dispatchedTasks, useDisclosure, readDisclosure, writeDisclosure,
  expandedTurns, toggleTurn, latestAssistantId, initialMsgIds, conclusionIds, artifactCount, onOpenDeliverables, timings }: OrcaTranscriptRowsProps) {
  const turnPromptMap = useMemo(() => {
    const map = new Map<string, string>(); let lastPrompt = ''
    for (const entry of items) if (entry.kind === 'row' && entry.slot?.row.kind === 'message') {
      if (entry.slot.row.message.role === 'user') { lastPrompt = entry.slot.row.message.text; if (entry.slot.turnKey) map.set(entry.slot.turnKey, lastPrompt) }
      else if (entry.slot.row.message.role === 'assistant' && entry.slot.turnKey && !map.has(entry.slot.turnKey) && lastPrompt) map.set(entry.slot.turnKey, lastPrompt)
    }
    return map
  }, [items])
  const turnWorkedMap = useMemo(() => new Map(timings.map(timing => [timing.turnId, timing.workedSeconds])), [timings])
  const content: React.ReactNode[] = []
  for (const item of items) {
    if (item.kind === 'activity' && item.group) {
      const open = readDisclosure(item.id) ?? false
      if (taskState) content.push(<TaskProcessDisclosure key={item.id} group={item.group} open={open} onToggle={() => writeDisclosure(item.id, !open)} />)
      else {
        const latest = item.group.at(-1)?.event
        const detailId = 'chat-activity-' + item.id.replace(/[^a-zA-Z0-9_-]/g, '-')
        content.push(<div data-chat-activity="" key={item.id} data-open={open || undefined}><button type="button" aria-expanded={open} aria-controls={detailId} onClick={() => writeDisclosure(item.id, !open)}>
          <ListChecks size={16} aria-hidden /><strong className="chat-activity__label">执行记录 · {item.group.length}</strong>
          <span className="chat-activity__latest">{latest?.kind === 'progress' && latest.summary.trim() ? latest.summary : latest ? chatEventLabel(latest.kind) : ''}</span><ChevronRight size={16} aria-hidden /></button>
          {open && <div id={detailId} className="chat-activity__details"><ActivityDetails group={item.group} /></div>}</div>)
      }
      continue
    }
    if (item.kind === 'notes') { const open = readDisclosure('notes') ?? false; content.push(<button key="notes" type="button" className="worker-notes" aria-expanded={open} onClick={() => writeDisclosure('notes', !open)}>{open ? '收起' : '展开'}执行思考 · {item.count} 条</button>); continue }
    const slot = item.slot
    if (!slot) continue
    const { row, status, turnKey } = slot
    const failed = row.kind === 'message' && ['aborted', 'failed'].includes(row.message.delivery ?? '')
    const recordedTurn = !taskState && turnStatus && turnKey ? turnStatus.get(turnKey) : null
    const hasRecordedSteps = Boolean(recordedTurn && (recordedTurn.steps.length > 0 || recordedTurn.thinking))
    const statusRow = status && (!failed || slot.turnFolds) ? status.workedSeconds === null
      ? <LiveTurnStatus view={turnStatus} turnId={turnKey} taskId={taskId} startedAt={status.startedAt} disconnected={composer?.connected === false} fallbackLabel={taskState ? '正在汇总任务回执…' : '正在分析请求…'} />
      : taskState && slot.turnFolds && turnKey ? <OrcaWorkingStatus disconnected={composer?.connected === false} startedAt={status.startedAt} workedSeconds={status.workedSeconds} expanded={expandedTurns.has(turnKey)} onToggle={() => toggleTurn(turnKey)} joinsBelow />
      : hasRecordedSteps ? <LiveTurnStatus view={turnStatus} turnId={turnKey} />
      : slot.turnFolds && turnKey ? <OrcaWorkingStatus disconnected={composer?.connected === false} startedAt={status.startedAt} workedSeconds={status.workedSeconds} expanded={expandedTurns.has(turnKey)} onToggle={() => toggleTurn(turnKey)} joinsBelow /> : null : null
    const isAssistantMsg = row.kind === 'message' && row.message.role === 'assistant' && !row.message.event
    const settledWorked = isAssistantMsg && !hasRecordedSteps && !slot.turnFolds && turnKey
      ? turnWorkedMap.get(turnKey) : undefined
    const isFreshArrival = Boolean(isAssistantMsg && row.id === latestAssistantId && !initialMsgIds.has(row.id))
    const isTaskConclusion = Boolean(taskState && row.kind === 'message' && conclusionIds.has(row.id))
    const promptText = isAssistantMsg && turnKey ? turnPromptMap.get(turnKey) : undefined
    const node = row.kind === 'run' ? <OrcaToolRun calls={row.calls} disclosure={useDisclosure(`run:${row.id}`, false)} />
      : row.kind === 'roster' ? <OrcaDispatchedRoster onOpenTask={onOpenTask} onAction={onAction} gates={dispatchGates} calls={turnKey ? dispatchedTasks(turnKey) : []} disclosure={useDisclosure(`roster:${row.id}`, false)} />
      : row.message.role === 'reasoning' ? <OrcaReasoningRow message={row.message} disclosure={useDisclosure(`reasoning:${row.id}`, false)} />
      : <OrcaMessageRow message={row.message} reveal={isFreshArrival} workedSeconds={settledWorked} onReedit={onReeditDraft} forceShowActions={row.id === latestAssistantId}
        onEditSubmit={row.message.role === 'user' && !working && composer?.connected !== false ? async text => { await onSend(text) } : undefined}
        onRegenerate={onRegenerateTurn && promptText && !working ? () => onRegenerateTurn(promptText) : undefined}
        conclusion={isTaskConclusion ? (taskState === 'done' ? 'delivered' : 'reply') : undefined}
        artifactCount={isTaskConclusion ? artifactCount : 0} onOpenDeliverables={isTaskConclusion ? onOpenDeliverables : undefined} />
    content.push(<div key={row.id} data-chat-row-id={row.id} data-chat-row={row.kind === 'message' ? row.message.role : row.kind} data-chat-row-kind={row.kind}
      className={cn('orca-chat-row flex flex-col gap-4', slot.continuesTurn && !slot.endsBlock && !(slot.endsResponse && !slot.activeTurnIsWorking) && '-mb-2')}>
      {slot.statusAbove ? statusRow : null}{slot.drawsRow ? node : null}{slot.statusAbove ? null : statusRow}</div>)
  }
  return <>{content}</>
}

export function ActivityDetails({ group }: { group: readonly OrcaChatMessage[] }) {
  const history = useHistoryWindow(group, { scope: group[0]!.id, id: message => message.id })
  return <div className="chat-activity__list"><EarlierRows history={history} noun="执行记录" />{history.shown.map(message => <OrcaMessageRow key={message.id} message={message} />)}</div>
}

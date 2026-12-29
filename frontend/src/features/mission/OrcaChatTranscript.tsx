import type { PromptPreview } from './PromptBubble'
import { getMotionPreference, getAppearanceMode, resolveAppearance, subscribeAppearance } from '../../lib/appearance'
import { useSyncExternalStore, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties } from 'react'
import { type WorkItemDto } from '../../contracts/api'
import { ArrowDown, Bot, ChevronRight, FileSearch, ListChecks, ListTodo, Terminal, X } from 'lucide-react'
import { SuperAgentMark } from '../../ui/PivotBrandMarks'
import { ModeBadgeIcon } from '../../ui/ModeBadgeIcon'
import { AgentCurveLoader } from '../../ui/AgentCurveLoader'
import { ChatTurnNav, type ChatTurnNavSource } from '../../ui/ChatTurnNav'
import { shortModelId } from './composerModels'
import { cn } from '@/lib/class-names'
import { translate, i18n } from '@/i18n/orca-i18n-pivot'
import { components } from '@/i18n/locales/zh.json'
import type { TurnStatusView } from '../../lib/turnStatus'
import { type OrcaChatMessage, type OrcaToolCall, type OrcaTurnTiming, type OrcaWorkerGroup, compareWorkerDockCardRows, orcaWorkerCounts, workerDockChipLabel, workerDockGlyph, workerDockSummary } from './orcaChatAdapter'
import { activityRows, classifyTaskTranscript } from './chatLifecycle'
import { orcaWorkerRosterMeasuredVars } from './orcaWorkerDockMeasure'
import { EarlierRows, useHistoryWindow } from '../../ui/HistoryWindow'
import { EMPTY_TICKS, OverlayScrollbar, type ScrollRailTick } from '../../ui/OverlayScrollbar'
import { buildOrcaTurnSlots, type OrcaTurnSlot } from './orcaTurnSlots'
import { NATIVE_CHAT_TRANSCRIPT_COLUMN_CLASS, useOrcaDisclosures, OrcaWorkingStatus, OrcaReasoningRow, OrcaToolRun, OrcaDispatchedRoster, groupRunsWithDispatches } from './OrcaRows'
import { chatEventLabel, OrcaMessageRow } from './OrcaMessageRow'
import { LiveTurnStatus, TaskProcessDisclosure, WorkerProgressLine } from './TurnActivityLine'
import { OrcaWorkerChip, OrcaWorkerRoster } from './OrcaWorkerDock'
import { OrcaWorkerSheet } from './OrcaWorkerSheet'
import { type ComposerContext, OrcaComposer } from './OrcaComposer'
import './orcaTranscript.css'

// Orca's own catalog loader feeds Electron `?url` assets; in Pivot2 the vendored
// zh catalog is added in-memory through the same i18n instance `translate()` reads.
if (!i18n.hasResourceBundle('zh', 'translation')) {
  i18n.addResourceBundle('zh', 'translation', { components: { 'native-chat': components['native-chat'] } }, false, false, { skipCopy: true })
}
void i18n.changeLanguage('zh')

const NATIVE_CHAT_APPEARANCE_ROOT_CLASS = 'native-chat-appearance bg-chat-canvas'

const WORKER_DOCK_FLOAT_CLASS = 'pointer-events-none relative h-0 shrink-0'
/** Orca's `nativeChatAppearanceStyle()` at its default settings (13px text,
 * 14px UI, 20px line height, 12px code, comfortable 46rem column). */
const NATIVE_CHAT_APPEARANCE_STYLE: CSSProperties = {
  '--chat-font-size': '13px',
  '--chat-ui-font-size': '14px',
  '--chat-line-height': '20px',
  '--chat-prose-line-height': '20px',
  '--chat-code-font-size': '12px',
  '--chat-content-max-width': '46rem',
  '--chat-inline-code-ratio': `${12 / 13}em`,
  '--chat-estimated-line-height': 22,
  '--chat-estimated-chars-per-line': 96,
  '--chat-estimated-spacing-scale': 1,
  '--chat-code-font-family': 'var(--font-mono)',
  '--chat-font-family': 'var(--font-sans)',
  '--chat-foreground-mix': '88%',
  '--chat-strong-mix': '98%',
} as CSSProperties

/* ── The chat surface itself ───────────────────────────────────────────────── */

export interface OrcaChatViewProps {
  readonly resultAction?: React.ReactNode
  readonly workActivity?: React.ReactNode
  readonly outbox?: readonly React.ReactNode[]
  readonly onOpenTask?: (item: WorkItemDto) => void
  readonly composer?: ComposerContext
  readonly title: string
  readonly messages: readonly OrcaChatMessage[]
  readonly timings?: readonly OrcaTurnTiming[]
  readonly foldWorker?: boolean
  readonly working?: boolean
  readonly workerGroups?: readonly OrcaWorkerGroup[]
  /** Kernel `task` items dispatched by a turn, for Orca's runAgent clause. */
  readonly dispatchedTasks?: ((turnId: string) => readonly OrcaToolCall[]) | null
  /** Turns whose assistant `task_ref` blocks prove a durable roster/task row. */
  readonly dispatchedTurnKeys?: ReadonlySet<string>
  readonly onSend: (text: string, handles?: readonly string[], preview?: PromptPreview) => Promise<unknown>
  readonly onStop?: () => void
  readonly onClose?: () => void
  readonly seed?: string | null
  /** Stable key for disclosures (Orca's memoryKey). */
  readonly memoryKey: string
  readonly taskId?: string
  readonly taskState?: WorkItemDto['state']
  readonly artifactCount?: number
  readonly turnStatus?: TurnStatusView
  readonly onOpenDeliverables?: () => void
  readonly readyAgentCount?: number
  readonly mainModel?: string
  readonly onOpenExecutors?: () => void
  readonly onReeditDraft?: (text: string) => void
  readonly onRegenerateTurn?: (promptText: string) => void
}

const GLOBAL_STARTERS = [
  { icon: Bot, title: '查看在线 Agent 与模型', desc: '核对本机主机、可用 CLI 与默认策略', text: '我现在的执行机和可用 Agent 有哪些？分别配了什么模型和权限？' },
  { icon: ListTodo, title: '梳理当前看板进度', desc: '汇总进行中、待审批与下一步优先项', text: '帮我查看当前看板上的任务进度和待处理事项，并给出优先级建议。' },
  { icon: FileSearch, title: '派发只读调研任务', desc: '让后台 Agent 查阅资料并产出报告', seed: '帮我调研：' },
  { icon: Terminal, title: '派发代码修改任务', desc: '在隔离 worktree 中改代码并跑测试', seed: '帮我修改代码：' },
] as const

function cssEscapeId(id: string): string {
  return typeof CSS !== 'undefined' && typeof CSS.escape === 'function' ? CSS.escape(id) : id
}
const selectChatRow = (id: string) => `[data-chat-row-id="${cssEscapeId(id)}"]`
function stripPreview(raw: string): string {
  return raw.replace(/```[\s\S]*?```/g, '[代码块]').replace(/`([^`]+)`/g, '$1').replace(/^[#>*\-\d.]+\s+/gm, '').replace(/[*_~]+/g, '').replace(/\s+/g, ' ').trim()
}

type TranscriptItem =
  | { id: string; kind: 'row'; slot: OrcaTurnSlot }
  | { id: string; kind: 'activity'; group: OrcaChatMessage[] }
  | { id: string; kind: 'notes'; count: number }

/** Count the rows the user can see. Folded work still belongs to its prompt,
 * and a run of routine events remains a single disclosure across page edges. */
function transcriptItems(
  slots: readonly OrcaTurnSlot[],
  messages: readonly OrcaChatMessage[],
  foldNotes: boolean,
  notesOpen: boolean,
  taskState?: WorkItemDto['state'],
) {
  if (taskState) {
    const classified = classifyTaskTranscript(messages, taskState)
    const items: TranscriptItem[] = []
    let group: OrcaChatMessage[] | undefined
    for (const slot of slots) {
      const { row } = slot
      if (row.kind === 'run') {
        if (!group) {
          group = []
          items.push({ id: 'execution:' + row.id, kind: 'activity', group })
        }
        for (const call of row.calls) {
          group.push({
            id: `call:${call.id}`, role: 'tool', text: call.input, timestamp: 0, turnId: null, tools: [],
            event: { id: call.id, kind: 'progress', summary: `读取 ${call.input.split('/').pop() || call.input}`, actor: '', occurred_at: '', path: call.input },
          })
        }
        continue
      }
      if (row.kind === 'message') {
        if (classified.liveWorkerIds.has(row.id)) continue
        if (classified.processIds.has(row.id)) {
          // Skip empty thinking-carrier progress shells; the reasoning entry itself is already kept.
          if (row.message.event?.kind === 'progress' && !row.message.event.summary.trim() && row.message.event.thinking) continue
          if (!group) {
            group = []
            items.push({ id: 'execution:' + row.id, kind: 'activity', group })
          }
          group.push(row.message)
          continue
        }
      }
      group = undefined
      if (slot.drawsRow || slot.status) items.push({ id: row.id, kind: 'row', slot })
    }
    return { items, conclusionIds: classified.conclusionIds, liveWorkerIds: classified.liveWorkerIds }
  }
  const routine = activityRows(messages)
  const notes = foldNotes ? messages.filter(m => m.role === 'reasoning' && !m.turnId) : []
  const items: TranscriptItem[] = []
  let group: OrcaChatMessage[] | undefined
  for (const slot of slots) {
    const { row } = slot
    if (slot.drawsRow && row.kind === 'message' && !slot.status && routine.has(row.id)) {
      if (!group) {
        group = []
        items.push({ id: 'execution:' + row.id, kind: 'activity', group })
      }
      group.push(row.message)
      continue
    }
    group = undefined
    if (notes.length && row.kind === 'message' && !row.message.turnId) {
      if (row.id === notes[0]?.id) items.push({ id: 'notes', kind: 'notes', count: notes.length })
      if (!notesOpen && (row.message.role === 'reasoning' || row.message.event?.thinking)) continue
    }
    if (slot.drawsRow || slot.status) items.push({ id: row.id, kind: 'row', slot })
  }
  return { items, conclusionIds: new Set<string>(), liveWorkerIds: new Set<string>() }
}

function ActivityDetails({ group }: { group: readonly OrcaChatMessage[] }) {
  const history = useHistoryWindow(group, { scope: group[0]!.id, id: message => message.id })
  return <div className="chat-activity__list">
    <EarlierRows history={history} noun="执行记录" />
    {history.shown.map(message => <OrcaMessageRow key={message.id} message={message} />)}
  </div>
}

const noDispatches = () => [] as readonly OrcaToolCall[]

export function OrcaChatView({
  title, messages, outbox, resultAction, workActivity, foldWorker, timings = [], working = false, workerGroups = [],
  dispatchedTasks = null, dispatchedTurnKeys, onSend, onStop, onClose, seed, memoryKey, composer, onOpenTask,
  taskId, taskState, artifactCount = 0, turnStatus, onOpenDeliverables,
  readyAgentCount, mainModel, onOpenExecutors, onReeditDraft, onRegenerateTurn,
}: OrcaChatViewProps) {
  const disclosures = useOrcaDisclosures(memoryKey)
  const scheme = useSyncExternalStore(subscribeAppearance, () => resolveAppearance(getAppearanceMode()), () => 'light' as const)
  const [expandedTurns, setExpandedTurns] = useState<ReadonlySet<string>>(() => new Set())
  const [rosterOpen, setRosterOpen] = useState(false)
  const [sheetId, setSheetId] = useState<string | null>(null)
  const [sheetHost, setSheetHost] = useState<HTMLDivElement | null>(null)
  const [now, setNow] = useState(() => Date.now())
  const scrollRef = useRef<HTMLDivElement>(null)
  const chipBox = useRef<HTMLDivElement>(null)
  const chipStack = useRef<HTMLDivElement>(null)
  const rosterRoot = useRef<HTMLDivElement>(null)
  const [showJump, setShowJump] = useState(false)
  const [scrolled, setScrolled] = useState(false)
  const initialMsgScope = useRef(memoryKey)
  const initialMsgIds = useRef<Set<string> | null>(null)
  if (initialMsgScope.current !== memoryKey) {
    initialMsgScope.current = memoryKey
    initialMsgIds.current = null
  }
  if (initialMsgIds.current === null) {
    initialMsgIds.current = new Set(messages.map((m) => m.id))
  }
  const followRef = useRef(true)
  const jumpingRef = useRef(false)
  const rootRef = useRef<HTMLDivElement>(null)

  const useDisclosure = useCallback((key: string, initial = false) => ({
    open: disclosures.read(key) ?? initial,
    setOpen: (next: boolean) => disclosures.write(key, next),
  }), [disclosures])

  const dispatchRuns = dispatchedTasks ?? noDispatches
  const rows = useMemo(
    () => groupRunsWithDispatches(messages, dispatchRuns, dispatchedTurnKeys),
    [messages, dispatchRuns, dispatchedTurnKeys],
  )
  const slots = useMemo(() => buildOrcaTurnSlots({ rows, timings, expandedTurnKeys: expandedTurns }), [rows, timings, expandedTurns])
  const notesOpen = disclosures.read('notes') ?? false
  const { items, conclusionIds, liveWorkerIds } = useMemo(
    () => transcriptItems(slots, messages, !!foldWorker, notesOpen, taskState),
    [slots, messages, foldWorker, notesOpen, taskState],
  )
  const liveWorkerMessages = useMemo(
    () => taskState === 'working' ? messages.filter(m => liveWorkerIds.has(m.id)) : [],
    [taskState, messages, liveWorkerIds],
  )
  const history = useHistoryWindow(items, { scope: memoryKey, id: item => item.id, follow: !showJump })
  const summary = useMemo(() => workerDockSummary(translate, workerGroups), [workerGroups])
  const chipLabel = useMemo(() => workerDockChipLabel(translate, summary), [summary])
  const sortedRows = useMemo(() => workerGroups.flatMap((group) => [...group.rows]).sort(compareWorkerDockCardRows), [workerGroups])
  const counts = orcaWorkerCounts(workerGroups)
  const chipGlyph = sortedRows.length ? workerDockGlyph(sortedRows[0]!) : 'done'

  // Follow only when already near the end. Both the viewport (keyboard,
  // growing draft) and content (async markdown, outbox, worker dock) can resize.
  const onScroll = useCallback(() => {
    const scroller = scrollRef.current
    if (!scroller || !scroller.clientHeight) return
    const isScrolled = scroller.scrollTop > 8
    setScrolled((prev) => (prev === isScrolled ? prev : isScrolled))
    const distance = scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight
    if (jumpingRef.current && distance > 2) return
    jumpingRef.current = false
    followRef.current = distance < 48
    setShowJump(!followRef.current)
  }, [])
  useLayoutEffect(() => {
    const scroller = scrollRef.current
    if (scroller && followRef.current && !jumpingRef.current) scroller.scrollTop = scroller.scrollHeight
  }, [slots, rosterOpen, outbox?.length])
  useLayoutEffect(() => {
    const scroller = scrollRef.current
    if (!scroller) return
    const resize = new ResizeObserver(() => {
      if (followRef.current && !jumpingRef.current) scroller.scrollTop = scroller.scrollHeight
      else onScroll()
    })
    resize.observe(scroller)
    if (scroller.firstElementChild) resize.observe(scroller.firstElementChild)
    const interrupt = () => { jumpingRef.current = false; onScroll() }
    // Expanding a record is an explicit request to read it, not to jump to
    // the newest message. Re-evaluate the distance after the disclosure grows.
    const read = (event: MouseEvent) => {
      if ((event.target as Element).closest?.('[aria-expanded="false"]')) {
        jumpingRef.current = false
        followRef.current = false
        requestAnimationFrame(onScroll)
      }
    }
    const events = ['wheel', 'touchstart', 'pointerdown', 'keydown', 'scrollend']
    events.forEach(name => scroller.addEventListener(name, interrupt, { passive: true }))
    scroller.addEventListener('click', read, true)
    return () => {
      resize.disconnect()
      events.forEach(name => scroller.removeEventListener(name, interrupt))
      scroller.removeEventListener('click', read, true)
    }
  }, [onScroll])
  const jump = useCallback(() => {
    const scroller = scrollRef.current
    if (!scroller) return
    const smooth = 'onscrollend' in scroller && !getMotionPreference() && !window.matchMedia('(prefers-reduced-motion: reduce)').matches
    jumpingRef.current = smooth
    followRef.current = true
    setShowJump(false)
    scroller.scrollTo({ top: scroller.scrollHeight, behavior: smooth ? 'smooth' : 'instant' })
  }, [])
  useEffect(() => {
    if (!counts.running) return
    const timer = setInterval(() => { if (!document.hidden) setNow(Date.now()) }, 30_000)
    return () => clearInterval(timer)
  }, [counts.running])
  // Orca's `useWorkerDockJumpLift`: measured chip room / jump lift / floor.
  // `workerDockScope(row) = workerChipAnchor(row)?.parentElement` is the
  // message-list inner column (or its parent) — an ancestor of the
  // viewport/inset/jump that read the vars, NOT the dock frame. In this
  // host the chip's slot sits on the same `NativeChatDockTranscript` as the
  // message list's inner column, so that column's parent is the transcript.
  useLayoutEffect(() => {
    const pane = rootRef.current
    const frame = rosterRoot.current
    const anchor = frame?.closest('[data-native-chat-worker-chip-slot]') ?? frame
    const scope = anchor?.parentElement ?? frame?.parentElement ?? null
    if (!counts.total || !pane || !scope) return
    return orcaWorkerRosterMeasuredVars({
      row: frame, chip: chipBox.current, stack: chipStack.current,
      scope, pane, open: rosterOpen,
    })
  }, [counts.total, rosterOpen])
  // Orca's `useWorkerDockOutsidePress` + Escape folding.
  useEffect(() => {
    if (!rosterOpen) return
    const press = (event: PointerEvent) => {
      const target = event.target
      if (!(target instanceof Element) || rosterRoot.current?.contains(target)) return
      const dialog = target.closest('[role="dialog"],[role="alertdialog"]')
      if (dialog && dialog !== rootRef.current?.closest('[role="dialog"]')) return
      setRosterOpen(false)
    }
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); setRosterOpen(false) }
    }
    document.addEventListener('pointerdown', press, true)
    document.addEventListener('keydown', onKey, true)
    return () => { document.removeEventListener('pointerdown', press, true); document.removeEventListener('keydown', onKey, true) }
  }, [rosterOpen])

  const toggleTurn = useCallback((turnId: string) => {
    setExpandedTurns((current) => {
      const next = new Set(current)
      if (next.has(turnId)) next.delete(turnId); else next.add(turnId)
      return next
    })
  }, [])

  // Orca's `NativeChatTranscriptRow`: status beneath the prompt; fold really
  // changes which rows draw. The bar's own `-mb-2` overhang follows
  // `nativeChatBarDrawsJoin` (working status sits right above a work row);
  // `NativeChatTranscriptRow.tsx:177-188` draws the separate `-mb-2` row join
  // for `continuesTurn` when `endsBlock`, the response's actions in a settled
  // turn and the "New" line do not keep the whole gap.
  const turnWorkedMap = useMemo(() => new Map(timings.map((t) => [t.turnId, t.workedSeconds])), [timings])
  const turnPromptMap = useMemo(() => {
    const map = new Map<string, string>()
    let lastPrompt = ''
    for (const row of rows) {
      if (row.kind === 'message' && row.message.role === 'user') {
        lastPrompt = row.message.text
        if (row.turnKey) map.set(row.turnKey, lastPrompt)
      } else if (row.kind === 'message' && row.message.role === 'assistant' && row.turnKey && !map.has(row.turnKey) && lastPrompt) {
        map.set(row.turnKey, lastPrompt)
      }
    }
    return map
  }, [rows])
  const latestAssistantId = useMemo(() => {
    for (let i = messages.length - 1; i >= 0; i -= 1) {
      if (messages[i].role === 'assistant') return messages[i].id
    }
    return null
  }, [messages])
  const content: React.ReactNode[] = []
  let hasLiveStatusRow = false
  for (const item of history.shown) {
    if (item.kind === 'activity') {
      const { id, group } = item
      const open = disclosures.read(id) ?? false
      if (taskState) {
        content.push(
          <TaskProcessDisclosure key={id} group={group} open={open}
            onToggle={() => disclosures.write(id, !open)} />,
        )
        continue
      }
      const latest = group.at(-1)!.event!
      const detailId = 'chat-activity-' + id.replace(/[^a-zA-Z0-9_-]/g, '-')
      content.push(
        <div data-chat-activity="" key={id} data-open={open || undefined}>
          <button type="button" aria-expanded={open} aria-controls={detailId} onClick={() => disclosures.write(id, !open)}>
            <ListChecks size={16} aria-hidden />
            <strong className="chat-activity__label">执行记录 · {group.length}</strong>
            <span className="chat-activity__latest">{latest.kind === 'progress' && latest.summary.trim() ? latest.summary : chatEventLabel(latest.kind)}</span>
            <ChevronRight size={16} aria-hidden />
          </button>
          {open && <div id={detailId} className="chat-activity__details"><ActivityDetails group={group} /></div>}
        </div>,
      )
      continue
    }
    if (item.kind === 'notes') {
      content.push(
        <button key="notes" type="button" className="worker-notes" aria-expanded={notesOpen} onClick={() => disclosures.write('notes', !notesOpen)}>
          {notesOpen ? '收起' : '展开'}执行思考 · {item.count} 条
        </button>)
      continue
    }
    const { slot } = item
    const { row, status, turnKey } = slot
    const failed = row.kind === 'message' && ['aborted', 'failed'].includes(row.message.delivery ?? '')
    const recordedTurn = !taskState && turnStatus && turnKey ? turnStatus.get(turnKey) : null
    const hasRecordedSteps = Boolean(recordedTurn && (recordedTurn.steps.length > 0 || recordedTurn.thinking))
    const isTaskConclusion = Boolean(taskState && row.kind === 'message' && conclusionIds.has(row.id))
    const rendersLiveStatus = Boolean(status && (!failed || slot.turnFolds) && status.workedSeconds === null && (turnKey || taskId))
    if (rendersLiveStatus) hasLiveStatusRow = true
    const statusRow = status && (!failed || slot.turnFolds) ? (
      status.workedSeconds === null ? (
        <LiveTurnStatus view={turnStatus} turnId={turnKey} taskId={taskId}
          startedAt={status.startedAt} disconnected={composer?.connected === false}
          fallbackLabel={taskState ? '正在汇总任务回执…' : '正在分析请求…'} />
      ) : taskState ? (
        slot.turnFolds && turnKey ? (
          <OrcaWorkingStatus disconnected={composer?.connected === false} startedAt={status.startedAt} workedSeconds={status.workedSeconds}
            expanded={expandedTurns.has(turnKey)} onToggle={() => toggleTurn(turnKey)} joinsBelow />
        ) : null
      ) : hasRecordedSteps ? (
        <LiveTurnStatus view={turnStatus} turnId={turnKey} />
      ) : slot.turnFolds && turnKey ? (
        <OrcaWorkingStatus disconnected={composer?.connected === false} startedAt={status.startedAt} workedSeconds={status.workedSeconds}
          expanded={expandedTurns.has(turnKey)} onToggle={() => toggleTurn(turnKey)} joinsBelow />
      ) : null
    ) : null
    const isAssistantMsg = row.kind === 'message' && row.message.role === 'assistant' && !row.message.event
    const promptText = isAssistantMsg && turnKey ? turnPromptMap.get(turnKey) : undefined
    const settledWorked = isAssistantMsg && !hasRecordedSteps && !slot.turnFolds && turnKey ? turnWorkedMap.get(turnKey) : undefined
    const isFreshArrival = Boolean(isAssistantMsg && row.id === latestAssistantId && initialMsgIds.current && !initialMsgIds.current.has(row.id))
    const rowNode = row.kind === 'run'
      ? <OrcaToolRun calls={row.calls} disclosure={useDisclosure(`run:${row.id}`, false)} />
      : row.kind === 'roster'
        ? <OrcaDispatchedRoster onOpenTask={onOpenTask} calls={turnKey ? dispatchRuns(turnKey) : []}
            disclosure={useDisclosure(`roster:${row.id}`, false)} />
        : row.message.role === 'reasoning'
          ? <OrcaReasoningRow message={row.message} disclosure={useDisclosure(`reasoning:${row.id}`, false)} />
          : <OrcaMessageRow message={row.message}
              reveal={isFreshArrival}
              workedSeconds={settledWorked}
              onReedit={onReeditDraft}
              onEditSubmit={row.message.role === 'user' && !working && composer?.connected !== false ? (async (nextText) => { await onSend(nextText) }) : undefined}
              onRegenerate={onRegenerateTurn && promptText && !working ? () => onRegenerateTurn(promptText) : undefined}
              conclusion={isTaskConclusion ? (taskState === 'done' ? 'delivered' : 'reply') : undefined}
              artifactCount={isTaskConclusion ? artifactCount : 0}
              onOpenDeliverables={isTaskConclusion ? onOpenDeliverables : undefined} />
    content.push(
      // NativeChatTranscriptRow: statusAbove on provider-opened turns (no
      // prompt in this conversation); otherwise beneath the user's prompt.
      <div key={row.id} data-chat-row-id={row.id} data-chat-row={row.kind === 'message' ? row.message.role : row.kind} data-chat-row-kind={row.kind}
        className={cn('orca-chat-row flex flex-col gap-4',
        slot.continuesTurn && !slot.endsBlock &&
          !(slot.endsResponse && !slot.activeTurnIsWorking) && '-mb-2')}>
        {slot.statusAbove ? statusRow : null}
        {slot.drawsRow ? rowNode : null}
        {slot.statusAbove ? null : statusRow}
      </div>,
    )
  }

  const navSources = useMemo<readonly ChatTurnNavSource[]>(() => {
    const out: ChatTurnNavSource[] = []
    for (let i = 0; i < history.shown.length; i += 1) {
      const item = history.shown[i]
      if (item.kind !== 'row' || item.slot.row.kind !== 'message' || item.slot.row.message.role !== 'user') continue
      const msg = item.slot.row.message
      let reply = ''
      for (let j = i + 1; j < history.shown.length; j += 1) {
        const next = history.shown[j]
        if (next.kind === 'row' && next.slot.row.kind === 'message') {
          if (next.slot.row.message.role === 'user') break
          if (next.slot.row.message.role === 'assistant' && next.slot.row.message.text.trim()) {
            reply = stripPreview(next.slot.row.message.text)
            break
          }
        }
      }
      const d = Number.isFinite(msg.timestamp) ? new Date(msg.timestamp) : null
      const clock = d ? `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}` : ''
      out.push({ id: item.slot.row.id, question: stripPreview(msg.text) || '提问', preview: reply || '等待回复…', timeLabel: clock })
    }
    return out
  }, [history.shown])
  const turnTicks = useMemo<readonly ScrollRailTick[]>(() => {
    if (navSources.length < 2) return EMPTY_TICKS
    return navSources.map((src) => ({
      id: src.id,
      getElement: () => scrollRef.current?.querySelector<HTMLElement>(selectChatRow(src.id)) ?? null,
      kind: 'turn' as const,
      label: src.question.slice(0, 48),
      onJump: () => {
        scrollRef.current?.querySelector<HTMLElement>(selectChatRow(src.id))?.scrollIntoView({ behavior: 'smooth', block: 'start' })
      },
    }))
  }, [navSources])
  const sheetRow = sortedRows.find(row => row.id === sheetId)
  const sheetShown = !!sheetRow
  const closeWorker = useCallback(() => {
    setSheetId(null)
    setRosterOpen(false)
    requestAnimationFrame(() => (chipBox.current?.querySelector('button') ?? rootRef.current)?.focus({ preventScroll: true }))
  }, [])
  useLayoutEffect(() => {
    if ((sheetId !== null && !sheetRow) || (rosterOpen && !sortedRows.length)) closeWorker()
  }, [sheetId, sheetRow, rosterOpen, sortedRows.length, closeWorker])
  return (
    <div ref={rootRef} data-native-chat-root="true" data-native-chat-working={working ? 'true' : 'false'} data-orca-chat=""
      tabIndex={-1} data-native-chat-scheme={scheme} style={NATIVE_CHAT_APPEARANCE_STYLE} aria-busy={working || undefined}
      className={cn(NATIVE_CHAT_APPEARANCE_ROOT_CLASS, 'orca-transcript flex h-full min-h-0 w-full flex-col focus:outline-none relative [container-type:size]')}>
      {/* NativeChatSubagentSheetLayer: contents keeps the pane's flex layout,
          inert still reaches every descendant while the sheet is shown. */}
      <div className="contents" inert={sheetShown}>
        {/* NativeChatDockTranscript */}
        <div data-chat-transcript="" data-roster-open={rosterOpen} data-has-turn-nav={navSources.length >= 2 ? 'true' : undefined} className="relative flex min-h-[clamp(calc(var(--spacing)*20),40%,calc(var(--spacing)*65))] flex-1 flex-col [[data-native-chat-dock-fit~=transcript]_&]:min-h-[var(--native-chat-worker-chip-floor,0px)]">
          {/* Orca NativeChatMessageList's inner column: the worker chip's slot
              shares this scope, whose parent carries the measured vars. */}
          <div className="relative flex min-h-0 flex-1 flex-col bg-chat-pane">
          <div className="relative min-h-[var(--native-chat-worker-chip-room,0px)] flex-1">
            <div ref={scrollRef} onScroll={onScroll} role="region" data-native-chat-scroll data-reading-history={showJump || undefined}
              aria-label={translate('components.native-chat.transcriptLabel', 'Conversation')}
              className="scrollbar-sleek relative h-full overflow-x-hidden overflow-y-auto [overflow-anchor:none] [scrollbar-gutter:stable_both-edges] focus-visible:outline-none">
              <div className="native-chat-transcript-inset overflow-x-clip pt-10 pb-[calc(var(--spacing)*8+var(--native-chat-worker-chip-room,0px))] px-3 sm:px-4">
                <div data-native-chat-transcript-column className={NATIVE_CHAT_TRANSCRIPT_COLUMN_CLASS}>
                  {!content.length && !outbox?.length && composer?.scope === 'global' &&
                    <div className="pivot-welcome"><SuperAgentMark size={22} strokeWidth={2.05} className="pivot-welcome__icon" /><h2>想完成什么？</h2>
                      <p>直接提问，或交代一项任务。需要后台执行时，可以在看板跟进进度和结果。</p>
                      <div className="pivot-welcome__grid" role="group" aria-label="快捷开始">
                        {GLOBAL_STARTERS.map((item) => {
                          const Icon = item.icon
                          return (
                            <button key={item.title} type="button" className="pivot-welcome__card" disabled={working}
                              onClick={() => {
                                if ('text' in item && composer?.connected !== false) void onSend(item.text)
                                else if ('seed' in item) onReeditDraft?.(item.seed)
                              }}>
                              <ModeBadgeIcon icon={Icon} size="lg" />
                              <span className="pivot-welcome__card-copy"><strong>{item.title}</strong><small>{item.desc}</small></span>
                            </button>
                          )
                        })}
                      </div>
                    </div>}
                  <EarlierRows history={history} noun="记录" onOlder={() => {
                    jumpingRef.current = false
                    followRef.current = false
                    setShowJump(true)
                  }} />
                  {content}
                  {taskState === 'working' && liveWorkerMessages.length > 0 && (
                    <WorkerProgressLine messages={liveWorkerMessages} />
                  )}
                  {taskId && !working && !hasLiveStatusRow && !liveWorkerMessages.length && (
                    <LiveTurnStatus view={turnStatus} taskId={taskId} disconnected={composer?.connected === false} />
                  )}
                  {workActivity}
                  {working && !hasLiveStatusRow && !liveWorkerMessages.length && (
                    <div className="orca-live-thinking" role="status" aria-label="正在思考回复">
                      <AgentCurveLoader state="thinking" size={17} />
                      <span>Super Agent 思考中…</span>
                    </div>
                  )}
                  {resultAction}
                  {outbox}
                </div>
              </div>
            </div>
            {navSources.length >= 2 && (
              <ChatTurnNav turns={navSources} scrollRef={scrollRef} itemSelector={selectChatRow} variant="stage" dataAttr="chat" ariaLabel="对话快速导航" />
            )}
            <OverlayScrollbar scrollRef={scrollRef} ticks={turnTicks} />
            {/* NativeChatJumpToLatest.tsx */}
            <button type="button" aria-label={translate('components.native-chat.jumpToLatest', 'Jump to latest')}
              data-shown={showJump} data-native-chat-jump-latest="" inert={!showJump}
              onMouseDown={(event) => event.preventDefault()} onClick={jump}
              className="orca-jump-latest absolute bottom-[max(calc(var(--spacing)*3),var(--native-chat-worker-jump-lift,0px))] left-1/2 flex size-8 -translate-x-1/2 items-center justify-center rounded-full border border-chat-composer-border bg-popover/90 text-popover-foreground shadow-sm transition-[opacity,translate,background-color] duration-150 ease-out hover:bg-popover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring motion-reduce:transition-none data-[shown=false]:pointer-events-none data-[shown=false]:translate-y-1 data-[shown=false]:opacity-0">
              <ArrowDown aria-hidden="true" size={16} />
            </button>
          </div>
        </div>
        {/* WorkerDockRoster.tsx: chip first in the DOM, panel stacks 8px above
            it; the zero-height float row measures the chip's room. Orca's
            `NativeChatWorkerChipSlot` sits INSIDE the message list's inner
            column, so `workerDockScope` writes the measured vars on that
            column's parent — an ancestor of viewport/inset/jump. */}
        {counts.total > 0 ? (
          <div data-native-chat-worker-chip-slot="" className="contents">
            <div data-native-chat-worker-dock=""
              className="pointer-events-none relative z-20 mx-auto w-full max-w-[calc(var(--chat-content-max-width)+var(--spacing)*6)] shrink-0 px-3 sm:max-w-[calc(var(--chat-content-max-width)+var(--spacing)*8)] sm:px-4">
              <div ref={rosterRoot} data-native-chat-background-tasks="true" data-worker-dock-float="" className={WORKER_DOCK_FLOAT_CLASS}>
                <div ref={chipStack}
                  className="pointer-events-none absolute inset-x-0 bottom-0 flex flex-col-reverse items-center gap-2">
                  <div ref={chipBox} className="pointer-events-auto flex w-full max-w-(--chat-content-max-width) flex-col items-center px-3">
                    <OrcaWorkerChip groups={workerGroups} label={chipLabel} glyph={chipGlyph}
                      spoken={summary.spoken} expanded={rosterOpen}
                      onToggle={() => setRosterOpen((value) => !value)} />
                  </div>
                  {rosterOpen ? (
                    <div className="pointer-events-auto flex w-full max-w-(--chat-content-max-width) px-3">
                      <OrcaWorkerRoster scheme={scheme} groups={workerGroups} now={now} onOpen={(row) => { setSheetId(row.id); setRosterOpen(false) }} />
                    </div>
                  ) : null}
                </div>
              </div>
            </div>
          </div>
        ) : null}
      </div>
        {/* NativeChatDock: everything under the transcript, composer last. */}
        <div data-native-chat-dock tabIndex={undefined}
          className="scrollbar-sleek flex min-h-0 shrink flex-col focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring">
          <OrcaComposer composer={composer} onSend={onSend} working={working} onStop={onStop} seed={seed} />
        </div>
      </div>
      <div ref={setSheetHost} className="contents" />
      {sheetRow ? (
        <OrcaWorkerSheet scheme={scheme} groups={workerGroups} row={sheetRow} host={sheetHost}
          onSwitch={(id) => {
            if (id === null) { closeWorker(); return }
            const next = sortedRows.find((row) => row.id === id)
            if (next) setSheetId(next.id)
          }}
          onClose={closeWorker} />
      ) : null}
      {/* The pane's own close control belongs to the host drawer, not Orca's
          Surface: A1 requires the root's first layer to be the transcript. */}
      {onClose ? (
        <header className="orca-global-bar" data-scrolled={scrolled ? 'true' : undefined} inert={sheetShown}>
          <span className="orca-global-title"><span className="orca-global-badge" aria-hidden="true"><SuperAgentMark size={15} strokeWidth={2.2} /></span><strong>Super Agent</strong><span>{title}</span></span>
          <span className="orca-global-actions">
            {(readyAgentCount !== undefined || mainModel) && (
              <button type="button" className="orca-global-pill" data-ok={readyAgentCount && readyAgentCount > 0 ? 'true' : undefined}
                title={mainModel ? `主脑模型：${mainModel}` : '打开执行器与模型设置'}
                onClick={() => onOpenExecutors?.()}>
                <i className="orca-global-pill__dot" aria-hidden="true" />
                <span>{readyAgentCount !== undefined && readyAgentCount > 0 ? `${readyAgentCount} 个 Agent 就绪` : (mainModel ? shortModelId(mainModel) : '查看环境')}</span>
              </button>
            )}
            <button type="button" aria-label={translate('components.native-chat.subagents.close', 'Close')} onClick={onClose}
              data-guide="close-dispatch" className="orca-global-close">
              <X aria-hidden="true" size={15} strokeWidth={1.7} />
            </button>
          </span>
        </header>
      ) : null}
    </div>
  )
}

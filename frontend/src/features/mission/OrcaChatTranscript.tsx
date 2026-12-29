import { getMotionPreference, getAppearanceMode, resolveAppearance, subscribeAppearance } from '../../lib/appearance'
import { useSyncExternalStore, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { translate } from '../../shared/orca/i18n'
import { type ChatTurnNavSource } from '../../ui/ChatTurnNav'
import type { OrcaToolCall } from './orcaChatAdapter'
import { orcaWorkerCounts, workerDockChipLabel, workerDockGlyph, workerDockSummary, compareWorkerDockCardRows } from './orcaChatAdapter'
import { orcaWorkerRosterMeasuredVars } from './orcaWorkerDockMeasure'
import { useHistoryWindow } from '../../ui/HistoryWindow'
import { EMPTY_TICKS, type ScrollRailTick } from '../../ui/OverlayScrollbar'
import { buildOrcaTurnSlots } from './orcaTurnSlots'
import { useOrcaDisclosures, groupRunsWithDispatches } from './OrcaRows'
import { OrcaTranscriptRows } from './OrcaTranscriptRows'
import { OrcaTranscriptSurface } from './OrcaTranscriptSurface'
import { transcriptItems, selectChatRow, stripPreview, type OrcaChatViewProps } from './transcriptItems'
import './orcaTranscript.css'

const noDispatches = () => [] as readonly OrcaToolCall[]

export type { OrcaChatViewProps } from './transcriptItems'

export function OrcaChatView({
  title, messages, outbox, resultAction, workActivity, foldWorker, timings = [], working = false, workerGroups = [],
  dispatchedTasks = null, dispatchedTurnKeys, onSend, onStop, onClose, seed, memoryKey, composer, onOpenTask,
  taskId, taskState, artifactCount = 0, turnStatus, onOpenDeliverables,
  onAction, dispatchGates,
  readyAgentCount, mainModel, workers, onOpenExecutors, stageWidthMode, onStageWidthToggle, onReeditDraft, onRegenerateTurn,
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
  const rows = useMemo(() => groupRunsWithDispatches(messages, dispatchRuns, dispatchedTurnKeys), [messages, dispatchRuns, dispatchedTurnKeys])
  const slots = useMemo(() => buildOrcaTurnSlots({ rows, timings, expandedTurnKeys: expandedTurns }), [rows, timings, expandedTurns])
  const notesOpen = disclosures.read('notes') ?? false
  const { items, conclusionIds, liveWorkerIds } = useMemo(() => transcriptItems(slots, messages, !!foldWorker, notesOpen, taskState), [slots, messages, foldWorker, notesOpen, taskState])
  const liveWorkerMessages = useMemo(() => taskState === 'working' ? messages.filter(m => liveWorkerIds.has(m.id)) : [], [taskState, messages, liveWorkerIds])
  const counts = orcaWorkerCounts(workerGroups)
  const history = useHistoryWindow(items, { scope: memoryKey, id: item => item.id, follow: !showJump })
  useLayoutEffect(() => {
    const scroller = scrollRef.current
    if (scroller && followRef.current && !jumpingRef.current) scroller.scrollTop = scroller.scrollHeight
  }, [slots, rosterOpen, outbox?.length])
  const onScroll = useCallback(() => {
    const scroller = scrollRef.current
    if (!scroller || !scroller.clientHeight) return
    const distance = scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight
    setScrolled(scroller.scrollTop > 8); if (jumpingRef.current && distance > 2) return
    jumpingRef.current = false; followRef.current = distance < 48; setShowJump(!followRef.current)
  }, [])
  useLayoutEffect(() => {
    const scroller = scrollRef.current
    if (!scroller) return
    const resize = new ResizeObserver(() => { if (followRef.current && !jumpingRef.current) scroller.scrollTop = scroller.scrollHeight; else onScroll() })
    resize.observe(scroller); if (scroller.firstElementChild) resize.observe(scroller.firstElementChild)
    const interrupt = () => { jumpingRef.current = false; onScroll() }
    const read = (event: MouseEvent) => {
      if ((event.target as Element).closest?.('[aria-expanded="false"]')) {
        jumpingRef.current = false; followRef.current = false; requestAnimationFrame(onScroll)
      }
    }
    const events = ['wheel', 'touchstart', 'pointerdown', 'keydown', 'scrollend']
    events.forEach(name => scroller.addEventListener(name, interrupt, { passive: true }))
    scroller.addEventListener('click', read, true)
    return () => { resize.disconnect(); events.forEach(name => scroller.removeEventListener(name, interrupt)); scroller.removeEventListener('click', read, true) }
  }, [onScroll])
  const jump = useCallback(() => {
    const scroller = scrollRef.current
    if (!scroller) return
    const smooth = 'onscrollend' in scroller && !getMotionPreference() && !window.matchMedia('(prefers-reduced-motion: reduce)').matches
    jumpingRef.current = smooth; followRef.current = true; setShowJump(false)
    scroller.scrollTo({ top: scroller.scrollHeight, behavior: smooth ? 'smooth' : 'instant' })
  }, [])
  useEffect(() => {
    if (!counts.running) return
    const timer = setInterval(() => { if (!document.hidden) setNow(Date.now()) }, 30_000)
    return () => clearInterval(timer)
  }, [counts.running])
  useLayoutEffect(() => {
    const pane = rootRef.current; const frame = rosterRoot.current
    const anchor = frame?.closest('[data-native-chat-worker-chip-slot]') ?? frame
    const scope = anchor?.parentElement ?? frame?.parentElement ?? null
    if (!counts.total || !pane || !scope) return
    return orcaWorkerRosterMeasuredVars({ row: frame, chip: chipBox.current, stack: chipStack.current, scope, pane, open: rosterOpen })
  }, [counts.total, rosterOpen])
  useLayoutEffect(() => {
    const root = rootRef.current
    const field = root?.querySelector<HTMLElement>('[data-composer-field]')
    if (!root || !field) return
    const sync = () => root.style.setProperty('--native-chat-global-jump-bottom', `${Math.ceil(field.getBoundingClientRect().height + 10)}px`)
    sync()
    const observer = typeof ResizeObserver === 'function' ? new ResizeObserver(sync) : null
    observer?.observe(field)
    return () => { observer?.disconnect(); root.style.removeProperty('--native-chat-global-jump-bottom') }
  }, [composer?.scope])
  useEffect(() => {
    if (!rosterOpen) return
    const press = (event: PointerEvent) => {
      const target = event.target
      if (!(target instanceof Element) || rosterRoot.current?.contains(target)) return
      const dialog = target.closest('[role="dialog"],[role="alertdialog"]')
      if (dialog && dialog !== rootRef.current?.closest('[role="dialog"]')) return
      setRosterOpen(false)
    }
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); setRosterOpen(false) } }
    document.addEventListener('pointerdown', press, true); document.addEventListener('keydown', onKey, true)
    return () => { document.removeEventListener('pointerdown', press, true); document.removeEventListener('keydown', onKey, true) }
  }, [rosterOpen])
  const summary = useMemo(() => workerDockSummary(translate, workerGroups), [workerGroups])
  const chipLabel = useMemo(() => workerDockChipLabel(translate, summary), [summary])
  const sortedRows = useMemo(() => workerGroups.flatMap(group => [...group.rows]).sort(compareWorkerDockCardRows), [workerGroups])
  const chipGlyph = sortedRows.length ? workerDockGlyph(sortedRows[0]!) : 'done'
  const toggleTurn = useCallback((turnId: string) => {
    setExpandedTurns(current => { const next = new Set(current); if (next.has(turnId)) next.delete(turnId); else next.add(turnId); return next })
  }, [])
  const latestAssistantId = useMemo(() => {
    for (let index = messages.length - 1; index >= 0; index -= 1) if (messages[index]?.role === 'assistant') return messages[index]!.id
    return null
  }, [messages])
  const hasLiveStatusRow = history.shown.some(item => {
    if (item.kind !== 'row' || !item.slot?.status || item.slot.status.workedSeconds !== null) return false
    const failed = item.slot.row.kind === 'message' && ['aborted', 'failed'].includes(item.slot.row.message.delivery ?? '')
    return (!failed || item.slot.turnFolds) && Boolean(item.slot.turnKey || taskId)
  })
  const content = <OrcaTranscriptRows items={history.shown} taskState={taskState} turnStatus={turnStatus} taskId={taskId} composer={composer}
    working={working} onOpenTask={onOpenTask} onAction={onAction} dispatchGates={dispatchGates} onSend={onSend} onReeditDraft={onReeditDraft} onRegenerateTurn={onRegenerateTurn}
    dispatchedTasks={dispatchRuns} useDisclosure={useDisclosure} readDisclosure={disclosures.read} writeDisclosure={disclosures.write}
    expandedTurns={expandedTurns} toggleTurn={toggleTurn} latestAssistantId={latestAssistantId} initialMsgIds={initialMsgIds.current ?? new Set()}
    conclusionIds={conclusionIds} artifactCount={artifactCount} onOpenDeliverables={onOpenDeliverables} timings={timings} />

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
  return <OrcaTranscriptSurface
    rootRef={rootRef} working={working} scheme={scheme} sheetShown={sheetShown} rosterOpen={rosterOpen} navSources={navSources} scrollRef={scrollRef}
    onScroll={onScroll} showJump={showJump} history={history} hasItems={history.shown.length > 0} composer={composer} onSend={onSend} onReeditDraft={onReeditDraft}
    content={content} taskState={taskState} jumpingRef={jumpingRef} followRef={followRef} setShowJump={setShowJump} liveWorkerMessages={liveWorkerMessages} taskId={taskId} hasLiveStatusRow={hasLiveStatusRow}
    turnStatus={turnStatus} workActivity={workActivity} resultAction={resultAction} outbox={outbox}
    turnTicks={turnTicks} jump={jump} counts={counts} rosterRoot={rosterRoot} chipStack={chipStack} chipBox={chipBox}
    workerGroups={workerGroups} sortedRows={sortedRows} chipLabel={chipLabel} chipGlyph={chipGlyph} summary={summary} now={now} setRosterOpen={setRosterOpen}
    setSheetId={setSheetId} sheetRow={sheetRow} sheetHost={sheetHost} closeWorker={closeWorker} setSheetHost={setSheetHost}
    onClose={onClose} scrolled={scrolled} title={title} readyAgentCount={readyAgentCount} mainModel={mainModel} workers={workers}
    onOpenExecutors={onOpenExecutors} stageWidthMode={stageWidthMode} onStageWidthToggle={onStageWidthToggle}
    onStop={onStop} seed={seed} />
}

import { ArrowDown, Maximize2, Minimize2, X } from 'lucide-react'
import type { Dispatch, MutableRefObject, ReactNode, RefObject, SetStateAction } from 'react'
import type { WorkItemDto } from '../../contracts/api'
import type { WorkerNodeDto } from '../../contracts/api'
import type { ResolvedAppearance } from '../../lib/appearance'
import type { TurnStatusView } from '../../lib/turnStatus'
import type { ChatTurnNavSource } from '../../ui/ChatTurnNav'
import type { ScrollRailTick } from '../../ui/OverlayScrollbar'
import { SuperAgentMark } from '../../ui/PivotBrandMarks'
import { ModeBadgeIcon } from '../../ui/ModeBadgeIcon'
import { AgentCurveLoader } from '../../ui/AgentCurveLoader'
import { ChatTurnNav } from '../../ui/ChatTurnNav'
import { EarlierRows } from '../../ui/HistoryWindow'
import { OverlayScrollbar } from '../../ui/OverlayScrollbar'
import { cn } from '../../shared/orca/classNames'
import { translate } from '../../shared/orca/i18n'
import { LiveTurnStatus, WorkerProgressLine } from './TurnActivityLine'
import { OrcaWorkerChip, OrcaWorkerRoster } from './OrcaWorkerDock'
import { OrcaWorkerSheet } from './OrcaWorkerSheet'
import { OnlineAgentsPopover } from './OnlineAgentsPopover'
import { OrcaComposer } from './OrcaComposer'
import type { ComposerContext } from './OrcaComposer'
import type { OrcaChatMessage, OrcaWorkerGroup, OrcaWorkerRow } from './orcaChatAdapter'
import type { OrcaChatViewProps, TranscriptItem } from './transcriptItems'
import { NATIVE_CHAT_TRANSCRIPT_COLUMN_CLASS } from './OrcaRows'
import { NATIVE_CHAT_APPEARANCE_ROOT_CLASS, WORKER_DOCK_FLOAT_CLASS, NATIVE_CHAT_APPEARANCE_STYLE, GLOBAL_STARTERS, selectChatRow } from './transcriptItems'
import type { StageWidthMode } from '../../lib/stageWidthPrefs'

interface Props {
  readonly rootRef: RefObject<HTMLDivElement | null>
  readonly working: boolean
  readonly scheme: ResolvedAppearance
  readonly sheetShown: boolean
  readonly rosterOpen: boolean
  readonly navSources: readonly ChatTurnNavSource[]
  readonly scrollRef: RefObject<HTMLDivElement | null>
  readonly onScroll: () => void
  readonly showJump: boolean
  readonly history: { readonly shown: readonly TranscriptItem[]; readonly start: number; readonly count: number; readonly older: () => void }
  readonly composer?: ComposerContext
  readonly onSend: OrcaChatViewProps['onSend']
  readonly onReeditDraft?: OrcaChatViewProps['onReeditDraft']
  readonly content: ReactNode
  readonly hasItems: boolean
  readonly taskState?: WorkItemDto['state']
  readonly liveWorkerMessages: readonly OrcaChatMessage[]
  readonly taskId?: string
  readonly hasLiveStatusRow: boolean
  readonly turnStatus?: TurnStatusView
  readonly workActivity?: ReactNode
  readonly resultAction?: ReactNode
  readonly outbox?: readonly ReactNode[]
  readonly turnTicks: readonly ScrollRailTick[]
  readonly jump: () => void
  readonly counts: { readonly total: number }
  readonly rosterRoot: RefObject<HTMLDivElement | null>
  readonly chipStack: RefObject<HTMLDivElement | null>
  readonly chipBox: RefObject<HTMLDivElement | null>
  readonly workerGroups: readonly OrcaWorkerGroup[]
  readonly sortedRows: readonly OrcaWorkerRow[]
  readonly chipLabel: string
  readonly chipGlyph: ReturnType<typeof import('./orcaChatAdapter').workerDockGlyph>
  readonly summary: { readonly spoken: string }
  readonly now: number
  readonly setRosterOpen: Dispatch<SetStateAction<boolean>>
  readonly setSheetId: Dispatch<SetStateAction<string | null>>
  readonly sheetRow?: OrcaWorkerRow
  readonly sheetHost: HTMLDivElement | null
  readonly closeWorker: () => void
  readonly setSheetHost: Dispatch<SetStateAction<HTMLDivElement | null>>
  readonly onClose?: () => void
  readonly scrolled: boolean
  readonly title: string
  readonly readyAgentCount?: number
  readonly mainModel?: string
  readonly workers?: readonly WorkerNodeDto[]
  readonly onOpenExecutors?: () => void
  readonly stageWidthMode?: StageWidthMode
  readonly onStageWidthToggle?: () => void
  readonly onStop?: () => void
  readonly seed?: string | null
  readonly jumpingRef: MutableRefObject<boolean>
  readonly followRef: MutableRefObject<boolean>
  readonly setShowJump: Dispatch<SetStateAction<boolean>>
}
export function OrcaTranscriptSurface(props: Props) {
  const { rootRef, working, scheme, sheetShown, rosterOpen, navSources, scrollRef, onScroll, showJump, history, composer,
    onSend, onReeditDraft, content, taskState, liveWorkerMessages, taskId, hasLiveStatusRow, turnStatus, workActivity, resultAction,
    outbox, turnTicks, jump, counts, rosterRoot, chipStack, chipBox, workerGroups, sortedRows, chipLabel,
    chipGlyph, summary, now, setRosterOpen, setSheetId, sheetRow, sheetHost, closeWorker, setSheetHost, onClose, scrolled, title,
    readyAgentCount, mainModel, workers, onOpenExecutors, stageWidthMode, onStageWidthToggle, onStop, seed, jumpingRef, followRef, setShowJump, hasItems } = props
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
                  {!hasItems && !outbox?.length && composer?.scope === 'global' &&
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
            <button type="button" aria-label={working ? '有新内容，回到最新' : translate('components.native-chat.jumpToLatest', 'Jump to latest')}
              data-shown={showJump} data-native-chat-jump-latest="" inert={!showJump}
              onMouseDown={(event) => event.preventDefault()} onClick={jump}
              className="orca-jump-latest absolute bottom-[max(calc(var(--spacing)*3),var(--native-chat-worker-jump-lift,0px))] left-1/2 flex size-8 -translate-x-1/2 items-center justify-center rounded-full border border-chat-composer-border bg-popover/90 text-popover-foreground shadow-sm transition-[opacity,translate,background-color] duration-150 ease-out hover:bg-popover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring motion-reduce:transition-none data-[shown=false]:pointer-events-none data-[shown=false]:translate-y-1 data-[shown=false]:opacity-0">
              <ArrowDown aria-hidden="true" size={15} /><span>{working ? '有新内容' : '回到最新'}</span>{working && <i aria-hidden="true" className="orca-jump-latest__dot" />}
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
                      onToggle={() => setRosterOpen(value => !value)} />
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
            {(readyAgentCount !== undefined || mainModel) && <OnlineAgentsPopover readyAgentCount={readyAgentCount} mainModel={mainModel} workers={workers} onOpenExecutors={onOpenExecutors} />}
            {stageWidthMode && onStageWidthToggle && <button type="button" className="orca-stage-width-toggle" aria-pressed={stageWidthMode === 'wide'}
              aria-label={stageWidthMode === 'wide' ? '切换到标准宽度' : '切换到宽屏'} title={stageWidthMode === 'wide' ? '切换到标准宽度' : '切换到宽屏'}
              onClick={onStageWidthToggle}>{stageWidthMode === 'wide' ? <Minimize2 size={15} aria-hidden="true" /> : <Maximize2 size={15} aria-hidden="true" />}</button>}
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

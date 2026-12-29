import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore, type ReactNode } from 'react'
import { ArrowDown, type PanelLeft } from 'lucide-react'
import { SuperAgentMark } from '../../ui/PivotBrandMarks'
import type { DailyMode } from '../../contracts/daily'
import type { ScreenProps } from '../../registry/types'
import { tabState } from '../../lib/prefs'
import { getAppearanceMode, resolveAppearance, subscribeAppearance } from '../../lib/appearance'
import { EarlierRows, useHistoryWindow } from '../../ui/HistoryWindow'
import { EMPTY_TICKS, OverlayScrollbar } from '../../ui/OverlayScrollbar'
import { OrcaComposer } from '../../features/mission/OrcaComposer'
import { ModelPicker } from '../../features/mission/ModelPicker'
import { OrcaMessageRow } from '../../features/mission/OrcaMessageRow'
import { useOrcaDisclosures } from '../../features/mission/OrcaRows'
import { PromptBubble } from '../../features/mission/PromptBubble'
import { createChatDrafts } from '../../features/mission/chatDrafts'
import { composerModelView } from '../../features/mission/composerModels'
import { useDailyConversation } from '../../entities/conversation/useDailyConversation'
import { DAILY_MODE_KEY } from '../../entities/conversation/useDailyThreads'
import { DAILY_MODE_META, DailyModePicker } from './DailyModePicker'
import { DailyLiveActivity, DailyStarterChips } from './DailyConfigCards'
import { DailyTurnView, groupDailyTurns } from './DailyTurnView'
import { DailyTurnNav } from './DailyTurnNav'
import { useDailyFollowScroll } from './useDailyFollowScroll'
import { PluginState, StatusDot } from '../shared/PluginPage'

const drafts = createChatDrafts('pivot.daily.draft.')

export function DailyConversationView({ id, reload, transport, dispatch, settings, autoConfig, cloudNotice }: {
  readonly id: string
  readonly reload: () => void
  readonly transport: NonNullable<ScreenProps['transport']>
  readonly dispatch?: ScreenProps['dispatch']
  readonly settings?: ScreenProps['view']['settings']
  readonly autoConfig?: { readonly threadId: string; readonly seed: string; readonly mode?: DailyMode; readonly revision: number }
  readonly cloudNotice?: ReactNode
}) {
  const conversation = useDailyConversation({ id, reload, transport, dispatch, settings, autoConfig })
  const { cloud, rows, pending, recovered, active, stream, activeStatus, offline, ready, hasTranscript, mode, setMode,
    conversationModel, setConversationModel, proposalBusy, proposalError, actOnProposal, reconcileProposal,
    editMessage, resync, abandonCount, confirmingAbandon, setAbandonKeys, confirmAbandon, send } = conversation
  const catalog = composerModelView(settings)
  const modelIds = catalog.models.map(item => item.id)
  const position = `pivot.daily.scroll.${id}`
  const initialRestoreStart = (() => {
    const start = Number(tabState.getItem(`${position}.start`) ?? -1)
    return Number.isSafeInteger(start) && start >= 0 ? start : undefined
  })()
  const [readingHint, setReadingHint] = useState(() => !!tabState.getItem(position))
  const restoredModelTurn = useRef<string | null | undefined>(undefined)
  const modelSelectionDirty = useRef(false)
  const scheme = useSyncExternalStore(subscribeAppearance, () => resolveAppearance(getAppearanceMode()), () => 'light')
  const disclosures = useOrcaDisclosures(id)
  const history = useHistoryWindow(rows, { scope: id, id: message => message.id, follow: !readingHint, restoreStart: initialRestoreStart })
  const activeStatusKey = activeStatus ? `${activeStatus.phase}:${activeStatus.steps?.length ?? 0}:${activeStatus.thinking?.length ?? 0}` : ''
  const follow = useDailyFollowScroll({ id, ready, hasTranscript, historyStart: history.start, stream, activeStatusKey,
    rowCount: rows.length, pendingCount: pending.length, recoveredCount: recovered.length, rows })
  const effectiveMode = cloud ? 'chat' : mode
  const modeMeta = DAILY_MODE_META[effectiveMode]
  useEffect(() => { setReadingHint(follow.reading) }, [follow.reading])
  useEffect(() => {
    if (cloud) { setConversationModel(null); return }
    const latest = [...rows].reverse().find(row => row.role === 'user')
    const turn = latest?.turn_id ?? null
    const block = latest?.blocks.find(item => item.kind === 'model' && typeof item.id === 'string')
    const restored = block?.override === true && typeof block.id === 'string' && modelIds.includes(block.id) ? block.id : null
    if (modelSelectionDirty.current && restoredModelTurn.current === turn) return
    if (restoredModelTurn.current === turn && conversationModel === restored) return
    setConversationModel(restored)
    restoredModelTurn.current = turn
    modelSelectionDirty.current = false
  }, [cloud, conversationModel, modelIds.join('\u0000'), rows, setConversationModel])
  const shownTurns = useMemo(() => groupDailyTurns(history.shown), [history.shown])
  const showStream = Boolean(stream && !rows.some(m => m.role === 'assistant' && m.turn_id === active?.turn_id))
  const activeStartedAt = active ? Date.parse(active.created_at) : null
  const empty = ready && !offline && !hasTranscript
  const updateMode = useCallback((next: DailyMode) => { setMode(next); tabState.setItem(DAILY_MODE_KEY + id, next) }, [id, setMode])
  const retry = () => conversation.retry()
  const onSend = async (text: string, handles: readonly string[] = [], preview?: Parameters<typeof send>[2]) => {
    try { await send(text, handles, preview, effectiveMode, conversationModel) } finally { void resync.current() }
  }
  return <div className="daily-chat native-chat-appearance" data-orca-chat="" data-native-chat-root="true" data-native-chat-scheme={scheme} data-empty={empty} data-offline={offline || undefined}>
    {offline && <PluginState variant="offline" compact={hasTranscript} className="daily-offline" title="对话连接已断开" description={hasTranscript ? '消息可能尚未同步，请重新连接后核对。' : '消息可能尚未同步，请检查连接后重新连接。'} onRetry={retry} retryLabel="重新连接" />}
    {!ready && !offline && <PluginState variant="loading" compact title="读取对话中…" />}
    {empty ? <div className="daily-welcome-wrap"><PluginState variant="empty" className="daily-welcome" icon={SuperAgentMark as unknown as typeof PanelLeft} title={cloud ? '想聊点什么？' : modeMeta.welcomeTitle} description={cloud ? '提问后会保存在历史对话中。仅用于问答，不会创建任务或读取工作内容。' : modeMeta.welcomeDesc} />
      {!cloud && <DailyStarterChips mode={effectiveMode} disabled={offline || !ready} onPick={text => { void onSend(text, [], { titles: [] }) }} />}</div> : hasTranscript && <div className="daily-scroll-host"><div className="daily-scroll" ref={follow.scrollerRef} data-reading-history={follow.reading || undefined} onScroll={follow.onScroll}><div className="daily-column" ref={follow.columnRef} data-native-chat-transcript-column="">
      {recovered.length > 0 && <div className="daily-recovery p2p-notice p2p-notice--wait" role="group" aria-label="待核对发送" data-pending-recovery={recovered.length}><div className="daily-recovery__main"><StatusDot tone="wait" role="status">有 {recovered.length} 条发送待核对</StatusDot><div className="daily-recovery__actions"><button type="button" className="p2p-btn p2p-btn--ghost" onClick={() => void resync.current()}>重新核对</button>{!confirmingAbandon && <button type="button" className="p2p-btn p2p-btn--ghost" data-abandon-pending onClick={() => setAbandonKeys(recovered.map(record => record.key))}>放弃本地跟踪</button>}</div></div>{confirmingAbandon ? <div className="daily-recovery__confirm" role="group" aria-label="确认放弃本地跟踪"><span data-abandon-confirm>确认放弃当前线程的 {abandonCount} 条本地待核对标记？只删除本机标记，不代表服务端未受理，也不会自动重发；其他线程、其他条目和损坏标记不受影响。</span><div className="daily-recovery__actions"><button type="button" className="p2p-btn p2p-btn--ghost" data-confirm-abandon onClick={confirmAbandon}>确认放弃本地跟踪</button><button type="button" className="p2p-btn p2p-btn--ghost" data-cancel-abandon onClick={() => setAbandonKeys(null)}>取消</button></div></div> : <p className="daily-recovery__warning" data-abandon-warning>放弃本地跟踪只清理本机待核对标记，不代表服务端未受理，也不会自动重发。</p>}</div>}
      <EarlierRows history={history} noun="消息" onOlder={() => follow.rememberPosition(follow.scrollerRef.current?.scrollTop ?? 0, history.start - history.count)} />
      {shownTurns.map((turn, index) => <DailyTurnView key={turn.id} turn={turn} threadId={id} cloud={cloud} isLatest={index === shownTurns.length - 1 && !active && !pending.length} hasFollowingTurns={index < shownTurns.length - 1} disclosures={disclosures} proposalBusy={proposalBusy} proposalError={proposalError} onApplyProposal={proposalId => void actOnProposal(proposalId, 'apply')} onDismissProposal={proposalId => void actOnProposal(proposalId, 'dismiss')} onReconcileProposal={(proposalId, outcome) => void reconcileProposal(proposalId, outcome)} onEditMessage={editMessage} onRetry={!cloud ? text => { void onSend(text, [], { titles: [] }) } : undefined} />)}
      {active && (active.status === 'processing' || active.status === 'pending') && <DailyLiveActivity status={activeStatus} startedAt={activeStartedAt} hasStreamText={!!stream} offline={offline} />}
      {showStream && <OrcaMessageRow hideCopy message={{ id: active?.turn_id ?? '', role: 'assistant', turnId: active?.turn_id ?? '', text: stream, timestamp: 0, tools: [] }} streaming />}
      {pending.map(item => <article key={item.client} data-role="user" data-outbox-state={item.accepted ? 'accepted' : 'sending'}><PromptBubble {...item.preview} body={item.text}><StatusDot role="status" tone={item.accepted ? 'wait' : 'accent'} className="delivery">{item.accepted ? '已接收，等待同步' : '发送中'}</StatusDot></PromptBubble></article>)}
    </div></div><DailyTurnNav turns={shownTurns} scrollRef={follow.scrollerRef} columnRef={follow.columnRef} /><OverlayScrollbar scrollRef={follow.scrollerRef} ticks={EMPTY_TICKS} /></div>}
    <div className="daily-dock"><div className="daily-dock__inner">{follow.reading && !empty && <button type="button" className="daily-latest" data-working={active ? 'true' : undefined} aria-label={active ? '有新内容，回到最新' : '回到最新消息'} title={active ? '有新内容' : '回到最新消息'} onClick={() => follow.jumpToLatest(history.reset)}><ArrowDown size={15} strokeWidth={1.8} aria-hidden /><span>{active ? '有新内容' : '回到最新'}</span>{active && <i aria-hidden="true" className="daily-latest__dot" />}</button>}
      <OrcaComposer composer={{ drafts, connected: !offline && ready, transport, scope: id, daily: id, turnId: active?.turn_id, modeControl: cloud ? undefined : <DailyModePicker value={effectiveMode} onChange={updateMode} disabled={offline} />, conversationModelControl: cloud ? undefined : <ModelPicker value={conversationModel} models={modelIds} defaultModel={settings?.model ?? null} catalogNotice={catalog.notice} onChange={value => { modelSelectionDirty.current = true; setConversationModel(value) }} disabled={offline} />, modePlaceholder: cloud ? undefined : modeMeta.placeholder, modeAriaLabel: cloud ? undefined : (effectiveMode === 'codex' ? '输入任务、命令或配置需求' : effectiveMode === 'chat' ? '输入问题' : effectiveMode === 'plan' ? '输入配置规划需求' : '输入配置指令') }} working={!!active} onStop={async () => { if (active?.turn_id) await transport.stopDaily(id, active.turn_id); void resync.current() }} onSend={onSend} />
      {cloud && (cloudNotice ?? <small>仅用于问答，不会创建任务或读取工作内容</small>)}
    </div></div>
  </div>
}

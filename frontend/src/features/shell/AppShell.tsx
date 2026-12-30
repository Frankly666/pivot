import { isCloud, isRestrictedCloud } from '../../lib/cloud'
import type { DailyMode } from '../../contracts/daily'
import { requestUuid } from '../../lib/ids'
import { tabState } from '../../lib/prefs'
/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-features__shell__AppShell.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:889 (data-act="rework-cancel")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * SA-41: dashboard-layout.tsx / app-rail.tsx shell is mounted here, kernel fields attached
 *        to Multica's page header via ScreenProps.mission instead of Pivot's old centered topbar.
 */
/** Registry-driven AppShell: NEVER imports features/* (F2 enforced). */

import { startTransition, Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { CardActionRequest, DecisionChoice, SettingsDto } from '../../contracts/api'
import { executeCardAction, executeResultAction } from '../../lib/cardActionRunner'
import { uid } from '../../lib/ids'
import { countMissionBuckets } from '../../lib/missionCounts'
import { applyTheme } from '../../lib/prefs'
import { submitWithReconciliation } from '../../lib/submissions'
import { KernelTransport, TransportError } from '../../lib/transport'
import { useScreens } from '../../registry/screens'
import { WorkbenchModalHost } from '../../registry/workbench'
import type { ConsoleDispatch, MissionViewControls } from '../../registry/types'
import { ScheduleTasks } from '../../ui/ScheduleTasks'
import { DesktopStatusBar, onlineReadyAgents, onlineWorkerCount, workerHeartbeatCount } from './DesktopStatusBar'
import { CraftToastHost } from '../../ui/CraftToast'
import { requestGlobalDispatch } from '../../registry/globalDispatch'
import { AppRail } from './MulticaChrome'
import MainSurface, { type MainView } from './MainSurface'
import { getConnectionLabel, getConnectionState, getShellViewMeta } from './shellModel'
import { useDailyRailIndicator } from './useDailyRailIndicator'
import { bindSharedTransport } from '../../entities/conversation/conversationTransport'

import { useMobileViewport } from './useMobileViewport'
import '../../styles/mobile-shell.css'

import { useAppShellConnection } from './useAppShellConnection'
const ACTION_EXPIRED = '按钮已过期，请刷新'
const ACTION_FAILED = '动作执行失败'
export function AppShell({ transport: injectedTransport, initialGuideView }: { readonly initialGuideView?: 'board' | 'settings', readonly transport?: KernelTransport }) {
  useMobileViewport()
  const screens = useScreens()
  const [activeScreenId, setActiveScreenId] = useState<string>(() => screens[0]?.id ?? 'console')
  const [mainView, setMainViewState] = useState<MainView>(() => initialGuideView ?? (tabState.getItem('pivot.space') === 'daily' ? 'daily' : 'board'))
  const dailyRail = useDailyRailIndicator(mainView === 'daily')
  const transport = useMemo(() => injectedTransport ?? new KernelTransport(), [injectedTransport])
  const { state, act, connect, sessionRef, aliveRef, workersRevision, setWorkersUnavailable,
    setSettingsUnavailable, workersUnavailable, settingsUnavailable, theme, setThemeState } = useAppShellConnection({
    transport, onRuntime: dailyRail.handleRuntime,
  })
  bindSharedTransport(transport)
  const setMainView = useCallback((next: MainView | ((prev: MainView) => MainView)) => {
    if (import.meta.env.MODE === 'test') { setMainViewState(next); return }
    startTransition(() => setMainViewState(next))
  }, [])
  useEffect(() => {
    if (mainView === 'daily' || mainView === 'board') tabState.setItem('pivot.space', mainView)
  }, [mainView])
  const [settingsPane, setSettingsPane] = useState('appearance')
  const [workbenchOpen, setWorkbenchOpen] = useState(false)
  const [chatOpen, setChatOpen] = useState(false)
  const [boardRequest, setBoardRequest] = useState(0)
  const [searchQuery, setSearchQuery] = useState('')
  const [searchOpen, setSearchOpen] = useState(false)
  const [notesOpen, setNotesOpen] = useState(false)
  const [notesText, setNotesText] = useState('')
  const [notesSeedText, setNotesSeedText] = useState('')
  const [notesSeedRevision, setNotesSeedRevision] = useState(0)
  const [dailyConfigRequest, setDailyConfigRequest] = useState<{ threadId: string; seed: string; mode?: DailyMode; revision: number }>()
  const workbenchTriggerRef = useRef<HTMLButtonElement>(null)
  const workbenchReturnRef = useRef<HTMLElement | null>(null)
  const openWorkbenchTrigger = useCallback(() => {
    if (isCloud()) { setMainView('magpie'); return }
    workbenchReturnRef.current = document.activeElement instanceof HTMLElement ? document.activeElement : null
    setMainView('board')
    setWorkbenchOpen(true)
  }, [])
  const closeWorkbench = useCallback(() => {
    setWorkbenchOpen(false)
    const target = workbenchReturnRef.current ?? workbenchTriggerRef.current
    target?.focus()
  }, [])
  const verifyWorkbench = useCallback(() => transport.fetchWorkbench(), [transport])

  const dispatch: ConsoleDispatch = useMemo(
    () => {
      const updateConfiguration = async (request: () => Promise<SettingsDto>) => {
        try {
          act({ type: 'configuration', configuration: await request() })
          setSettingsUnavailable(false)
        } catch (cause) {
          act({ type: 'notice', error: cause instanceof Error ? cause.message : '设置请求失败' })
          throw cause
        }
      }
      return {
        runResultAction: async (parent, detail, id, commandId) => {
          if (parent.session_id !== sessionRef.current) throw new Error('会话已切换。')
          const created = await executeResultAction(transport, parent, detail, id, commandId)
          // The POST receipt can arrive before the task event. The reducer
          // merges by id and timestamp, so a newer SSE row always wins.
          if (aliveRef.current && created.session_id === sessionRef.current) {
            act({ type: 'sse', kind: 'task', payload: { task: created } })
          }
          return created
        },
        sendMessage: (submission) => submitWithReconciliation(transport, submission),
        stopTurn: async (turnId) => {
          const stopped = await transport.stopTurn(turnId)
          if (stopped.aborted) act({ type: 'sse', kind: 'turn', payload: { phase: 'end', turn_id: stopped.turn_id, status: stopped.status, task_ids: [] } })
          return stopped
        },
        resolveGate: async (gateId, decision: DecisionChoice, text?: string) => { await transport.resolveGate(gateId, uid('dec'), decision, text) },
        cancelItem: async (id) => { await transport.cancelWorkItem(id, uid('cmd')) },
        setTaskPriority: async (item, value, commandId) => {
          if (item.session_id !== sessionRef.current) throw new Error('当前会话无权修改这项任务')
          const saved = await transport.setTaskPriority(item.id, value, commandId)
          if (saved.id !== item.id || saved.session_id !== item.session_id || saved.session_id !== sessionRef.current ||
              saved.priority !== value || !Number.isFinite(Date.parse(saved.updated_at))) throw new Error('优先级未确认')
          // A receipt and its SSE echo use the same freshness-checked upsert.
          if (aliveRef.current) act({ type: 'sse', kind: 'task', payload: { task: saved } })
        },
        setPaused: async (paused) => { await transport.setPaused(paused, uid('cmd')) },
        refreshModels: () => updateConfiguration(() => transport.fetchSettings(true)),
        saveModel: (model) => updateConfiguration(() => transport.saveModel(model)),
        saveUiSetting: async (key, value) => { await transport.saveUiSetting(key, value) },
        savePreference: async (key, value) => { act({ type: 'preferences', preferences: await transport.savePreference(key, value) }) },
        observeWorkers: (workers) => {
          if (!aliveRef.current) return
          workersRevision.current++
          setWorkersUnavailable(false)
          act({ type: 'workers', workers })
        },
        toggleWorker: async (id, paused) => {
          await transport.toggleWorker(id, paused)
          const workers = await transport.fetchWorkers().catch(() => null)
          if (!aliveRef.current) return
          workersRevision.current++
          setWorkersUnavailable(!workers)
          if (workers) act({ type: 'workers', workers })
        },
        setTheme: (next) => { applyTheme(next); setThemeState(next) },
        retryConnect: () => { void connect() },
      }
    },
    [transport, connect],
  )

  const runCardAction = useCallback(async (request: CardActionRequest) => {
    // followup carries its own client_message_id so a retry keeps the same identity; commands get a fresh idempotency id.
    const commandId = request.commandId || uid(request.context.gateId ? 'dec' : 'cmd')
    try {
      await executeCardAction(transport, { ...request, commandId })
    } catch (cause) {
      if (cause instanceof TransportError && cause.status === 409) {
        act({ type: 'notice', error: ACTION_EXPIRED })
        void connect()
        throw new Error(ACTION_EXPIRED)
      }
      const message = cause instanceof Error ? cause.message : ACTION_FAILED
      act({ type: 'notice', error: message })
      throw cause instanceof Error ? cause : new Error(message)
    }
  }, [transport, connect])

  const visibleScreens = screens.filter((s) => s.visible(state))
  const currentScreen = visibleScreens.find((s) => s.id === activeScreenId) ?? visibleScreens[0]
  const ScreenComponent = currentScreen?.mount
  const scheduleTasks = useMemo(() => state.items.map(({ id, goal, repo }) => ({ id, goal, repo })), [state.items])
  const counts = useMemo(() => countMissionBuckets(state.items), [state.items])
  const workerNow = Date.now()
  const onlineWorkers = onlineWorkerCount(state.workers, workerNow, isCloud())
  const workerHeartbeat = workerHeartbeatCount(state.workers, workerNow)
  const readyAgents = useMemo(() => onlineReadyAgents(state.workers, workerNow), [state.workers, Math.floor(workerNow / 30_000)])
  const connectionState = getConnectionState(state.connected, state.initialSnapshot === 'loading', !!state.activityResyncing)
  const viewMeta = getShellViewMeta(mainView)
  const sendNotesToComposer = useCallback((text: string) => {
    setNotesText('')
    setNotesOpen(false)
    requestGlobalDispatch(text)
    setNotesSeedText(text)
    setNotesSeedRevision((value) => value + 1)
  }, [])
  /* Three-state main content (see MainView). Closing either non-board page returns to the board;
   * there is no back-stack, so closing one never lands on the other. */
  /* User 20:18/20:22: the rail's Magpie mark swaps the whole content area to the
   * official native iframe (no dialog, no settings pane). */
  const openMagpieNative = useCallback(() => { setWorkbenchOpen(false); setMainView('magpie') }, [])
  const openSettings = useCallback(() => setMainView((current) => current === 'settings' ? 'board' : 'settings'), [])
  const openAppearance = useCallback(() => { setSettingsPane('appearance'); setMainView('settings') }, [])
  const closeSurface = useCallback(() => setMainView('board'), [])
  /** Settings panes are all embedded in the settings page — `executors` (worker) included. Neither the
   * settings nav nor a pane change ever leaves settings, so mainView stays `settings`. */
  const openSettingsPane = useCallback((pane?: string) => {
    if (pane) setSettingsPane(pane)
    setMainView('settings')
  }, [])
  const openDailyConfig = useCallback((seed?: string, mode: DailyMode = 'codex') => {
    const prompt = seed?.trim() || '请帮我一键检查并配置当前环境：查看主脑模型、官方 Agent（Claude Code / Codex / Gemini 等）安装与启用状态、在线执行机与工作区，告诉我还缺什么并给出可直接确认或执行的配置方案。'
    setDailyConfigRequest(prev => ({ threadId: requestUuid(), seed: prompt, mode, revision: (prev?.revision ?? 0) + 1 }))
    setMainView('daily')
  }, [])
  const openModelSettings = useCallback(() => {
    // Do not restore focus to an opener that will be hidden with the board.
    setWorkbenchOpen(false)
    openSettingsPane('executors')
  }, [openSettingsPane])
  const handleSettingsPaneChange = useCallback((pane: string) => {
    setSettingsPane(pane)
  }, [])
  // SA-44: New / rail compose / column + / ⌘ focus all open the global RIGHT drawer.
  const focusDispatch = useCallback(() => requestGlobalDispatch(), [])
  // SA-42 D: the rail SearchButton (and ⌘K) opens the Multica command palette,
  // which owns the one search input bound to the projection's query.
  const openSearch = useCallback(() => { setMainView('board'); setSearchOpen(true) }, [])
  const closeSearch = useCallback(() => setSearchOpen(false), [])
  // The shortcut opens global task search from any shell surface, not only the board.
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        if (event.isComposing || document.querySelector('[data-mobile-open], [data-peek-content][inert], [data-mission-session-gate-peek][aria-modal="true"]')) return
        event.preventDefault()
        setMainView('board')
        setSearchOpen((open) => (mainView === 'board' ? !open : true))
        return
      }
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'j') {
        if (event.isComposing || document.querySelector('[data-mobile-open], [data-mission-session-gate-peek][aria-modal="true"]')) return
        event.preventDefault()
        setMainView('board')
        if (chatOpen && mainView === 'board') {
          setChatOpen(false)
        } else {
          requestGlobalDispatch()
        }
      }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [mainView, chatOpen])

  const [registeredDetail, showDetail] = useState<string>()
  const mission: MissionViewControls = useMemo(() => ({
    registeredDetail,
    workLookupActivity: transport.workLookupActivity.view,
    turnStatus: transport.turnStatus.view,
    chatOpen, setChatOpen, boardRequest,
    searchQuery,
    seedText: notesSeedText,
    seedRevision: notesSeedRevision,
    onSearchChange: setSearchQuery,
    searchOpen,
    onOpenSearch: openSearch,
    onCloseSearch: closeSearch,
    notesOpen,
    notesText,
    onToggleNotes: () => setNotesOpen((open) => !open),
    onNotesTextChange: setNotesText,
    onSendNotesToComposer: sendNotesToComposer,
    onOpenWorkbench: openWorkbenchTrigger,
    onOpenSettingsPane: openSettingsPane,
    onOpenDailyConfig: isRestrictedCloud() ? undefined : openDailyConfig,
    dailyConfigRequest,
  }), [transport, registeredDetail, chatOpen, boardRequest, searchQuery, notesSeedText, notesSeedRevision, searchOpen, openSearch, closeSearch, notesOpen, notesText, sendNotesToComposer, openWorkbenchTrigger, openSettingsPane, openDailyConfig, dailyConfigRequest])

  const shellChrome = useMemo(() => ({
    counts,
    connected: state.connected,
    paused: state.paused,
    onlineWorkers,
    workerHeartbeat,
    workerTotal: state.workers.length,
    plugins: state.plugins,
    theme,
    onTogglePause: () => { void dispatch.setPaused(!state.paused) },
    onOpenWorkbench: openWorkbenchTrigger,
    onOpenAppearance: openAppearance,
    onOpenSettings: openSettings,
    onOpenSettingsPane: openSettingsPane,
    onFocusDispatch: focusDispatch,
    onOpenSearch: openSearch,
    onBrandClick: () => { setMainView('board'); setActiveScreenId('console') },
  }), [counts, state.connected, state.paused, state.plugins, onlineWorkers, workerHeartbeat, state.workers.length, theme, dispatch, openWorkbenchTrigger, openAppearance, openSettings, openSettingsPane, focusDispatch, openSearch])

  return (
    <div className="pivot-shell super-shell sa41-shell" data-pivot-shell data-sa41-shell data-main-view={mainView}
      data-pivot-view={mainView} data-connection-state={connectionState} aria-label="Pivot 工作台">
      <a className="p2-skip-link" href="#pivot-main-content">跳到主要内容</a>
      <p className="p2-sr-only" id="pivot-shell-status" aria-live="polite">
        {viewMeta.label}。{getConnectionLabel(connectionState)}。
      </p>
      {/* Multica dashboard-layout.tsx: AppRail + AppShellCard (space panel + page). */}
      {/* SA-84 #11: AppRailProps no longer has onOpenAppearance. User 19:44: the rail has
       * 工作 / 聊天 / registry workspaces plus Magpie, feedback and 设置 — no search button,
       * no 收件箱 badge, no compose input (user 20:19). Search stays on ⌘K. */}
      <AppRail
        workspaceScreens={visibleScreens}
        onSelectScreen={id => {
          if (import.meta.env.MODE === 'test') { showDetail(undefined); setMainView(`screen:${id}`); return }
          startTransition(() => { showDetail(undefined); setMainViewState(`screen:${id}`) })
        }}
        onOpenSettings={openSettings}
        onOpenMagpie={openMagpieNative}
        chatOpen={mainView === 'daily'}
        chatIndicator={dailyRail.indicator}
        onSelectWork={() => { closeSurface(); if (mainView === 'board') { setChatOpen(false); setBoardRequest((n) => n + 1) } }}
        onSelectChat={() => {
          if (dailyRail.indicator.latestThreadId) tabState.setItem('pivot.daily.current', dailyRail.indicator.latestThreadId)
          dailyRail.clearUnread()
          setMainView('daily')
        }}
        mainView={mainView}
      />
      {/* Main content is MainSurface's job: SA-45 settings on `sa41-card sa41-card--settings`
       * (Multica full-page settings, no scrim; worker is its embedded `executors` pane) or the board
       * screen on `sa41-card`. `mainView` is never set to `worker` any more. */}
      <ScheduleTasks value={scheduleTasks}>
        <MainSurface
          transport={transport}
          mainView={mainView}
          onVerifyWorkbench={verifyWorkbench}
          view={state}
          dispatch={dispatch}
          theme={theme}
          screen={ScreenComponent}
          settingsPane={settingsPane}
          onSettingsPaneChange={handleSettingsPaneChange}
          onClose={closeSurface}
          openWorkbench={openWorkbenchTrigger}
          onOpenMagpie={openMagpieNative}
          runCardAction={runCardAction}
          mission={mission}
          shellChrome={shellChrome}
          statusBar={<DesktopStatusBar view={state}
            onlineWorkers={workersUnavailable ? undefined : onlineWorkers}
            workerTotal={workersUnavailable ? undefined : state.workers.length}
            workerHeartbeat={workersUnavailable ? undefined : workerHeartbeat}
            readyAgents={workersUnavailable ? undefined : readyAgents}
            model={settingsUnavailable ? undefined : state.settings?.model}
            onOpenSettingsPane={mainView === 'settings' ? undefined : openSettingsPane} />}
        />
      </ScheduleTasks>
      {workbenchOpen ? <Suspense fallback={null}><WorkbenchModalHost view={state} dispatch={dispatch} theme={theme} onVerify={verifyWorkbench} onClose={closeWorkbench} onOpenModelSettings={openModelSettings} /></Suspense> : null}
      <CraftToastHost />
    </div>
  )
}

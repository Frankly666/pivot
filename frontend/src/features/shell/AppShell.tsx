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

import { startTransition, Suspense, useCallback, useEffect, useMemo, useReducer, useRef, useState } from 'react'
import type { CardActionRequest, DecisionChoice, SettingsDto } from '../../contracts/api'
import { executeCardAction, executeResultAction } from '../../lib/cardActionRunner'
import { uid } from '../../lib/ids'
import { countMissionBuckets } from '../../lib/missionCounts'
import { emitCapabilitiesRefresh } from '../../lib/marketplaceEvents'
import { applyTheme, loadTheme, paintTheme, type ThemeMode } from '../../lib/prefs'
import { reconnectDelay } from '../../lib/reconnect'
import { INITIAL_STATE, reduceConsoleState } from '../../lib/store'
import { submitWithReconciliation } from '../../lib/submissions'
import { KernelTransport, TransportError } from '../../lib/transport'
import { useScreens } from '../../registry/screens'
import { syncExtensionStates } from '../../registry/extensions'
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

const STREAM_LOST = '控制面连接已断开'
const CONTROL_PLANE_DOWN = '控制面未连接'
const ACTION_EXPIRED = '按钮已过期，请刷新'
const ACTION_FAILED = '动作执行失败'

export function AppShell({ transport: injectedTransport, initialGuideView }: { readonly initialGuideView?: 'board' | 'settings', readonly transport?: KernelTransport }) {
  useMobileViewport()
  const transport = useMemo(() => injectedTransport ?? new KernelTransport(), [injectedTransport])
  bindSharedTransport(transport)
  const [state, act] = useReducer(reduceConsoleState, INITIAL_STATE)
  // Failed reads leave the last good data in the store for the rest of the UI.
  // The status bar must not present that cache as a fresh observation.
  // Ignore periodic requests started before an explicit recheck or a new snapshot.
  const workersRevision = useRef(0)
  const refreshWorkersRef = useRef<() => void>(() => {})
  const [workersUnavailable, setWorkersUnavailable] = useState(false)
  const [settingsUnavailable, setSettingsUnavailable] = useState(false)
  const screens = useScreens()
  const [theme, setThemeState] = useState<ThemeMode>(() => loadTheme())
  const [activeScreenId, setActiveScreenId] = useState<string>(() => screens[0]?.id ?? 'console')
  /* Main content is exactly one mutually exclusive page (board / SA-45 settings full
   * page / SA-46 in-shell worker CollectionPage / User 20:18 Magpie native page).
   * A single value makes the illegal "both open" combination unrepresentable instead of
   * relying on every setter pairing its own clears. MainSurface renders the one page
   * `mainView` names; this file keeps the state machine. */
  const [mainView, setMainViewState] = useState<MainView>(() => initialGuideView ?? (tabState.getItem('pivot.space') === 'daily' ? 'daily' : 'board'))
  const dailyRail = useDailyRailIndicator(mainView === 'daily')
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
  // The real external trigger clicked to open the dialog (captured before opening).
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
  const closeStreamRef = useRef<(() => void) | null>(null)
  const retryTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const retryAttemptRef = useRef(0)
  const aliveRef = useRef(true)
  const connection = useRef(0)
  const sessionRef = useRef('user:primary')
  const cursorRef = useRef(0)

  const clearRetry = useCallback(() => {
    if (retryTimerRef.current !== null) clearTimeout(retryTimerRef.current)
    retryTimerRef.current = null
  }, [])

  // Every (re)connect re-snapshots first, then subscribes from the last seen cursor; a failed
  // attempt or a dropped stream schedules the next one with backoff.
  const connect = useCallback(async () => {
    const generation = ++connection.current
    clearRetry()
    closeStreamRef.current?.()
    closeStreamRef.current = null
    try {
      const [snap, settings] = await Promise.all([
        transport.fetchSnapshot(), transport.fetchSettings().catch(() => undefined),
      ])
      void transport.fetchHostPlugins?.().then(res => syncExtensionStates(res.extensions ?? [])).catch(() => {})
      if (!aliveRef.current || generation !== connection.current) return
      sessionRef.current = snap.session_id
      workersRevision.current++
      setWorkersUnavailable(false)
      setSettingsUnavailable(!settings)
      act({
        type: 'snapshot',
        snapshot: {
          sessionId: snap.session_id,
          active_turn: snap.active_turn,
          paused: snap.paused,
          messages: snap.messages,
          items: snap.tasks,
          gates: snap.gates,
          preferences: snap.preferences,
          workers: snap.workers,
          plugins: snap.plugins,
        },
        settings,
      })
      retryAttemptRef.current = 0
      let pluginRevision = 0
      closeStreamRef.current = transport.openStream({
        onCursor: (cursor) => { cursorRef.current = Math.max(cursorRef.current, cursor) },
        onMessage: (payload) => { if (payload.session_id === sessionRef.current) act({ type: 'sse', kind: 'message', payload }) },
        onWorkItem: (item) => { if (item.session_id === sessionRef.current) act({ type: 'sse', kind: 'task', payload: { task: item } }) },
        onGate: (payload) => { if (payload.session_id === sessionRef.current) act({ type: 'sse', kind: 'gate', payload }) },
        onTurn: (payload) => { if (payload.session_id === sessionRef.current) act({ type: 'sse', kind: 'turn', payload }) },
        onRuntime: (payload) => {
          dailyRail.handleRuntime(payload)
          if (payload.plugins_refresh === true) {
            const revision = ++pluginRevision
            void transport.registeredPlugins().then(plugins => {
              if (generation === connection.current && revision === pluginRevision) act({ type: 'plugins', plugins })
            }).catch(() => {})
            emitCapabilitiesRefresh({ plugins: true })
          }
          if (payload.capabilities_refresh === true) emitCapabilitiesRefresh({ capabilities: true })
          if (payload.workers_refresh === true || (payload.daily_turn as { phase?: string } | undefined)?.phase === 'end') {
            refreshWorkersRef.current()
          }
          if (typeof payload.paused === 'boolean') act({ type: 'sse', kind: 'runtime', payload })
        },
        onHeartbeat: () => act({ type: 'sse', kind: 'heartbeat', payload: {} }),
        onDisconnect: (info) => {
          if (info.reason === 'resync') {
            act({ type: 'activity-resync' })
            cursorRef.current = info.cursor
            retryTimerRef.current = setTimeout(() => { void connect() }, 0)
            return
          }
          cursorRef.current = Math.max(cursorRef.current, info.cursor)
          act({ type: 'disconnect', error: STREAM_LOST })
          const attempt = retryAttemptRef.current
          retryAttemptRef.current = attempt + 1
          retryTimerRef.current = setTimeout(() => { void connect() }, reconnectDelay(attempt))
        },
      }, cursorRef.current)
    } catch (cause) {
      if (!aliveRef.current || generation !== connection.current) return
      const auth = cause instanceof TransportError && (cause.status === 401 || cause.status === 403)
      act({ type: 'disconnect', error: auth ? (!/^HTTP \d+$/.test(cause.message) ? cause.message : isCloud() ? '登录已失效，请重新登录。' : '当前浏览器尚未登录本机工作台，请运行 ./pivot login 完成登录。') : CONTROL_PLANE_DOWN })
      if (auth) return
      retryTimerRef.current = setTimeout(() => { void connect() }, reconnectDelay(retryAttemptRef.current++))
    }
  }, [transport, clearRetry])

  useEffect(() => {
    paintTheme(theme)
  }, [theme])

  useEffect(() => {
    aliveRef.current = true
    // Browsers can keep an EventSource alive until its heartbeat times out.
    // Suspend writes immediately and fetch a fresh snapshot on network recovery.
    const suspend = () => {
      connection.current++
      clearRetry()
      closeStreamRef.current?.()
      closeStreamRef.current = null
    }
    const offline = () => {
      suspend()
      act({ type: 'disconnect', error: STREAM_LOST })
    }
    const online = () => { void connect() }
    window.addEventListener('offline', offline)
    window.addEventListener('online', online)
    void connect()
    return () => {
      aliveRef.current = false
      window.removeEventListener('offline', offline)
      window.removeEventListener('online', online)
      suspend()
    }
  }, [connect, clearRetry])

  // Worker presence is not part of the six SSE topics. Refresh on lease changes
  // and while the tab is visible, without replacing the transcript snapshot.
  const running = state.items.some((task) => task.state === 'working')
  useEffect(() => {
    if (!state.connected) return
    const controller = new AbortController()
    let busy = false
    let queued = false
    const refresh = async () => {
      if (document.hidden) return
      if (busy) { queued = true; return }
      busy = true
      const revision = workersRevision.current
      try {
        const workers = await transport.fetchWorkers(controller.signal)
        if (!controller.signal.aborted && revision === workersRevision.current) {
          setWorkersUnavailable(false)
          act({ type: 'workers', workers })
        }
      } catch {
        if (!controller.signal.aborted && revision === workersRevision.current) setWorkersUnavailable(true)
      } finally {
        busy = false
        if (queued && !controller.signal.aborted) { queued = false; void refresh() }
      }
    }
    refreshWorkersRef.current = () => { void refresh() }
    if (running) void refresh()
    const timer = window.setInterval(refresh, 30000)
    document.addEventListener('visibilitychange', refresh)
    return () => {
      refreshWorkersRef.current = () => {}
      controller.abort()
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', refresh)
    }
  }, [transport, state.connected, running])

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

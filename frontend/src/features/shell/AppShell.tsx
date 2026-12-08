/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-features__shell__AppShell.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:889 (data-act="rework-cancel")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * SA-41: dashboard-layout.tsx / app-rail.tsx shell is mounted here, kernel fields attached
 *        to Multica's page header via ScreenProps.mission instead of Pivot's old centered topbar.
 */
/** Registry-driven AppShell: NEVER imports features/* (F2 enforced). */

import { Suspense, useCallback, useEffect, useMemo, useReducer, useRef, useState , lazy} from 'react'
import type { CardActionRequest, DecisionChoice, SettingsDto } from '../../contracts/api'
import { executeCardAction } from '../../lib/cardActionRunner'
import { uid } from '../../lib/ids'
import { countMissionBuckets } from '../../lib/missionCounts'
import { applyTheme, loadTheme, type ThemeMode } from '../../lib/prefs'
import { reconnectDelay } from '../../lib/reconnect'
import { INITIAL_STATE, reduceConsoleState } from '../../lib/store'
import { submitWithReconciliation } from '../../lib/submissions'
import { KernelTransport, TransportError } from '../../lib/transport'
import { SCREENS } from '../../registry/screens'
import { SettingsModalHost } from '../../registry/settings'
const WorkerSurface = lazy(() => import('../settings/ExecutorsPane'))
import { WorkbenchModalHost } from '../../registry/workbench'
import type { ConsoleDispatch, MissionViewControls } from '../../registry/types'
import { activeWorkerCount } from '../../ui/ConsoleTopbar'
import { AppRail } from './MulticaChrome'

const STREAM_LOST = '控制面连接已断开'
const CONTROL_PLANE_DOWN = '控制面未连接'
const ACTION_EXPIRED = '按钮已过期，请刷新'
const ACTION_FAILED = '动作执行失败'

export function AppShell({ transport: injectedTransport }: { readonly transport?: KernelTransport }) {
  const transport = useMemo(() => injectedTransport ?? new KernelTransport(), [injectedTransport])
  const [state, act] = useReducer(reduceConsoleState, INITIAL_STATE)
  const [theme, setThemeState] = useState<ThemeMode>(() => loadTheme())
  const [activeScreenId, setActiveScreenId] = useState<string>(() => SCREENS[0]?.id ?? 'console')
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [settingsPane, setSettingsPane] = useState('appearance')
  const [workerOpen, setWorkerOpen] = useState(false)
  const [workbenchState, setWorkbenchState] = useState<{ readonly open: boolean; readonly initialPickerExpanded: boolean }>({ open: false, initialPickerExpanded: false })
  const [searchQuery, setSearchQuery] = useState('')
  const [searchOpen, setSearchOpen] = useState(false)
  const [notesOpen, setNotesOpen] = useState(false)
  const [notesText, setNotesText] = useState('')
  const [notesSeedText, setNotesSeedText] = useState('')
  const [notesSeedRevision, setNotesSeedRevision] = useState(0)
  const workbenchTriggerRef = useRef<HTMLButtonElement>(null)
  // The real external trigger clicked to open the dialog (captured before opening).
  const workbenchReturnRef = useRef<HTMLElement | null>(null)
  const openWorkbench = useCallback((initialPickerExpanded: boolean) => {
    workbenchReturnRef.current = document.activeElement instanceof HTMLElement ? document.activeElement : null
    setWorkbenchState({ open: true, initialPickerExpanded })
  }, [])
  // ScreenProps callback (composer model button): open with picker expanded.
  const openWorkbenchFromComposer = useCallback(() => openWorkbench(true), [openWorkbench])
  // Topbar Magpie trigger: default official native full area (picker collapsed).
  const openWorkbenchTrigger = useCallback(() => openWorkbench(false), [openWorkbench])
  const closeWorkbench = useCallback(() => {
    setWorkbenchState((current) => ({ ...current, open: false }))
    const target = workbenchReturnRef.current ?? workbenchTriggerRef.current
    target?.focus()
  }, [])
  const verifyWorkbench = useCallback(() => transport.fetchWorkbench(), [transport])
  const closeStreamRef = useRef<(() => void) | null>(null)
  const retryTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const retryAttemptRef = useRef(0)
  const aliveRef = useRef(true)
  const sessionRef = useRef('user:primary')
  const cursorRef = useRef(0)

  const clearRetry = useCallback(() => {
    if (retryTimerRef.current !== null) clearTimeout(retryTimerRef.current)
    retryTimerRef.current = null
  }, [])

  // Every (re)connect re-snapshots first, then subscribes from the last seen cursor; a failed
  // attempt or a dropped stream schedules the next one with backoff.
  const connect = useCallback(async () => {
    clearRetry()
    closeStreamRef.current?.()
    closeStreamRef.current = null
    try {
      const [snap, settings] = await Promise.all([transport.fetchSnapshot(), transport.fetchSettings()])
      if (!aliveRef.current) return
      sessionRef.current = snap.session_id
      act({
        type: 'snapshot',
        snapshot: {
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
      closeStreamRef.current = transport.openStream({
        onCursor: (cursor) => { cursorRef.current = Math.max(cursorRef.current, cursor) },
        onMessage: (payload) => { if (payload.session_id === sessionRef.current) act({ type: 'sse', kind: 'message', payload }) },
        onWorkItem: (item) => { if (item.session_id === sessionRef.current) act({ type: 'sse', kind: 'task', payload: { task: item } }) },
        onGate: (payload) => { if (payload.session_id === sessionRef.current) act({ type: 'sse', kind: 'gate', payload }) },
        onTurn: (payload) => { if (payload.session_id === sessionRef.current) act({ type: 'sse', kind: 'turn', payload }) },
        onRuntime: (payload) => act({ type: 'sse', kind: 'runtime', payload }),
        onHeartbeat: () => act({ type: 'sse', kind: 'heartbeat', payload: {} }),
        onDisconnect: (info) => {
          cursorRef.current = Math.max(cursorRef.current, info.cursor)
          act({ type: 'disconnect', error: STREAM_LOST })
          const attempt = retryAttemptRef.current
          retryAttemptRef.current = attempt + 1
          retryTimerRef.current = setTimeout(() => { void connect() }, reconnectDelay(attempt))
        },
      }, cursorRef.current)
    } catch {
      if (!aliveRef.current) return
      act({ type: 'disconnect', error: CONTROL_PLANE_DOWN })
      const attempt = retryAttemptRef.current
      retryAttemptRef.current = attempt + 1
      retryTimerRef.current = setTimeout(() => { void connect() }, reconnectDelay(attempt))
    }
  }, [transport, clearRetry])

  useEffect(() => {
    applyTheme(theme)
  }, [theme])

  useEffect(() => {
    aliveRef.current = true
    void connect()
    return () => {
      aliveRef.current = false
      clearRetry()
      closeStreamRef.current?.()
      closeStreamRef.current = null
    }
  }, [connect, clearRetry])

  const dispatch: ConsoleDispatch = useMemo(
    () => {
      const updateConfiguration = async (request: () => Promise<SettingsDto>) => {
        try {
          act({ type: 'configuration', configuration: await request() })
        } catch (cause) {
          act({ type: 'notice', error: cause instanceof Error ? cause.message : '设置请求失败' })
          throw cause
        }
      }
      return {
        sendMessage: (submission) => submitWithReconciliation(transport, submission),
        stopTurn: async (turnId) => {
          const stopped = await transport.stopTurn(turnId)
          if (stopped.aborted) act({ type: 'sse', kind: 'turn', payload: { phase: 'end', turn_id: stopped.turn_id, status: stopped.status, task_ids: [] } })
          return stopped
        },
        resolveGate: async (gateId, decision: DecisionChoice, text?: string) => { await transport.resolveGate(gateId, uid('dec'), decision, text) },
        cancelItem: async (id) => { await transport.cancelWorkItem(id, uid('cmd')) },
        setPaused: async (paused) => { await transport.setPaused(paused, uid('cmd')) },
        refreshModels: () => updateConfiguration(() => transport.fetchSettings(true)),
        saveModel: (model) => updateConfiguration(() => transport.saveModel(model)),
        saveUiSetting: async (key, value) => { await transport.saveUiSetting(key, value) },
        savePreference: async (key, value) => { act({ type: 'preferences', preferences: await transport.savePreference(key, value) }) },
        toggleWorker: async (id, paused) => { await transport.toggleWorker(id, paused) },
        setTheme: (next) => { applyTheme(next); setThemeState(next) },
        retryConnect: () => { void connect() },
      }
    },
    [transport, connect],
  )

  const runCardAction = useCallback(async (request: CardActionRequest) => {
    // followup carries its own client_message_id so a retry keeps the same identity; commands get a fresh idempotency id.
    const commandId = request.action.kind === 'followup' && request.commandId ? request.commandId : uid(request.context.gateId ? 'dec' : 'cmd')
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

  const visibleScreens = SCREENS.filter((s) => s.visible(state))
  const currentScreen = visibleScreens.find((s) => s.id === activeScreenId) ?? visibleScreens[0]
  const ScreenComponent = currentScreen?.mount
  const counts = useMemo(() => countMissionBuckets(state.items), [state.items])
  const onlineWorkers = useMemo(() => activeWorkerCount(state.workers, Date.now()), [state.workers])
  const sendNotesToComposer = useCallback((text: string) => {
    setNotesText('')
    setNotesOpen(false)
    setNotesSeedText(text)
    setNotesSeedRevision((value) => value + 1)
  }, [])
  const openSettings = useCallback(() => setSettingsOpen(true), [])
  const openAppearance = useCallback(() => { setSettingsPane('appearance'); setSettingsOpen(true) }, [])
  const focusDispatch = useCallback(() => document.querySelector<HTMLTextAreaElement>('.mc-panel__dispatch textarea')?.focus(), [])
  // SA-42 D: the rail SearchButton (and ⌘K) opens the Multica command palette,
  // which owns the one search input bound to the projection's query.
  const openSearch = useCallback(() => setSearchOpen(true), [])
  const closeSearch = useCallback(() => setSearchOpen(false), [])
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault()
        setSearchOpen((open) => !open)
      }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [])

  const mission: MissionViewControls = useMemo(() => ({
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
    onOpenSettingsPane: (pane) => { if (pane === 'executors') { setWorkerOpen(true); return }; if (pane) setSettingsPane(pane); setSettingsOpen(true) },
  }), [searchQuery, notesSeedText, notesSeedRevision, searchOpen, openSearch, closeSearch, notesOpen, notesText, sendNotesToComposer, openWorkbenchTrigger])

  const shellChrome = useMemo(() => ({
    counts,
    connected: state.connected,
    paused: state.paused,
    onlineWorkers,
    workerTotal: state.workers.length,
    plugins: state.plugins,
    theme,
    onTogglePause: () => { void dispatch.setPaused(!state.paused) },
    onOpenWorkbench: openWorkbenchTrigger,
    onOpenAppearance: openAppearance,
    onOpenSettings: openSettings,
    onOpenSettingsPane: (pane?: string) => { if (pane === 'executors') { setWorkerOpen(true); return }; if (pane) setSettingsPane(pane); setSettingsOpen(true) },
    onFocusDispatch: focusDispatch,
    onOpenSearch: openSearch,
    onBrandClick: () => setActiveScreenId('console'),
  }), [counts, state.connected, state.paused, state.plugins.length, onlineWorkers, state.workers.length, theme, dispatch, openWorkbenchTrigger, openAppearance, openSettings, focusDispatch, openSearch])

  return (
    <div className="pivot-shell super-shell sa41-shell" data-pivot-shell data-sa41-shell>
      {/* Multica dashboard-layout.tsx: AppRail + AppShellCard (space panel + page). */}
      <AppRail
        onOpenSettings={() => { setWorkerOpen(false); openSettings() }}
        onOpenAppearance={() => { setWorkerOpen(false); openAppearance() }}
        onOpenWorkbench={() => { setWorkerOpen(false); openWorkbenchTrigger() }}
        onSearch={() => { setWorkerOpen(false); openSearch() }}
        onDispatchFocus={focusDispatch}
        attentionCount={counts.attention}
      />
      <div className="sa41-shell__content">
        <main className="sa41-card" data-mc="page">
          <div className="sa41-card__page">
            <Suspense fallback={<div className="mission-empty"><p>页面加载中…</p></div>}>
              {workerOpen ? (
                <WorkerSurface view={state} dispatch={dispatch} theme={theme} fullPage onClose={() => setWorkerOpen(false)} />
              ) : ScreenComponent ? (
                <ScreenComponent view={state} dispatch={dispatch} theme={theme} openWorkbench={openWorkbenchFromComposer} runCardAction={runCardAction} mission={mission} shellChrome={shellChrome} />
              ) : null}
            </Suspense>
          </div>
        </main>
      </div>

      {settingsOpen ? (
        <Suspense fallback={null}>
          <SettingsModalHost
            view={state}
            dispatch={dispatch}
            theme={theme}
            initialPane={settingsPane}
            onPaneChange={(pane) => {
              if (pane === 'executors') { setSettingsOpen(false); setWorkerOpen(true); return }
              setSettingsPane(pane)
            }}
            onOpenWorker={() => { setSettingsOpen(false); setWorkerOpen(true) }}
            onClose={() => setSettingsOpen(false)}
          />
        </Suspense>
      ) : null}
      {workbenchState.open ? <Suspense fallback={null}><WorkbenchModalHost view={state} dispatch={dispatch} theme={theme} onVerify={verifyWorkbench} onClose={closeWorkbench} initialPickerExpanded={workbenchState.initialPickerExpanded} /></Suspense> : null}
    </div>
  )
}

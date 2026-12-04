/** Registry-driven AppShell: NEVER imports features/* (F2 enforced). */

import { Suspense, useCallback, useEffect, useMemo, useReducer, useRef, useState } from 'react'
import type { CardActionRequest, DecisionChoice, SettingsDto } from '../../contracts/api'
import { executeCardAction } from '../../lib/cardActionRunner'
import { uid } from '../../lib/ids'
import { applyTheme, loadTheme, type ThemeMode } from '../../lib/prefs'
import { reconnectDelay } from '../../lib/reconnect'
import { INITIAL_STATE, reduceConsoleState } from '../../lib/store'
import { submitWithReconciliation } from '../../lib/submissions'
import { KernelTransport, TransportError } from '../../lib/transport'
import { SCREENS } from '../../registry/screens'
import { SettingsModalHost } from '../../registry/settings'
import { WorkbenchModalHost } from '../../registry/workbench'
import type { ConsoleDispatch } from '../../registry/types'
import { Button, PauseGlyph, PivotMark, PlayGlyph, SettingsGlyph } from '../../ui/primitives'

const STREAM_LOST = '控制面连接已断开'
const CONTROL_PLANE_DOWN = '控制面未连接'
const ACTION_EXPIRED = '按钮已过期，已刷新最新状态。'
const ACTION_FAILED = '动作执行失败'

export function AppShell({ transport: injectedTransport }: { readonly transport?: KernelTransport }) {
  const transport = useMemo(() => injectedTransport ?? new KernelTransport(), [injectedTransport])
  const [state, act] = useReducer(reduceConsoleState, INITIAL_STATE)
  const [theme, setThemeState] = useState<ThemeMode>(() => loadTheme())
  const [activeScreenId, setActiveScreenId] = useState<string>(() => SCREENS[0]?.id ?? 'console')
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [workbenchState, setWorkbenchState] = useState<{ readonly open: boolean; readonly initialPickerExpanded: boolean }>({ open: false, initialPickerExpanded: false })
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
        savePreference: async (key, value) => { await transport.savePreference(key, value) },
        toggleWorker: async (id, paused) => { await transport.toggleWorker(id, paused) },
        setTheme: (next) => { applyTheme(next); setThemeState(next) },
        retryConnect: () => { void connect() },
      }
    },
    [transport, connect],
  )

  const runCardAction = useCallback(async (request: CardActionRequest) => {
    try {
      await executeCardAction(transport, { ...request, commandId: uid(request.context.gateId ? 'dec' : 'cmd') })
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

  return (
    <div className="pivot-shell super-shell" data-pivot-shell>
      <header className="pivot-topbar">
        <div className="pivot-topbar__tabs">
          <button type="button" className="pivot-topbar__brand" onClick={() => setActiveScreenId('console')}>
            <PivotMark />
            <span>Pivot</span>
          </button>
          {visibleScreens.map((scr) => (
            <button
              key={scr.id}
              type="button"
              className={`pivot-topbar__tab ${scr.id === currentScreen?.id ? 'is-active' : ''}`}
              onClick={() => setActiveScreenId(scr.id)}
            >
              {scr.title}
            </button>
          ))}
        </div>

        <div className="pivot-topbar__actions">
          <span className="pivot-connection" data-tone={state.connected ? (state.paused ? 'attention' : 'done') : 'archived'}>
            <span className="dot" data-state={state.connected ? (state.paused ? 'attention' : 'done') : 'archived'} />
            {state.connected ? (state.paused ? '已暂停 · 暂停接单' : '在线 · 无阻塞') : '离线 · 无真实数据'}
          </span>
          <Button
            tone={state.paused ? 'primary' : 'default'}
            disabled={!state.connected}
            aria-label={state.paused ? '恢复' : '暂停'}
            title={state.paused ? '恢复接单' : '暂停新任务'}
            onClick={() => void dispatch.setPaused(!state.paused)}
          >
            {state.paused ? <PlayGlyph /> : <PauseGlyph />}
          </Button>
          <button ref={workbenchTriggerRef} type="button" className="pivot-topbar__tab workbench-trigger" onClick={openWorkbenchTrigger}>Magpie 工作台</button>
          <Button onClick={() => setSettingsOpen(true)} aria-label="设置" title="设置">
            <SettingsGlyph />
          </Button>
        </div>
      </header>

      <div className="pivot-main">
        <Suspense fallback={<div className="mission-empty"><p>页面加载中…</p></div>}>
          {ScreenComponent ? <ScreenComponent view={state} dispatch={dispatch} theme={theme} openWorkbench={openWorkbenchFromComposer} runCardAction={runCardAction} /> : null}
        </Suspense>
      </div>

      {settingsOpen ? (
        <Suspense fallback={null}>
          <SettingsModalHost view={state} dispatch={dispatch} theme={theme} onClose={() => setSettingsOpen(false)} />
        </Suspense>
      ) : null}
      {workbenchState.open ? <Suspense fallback={null}><WorkbenchModalHost view={state} dispatch={dispatch} theme={theme} onVerify={verifyWorkbench} onClose={closeWorkbench} initialPickerExpanded={workbenchState.initialPickerExpanded} /></Suspense> : null}
    </div>
  )
}

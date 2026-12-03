/** Registry-driven AppShell: NEVER imports features/* (F2 enforced). */

import { Suspense, useCallback, useEffect, useMemo, useReducer, useRef, useState } from 'react'
import type { DecisionChoice } from '../../contracts/api'
import { applyTheme, loadTheme, type ThemeMode } from '../../lib/prefs'
import { INITIAL_STATE, reduceConsoleState } from '../../lib/store'
import { KernelTransport } from '../../lib/transport'
import { SCREENS } from '../../registry/screens'
import { SettingsModalHost } from '../../registry/settings'
import type { ConsoleDispatch } from '../../registry/types'
import { Button, PauseGlyph, PivotMark, PlayGlyph, SettingsGlyph } from '../../ui/primitives'

function uid(prefix: string): string {
  const r = typeof crypto !== 'undefined' && crypto.randomUUID ? crypto.randomUUID().slice(0, 12) : `${Date.now().toString(36)}`
  return `${prefix}_${r}`
}

export function AppShell({ transport: injectedTransport }: { readonly transport?: KernelTransport }) {
  const transport = useMemo(() => injectedTransport ?? new KernelTransport(), [injectedTransport])
  const [state, act] = useReducer(reduceConsoleState, INITIAL_STATE)
  const [theme, setThemeState] = useState<ThemeMode>(() => loadTheme())
  const [activeScreenId, setActiveScreenId] = useState<string>(() => SCREENS[0]?.id ?? 'console')
  const [settingsOpen, setSettingsOpen] = useState(false)
  const closeStreamRef = useRef<(() => void) | null>(null)

  const connect = useCallback(async () => {
    closeStreamRef.current?.()
    try {
      const [snap, settings] = await Promise.all([transport.fetchSnapshot(), transport.fetchSettings()])
      act({
        type: 'snapshot',
        snapshot: {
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
      closeStreamRef.current = transport.openStream({
        onMessage: (payload) => act({ type: 'sse', kind: 'message', payload }),
        onWorkItem: (item) => act({ type: 'sse', kind: 'task', payload: { task: item } }),
        onGate: (payload) => act({ type: 'sse', kind: 'gate', payload }),
        onTurn: (payload) => act({ type: 'sse', kind: 'turn', payload }),
        onRuntime: (payload) => act({ type: 'sse', kind: 'runtime', payload }),
        onHeartbeat: () => act({ type: 'sse', kind: 'heartbeat', payload: {} }),
        onDisconnect: () => act({ type: 'disconnect', error: '控制面连接已断开' }),
      })
    } catch {
      act({ type: 'disconnect', error: '控制面未连接' })
    }
  }, [transport])

  useEffect(() => {
    applyTheme(theme)
  }, [theme])

  useEffect(() => {
    void connect()
    return () => closeStreamRef.current?.()
  }, [connect])

  const dispatch: ConsoleDispatch = useMemo(
    () => ({
      sendMessage: async (text, refId) => { await transport.sendMessage(uid('cm'), text, refId) },
      resolveGate: async (gateId, decision: DecisionChoice, text?: string) => { await transport.resolveGate(gateId, uid('dec'), decision, text) },
      cancelItem: async (id) => { await transport.cancelWorkItem(id, uid('cmd')) },
      setPaused: async (paused) => { await transport.setPaused(paused, uid('cmd')) },
      saveUiSetting: async (key, value) => { await transport.saveUiSetting(key, value) },
      savePreference: async (key, value) => { await transport.savePreference(key, value) },
      toggleWorker: async (id, paused) => { await transport.toggleWorker(id, paused) },
      setTheme: (next) => { applyTheme(next); setThemeState(next) },
      retryConnect: () => { void connect() },
    }),
    [transport, connect],
  )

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
          <Button onClick={() => setSettingsOpen(true)} aria-label="设置" title="设置">
            <SettingsGlyph />
          </Button>
        </div>
      </header>

      <div className="pivot-main">
        <Suspense fallback={<div className="mission-empty"><p>页面加载中…</p></div>}>
          {ScreenComponent ? <ScreenComponent view={state} dispatch={dispatch} theme={theme} /> : null}
        </Suspense>
      </div>

      {settingsOpen ? (
        <Suspense fallback={null}>
          <SettingsModalHost view={state} dispatch={dispatch} theme={theme} onClose={() => setSettingsOpen(false)} />
        </Suspense>
      ) : null}
    </div>
  )
}

import { useCallback, useEffect, useReducer, useRef, useState } from 'react'
import { isCloud } from '../../lib/cloud'
import { emitCapabilitiesRefresh } from '../../lib/marketplaceEvents'
import { loadTheme, type ThemeMode } from '../../lib/prefs'
import { reconnectDelay } from '../../lib/reconnect'
import { INITIAL_STATE, reduceConsoleState } from '../../lib/store'
import { type KernelTransport, TransportError } from '../../lib/transport'
import { syncExtensionStates } from '../../registry/extensions'

const STREAM_LOST = '控制面连接已断开'
const CONTROL_PLANE_DOWN = '控制面未连接'

type RuntimeRail = { readonly handleRuntime: (payload: Record<string, unknown>) => void }

export function useAppShellConnection({ transport, dailyRail }: { readonly transport: KernelTransport; readonly dailyRail: RuntimeRail }) {
  const [state, act] = useReducer(reduceConsoleState, INITIAL_STATE)
  const workersRevision = useRef(0)
  const refreshWorkersRef = useRef<() => void>(() => {})
  const [workersUnavailable, setWorkersUnavailable] = useState(false)
  const [settingsUnavailable, setSettingsUnavailable] = useState(false)
  const [theme, setThemeState] = useState<ThemeMode>(() => loadTheme())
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
  const connect = useCallback(async () => {
    const generation = ++connection.current
    clearRetry()
    closeStreamRef.current?.()
    closeStreamRef.current = null
    try {
      const [snap, settings] = await Promise.all([transport.fetchSnapshot(), transport.fetchSettings().catch(() => undefined)])
      void transport.fetchHostPlugins?.().then(res => syncExtensionStates(res.extensions ?? [])).catch(() => {})
      if (!aliveRef.current || generation !== connection.current) return
      sessionRef.current = snap.session_id
      workersRevision.current += 1
      setWorkersUnavailable(false)
      setSettingsUnavailable(!settings)
      act({ type: 'snapshot', snapshot: { sessionId: snap.session_id, active_turn: snap.active_turn, paused: snap.paused, messages: snap.messages, items: snap.tasks, gates: snap.gates, preferences: snap.preferences, workers: snap.workers, plugins: snap.plugins }, settings })
      retryAttemptRef.current = 0
      let pluginRevision = 0
      closeStreamRef.current = transport.openStream({
        onCursor: cursor => { cursorRef.current = Math.max(cursorRef.current, cursor) },
        onMessage: payload => { if (payload.session_id === sessionRef.current) act({ type: 'sse', kind: 'message', payload }) },
        onWorkItem: item => { if (item.session_id === sessionRef.current) act({ type: 'sse', kind: 'task', payload: { task: item } }) },
        onGate: payload => { if (payload.session_id === sessionRef.current) act({ type: 'sse', kind: 'gate', payload }) },
        onTurn: payload => { if (payload.session_id === sessionRef.current) act({ type: 'sse', kind: 'turn', payload }) },
        onRuntime: payload => {
          dailyRail.handleRuntime(payload)
          if (payload.plugins_refresh === true) {
            const revision = ++pluginRevision
            void transport.registeredPlugins().then(plugins => { if (generation === connection.current && revision === pluginRevision) act({ type: 'plugins', plugins }) }).catch(() => {})
            emitCapabilitiesRefresh({ plugins: true })
          }
          if (payload.capabilities_refresh === true) emitCapabilitiesRefresh({ capabilities: true })
          if (payload.workers_refresh === true || (payload.daily_turn as { phase?: string } | undefined)?.phase === 'end') refreshWorkersRef.current()
          if (typeof payload.paused === 'boolean') act({ type: 'sse', kind: 'runtime', payload })
        },
        onHeartbeat: () => act({ type: 'sse', kind: 'heartbeat', payload: {} }),
        onDisconnect: info => {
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
  }, [transport, clearRetry, dailyRail])

  useEffect(() => {
    aliveRef.current = true
    const suspend = () => { connection.current += 1; clearRetry(); closeStreamRef.current?.(); closeStreamRef.current = null }
    const offline = () => { suspend(); act({ type: 'disconnect', error: STREAM_LOST }) }
    const online = () => { void connect() }
    window.addEventListener('offline', offline)
    window.addEventListener('online', online)
    void connect()
    return () => { aliveRef.current = false; window.removeEventListener('offline', offline); window.removeEventListener('online', online); suspend() }
  }, [connect, clearRetry])

  const running = state.items.some(task => task.state === 'working')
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
        if (!controller.signal.aborted && revision === workersRevision.current) { setWorkersUnavailable(false); act({ type: 'workers', workers }) }
      } catch {
        if (!controller.signal.aborted && revision === workersRevision.current) setWorkersUnavailable(true)
      } finally { busy = false; if (queued && !controller.signal.aborted) { queued = false; void refresh() } }
    }
    refreshWorkersRef.current = () => { void refresh() }
    if (running) void refresh()
    const timer = window.setInterval(refresh, 30000)
    document.addEventListener('visibilitychange', refresh)
    return () => { refreshWorkersRef.current = () => {}; controller.abort(); window.clearInterval(timer); document.removeEventListener('visibilitychange', refresh) }
  }, [transport, state.connected, running])

  return { state, act, connect, sessionRef, aliveRef, workersRevision, setWorkersUnavailable, setSettingsUnavailable, workersUnavailable, settingsUnavailable, theme, setThemeState }
}

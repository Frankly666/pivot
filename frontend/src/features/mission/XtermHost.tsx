/** xterm.js host: dynamically imports the renderer, owns its fit observer and the WS pump. */
import { useEffect, useRef, useState, type MutableRefObject } from 'react'
import type { TerminalSessionDto } from '../../contracts/api'
import type { KernelTransport } from '../../lib/transport'
import '@xterm/xterm/css/xterm.css'

/** The backend keeps an idle bypass PTY for IDLE_SESSION_TTL_S after a WS drop. */
const RECONNECT_WINDOW_MS = 60_000

export interface XtermHostProps {
  readonly session: TerminalSessionDto
  readonly transport: KernelTransport
  readonly taskId?: string
  readonly target?: { job_id: string; worker_id: string | null }
  readonly onExit?: (message: string) => void
  /** Updated with every fresh ticket so 离开 always closes the current terminal. */
  readonly sessionRef?: MutableRefObject<TerminalSessionDto | null>
  /** False while 离开 / unmount is in progress: no reconnect. */
  readonly activeRef?: MutableRefObject<boolean>
}

type Frame = { type?: string; data?: string; message?: string; code?: number; reason?: string }

export function XtermHost({ session, transport, taskId, target, onExit, sessionRef, activeRef }: XtermHostProps) {
  const nodeRef = useRef<HTMLDivElement>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    const node = nodeRef.current
    if (!node) return
    let disposed = false
    let ws: WebSocket | null = null
    let cleanup = () => undefined
    const started = Date.now()
    void (async () => {
      const [{ Terminal }, { FitAddon }] = await Promise.all([import('@xterm/xterm'), import('@xterm/addon-fit')])
      if (disposed || !nodeRef.current) return
      const term = new Terminal({ fontFamily: 'var(--font-mono, monospace)', fontSize: 12, cursorBlink: true, scrollback: 2000, convertEol: true })
      const fit = new FitAddon()
      term.loadAddon(fit)
      term.open(node)
      const send = (frame: unknown) => { if (ws?.readyState === WebSocket.OPEN) ws.send(JSON.stringify(frame)) }
      term.onData((data) => send({ type: 'input', data }))
      try { fit.fit() } catch { /* no layout in a headless test */ }
      const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(() => {
        try {
          fit.fit()
          send({ type: 'resize', cols: term.cols, rows: term.rows })
        } catch { /* hidden panel */ }
      })
      if (node) observer?.observe(node)
      let current = session
      let realExit = false
      let reconnecting = false
      const stopped = () => disposed || realExit || (activeRef !== undefined && !activeRef.current)
      const reissue = async () => {
        if (stopped() || reconnecting || !taskId || !target) return false
        if (Date.now() - started > RECONNECT_WINDOW_MS) {
          term.write('\r\n重连窗口已结束，请重新进入工作机\r\n')
          return false
        }
        reconnecting = true
        try {
          const fresh = await transport.openTerminal(taskId, target, current.terminal_id)
          if (stopped()) return false
          current = fresh
          if (sessionRef) sessionRef.current = fresh
          attach(fresh)
          return true
        } catch {
          return false
        } finally {
          reconnecting = false
        }
      }
      const attach = (live: TerminalSessionDto) => {
        const socket = transport.terminalSocket(live)
        ws = socket
        socket.onmessage = (event) => {
          let frame: Frame
          try { frame = JSON.parse(String(event.data)) as Frame } catch { return }
          if (frame.type === 'output' && frame.data) term.write(frame.data)
          else if (frame.type === 'error') {
            const message = frame.message || '终端不可用'
            term.write(`\r\n${message}\r\n`)
            setError(message)
          } else if (frame.type === 'exit') {
            realExit = true
            const message = frame.reason === 'closed' ? '会话已结束' : `进程已退出 (${frame.code ?? '?'})`
            term.write(`\r\n${message}\r\n`)
            onExit?.(message)
          }
        }
        socket.onclose = () => {
          if (stopped()) return
          term.write('\r\n连接中断，正在重连…\r\n')
          void reissue().then((ok) => { if (!ok && !stopped()) term.write('\r\n连接已关闭\r\n') })
        }
        socket.onerror = () => { setError('终端连接失败') }
      }
      attach(session)
      cleanup = () => {
        observer?.disconnect()
        ws?.close()
        term.dispose()
      }
    })().catch(() => setError('终端组件加载失败'))
    return () => { disposed = true; cleanup() }
  }, [session, transport, taskId, target?.job_id, target?.worker_id, onExit, sessionRef, activeRef])
  return (
    <div className="takeover__terminal" data-takeover-terminal>
      <div className="takeover__xterm" ref={nodeRef} />
      {error ? <p className="takeover__error" role="status">{error}</p> : null}
    </div>
  )
}

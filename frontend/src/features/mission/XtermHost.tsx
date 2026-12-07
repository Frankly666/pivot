/** xterm.js host: dynamically imports the renderer, owns its fit observer and the WS pump. */
import { useEffect, useRef, useState } from 'react'
import type { TerminalSessionDto } from '../../contracts/api'
import type { KernelTransport } from '../../lib/transport'
import '@xterm/xterm/css/xterm.css'

export interface XtermHostProps {
  readonly session: TerminalSessionDto
  readonly transport: KernelTransport
  readonly onExit?: (message: string) => void
}

type Frame = { type?: string; data?: string; message?: string; code?: number; reason?: string }

export function XtermHost({ session, transport, onExit }: XtermHostProps) {
  const nodeRef = useRef<HTMLDivElement>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    const node = nodeRef.current
    if (!node) return
    let disposed = false
    let ws: WebSocket | null = null
    let cleanup = () => undefined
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
      ws = transport.terminalSocket(session)
      ws.onmessage = (event) => {
        let frame: Frame
        try { frame = JSON.parse(String(event.data)) as Frame } catch { return }
        if (frame.type === 'output' && frame.data) term.write(frame.data)
        else if (frame.type === 'error') {
          const message = frame.message || '终端不可用'
          term.write(`\r\n${message}\r\n`)
          setError(message)
        } else if (frame.type === 'exit') {
          const message = frame.reason === 'closed' ? '会话已结束' : `进程已退出 (${frame.code ?? '?'})`
          term.write(`\r\n${message}\r\n`)
          onExit?.(message)
        }
      }
      ws.onclose = () => { if (!disposed) term.write('\r\n连接已关闭\r\n') }
      ws.onerror = () => { setError('终端连接失败') }
      cleanup = () => {
        observer?.disconnect()
        ws?.close()
        term.dispose()
      }
    })().catch(() => setError('终端组件加载失败'))
    return () => { disposed = true; cleanup() }
  }, [session, transport, onExit])
  return (
    <div className="takeover__terminal" data-takeover-terminal>
      <div className="takeover__xterm" ref={nodeRef} />
      {error ? <p className="takeover__error" role="status">{error}</p> : null}
    </div>
  )
}

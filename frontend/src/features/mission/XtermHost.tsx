import { useEffect, useRef, useState, type MutableRefObject } from 'react'
import type { TerminalSessionDto } from '../../contracts/api'
import type { TerminalTarget } from './terminalTarget'
import type { KernelTransport } from '../../lib/transport'
import { getAppearanceMode, resolveAppearance, subscribeAppearance } from '../../lib/appearance'
import { DEFAULT_TERMINAL_THEMES } from '../../vendor/orca/src/shared/terminal-themes/defaults'
import '@xterm/xterm/css/xterm.css'

export interface XtermHostProps {
  session: TerminalSessionDto
  transport: KernelTransport
  taskId: string
  target: TerminalTarget
  sessionRef: MutableRefObject<TerminalSessionDto | null>
  onStatus: (label: string) => void
}
type Frame = { type?: string; data?: string; message?: string; code?: number; reason?: string }

export function XtermHost({ session, transport, taskId, target, onStatus, sessionRef }: XtermHostProps) {
  const nodeRef = useRef<HTMLDivElement>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    const node = nodeRef.current
    if (!node) return
    let disposed = false
    let exited = false
    let socket: WebSocket | undefined
    let retry = 0
    let firstConnect = true
    let timer = 0
    let firstOutput = 0
    onStatus("正在初始化终端")
    let cleanup = () => {}
    const stopped = () => disposed || exited
    function fail(reason: string) {
      if (stopped()) return
      setError(reason); onStatus('已断开'); exited = true
    }
    async function mount(element: HTMLDivElement) {
      const [{ Terminal }, { FitAddon }] = await Promise.all([import('@xterm/xterm'), import('@xterm/addon-fit')])
      if (disposed) return
      const theme = () => DEFAULT_TERMINAL_THEMES[resolveAppearance(getAppearanceMode()) === 'dark' ? 'Ghostty Default Style Dark' : 'Builtin Tango Light']
      const term = new Terminal({ theme: theme(), fontFamily: '"JetBrains Mono", "SF Mono", Menlo, monospace',
        fontSize: 13, lineHeight: 1.35, cursorBlink: true, scrollback: 3000, minimumContrastRatio: 4.5 })
      const fit = new FitAddon()
      term.loadAddon(fit)
      term.open(element)
      const syncTheme = () => {
        const palette = theme()
        term.options.theme = palette
        if (element.parentElement) element.parentElement.style.backgroundColor = palette.background ?? ''
      }
      syncTheme()
      const unsubscribe = subscribeAppearance(syncTheme)
      const send = (frame: unknown) => {
        if (!stopped() && socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify(frame))
      }
      term.onData(data => send({ type: 'input', data }))
      let lastDimensions = ''
      const resize = () => {
        if (disposed || !element.clientWidth || !element.clientHeight) return
        fit.fit()
        const dimensions = term.cols + ':' + term.rows
        if (socket?.readyState !== WebSocket.OPEN || lastDimensions === dimensions) return
        lastDimensions = dimensions
        send({ type: 'resize', cols: term.cols, rows: term.rows })
      }
      // WebGL uses physical pixel sizes while xterm computes cells from CSS size × DPR.
      // On displays reporting incompatible sizes, keep the DOM renderer to avoid clipped lines.
      let renderer: import('@xterm/addon-webgl').WebglAddon | undefined
      let requested = false
      let compatible = true
      const observer = new ResizeObserver(([entry]) => {
        if (disposed || !entry?.contentRect.width || !entry.contentRect.height) return
        const device = entry.devicePixelContentBoxSize?.[0]
        const dpr = window.devicePixelRatio
        compatible = !device || (Math.abs(device.inlineSize - entry.contentRect.width * dpr) < 3 &&
          Math.abs(device.blockSize - entry.contentRect.height * dpr) < 3)
        if (!compatible && renderer) { renderer.dispose(); renderer = undefined }
        if (compatible && !requested) {
          requested = true
          void import('@xterm/addon-webgl').then(({ WebglAddon }) => {
            if (disposed || !compatible || !element.clientWidth || !element.clientHeight) return
            const addon = new WebglAddon()
            addon.onContextLoss(() => { addon.dispose(); renderer = undefined; resize() })
            term.loadAddon(addon)
            renderer = addon
            resize()
          }).catch(() => { /* DOM rendering is the fallback on systems without GPU support. */ })
        }
        resize()
      })
      observer.observe(element)
      cleanup = () => { unsubscribe(); observer.disconnect(); term.dispose() }
      function attach(ticket: TerminalSessionDto) {
        const ws = transport.terminalSocket(ticket)
        socket = ws
        ws.onopen = () => {
          if (stopped()) return
          lastDimensions = ''
          onStatus('等待执行机'); resize()
          firstOutput = window.setTimeout(() => {
            if (!stopped()) onStatus('尚未收到输出，请检查执行机连接')
          }, 8000)
          // The connection may finish while the user is typing next to it.
          if (firstConnect && element.clientWidth
            && element.closest('[data-takeover-panel]')?.contains(document.activeElement)) term.focus()
          firstConnect = false
        }
        ws.onmessage = event => {
          if (stopped()) return
          let frame: Frame
          try { frame = JSON.parse(String(event.data)) as Frame } catch { return }
          if (frame.type === 'output' && frame.data) { window.clearTimeout(firstOutput); retry = 0; onStatus('已连接'); term.write(frame.data) }
          if (frame.type === 'error') fail(frame.message || (target.mode === 'resume' ? '无法恢复原会话' : '终端不可用'))
          if (frame.type === 'exit') {
            exited = true
            onStatus(frame.reason === 'closed' ? '会话已结束' : `已退出 (${frame.code ?? '?'})`)
          }
        }
        ws.onclose = e => {
          window.clearTimeout(firstOutput)
          if (stopped()) return
          if (e.code >= 4000 || retry >= 3) { fail('会话已断开，请重新连接'); return }
          onStatus('正在重连')
          timer = window.setTimeout(async () => {
            if (stopped()) return
            try {
              const next = await transport.openTerminal(taskId, target, ticket.terminal_id)
              if (stopped()) return
              if (next.terminal_id !== ticket.terminal_id) { fail('会话已变化，请重新选择工作机'); return }
              sessionRef.current = next
              attach(next)
            } catch { fail('会话已结束，请重新连接') }
          }, 500 * 2 ** retry++)
        }
      }
      attach(session)
    }
    void mount(node).catch(() => fail('终端初始化失败，请重新连接'))
    return () => { disposed = true; window.clearTimeout(firstOutput); window.clearTimeout(timer); socket?.close(); cleanup() }
  }, [session, transport, taskId, target, onStatus, sessionRef])
  return <div className="terminal-view" data-takeover-terminal>
    <div className="terminal-pad"><div className="terminal-fit" ref={nodeRef} /></div>
    {error && <p role="alert">{error}</p>}
  </div>
}

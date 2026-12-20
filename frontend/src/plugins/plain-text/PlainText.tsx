import { useEffect, useState } from 'react'
import type { RendererProps } from '../../registry/renderers'
import { PluginState } from '../shared/PluginPage'
import './plain-text.css'

export default function PlainText({ artifact, transport }: RendererProps) {
  const [text, setText] = useState('')
  const [status, setStatus] = useState<'loading' | 'ready' | 'error'>(transport ? 'loading' : 'error')
  const [attempt, retry] = useState(0)
  useEffect(() => {
    if (!transport) { setStatus('error'); return }
    const controller = new AbortController()
    setStatus('loading')
    setText('')
    void transport.fetchArtifact(artifact.sha256, controller.signal).then(bytes => {
      if (controller.signal.aborted) return
      setText(new TextDecoder().decode(bytes.slice(0, 65536)) +
        (bytes.byteLength > 65536 ? '\n仅显示前 64 KiB，请下载查看全文。' : ''))
      setStatus('ready')
    }).catch(() => { if (!controller.signal.aborted) setStatus('error') })
    return () => controller.abort()
  }, [artifact.sha256, transport, attempt])
  if (!transport) return <PluginState compact variant="offline" title="未连接读取通道"
    description="请打开工作区连接后重试。" />
  if (status === 'loading') return <PluginState compact variant="loading" title="正在读取…" />
  if (status === 'error') return <PluginState compact variant="error" title="无法读取正文"
    description="请收起后重试，或重新打开该产物。" onRetry={() => retry(n => n + 1)} retryLabel="重新读取" />
  return <pre className="plain-text-artifact">{text}</pre>
}

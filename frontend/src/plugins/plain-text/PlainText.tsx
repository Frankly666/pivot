import { useEffect, useState } from 'react'
import type { RendererProps } from '../../registry/renderers'

export default function PlainText({ artifact, transport }: RendererProps) {
  const [text, setText] = useState('正在读取…')
  useEffect(() => {
    if (!transport) return
    const controller = new AbortController()
    void transport.fetchArtifact(artifact.sha256, controller.signal).then(bytes => {
      if (!controller.signal.aborted) setText(new TextDecoder().decode(bytes.slice(0, 65536)) +
        (bytes.byteLength > 65536 ? '\n仅显示前 64 KiB，请下载查看全文。' : ''))
    }).catch(() => { if (!controller.signal.aborted) setText('无法读取，请收起后重试。') })
    return () => controller.abort()
  }, [artifact.sha256, transport])
  return <pre style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{transport ? text : '未连接读取通道'}</pre>
}

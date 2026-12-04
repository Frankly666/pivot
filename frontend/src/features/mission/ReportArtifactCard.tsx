/** Renderer for `report` artifacts: the report body shown inline, plus a link to the original. */

import { useEffect, useState } from 'react'
import type { RendererProps } from '../../registry/renderers'
import { Markdown } from '../../lib/markdown'

export const REPORT_PREVIEW_BYTES = 256 * 1024

type ReportState =
  | { readonly status: 'loading' }
  | { readonly status: 'failed'; readonly message: string }
  | { readonly status: 'ready'; readonly text: string; readonly truncated: boolean }

function formatSize(size: number | undefined): string | null {
  if (!size) return null
  if (size < 1024) return `${size} B`
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KiB`
  return `${(size / (1024 * 1024)).toFixed(1)} MiB`
}

/** Only the first REPORT_PREVIEW_BYTES are decoded, so an oversized report never stalls the page. */
export function decodeReport(buffer: ArrayBuffer): { text: string; truncated: boolean } {
  const truncated = buffer.byteLength > REPORT_PREVIEW_BYTES
  const head = truncated ? buffer.slice(0, REPORT_PREVIEW_BYTES) : buffer
  const text = new TextDecoder('utf-8').decode(head)
  // A multi-byte character cut by the byte limit decodes to one trailing U+FFFD; drop it.
  return { text: truncated ? text.replace(/\uFFFD$/, '') : text, truncated }
}

export default function ReportArtifactCard({ artifact, href, transport }: RendererProps) {
  const [state, setState] = useState<ReportState>({ status: 'loading' })
  const size = formatSize(artifact.size)
  const url = href ?? artifact.uri

  useEffect(() => {
    // The detail always hands the transport in; without it there is nothing to read and nothing to show.
    if (!transport) {
      setState({ status: 'failed', message: '未连接读取通道' })
      return
    }
    const controller = new AbortController()
    let active = true
    setState({ status: 'loading' })
    void transport.fetchArtifact(artifact.sha256, controller.signal)
      .then((buffer) => { if (active) setState({ status: 'ready', ...decodeReport(buffer) }) })
      .catch((cause: unknown) => {
        if (!active || controller.signal.aborted) return
        setState({ status: 'failed', message: cause instanceof Error ? cause.message : '读取失败' })
      })
    return () => { active = false; controller.abort() }
  }, [transport, artifact.sha256])

  return (
    <article className="report" data-artifact-kind={artifact.kind} data-report-state={state.status}>
      <header className="report__head">
        <span className="report__title" title={artifact.title}>{artifact.title || artifact.kind}</span>
        {size ? <span className="report__size">{size}</span> : null}
        <a className="report__open" href={url} target="_blank" rel="noreferrer">打开原文</a>
      </header>
      {state.status === 'loading' ? <p className="report__status" role="status">正在读取报告…</p> : null}
      {state.status === 'failed' ? (
        <p className="report__status is-error" role="alert">
          报告读取失败：{state.message}。可用上方「打开原文」查看。
        </p>
      ) : null}
      {state.status === 'ready' ? (
        <>
          <Markdown className="report__body" text={state.text} />
          {state.truncated ? (
            <p className="report__more">
              只显示前 256 KB。<a href={url} target="_blank" rel="noreferrer">打开原文</a>
            </p>
          ) : null}
        </>
      ) : null}
    </article>
  )
}

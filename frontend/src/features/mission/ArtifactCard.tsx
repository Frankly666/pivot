/** Collapsible artifact/plan preview card. Replaces the flat evidence wall in task details. */
import './OrcaEvidenceMobile.css'
import { Suspense, useState } from 'react'
import { ChevronRight } from 'lucide-react'
import type { ArtifactDto } from '../../contracts/api'
import type { KernelTransport } from '../../lib/transport'
import { resolveArtifactRenderer } from '../../registry/renderers'

export function artifactLineCount(text: string): number {
  return text.replace(/\r\n?/g, '\n').split('\n').filter((line) => line.trim() !== '').length
}

function formatSize(size: number | undefined): string | null {
  if (!size) return null
  if (size < 1024) return `${size} B`
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KiB`
  return `${(size / (1024 * 1024)).toFixed(1)} MiB`
}

export function ArtifactCard({ artifact, href, transport }: {
  readonly artifact: ArtifactDto
  readonly href?: string
  readonly transport: KernelTransport
}) {
  const [open, setOpen] = useState(false)
  const Renderer = resolveArtifactRenderer(artifact.kind)
  const size = formatSize(artifact.size)
  const title = artifact.title || artifact.kind
  // The DTO has no line count; only the byte size is real. Never invent a line count.
  const count = artifact.size ? `${size} · ${artifact.kind}` : artifact.kind
  return (
    <article className="artifact-card" data-artifact-card={open ? 'open' : 'closed'} data-artifact-kind={artifact.kind}>
      <button type="button" className="artifact-card__head" aria-expanded={open} onClick={() => setOpen((value) => !value)}>
        <ChevronRight size={13} className="artifact-card__chevron" aria-hidden="true" />
        <span className="artifact-card__title" title={title}>{title}</span>
        <span className="artifact-card__count">{count}</span>
        <span className="artifact-card__action">{open ? '收起' : '展开预览'}</span>
      </button>
      {open ? (
        <div className="artifact-card__body" data-artifact-card-body>
          <Suspense fallback={<p className="artifact-card__empty">正在读取预览…</p>}>
            <Renderer artifact={artifact} href={href} transport={transport} />
          </Suspense>
        </div>
      ) : null}
    </article>
  )
}

import type { RendererProps } from '../../registry/renderers'

function formatSize(size: number | undefined): string | null {
  if (!size) return null
  if (size < 1024) return `${size} B`
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KiB`
  return `${(size / (1024 * 1024)).toFixed(1)} MiB`
}

/** Renderer for `report` artifacts: a titled document chip that opens the report in a new window. */
export default function ReportArtifactCard({ artifact, href }: RendererProps) {
  const size = formatSize(artifact.size)
  return (
    <a className="chip art-report" data-artifact-kind={artifact.kind} href={href ?? artifact.uri} target="_blank" rel="noreferrer" title={artifact.title}>
      <span className="art-report__title">{artifact.title || artifact.kind}</span>
      {size ? <span className="art-report__size">{size}</span> : null}
    </a>
  )
}

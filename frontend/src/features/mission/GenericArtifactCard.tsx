import type { RendererProps } from '../../registry/renderers'

export default function GenericArtifactCard({ artifact, href }: RendererProps) {
  return (
    <a className="chip" href={href ?? artifact.uri} target="_blank" rel="noreferrer">
      <span>{artifact.title || artifact.kind}</span>
      {artifact.size ? <span>({artifact.size} B)</span> : null}
    </a>
  )
}

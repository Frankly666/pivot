import type { ArtifactDto } from '../../contracts/api'

export default function GenericArtifactCard({ artifact }: { readonly artifact: ArtifactDto }) {
  return (
    <a className="chip" href={artifact.uri} target="_blank" rel="noreferrer">
      <span>{artifact.title || artifact.kind}</span>
      {artifact.size ? <span>({artifact.size} B)</span> : null}
    </a>
  )
}

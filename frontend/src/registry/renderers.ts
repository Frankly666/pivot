import { getViews, views } from './plugins'
import { lazy } from 'react'
import type { ArtifactDto } from '../contracts/api'
import type { KernelTransport } from '../lib/transport'

export interface RendererProps {
  readonly artifact: ArtifactDto
  /** Already resolved by transport.resolveHref so the link works under any API base. */
  readonly href?: string
  /** The single network boundary; renderers that read artifact bytes must go through it. */
  readonly transport?: KernelTransport
}

const GenericArtifactCard = lazy(() => import('../features/mission/GenericArtifactCard'))
export const RENDERERS = views.renderers

export function resolveArtifactRenderer(kind: string) {
  const current = getViews().renderers
  return Object.hasOwn(current, kind) ? current[kind] : GenericArtifactCard
}

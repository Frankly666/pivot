/** Artifact renderers registry with safe generic fallback (02 §3.8, G8-T6). */

import { lazy, type ComponentType, type LazyExoticComponent } from 'react'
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
const ReportArtifactCard = lazy(() => import('../features/mission/ReportArtifactCard'))

export const RENDERERS: Readonly<Record<string, LazyExoticComponent<ComponentType<RendererProps>>>> = {
  report: ReportArtifactCard,
}

export function resolveArtifactRenderer(kind: string): LazyExoticComponent<ComponentType<RendererProps>> {
  return RENDERERS[kind] ?? GenericArtifactCard
}

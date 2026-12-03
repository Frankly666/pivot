/** Artifact renderers registry with safe generic fallback (02 §3.8, G8-T6). */

import { lazy, type ComponentType, type LazyExoticComponent } from 'react'
import type { ArtifactDto } from '../contracts/api'

export interface RendererProps {
  readonly artifact: ArtifactDto
}

const GenericArtifactCard = lazy(() => import('../features/mission/GenericArtifactCard'))

export const RENDERERS: Readonly<Record<string, LazyExoticComponent<ComponentType<RendererProps>>>> = {}

export function resolveArtifactRenderer(kind: string): LazyExoticComponent<ComponentType<RendererProps>> {
  return RENDERERS[kind] ?? GenericArtifactCard
}
